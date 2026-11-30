"""Eurostat SDMX-CSV parser and append-only fixings store (stored sample responses, no network)."""

import sys
from pathlib import Path

try:
    import iice.ingest.eurostat  # noqa: F401  (installed package)
except ImportError:  # running from a checkout without the package installed
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from iice.ingest import eurostat
from iice.ingest.common import FIXINGS_HEADER, Fixing, merge_fixings, read_fixings

FIXTURES = Path(__file__).parent / "fixtures" / "eurostat"


def _text(key):
    return (FIXTURES / eurostat.raw_filename(key)).read_text(encoding="utf-8")


def test_parse_keeps_published_strings_and_bases():
    i15 = eurostat.parse_sdmx_csv(_text("M.I15.TOT_X_TBC.EA"), "M.I15.TOT_X_TBC.EA", "2026-11-30")
    i25 = eurostat.parse_sdmx_csv(_text("M.I25.TOT_X_TBC.EA"), "M.I25.TOT_X_TBC.EA", "2026-11-30")
    by = {(f.base, f.ref_month): f for f in i15 + i25}
    assert by[("2025=100", "2025-12")].value == "100.61"
    assert by[("2015=100", "2025-12")].value == "128.91"
    f = by[("2015=100", "2017-01")]  # flagged 'b' in the response: value kept, flag dropped
    assert (f.index_id, f.value, f.vintage, f.revision, f.publisher, f.published_on, f.source_key) == (
        "HICPXT_EA", "100.19", "final", 0, "EUROSTAT", "", "eurostat-hicp-api")
    assert [x.ref_month for x in i25] == sorted(x.ref_month for x in i25)


def test_parse_rejects_wrong_series_and_bad_values():
    with pytest.raises(ValueError):
        eurostat.parse_sdmx_csv(_text("M.I15.TOT_X_TBC.EA"), "M.I25.TOT_X_TBC.EA", "2026-11-30")
    bad = _text("M.I25.TOT_X_TBC.EA").replace("100.61", "1O0.61")
    with pytest.raises(ValueError):
        eurostat.parse_sdmx_csv(bad, "M.I25.TOT_X_TBC.EA", "2026-11-30")
    with pytest.raises(ValueError):
        eurostat.parse_sdmx_csv("a,b\n1,2\n", "M.I25.TOT_X_TBC.EA", "2026-11-30")


def test_update_offline_writes_contract_and_is_idempotent(tmp_path):
    s1 = eurostat.update_fixings(tmp_path, FIXTURES, offline=True, retrieved_on="2026-11-30", golden_dir=tmp_path / "no-golden")
    assert s1["new"] == 9 and s1["rows"] == 9
    text = (tmp_path / "HICPXT_EA.csv").read_text(encoding="utf-8")
    assert text.splitlines()[0] == ",".join(FIXINGS_HEADER)
    s2 = eurostat.update_fixings(tmp_path, FIXTURES, offline=True, retrieved_on="2026-12-01", golden_dir=tmp_path / "no-golden")
    assert s2["new"] == 0 and s2["unchanged"] == 9 and s2["revised"] == 0
    assert (tmp_path / "HICPXT_EA.csv").read_text(encoding="utf-8") == text


def test_changed_value_appends_revision_and_never_overwrites(tmp_path):
    eurostat.update_fixings(tmp_path, FIXTURES, offline=True, retrieved_on="2026-11-30", golden_dir=tmp_path / "no-golden")
    raw = tmp_path / "raw"
    raw.mkdir()
    for key in eurostat.SERIES:
        (raw / eurostat.raw_filename(key)).write_text(_text(key).replace("128.91", "128.92"), encoding="utf-8")
    s = eurostat.update_fixings(tmp_path, raw, offline=True, retrieved_on="2026-12-15", golden_dir=tmp_path / "no-golden")
    assert s["revised"] == 1
    rows = [f for f in read_fixings(tmp_path / "HICPXT_EA.csv") if f.ref_month == "2025-12" and f.base == "2015=100"]
    assert [(f.value, f.vintage, f.revision, f.retrieved_on) for f in rows] == [
        ("128.91", "final", 0, "2026-11-30"),
        ("128.92", "revised", 1, "2026-12-15"),
    ]


def test_merge_revision_counter_follows_latest_value():
    a = Fixing("X", "2026-01", "b", "1.0", "final", 0, "P", "", "k", "d1")
    b = Fixing("X", "2026-01", "b", "1.1", "final", 0, "P", "", "k", "d2")
    c = Fixing("X", "2026-01", "b", "1.0", "final", 0, "P", "", "k", "d3")
    rows, _ = merge_fixings([a], [b])
    rows, stats = merge_fixings(rows, [c])  # back to the first value: still a new revision
    assert [(r.value, r.revision) for r in rows] == [("1.0", 0), ("1.1", 1), ("1.0", 2)]
    assert stats["revised"] == 1
