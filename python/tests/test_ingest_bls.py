"""BLS CPI-U parser, Treasury attestation and fixings build (stored sample responses, no network).

Fixtures are real responses trimmed to a few years: BLS API v2 for 2006-2007 (1 decimal, then 3),
2016 (4 months revised since first publication) and 2025-2026 (October 2025 not published), and the
Fiscal Data Ref CPI on the 1st of the matching months (rows of tips_cpi_data_detail).
"""

import json
import shutil
import sys
from pathlib import Path

try:
    import iice.ingest.bls  # noqa: F401  (installed package)
except ImportError:  # running from a checkout without the package installed
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from iice.ingest import bls
from iice.ingest.common import FIXINGS_HEADER, WRITER_LOCK, read_fixings

FIXTURES = Path(__file__).parent / "fixtures" / "bls"


def _bls():
    return bls.load_bls(FIXTURES)


def _attestation():
    return bls.attest(_bls(), bls.load_fiscal(FIXTURES))


def test_parse_keeps_published_strings_and_missing_month():
    s = _bls()
    assert s.values["2006-12"] == "201.8"  # 1 decimal before 2007
    assert s.values["2007-12"] == "210.036"  # 3 decimals since
    assert s.values["2025-09"] == "324.800"  # trailing zero kept
    assert "2025-10" not in s.values
    assert s.missing == {"2025-10": "X: Data unavailable due to the 2025 lapse in appropriations"}
    assert len(s.values) == 24 + 12 + 21  # 2006-2007, 2016, 2025-01..2026-10 minus 2025-10


def test_parse_rejects_refused_request_wrong_series_bad_value_and_duplicates():
    good = (FIXTURES / "CUUR0000SA0_2016-2016.json").read_text(encoding="utf-8")
    refused = json.dumps({"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold"], "Results": {}})
    with pytest.raises(ValueError, match="REQUEST_NOT_PROCESSED"):
        bls.parse_bls_json(refused)
    with pytest.raises(ValueError, match="expected one series"):
        bls.parse_bls_json(good.replace("CUUR0000SA0", "CUSR0000SA0"))
    with pytest.raises(ValueError, match="bad value"):
        bls.parse_bls_json(good.replace('"240.229"', '"240,229"'))
    s = bls.parse_bls_json(good)
    with pytest.raises(ValueError, match="duplicate month"):
        bls.parse_bls_json(good, s)


def test_trim_to_bls_precision_only_drops_zeros():
    assert bls.trim_to("218.00900", 3) == "218.009"
    assert bls.trim_to("201.80000", 1) == "201.8"
    assert bls.trim_to("218.00910", 3) is None
    assert bls.index_date_for("2025-10") == "2026-01-01"
    assert bls.index_date_for("2016-11") == "2017-02-01"


def test_fiscal_url_batch_stays_short_and_partial_pages_are_refused():
    months = [bls.month_add("2008-02", i) for i in range(bls.FISCAL_BATCH)]
    url = bls.fiscal_url([bls.index_date_for(m) for m in months])
    assert len(url) < 700  # 60 dates (847 characters) answered HTTP 404 on 2026-12-01
    assert "fields=index_date,ref_cpi" in url and "filter=index_date:in:(2008-05-01," in url
    with pytest.raises(ValueError, match="partial page"):
        bls.parse_fiscal_json(json.dumps({"data": [], "meta": {"total-count": 20000, "total-pages": 2}}))


def test_attestation_lists_equal_differing_uncovered_and_substitute():
    a = _attestation()
    assert a.errors == []
    assert a.differs == [
        ("2016-05", "240.236", "240.229"),
        ("2016-06", "241.038", "241.018"),
        ("2016-07", "240.647", "240.628"),
        ("2016-08", "240.853", "240.849"),
    ]
    assert len(a.attested) == 12 + 11 + 8 and len(a.equal) == len(a.attested) - 4
    assert a.attested["2025-11"] == "324.122"
    assert a.not_covered == [f"{y}-{m:02d}" for y in (2006, 2007) for m in range(1, 13)] + ["2026-09", "2026-10"]
    assert a.substitutes == {"2025-10": "325.60400"}
    assert "2016-05: Treasury (first publication) 240.236, BLS now 240.229" in bls.attestation_report(_bls(), a)


def test_attestation_errors_on_inconsistent_treasury_data():
    s = _bls()
    fiscal = bls.load_fiscal(FIXTURES)
    fiscal["2026-01-01"] = {"325.60500"}  # substitute not matched
    fiscal["2016-04-01"] = {"236.91600", "236.91700"}  # two Ref CPI on one date
    fiscal["2016-05-01"] = {"238.13210"}  # not exact at 3 decimals
    errs = "\n".join(bls.attest(s, fiscal).errors)
    assert "2025-10: Fiscal Data Ref CPI ['325.60500']" in errs
    assert "2016-01: several Ref CPI" in errs
    assert "2016-02: Ref CPI 238.13210 not exact" in errs
    s.missing["2026-03"] = "X: test"
    assert any(e.startswith("2026-03: not published by the BLS and no Treasury substitute") for e in bls.attest(s, fiscal).errors)


def test_a_substitute_month_missing_from_the_bls_range_is_an_error():
    """A BLS answer that skips 2025-10 (no "-" either) would silently lose the substitute row."""
    around = bls.BlsSeries(values={"2025-09": "324.800", "2025-11": "325.031"}, missing={})
    assert any("2025-10" in e for e in bls.attest(around, {}).errors)
    before = bls.BlsSeries(values={"2025-08": "323.976", "2025-09": "324.800"}, missing={})
    assert not any("2025-10" in e for e in bls.attest(before, {}).errors)  # a cache that ends earlier


def test_a_substitute_not_checked_against_fiscal_data_is_not_written():
    """The substitute row cites Fiscal Data, so it needs the Fiscal Data Ref CPI that confirms it."""
    series = bls.BlsSeries(values={"2025-09": "324.800"}, missing={})
    snap, _ = bls.build_snapshot(series, bls.Attestation(), retrieved_on="2026-12-07")
    assert [f.ref_month for f in snap if f.vintage == "substitute"] == []
    checked = bls.Attestation(substitutes={"2025-10": "325.60400"})
    snap, _ = bls.build_snapshot(series, checked, retrieved_on="2026-12-07")
    assert [(f.ref_month, f.value, f.source_key) for f in snap if f.vintage == "substitute"] == [
        ("2025-10", "325.604", "fiscaldata-tips-detail")]


def test_build_writes_first_publications_revisions_and_substitute(tmp_path):
    out = tmp_path / "USCPI_U_NSA.csv"
    st = bls.update_fixings(out, FIXTURES, FIXTURES, retrieved_on="2026-12-01")
    assert st["by_vintage"] == {"final": 57, "revised": 4, "substitute": 1}
    assert out.read_text(encoding="utf-8").splitlines()[0] == ",".join(FIXINGS_HEADER)
    rows = {(f.ref_month, f.publisher, f.revision): f for f in read_fixings(out)}
    may = rows[("2016-05", "BLS", 0)]
    assert (may.value, may.vintage, may.source_key) == ("240.236", "final", bls.ATTEST_SOURCE)
    rev = rows[("2016-05", "BLS", 1)]
    assert (rev.value, rev.vintage, rev.source_key) == ("240.229", "revised", bls.BLS_SOURCE)
    assert rows[("2016-09", "BLS", 0)].source_key == bls.ATTEST_SOURCE and ("2016-09", "BLS", 1) not in rows
    assert rows[("2006-12", "BLS", 0)].source_key == bls.BLS_SOURCE  # not covered by Fiscal Data
    oct25 = [f for f in read_fixings(out) if f.ref_month == "2025-10"]
    assert [(f.value, f.vintage, f.revision, f.publisher, f.source_key) for f in oct25] == [
        ("325.604", "substitute", 0, "US_TREASURY", "fiscaldata-tips-detail")]
    text = out.read_text(encoding="utf-8")
    st2 = bls.update_fixings(out, FIXTURES, FIXTURES, retrieved_on="2026-12-02")
    assert st2["new"] == 0 and st2["revised"] == 0 and out.read_text(encoding="utf-8") == text


def test_build_refuses_rejected_attestation_and_appends_new_bls_revision(tmp_path):
    raw = tmp_path / "raw"
    shutil.copytree(FIXTURES, raw)
    out = tmp_path / "USCPI_U_NSA.csv"
    bls.update_fixings(out, raw, raw, retrieved_on="2026-12-01")
    p = raw / "CUUR0000SA0_2025-2026.json"
    p.write_text(p.read_text(encoding="utf-8").replace('"337.511"', '"337.600"'), encoding="utf-8")
    st = bls.update_fixings(out, raw, raw, retrieved_on="2026-12-02")
    assert st["revised"] == 1
    oct26 = [f for f in read_fixings(out) if f.ref_month == "2026-10"]
    assert [(f.value, f.vintage, f.revision) for f in oct26] == [("337.511", "final", 0), ("337.600", "revised", 1)]
    f = raw / "ref_cpi_1st_sample.json"
    f.write_text(f.read_text(encoding="utf-8").replace('"325.60400"', '"325.60500"'), encoding="utf-8")
    with pytest.raises(ValueError, match="attestation rejected"):
        bls.update_fixings(out, raw, raw)


def test_fetch_in_a_new_year_replaces_the_superseded_last_chunk(tmp_path, monkeypatch):
    """fetch_bls(last_year=2027) over the 2026 files: 2023-2026 becomes 2023-2027, no duplicate month."""
    from urllib.parse import parse_qs, urlparse

    from iice.ingest import common

    recent = (FIXTURES / "CUUR0000SA0_2025-2026.json").read_bytes()

    def body(a: int) -> bytes:  # one month per older chunk, the real sample for the last one
        if a == 2023:
            return recent
        return json.dumps({"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": bls.SERIES_ID,
                           "data": [{"year": str(a), "period": "M01", "value": "10.0"}]}]}}).encode()

    class Resp:
        status = 200

        def __init__(self, url):
            self.data = body(int(parse_qs(urlparse(url).query)["startyear"][0]))

        def read(self):
            return self.data

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(common.urllib.request, "urlopen", lambda req, timeout=None, context=None: Resp(req.full_url))
    monkeypatch.setattr(bls.time, "sleep", lambda s: None)
    raw = tmp_path / "bls"
    bls.fetch_bls(raw, last_year=2026)
    assert (raw / bls.raw_filename(2023, 2026)).exists()
    s = bls.fetch_bls(raw, last_year=2027)
    names = sorted(p.name for p in raw.iterdir() if p.name != WRITER_LOCK)
    assert bls.raw_filename(2023, 2027) in names and bls.raw_filename(2023, 2026) not in names
    assert len(names) == len(bls.chunks(bls.FIRST_YEAR, 2027))
    assert s.values["2026-10"] == "337.511"


def test_bls_url_uses_the_optional_registration_key(monkeypatch):
    from iice.ingest import bls

    monkeypatch.delenv("BLS_API_KEY", raising=False)
    assert "registrationkey" not in bls._bls_url(2023, 2026)
    monkeypatch.setenv("BLS_API_KEY", "k123")
    assert bls._bls_url(2023, 2026).endswith("&registrationkey=k123")
