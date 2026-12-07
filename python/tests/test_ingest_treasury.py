"""Fiscal Data TIPS parser, ISIN check digit and golden rows (stored JSON samples, no network).

The samples under fixtures/treasury are real Fiscal Data pages trimmed to a few rows (3 CUSIPs of
the summary; 10 detail rows around the October 2025 substitute, split over 2 pages); `meta` and
`links` were adjusted to the trimmed row counts.
"""

import csv
import json
import shutil
import sys
from pathlib import Path

try:
    import iice.golden.treasury  # noqa: F401
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from iice.golden import retrieval, treasury  # noqa: E402
from iice.ingest.validate import check_instrument_keys, tomllib  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "treasury"
REPO = Path(__file__).resolve().parents[2]


def _pages(dataset: str) -> list[bytes]:
    return [p.read_bytes() for p in sorted((FIX / dataset).glob("page-*.json"))]


# ---------------------------------------------------------------- ISIN

def test_isin_check_digit_on_existing_isins():
    ids = sorted(p.stem for p in (REPO / "data" / "instruments").glob("*.toml")
                 if not p.stem.startswith(("US", "JGBI-")))  # JGBI-NNN: MoF issue numbers, ADR-0016
    assert len(ids) >= 42
    for isin in ids:
        assert treasury.isin_check_digit(isin[:11]) == isin[11], isin


def test_cusip_to_isin():
    assert treasury.cusip_to_isin("912810FD5") == "US912810FD55"  # TIPS of April 2028
    assert treasury.cusip_to_isin("91282CNS6") == "US91282CNS60"  # Luhn by hand: digit sum 60
    with pytest.raises(ValueError):
        treasury.cusip_to_isin("912810FD")  # 8 characters
    with pytest.raises(ValueError):
        treasury.isin_check_digit("us912810FD5")


# ---------------------------------------------------------------- parser

def test_parse_pages_concatenates_in_order():
    rows = treasury.parse_pages(_pages(treasury.DETAIL), treasury.DETAIL)
    assert len(rows) == 10
    assert [r["index_date"] for r in rows] == sorted(r["index_date"] for r in rows)
    first = rows[0]
    assert (first["cusip"], first["index_date"], first["ref_cpi"], first["index_ratio"]) == (
        "912810FD5", "2025-12-31", "325.57806", "2.01297")


def test_parse_pages_rejects_missing_page_and_wrong_order():
    pages = _pages(treasury.DETAIL)
    with pytest.raises(ValueError, match="pages on disk"):
        treasury.parse_pages(pages[:1], treasury.DETAIL)
    with pytest.raises(ValueError, match="page 1 is"):
        treasury.parse_pages(pages[::-1], treasury.DETAIL)


def test_parse_pages_rejects_count_mismatch():
    doc = json.loads(_pages(treasury.SUMMARY)[0])
    doc["meta"]["total-count"] += 1
    with pytest.raises(ValueError, match="rows received"):
        treasury.parse_pages([json.dumps(doc).encode()], treasury.SUMMARY)


def test_summary_keeps_published_strings():
    tips = treasury.summary_instruments(treasury.parse_pages(_pages(treasury.SUMMARY), treasury.SUMMARY))
    assert sorted(tips) == ["912810FD5", "91282CNS6", "91282CPU9"]
    t = tips["912810FD5"]
    assert (t.isin, t.series, t.coupon, t.dated_date, t.maturity_date, t.ref_cpi_dated) == (
        "US912810FD55", "TIPS of April 2028", "3.625000", "1998-04-15", "2028-04-15", "161.740000")


def test_summary_rejects_conflicting_rows():
    rows = treasury.parse_pages(_pages(treasury.SUMMARY), treasury.SUMMARY)
    dup = dict(rows[0], ref_cpi_on_dated_date="161.750000")
    with pytest.raises(ValueError, match="disagree"):
        treasury.summary_instruments(rows + [dup])


def test_instrument_toml_matches_contract():
    tips = treasury.summary_instruments(treasury.parse_pages(_pages(treasury.SUMMARY), treasury.SUMMARY))
    d = tomllib.loads(treasury.instrument_toml(tips["912810FD5"]))
    assert check_instrument_keys(d) == []
    assert d["id"] == "US912810FD55"
    assert d["name"] == "TIPS of April 2028 (CUSIP 912810FD5)"
    assert d["family"] == "TIPS"
    assert d["base_reference_index"] == [
        {"base": "1982-84=100", "value": "161.740000", "source": "fiscaldata-tips-summary"}]


# ---------------------------------------------------------------- golden rows

def _summary_and_detail():
    tips = treasury.summary_instruments(treasury.parse_pages(_pages(treasury.SUMMARY), treasury.SUMMARY))
    detail = treasury.parse_pages(_pages(treasury.DETAIL), treasury.DETAIL)
    return tips, detail


def test_golden_one_ref_row_per_date_on_first_cusip():
    tips, detail = _summary_and_detail()
    g = treasury.golden_rows(detail, tips)
    assert (g.ratio_rows, g.ref_rows, g.dates, g.excluded_cusips) == (10, 5, 5, {})
    assert sorted(g.by_year) == ["2025", "2026"]
    refs = [r for rows in g.by_year.values() for r in rows if r[3] == "ref_index"]
    assert refs[1] == ["US_TREASURY", "US912810FD55", "2026-01-01", "ref_index", "325.60400", "1982-84=100",
                       "fiscaldata-tips-detail"]
    assert {r[1] for r in refs} == {"US912810FD55"}


def test_golden_excludes_cusip_absent_from_summary():
    tips, detail = _summary_and_detail()
    del tips["91282CNS6"]
    g = treasury.golden_rows(detail, tips)
    assert g.excluded_cusips == {"91282CNS6": 5}
    assert g.ratio_rows == 5


def test_golden_rejects_ref_cpi_differing_between_cusips():
    tips, detail = _summary_and_detail()
    detail[1] = dict(detail[1], ref_cpi="325.57807")
    with pytest.raises(ValueError, match="Ref CPI differs"):
        treasury.golden_rows(detail, tips)


def test_cmd_golden_writes_years_and_manifest(tmp_path):
    raw = tmp_path / "raw"
    shutil.copytree(FIX, raw)
    for ds in treasury.DATASETS:  # an earlier fetch
        retrieval.record(raw, treasury.manifest_file(ds), treasury.raw_sha256(raw, ds), "2026-12-01")
    out = tmp_path / "golden"
    assert treasury.cmd_golden(raw, out) == 0
    assert sorted(p.name for p in out.glob("*.csv")) == ["2025.csv", "2026.csv", "manifest.csv"]
    with open(out / "2026.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == treasury.GOLDEN_HEADER
    assert len(rows) == 12  # 4 dates x (1 ref_index + 2 index_ratio)
    with open(out / "manifest.csv", newline="", encoding="utf-8") as f:
        man = list(csv.DictReader(f))
    assert [m["url"] for m in man] == [treasury.query_url(ds) for ds in treasury.DATASETS]
    assert man[1]["sha256"] == treasury.raw_sha256(raw, treasury.DETAIL)
    assert [m["retrieved_on"] for m in man] == ["2026-12-01", "2026-12-01"]


def test_cmd_instruments(tmp_path):
    raw = tmp_path / "raw"
    shutil.copytree(FIX, raw)
    assert treasury.cmd_instruments(raw, tmp_path / "inst") == 0
    assert sorted(p.stem for p in (tmp_path / "inst").glob("*.toml")) == [
        "US912810FD55", "US91282CNS60", "US91282CPU98"]
