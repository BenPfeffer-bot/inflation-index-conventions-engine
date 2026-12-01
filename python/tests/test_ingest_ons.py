"""ONS RPI (CHAW) parser and fixings build (stored sample of the generator CSV, no network).

The fixture is the real file trimmed to its header, one annual row, two quarterly rows and the
sixteen contiguous monthly rows 1987 JAN to 1988 APR.
"""

import shutil
import sys
from pathlib import Path

try:
    import iice.ingest.ons  # noqa: F401  (installed package)
except ImportError:  # running from a checkout without the package installed
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from iice.ingest import ons
from iice.ingest.common import read_fixings

FIX = Path(__file__).parent / "fixtures" / "ons"
LAST = ons.parse_ons_csv((FIX / "chaw_sample.csv").read_text(encoding="utf-8")).values["1988-04"]


def sample() -> str:
    return (FIX / "chaw_sample.csv").read_text(encoding="utf-8")


def test_parse_keeps_monthly_rows_only_as_published_strings():
    s = ons.parse_ons_csv(sample())
    assert (s.cdid, s.dataset, s.title) == ("CHAW", "MM23", "RPI All Items Index: Jan 1987=100")
    assert s.release_date == "18-11-2026"
    assert s.values["1987-01"] == "100.0"  # trailing zero kept
    assert s.values["1987-12"] == "103.3"
    assert s.values["1988-04"] == "105.8"
    assert "1987" not in s.values and not any("Q" in m for m in s.values)  # annual and quarterly rows dropped


def test_parse_rejects_a_gap_a_duplicate_a_bad_value_and_another_series():
    lines = sample().splitlines()
    gap = "\n".join(x for x in lines if not x.startswith('"1987 MAR"'))
    with pytest.raises(ValueError, match="missing months"):
        ons.parse_ons_csv(gap)
    with pytest.raises(ValueError, match="duplicate month"):
        ons.parse_ons_csv(sample() + '"1987 JAN","100.0"\n')
    with pytest.raises(ValueError, match="bad value"):
        ons.parse_ons_csv(sample().replace('"1987 FEB","100.4"', '"1987 FEB","100.43"'))
    with pytest.raises(ValueError, match="expected CHAW"):
        ons.parse_ons_csv(sample().replace('"CDID","CHAW"', '"CDID","L522"'))
    with pytest.raises(ValueError):
        ons.parse_ons_csv("<html><body>Just a moment...</body></html>")


def test_month_add():
    assert ons.month_add("1987-12", 1) == "1988-01"
    assert ons.month_add("2026-01", -1) == "2025-12"


def test_snapshot_rows_are_final_revision_zero_ons(tmp_path):
    s = ons.parse_ons_csv(sample())
    rows = ons.build_snapshot(s, "2026-12-01")
    assert len(rows) == len(s.values)
    assert {(r.vintage, r.revision, r.publisher, r.base, r.source_key) for r in rows} == {
        ("final", 0, "ONS", "1987-01=100", "ons-rpi-chaw")}
    assert [r.ref_month for r in rows] == sorted(s.values)


def test_update_fixings_is_idempotent_and_revises_nothing_silently(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    shutil.copy(FIX / "chaw_sample.csv", raw / ons.RAW_NAME)
    out = tmp_path / "UKRPI.csv"
    st = ons.update_fixings(out, raw, "2026-12-01")
    assert st["new"] == st["months"] == 16 and st["first"] == "1987-01" and st["last"] == "1988-04"
    st = ons.update_fixings(out, raw, "2026-12-02")
    assert (st["new"], st["unchanged"], st["revised"]) == (0, 16, 0)
    assert len(read_fixings(out)) == 16
    # a changed ONS value is appended as a revision, never rewritten (and reported)
    (raw / ons.RAW_NAME).write_text(sample().replace('"1988 APR","105.8"', '"1988 APR","999.9"'), encoding="utf-8")
    st = ons.update_fixings(out, raw, "2026-12-03")
    assert st["revised"] == 1
    last = [f for f in read_fixings(out) if f.ref_month == "1988-04"]
    assert [(f.value, f.revision) for f in last] == [(LAST, 0), ("999.9", 1)]


# --- DMO attestation (D4O XLS, D10C XML; real files trimmed, see fixtures/ons) --------------------

def _dmo_dir(tmp_path, d10c=None):
    d = tmp_path / "dmo"
    d.mkdir()
    shutil.copy(FIX / "d4o_rpi_data.xls", d / "20261201 - RPI Data.xls")
    text = d10c if d10c is not None else (FIX / "d10c_sample.xml").read_text(encoding="utf-8")
    (d / "20261201 - Index Ratio Data for Index-linked Gilts with a 3-month Indexation Lag.xml").write_text(
        text, encoding="utf-8")
    return d


def _series(**over):
    s = ons.OnsSeries(values={"2025-10": "407.4", "2025-11": "405.6", "2026-01": "406.4"})
    s.values.update(over)
    return s


def test_parse_d4o_row_and_header(tmp_path):
    rows = ons.parse_d4o(FIX / "d4o_rpi_data.xls")
    assert rows == [{"month": "2026-01", "rpi_1974": "1603.2480", "rpi_1987": "406.4", "published": "2026-02-18"}]


def test_parse_d10c_keeps_first_of_month_lines():
    firsts, n = ons.parse_d10c(FIX / "d10c_sample.xml")
    assert n == 99 and sorted(firsts) == ["2026-01", "2026-02"]
    assert list(firsts["2026-01"]) == ["407.40000"] and len(firsts["2026-01"]["407.40000"]) == 33
    assert list(firsts["2026-02"]) == ["405.60000"]


def test_attest_equal_months_and_d4o(tmp_path):
    att = ons.attest_dmo(_series(), _dmo_dir(tmp_path))
    assert (len(att.compared), att.equal, att.differs, att.gilts) == (2, 2, [], 33)
    assert [(m, o, d) for m, o, d in att.compared] == [("2025-10", "407.4", "407.40000"), ("2025-11", "405.6", "405.60000")]
    assert "equal" in att.d4o[0] and "1974 base 1603.2480 = 1987 x 3.945: yes" in att.d4o[0]
    assert "2 months compared (2025-10..2025-11), 2 equal, 0 differences" in ons.attestation_report(att)


def test_attest_reports_differences_without_rewriting(tmp_path):
    att = ons.attest_dmo(_series(**{"2025-11": "405.7", "2026-01": "406.5"}), _dmo_dir(tmp_path))
    assert att.equal == 1 and len(att.differs) == 1
    assert "ONS 405.7, D10C Ref RPI on 2026-02-01 405.60000" in att.differs[0]
    assert "DIFFERS" in att.d4o[0]


def test_attest_flags_gilts_disagreeing(tmp_path):
    txt = (FIX / "d10c_sample.xml").read_text(encoding="utf-8")
    txt = txt.replace('REFERENCE_RPI="407.40000"', 'REFERENCE_RPI="407.40001"', 1)
    att = ons.attest_dmo(_series(), _dmo_dir(tmp_path, txt))
    assert any("gilts disagree" in x for x in att.differs)
    assert att.equal == 2 and len(att.compared) == 3  # one gilt differs, 32 agree, plus 2025-11


def test_attest_lists_months_without_ons_value(tmp_path):
    s = _series()
    del s.values["2025-11"]
    att = ons.attest_dmo(s, _dmo_dir(tmp_path))
    assert att.not_covered == ["2026-02-01 (RPI 2025-11)"] and att.equal == 1


def test_attest_requires_a_d10c_file(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(FileNotFoundError):
        ons.attest_dmo(_series(), tmp_path / "empty")


# --- CPIH (L522) -----------------------------------------------------------------------------------
# The fixture is the real L522 file trimmed to its header, one annual row, two quarterly rows and the
# sixteen contiguous monthly rows 1988 JAN to 1989 APR.

def cpih_sample() -> str:
    return (FIX / "l522_sample.csv").read_text(encoding="utf-8")


def test_cpih_parse_keeps_monthly_rows_as_published_strings():
    s = ons.parse_ons_csv(cpih_sample(), ons.L522)
    assert (s.cdid, s.dataset, s.title) == ("L522", "MM23", "CPIH INDEX 00: ALL ITEMS 2015=100")
    assert len(s.values) == 16 and min(s.values) == "1988-01" and max(s.values) == "1989-04"
    assert s.values["1988-01"] == "46.9"
    assert "1988" not in s.values and not any("Q" in m for m in s.values)


def test_cpih_and_rpi_files_are_not_interchangeable():
    with pytest.raises(ValueError, match="expected L522"):
        ons.parse_ons_csv(sample(), ons.L522)
    with pytest.raises(ValueError, match="expected CHAW"):
        ons.parse_ons_csv(cpih_sample())


def test_cpih_parse_rejects_a_gap():
    gap = "\n".join(x for x in cpih_sample().splitlines() if not x.startswith('"1988 MAR"'))
    with pytest.raises(ValueError, match="missing months"):
        ons.parse_ons_csv(gap, ons.L522)


def test_cpih_snapshot_is_final_revision_zero_with_no_publication_date(tmp_path):
    s = ons.parse_ons_csv(cpih_sample(), ons.L522)
    rows = ons.build_snapshot(s, "2026-12-01", ons.L522)
    assert {(r.index_id, r.vintage, r.revision, r.publisher, r.base, r.source_key, r.published_on) for r in rows} == {
        ("UKCPIH", "final", 0, "ONS", "2015=100", "ons-cpih-l522", "")}


def test_cpih_update_fixings_appends_a_revision_never_rewrites(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    shutil.copy(FIX / "l522_sample.csv", raw / ons.L522.raw_name)
    out = tmp_path / "UKCPIH.csv"
    st = ons.update_fixings(out, raw, "2026-12-01", ons.L522)
    assert st["new"] == st["months"] == 16 and (st["first"], st["last"]) == ("1988-01", "1989-04")
    st = ons.update_fixings(out, raw, "2026-12-02", ons.L522)
    assert (st["new"], st["unchanged"], st["revised"]) == (0, 16, 0)
    last = cpih_sample().splitlines()[-1]
    (raw / ons.L522.raw_name).write_text(cpih_sample().replace(last, '"1989 APR","99.9"'), encoding="utf-8")
    assert ons.update_fixings(out, raw, "2026-12-03", ons.L522)["revised"] == 1
    assert [(f.value, f.revision, f.vintage) for f in read_fixings(out) if f.ref_month == "1989-04"][-1] == ("99.9", 1, "revised")


def test_cli_series_selects_the_index_and_leaves_rpi_default(tmp_path):
    raw = tmp_path / "data" / "raw" / "ons"
    raw.mkdir(parents=True)
    shutil.copy(FIX / "l522_sample.csv", raw / ons.L522.raw_name)
    shutil.copy(FIX / "chaw_sample.csv", raw / ons.CHAW.raw_name)
    assert ons.main(["build", "--series", "l522", "--data", str(tmp_path / "data"), "--retrieved-on", "2026-12-01"]) == 0
    assert ons.main(["build", "--data", str(tmp_path / "data"), "--retrieved-on", "2026-12-01"]) == 0
    assert len(read_fixings(tmp_path / "data" / "fixings" / "UKCPIH.csv")) == 16
    assert {f.index_id for f in read_fixings(tmp_path / "data" / "fixings" / "UKRPI.csv")} == {"UKRPI"}
