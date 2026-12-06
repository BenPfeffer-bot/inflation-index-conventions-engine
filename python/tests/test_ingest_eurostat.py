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
INDICES = Path(__file__).resolve().parents[2] / "data" / "indices"  # the checkout, also when iice is installed


def _text(key):
    return (FIXTURES / eurostat.raw_filename(key)).read_text(encoding="utf-8")


GOLDEN_HEADER = "issuer,instrument_id,date,quantity,expected,base,source_key\n"
BJ2015, BJ2025 = (csv_name for csv_name, _, _ in eurostat.ARCHIVES.values())
# The rebasing link month 2025-12 (data/indices/HICPXT_EA.toml), on 2026-03-01 in both archives.
LINK_2015 = "FINANZAGENTUR,DE0001030559,2026-03-01,ref_index,128.89000,2015=100,finanzagentur-archiv-bj2015\n"
LINK_2025 = "FINANZAGENTUR,DE0001030559,2026-03-01,ref_index,100.61000,2025=100,finanzagentur-archiv-bj2025\n"


def _archives(tmp_path: Path, bj2015: str = LINK_2015, bj2025: str = LINK_2025) -> Path:
    """Both Finanzagentur golden files, attesting only the link month 2025-12 in each base."""
    g = tmp_path / "golden"
    g.mkdir(exist_ok=True)
    (g / BJ2015).write_text(GOLDEN_HEADER + bj2015, encoding="utf-8")
    (g / BJ2025).write_text(GOLDEN_HEADER + bj2025, encoding="utf-8")
    return g


def test_refuses_to_fetch_or_write_without_every_archive(tmp_path, monkeypatch):
    """2015 archive refreshed, 2025 archive missing: the API value of 2026-01 (base 2025) would be
    stored as its first publication. Nothing is fetched or written."""
    g = _archives(tmp_path)
    (g / "archiv_referenzindex_bj2025.csv").unlink()
    monkeypatch.setattr(eurostat, "download", lambda *a, **k: pytest.fail("fetched without the archives"))
    with pytest.raises(FileNotFoundError, match=r"archiv_referenzindex_bj2025\.csv.*run finanzagentur first"):
        eurostat.update_fixings(tmp_path / "fixings", tmp_path / "raw", golden_dir=g, indices_dir=INDICES)
    assert not (tmp_path / "fixings").exists() and not (tmp_path / "raw").exists()


@pytest.mark.parametrize("archives, message", [
    ({"bj2015": ""}, r"archiv_referenzindex_bj2015\.csv: no reference index on the 1st of a month in base 2015=100"),
    ({"bj2025": ""}, r"archiv_referenzindex_bj2025\.csv: no reference index on the 1st of a month in base 2025=100"),
    ({"bj2025": LINK_2025.replace("2025=100", "2015=100")},
     r"archiv_referenzindex_bj2025\.csv 2026-03-01: base '2015=100', the archive is '2025=100'"),
    ({"bj2015": LINK_2015.replace("2026-03-01", "2026-02-01")},
     r"archiv_referenzindex_bj2015\.csv: lacks 2025-12 \(2015=100\), link month of the rebasing"),
    ({"bj2015": LINK_2015.replace("2026-03-01", "2026-01-01") + LINK_2015},
     r"archiv_referenzindex_bj2015\.csv: no reference index on the 1st of the month for 2025-11 \(2015=100"),
    # The archive starts on 2016-03-02: its 1st, fixing month 2015-12, is lost.
    ({"bj2015": LINK_2015.replace("2026-03-01", "2016-03-02") + LINK_2015},
     r"archiv_referenzindex_bj2015\.csv: no reference index on the 1st of the month for 2015-12\.\.2025-11 \(2015=100"),
    # The archive ends on 2026-04-15, interpolated from 2026-01 and 2026-02: the 1sts that attest them are lost.
    ({"bj2025": LINK_2025 + LINK_2025.replace("2026-03-01", "2026-04-15")},
     r"archiv_referenzindex_bj2025\.csv: no reference index on the 1st of the month for 2026-01\.\.2026-02 \(2025=100"),
    # The ref_index rows of 2016-03 are lost, its index ratios remain: they need fixing month 2015-12 too.
    ({"bj2015": LINK_2015.replace("2026-03-01,ref_index,128.89000", "2016-03-01,index_ratio,1.00000") + LINK_2015},
     r"archiv_referenzindex_bj2015\.csv: no reference index on the 1st of the month for 2015-12\.\.2025-11 \(2015=100"),
], ids=["2015-header-only", "2025-header-only", "2025-wrong-base", "2015-misses-link-month", "2015-gap",
        "2015-loses-its-first-1st", "2025-loses-its-last-1sts", "2015-keeps-only-ratios-of-its-first-month"])
def test_an_archive_that_does_not_cover_its_base_stops_the_ingest(tmp_path, monkeypatch, archives, message):
    """An archive that does not attest its own base (header only, other base, link month or a month of
    its range missing): the current API value of a revised month would be stored as its first
    publication, and merge_fixings would then refuse the true one at revision 0. Nothing is fetched
    and the fixings stay as they were."""
    fixings = tmp_path / "fixings"
    eurostat.update_fixings(fixings, FIXTURES, offline=True, retrieved_on="2026-11-30", golden_dir=_archives(tmp_path), indices_dir=INDICES)
    before = (fixings / "HICPXT_EA.csv").read_bytes()
    g = _archives(tmp_path, **archives)
    monkeypatch.setattr(eurostat, "download", lambda *a, **k: pytest.fail("fetched without a covering archive"))
    with pytest.raises(ValueError, match=message):
        eurostat.update_fixings(fixings, tmp_path / "raw", golden_dir=g, indices_dir=INDICES)
    assert (fixings / "HICPXT_EA.csv").read_bytes() == before
    assert not (tmp_path / "raw").exists()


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
    s1 = eurostat.update_fixings(tmp_path, FIXTURES, offline=True, retrieved_on="2026-11-30", golden_dir=_archives(tmp_path), indices_dir=INDICES)
    assert s1["new"] == 9 and s1["rows"] == 10  # 2025-12 (2015=100): first publication 128.89, then 128.91
    text = (tmp_path / "HICPXT_EA.csv").read_text(encoding="utf-8")
    assert text.splitlines()[0] == ",".join(FIXINGS_HEADER)
    s2 = eurostat.update_fixings(tmp_path, FIXTURES, offline=True, retrieved_on="2026-12-01", golden_dir=_archives(tmp_path), indices_dir=INDICES)
    assert s2["new"] == 0 and s2["revised"] == 0
    assert (tmp_path / "HICPXT_EA.csv").read_text(encoding="utf-8") == text


def test_changed_value_appends_revision_and_never_overwrites(tmp_path):
    eurostat.update_fixings(tmp_path, FIXTURES, offline=True, retrieved_on="2026-11-30", golden_dir=_archives(tmp_path), indices_dir=INDICES)
    raw = tmp_path / "raw"
    raw.mkdir()
    for key in eurostat.SERIES:
        (raw / eurostat.raw_filename(key)).write_text(_text(key).replace("128.68", "128.69"), encoding="utf-8")
    s = eurostat.update_fixings(tmp_path, raw, offline=True, retrieved_on="2026-12-15", golden_dir=_archives(tmp_path), indices_dir=INDICES)
    assert s["revised"] == 1
    rows = [f for f in read_fixings(tmp_path / "HICPXT_EA.csv") if f.ref_month == "2025-11" and f.base == "2015=100"]
    assert [(f.value, f.vintage, f.revision, f.retrieved_on) for f in rows] == [
        ("128.68", "final", 0, "2026-11-30"),
        ("128.69", "revised", 1, "2026-12-15"),
    ]


def test_merge_revision_counter_follows_latest_value():
    a = Fixing("X", "2026-01", "b", "1.0", "final", 0, "P", "", "k", "d1")
    b = Fixing("X", "2026-01", "b", "1.1", "final", 0, "P", "", "k", "d2")
    c = Fixing("X", "2026-01", "b", "1.0", "final", 0, "P", "", "k", "d3")
    rows, _ = merge_fixings([a], [b])
    rows, stats = merge_fixings(rows, [c])  # back to the first value: still a new revision
    assert [(r.value, r.revision) for r in rows] == [("1.0", 0), ("1.1", 1), ("1.0", 2)]
    assert stats["revised"] == 1
