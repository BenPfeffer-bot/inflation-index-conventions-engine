"""INSEE BDM parser and FRCPI_XT fixings build (stored samples, no network).

Fixtures are real responses trimmed to a few months: the France series of bases 1998, 2015 and 2025
for 1998, 1999-01..02, 2006-01..02, 2015-11..2016-01 and 2025-11..2026-02.
"""

import re
import shutil
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

import tomllib

from iice.ingest import insee
from iice.ingest.common import read_fixings, write_fixings

FIXTURES = Path(__file__).parent / "fixtures" / "insee"
ROOT = Path(__file__).resolve().parents[2]


def test_series_are_the_bases_of_the_index_definition():
    with open(ROOT / "data" / "indices" / "FRCPI_XT.toml", "rb") as f:
        bases = tomllib.load(f)["bases"]
    assert insee.SERIES == {b["id"]: b["series_key"] for b in bases}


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


def test_build_writes_insee_rows_then_revisions_and_is_idempotent(tmp_path):
    out = tmp_path / "FRCPI_XT.csv"
    stats = insee.update_fixings(out, FIXTURES, retrieved_on="2026-12-01")
    rows = read_fixings(out)
    n = sum(len(insee.load_series(FIXTURES, i).values) for i in insee.SERIES.values())
    assert len(rows) == stats["new"] == n
    assert all(r.vintage == "final" and r.revision == 0 and r.publisher == "INSEE" for r in rows)
    assert {r.source_key for r in rows} == {f"insee-bdm-{i}" for i in insee.SERIES.values()}
    by = {(r.ref_month, r.base): r for r in rows}
    assert by[("2025-12", "2015=100")].value == "119.76"
    stats = insee.update_fixings(out, FIXTURES, retrieved_on="2026-12-02")
    assert (stats["new"], stats["revised"], stats["unchanged"]) == (0, 0, n)

    raw = tmp_path / "raw"
    shutil.copytree(FIXTURES, raw)
    p = raw / "011814056.xml"
    text = re.sub(r'(TIME_PERIOD="2026-01" OBS_VALUE=")[^"]*"', r'\g<1>99.58"', p.read_text(encoding="utf-8"))
    p.write_text(text, encoding="utf-8")
    stats = insee.update_fixings(out, raw, retrieved_on="2026-12-03")
    assert stats["revised"] == 1
    jan = [r for r in read_fixings(out) if (r.ref_month, r.base) == ("2026-01", "2025=100")]
    assert [(r.value, r.vintage, r.revision) for r in jan] == [("99.57", "final", 0), ("99.58", "revised", 1)]


def test_provisional_observation_waits_for_its_definitive_value(tmp_path):
    raw = tmp_path / "raw"
    shutil.copytree(FIXTURES, raw)
    p = raw / "011814056.xml"
    good = p.read_text(encoding="utf-8")
    p.write_text(good.replace('OBS_VALUE="100.2" OBS_STATUS="A" OBS_QUAL="DEF"',
                              'OBS_VALUE="100.3" OBS_STATUS="A" OBS_QUAL="PROV"'), encoding="utf-8")
    out = tmp_path / "FRCPI_XT.csv"
    stats = insee.update_fixings(out, raw, retrieved_on="2026-03-01")
    assert stats["not_definitive"] == [("2026-02", "2025=100")]
    assert not [r for r in read_fixings(out) if (r.ref_month, r.base) == ("2026-02", "2025=100")]

    p.write_text(good, encoding="utf-8")  # INSEE now serves the month as definitive
    stats = insee.update_fixings(out, raw, retrieved_on="2026-03-15")
    assert stats["new"] == 1 and stats["not_definitive"] == []
    feb = [r for r in read_fixings(out) if (r.ref_month, r.base) == ("2026-02", "2025=100")]
    assert [(r.value, r.vintage, r.revision) for r in feb] == [("100.2", "final", 0)]


def test_build_refuses_a_series_whose_title_has_another_base(tmp_path):
    raw = tmp_path / "raw"
    shutil.copytree(FIXTURES, raw)
    p = raw / "011814056.xml"
    p.write_text(p.read_text(encoding="utf-8").replace("Base 2025", "Base 2030"), encoding="utf-8")
    with pytest.raises(ValueError, match="base 2030=100, expected 2025=100"):
        insee.update_fixings(tmp_path / "out.csv", raw)
    assert not (tmp_path / "out.csv").exists()


def _latest(rows) -> dict:
    """(ref_month, base) -> (value, source_key) of the highest revision; the store keeps the older ones."""
    out = {}
    for r in sorted(rows, key=lambda r: r.revision):
        out[(r.ref_month, r.base)] = (Decimal(r.value), r.source_key)
    return out


def _assert_store_matches_a_fresh_build(raw: Path, store: Path, tmp_path: Path) -> None:
    out = tmp_path / "fresh.csv"
    insee.update_fixings(out, raw, retrieved_on="2026-12-01")
    assert _latest(read_fixings(out)) == _latest(read_fixings(store))


def test_stored_fixings_match_a_fresh_build_from_the_raw_files(tmp_path):
    raw, store = ROOT / "data/raw/insee", ROOT / "data/fixings/FRCPI_XT.csv"
    if not (raw.exists() and store.exists()):
        pytest.skip("raw files not present")
    _assert_store_matches_a_fresh_build(raw, store, tmp_path)


def test_a_store_holding_revisions_matches_a_fresh_build(tmp_path):
    store = tmp_path / "store.csv"
    insee.update_fixings(store, FIXTURES, retrieved_on="2026-12-01")
    raw = tmp_path / "raw"
    shutil.copytree(FIXTURES, raw)
    p = raw / "011814056.xml"
    p.write_text(p.read_text(encoding="utf-8").replace('OBS_VALUE="99.57"', 'OBS_VALUE="99.58"'), encoding="utf-8")
    insee.update_fixings(store, raw, retrieved_on="2026-12-02")
    _assert_store_matches_a_fresh_build(raw, store, tmp_path)


LEGACY_STORE = FIXTURES / "FRCPI_XT_before_adr17.csv"  # the store on main, cut to the fixture months


def test_a_store_written_before_adr17_is_migrated_to_the_bdm_keys(tmp_path):
    store = tmp_path / "FRCPI_XT.csv"
    legacy = read_fixings(LEGACY_STORE)
    # a month revised locally: first value 99.4, then 99.5, the value the BDM serves today
    rows = [replace(legacy[0], value="99.4")] + legacy[1:] + [
        replace(legacy[0], vintage="revised", revision=1, retrieved_on="2026-12-02")]
    write_fixings(store, rows)

    stats = insee.update_fixings(store, FIXTURES, retrieved_on="2026-12-04")
    expected = insee.date_first_publications(  # ADR-0021, tested in test_frcpi_publication_times.py
        [replace(r, source_key=f"insee-bdm-{insee.SERIES[r.base]}") for r in rows], FIXTURES)
    assert sorted(read_fixings(store), key=str) == sorted(expected, key=str)
    assert stats["migrated_from_aft"] == 13
    assert (stats["new"], stats["revised"], stats["unchanged"]) == (0, 0, len(legacy))
    stats = insee.update_fixings(store, FIXTURES, retrieved_on="2026-12-05")
    assert stats["migrated_from_aft"] == 0 and stats["new"] == 0


def test_a_legacy_row_the_bdm_does_not_confirm_stops_the_run(tmp_path):
    store = tmp_path / "FRCPI_XT.csv"
    store.write_text(LEGACY_STORE.read_text(encoding="utf-8").replace(
        "2025-12,2025=100,99.95,final,0,INSEE,,aft-oati-ipc", "2025-12,2025=100,99.96,final,0,INSEE,,aft-oati-ipc"),
        encoding="utf-8")
    before = store.read_bytes()
    with pytest.raises(ValueError, match=r"1 aft-oati-ipc rows differ from the INSEE BDM.*2025-12 2025=100 99\.96 "
                                         r"\(BDM 99\.95\)"):
        insee.update_fixings(store, FIXTURES)
    assert store.read_bytes() == before
