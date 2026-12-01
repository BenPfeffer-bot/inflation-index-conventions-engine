"""INSEE BDM parser, series choice and AFT attestation for FRCPI_XT (stored samples, no network).

Fixtures are real responses trimmed to a few months: the six candidate BDM series (France and
metropolitan France, bases 1998, 2015, 2025) for 1998, 1999-01..02, 2006-01..02, 2015-11..2016-01
and 2025-11..2026-02, and the same months of sheet Ind_FR of the AFT file 2026-11_IPC.xls, written
as CSV (cells as repr of the xlrd float).
"""

import re
import shutil
import sys
from decimal import Decimal
from pathlib import Path

try:
    import iice.ingest.insee  # noqa: F401  (installed package)
except ImportError:  # running from a checkout without the package installed
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from iice.ingest import insee
from iice.ingest.common import read_fixings

FIXTURES = Path(__file__).parent / "fixtures" / "insee"
AFT = FIXTURES / "IPC_extract.csv"


def _series(raw=FIXTURES):
    return insee.load_all(raw)


def _aft():
    return insee.parse_aft_xls(AFT)


# --- BDM parser ----------------------------------------------------------------------------------

def test_parse_keeps_served_strings_and_metadata():
    s = insee.load_series(FIXTURES, "011814056")
    assert s.base == "2025=100"
    assert s.decimals == 2
    assert "France - Ensemble hors Tabac" in s.title_fr
    assert s.values["2025-12"] == "99.95"
    assert s.values["2026-02"] == "100.2"  # trailing zero dropped by the BDM, stored as served
    assert set(s.qual.values()) == {"DEF"}
    old = insee.load_series(FIXTURES, "000641194")
    assert old.base == "1998=100"
    assert old.values["1999-01"] == "99.6"  # 1 decimal up to 2005
    assert old.values["2006-01"] == "111.78"
    assert len(old.values) == 18


def test_parse_rejects_error_wrong_series_bad_value_and_duplicate():
    good = (FIXTURES / "011814056.xml").read_text(encoding="utf-8")
    err = ('<?xml version="1.0" encoding="UTF-8"?><mes:Error xmlns:mes="m"><mes:ErrorMessage code="100">'
           '<com:Text xmlns:com="c">No results found.</com:Text></mes:ErrorMessage></mes:Error>')
    with pytest.raises(ValueError, match="No results found"):
        insee.parse_sdmx(err, "011814056")
    with pytest.raises(ValueError, match="expected one series"):
        insee.parse_sdmx(good, "011814062")
    with pytest.raises(ValueError, match="bad OBS_VALUE"):
        insee.parse_sdmx(good.replace('OBS_VALUE="99.95"', 'OBS_VALUE="99,95"'), "011814056")
    obs = re.search(r'<Obs TIME_PERIOD="2025-12"[^>]*/>', good).group(0)
    with pytest.raises(ValueError, match="duplicate month 2025-12"):
        insee.parse_sdmx(good.replace(obs, obs + obs), "011814056")


# --- AFT file ------------------------------------------------------------------------------------

def test_aft_publications_and_conversions():
    a = _aft()
    assert a.published["2025=100"] == {"2025-12": Decimal("99.95"), "2026-01": Decimal("99.57"),
                                       "2026-02": Decimal("100.2")}
    assert a.published["2015=100"]["2015-12"] == Decimal("100.04")
    assert a.published["2015=100"]["2025-12"] == Decimal("119.76")
    assert "2025-11" in a.converted["2025=100"]  # 5-decimal conversion, never a fixing
    assert "2015-11" in a.converted["2015=100"]
    # base 1998 before 1999-01: base 1990 x 100/114.9, including the cells printed 100.0
    assert a.converted["1998=100"] == [f"1998-{m:02d}" for m in range(1, 13)]
    assert min(a.published["1998=100"]) == "1999-01"


def test_aft_rejects_base_1998_cell_that_is_not_the_base_1990_conversion():
    header, rows = insee.read_aft_csv(AFT)
    c98 = header.index("base1998")
    month, cells = rows[7]  # 1998-08, printed 100.0
    assert month == "1998-08" and cells[c98] == 100.0
    cells[c98] = 100.1
    with pytest.raises(ValueError, match="1998-08 base 1998 100.1 is not base 1990"):
        insee.parse_aft(header, rows)


# --- series choice (ADR-0011) --------------------------------------------------------------------

def test_choice_keeps_the_france_series_in_every_base():
    choices = insee.choose(_series(), _aft())
    assert {b: c.winner for b, c in choices.items()} == {
        "1998=100": "000641194", "2015=100": "001763852", "2025=100": "011814056"}
    assert choices["2025=100"].discriminating == ["2025-12"]  # AFT 99.95, métropole 99.94
    assert choices["2025=100"].mismatches["011814062"] == [("2025-12", "99.95", "99.94")]
    assert choices["1998=100"].discriminating == ["2006-01", "2006-02", "2015-11", "2015-12"]
    assert all(not choices[b].mismatches[c.winner] for b, c in choices.items())


def test_choice_without_discriminating_month_or_with_two_matches_has_no_winner():
    series = _series()
    met = series["011814062"]
    met.values["2025-12"] = "99.95"  # now both candidates agree everywhere the AFT publishes
    ch = insee.choose(series, _aft())["2025=100"]
    assert ch.winner is None and "no discriminating month" in ch.reason
    series = _series()
    series["011814056"].values["2025-12"] = "99.93"  # France now wrong, métropole wrong too
    ch = insee.choose(series, _aft())["2025=100"]
    assert ch.winner is None and "0 candidates" in ch.reason


# --- attestation and fixings ---------------------------------------------------------------------

def test_attest_uses_aft_first_publications_and_never_a_conversion():
    series, aft = _series(), _aft()
    a = insee.attest(series, aft, insee.choose(series, aft), "2026-12-01")
    assert not a.errors and not a.differs
    assert {b: len(v) for b, v in a.attested.items()} == {"1998=100": 6, "2015=100": 4, "2025=100": 3}
    aft_rows = [r for r in a.rows if r.source_key == insee.AFT_SOURCE]
    assert all(len(r.value.partition(".")[2]) <= 2 for r in a.rows)
    assert ("2026-02", "2025=100", "100.2") in {(r.ref_month, r.base, r.value) for r in aft_rows}
    assert "1998-08" in a.not_attested["1998=100"]  # AFT 100.0 there is a conversion


def test_build_writes_revision0_then_revised_and_is_idempotent(tmp_path):
    out = tmp_path / "FRCPI_XT.csv"
    stats, _ = insee.update_fixings(out, FIXTURES, AFT, retrieved_on="2026-12-01")
    rows = read_fixings(out)
    assert len(rows) == 18 + 21 + 23
    assert stats["revised"] == 0
    by = {(r.ref_month, r.base): r for r in rows}
    assert by[("2025-12", "2025=100")].source_key == "aft-oati-ipc"
    assert by[("2025-12", "2015=100")].value == "119.76"
    assert by[("2025-11", "2025=100")].source_key == "insee-bdm-011814056"  # AFT has a conversion only
    assert all(r.vintage == "final" and r.revision == 0 and r.publisher == "INSEE" for r in rows)
    stats, _ = insee.update_fixings(out, FIXTURES, AFT, retrieved_on="2026-12-02")
    assert stats["new"] == 0 and stats["revised"] == 0 and len(read_fixings(out)) == len(rows)

    # INSEE now serves another value for an attested month (in both candidates, so the month does not
    # discriminate): a revised row, revision 0 unchanged
    raw = tmp_path / "raw"
    shutil.copytree(FIXTURES, raw)
    for idbank in ("011814056", "011814062"):
        p = raw / f"{idbank}.xml"
        text = re.sub(r'(TIME_PERIOD="2026-01" OBS_VALUE=")[^"]*"', r'\g<1>99.58"', p.read_text(encoding="utf-8"))
        p.write_text(text, encoding="utf-8")
    stats, report = insee.update_fixings(out, raw, AFT, retrieved_on="2026-12-03")
    assert stats["revised"] == 1
    jan = [r for r in read_fixings(out) if (r.ref_month, r.base) == ("2026-01", "2025=100")]
    assert [(r.value, r.vintage, r.revision, r.source_key) for r in jan] == [
        ("99.57", "final", 0, "aft-oati-ipc"), ("99.58", "revised", 1, "insee-bdm-011814056")]
    assert "2025=100 2026-01: AFT 99.57, INSEE now 99.58" in report


def test_build_stops_when_no_series_is_chosen(tmp_path):
    raw = tmp_path / "raw"
    shutil.copytree(FIXTURES, raw)
    p = raw / "011814062.xml"
    p.write_text(p.read_text(encoding="utf-8").replace('OBS_VALUE="99.94"', 'OBS_VALUE="99.95"'), encoding="utf-8")
    with pytest.raises(ValueError, match="no series chosen"):
        insee.update_fixings(tmp_path / "out.csv", raw, AFT)
    assert not (tmp_path / "out.csv").exists()


def test_stored_fixings_match_a_fresh_build_from_the_raw_files(tmp_path):
    root = Path(__file__).resolve().parents[2]
    raw, aft, store = root / "data/raw/insee", root / "data/raw/aft-oati/2026-11_IPC.xls", root / "data/fixings/FRCPI_XT.csv"
    if not (raw.exists() and aft.exists() and store.exists()):
        pytest.skip("raw files not present")
    pytest.importorskip("xlrd")
    out = tmp_path / "FRCPI_XT.csv"
    insee.update_fixings(out, raw, aft, retrieved_on="2026-12-01")
    key = lambda r: (r.ref_month, r.base, r.value, r.vintage, r.revision, r.source_key)  # noqa: E731
    assert sorted(map(key, read_fixings(out))) == sorted(map(key, read_fixings(store)))
