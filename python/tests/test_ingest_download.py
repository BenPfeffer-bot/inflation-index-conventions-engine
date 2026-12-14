"""Safe download: a refused, empty, header-only or shorter response never replaces a stored raw file
(simulated HTTP responses, no network)."""

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from iice.golden import finanzagentur, mef, mof, treasury
from iice.ingest import bls, common, eurostat, insee, ons
from iice.ingest.common import Fixing, merge_fixings

FIX = Path(__file__).parent / "fixtures"
EUROSTAT_KEY = "M.I25.TOT_X_TBC.EA"
EUROSTAT_RAW = FIX / "eurostat" / f"prc_hicp_minr_{EUROSTAT_KEY}.csv"


class _Response:
    status = 200

    def __init__(self, body: bytes):
        self.body = body

    def read(self) -> bytes:
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch):
    """serve(body) or serve({url_part: body}): what the next requests receive."""
    def install(bodies):
        def urlopen(req, timeout=None, context=None):
            if isinstance(bodies, bytes):
                return _Response(bodies)
            return _Response(next(b for part, b in bodies.items() if part in req.full_url))
        monkeypatch.setattr(common.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(bls.time, "sleep", lambda s: None)
    monkeypatch.setattr(treasury.time, "sleep", lambda s: None)
    return install


def _eurostat_months(p: Path) -> list:
    return eurostat.parse_sdmx_csv(p.read_text(encoding="utf-8"), EUROSTAT_KEY, "2026-12-03")


def _stored(tmp_path: Path, src: Path, name: str | None = None) -> Path:
    dest = tmp_path / "raw" / (name or src.name)
    dest.parent.mkdir(parents=True)
    dest.write_bytes(src.read_bytes())
    return dest


def _assert_rejected(dest: Path, before: bytes, err: pytest.ExceptionInfo, reason: str) -> None:
    assert dest.read_bytes() == before
    assert not (dest.parent / ".part").exists()
    assert "rejected" in str(err.value) and str(dest) in str(err.value) and reason in str(err.value)


def test_good_response_replaces_the_stored_file(tmp_path, serve):
    dest = tmp_path / "raw" / EUROSTAT_RAW.name
    serve(EUROSTAT_RAW.read_bytes())
    common.download("https://x/eurostat", dest, _eurostat_months)
    assert dest.read_bytes() == EUROSTAT_RAW.read_bytes()
    assert sorted(p.name for p in dest.parent.iterdir()) == [common.WRITER_LOCK, dest.name]


def test_same_records_keep_the_stored_bytes(tmp_path, serve):
    """A response that differs only in a field the parser ignores (here LAST UPDATE) is not written."""
    dest = _stored(tmp_path, EUROSTAT_RAW)
    before = dest.read_bytes()
    served = before.replace(b"18/11/26 11:00:00", b"03/12/26 21:52:47")
    assert served != before
    serve(served)
    assert common.download("https://x/eurostat", dest, _eurostat_months) == served
    assert dest.read_bytes() == before and not (dest.parent / ".part").exists()
    serve(served.replace(b"100.61", b"100.62"))  # a revision is written
    common.download("https://x/eurostat", dest, _eurostat_months)
    assert b"100.62" in dest.read_bytes()


def test_bls_quota_refusal_keeps_the_stored_chunk(tmp_path, serve):
    dest = _stored(tmp_path, FIX / "bls" / "CUUR0000SA0_2025-2026.json", bls.raw_filename(1913, 1922))
    before = dest.read_bytes()
    serve(json.dumps({"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold reached"],
                      "Results": {}}).encode())
    with pytest.raises(ValueError) as err:
        bls.fetch_bls(dest.parent, last_year=2026)
    _assert_rejected(dest, before, err, "daily threshold")


def test_ons_html_page_keeps_the_only_copy(tmp_path, serve):
    dest = _stored(tmp_path, FIX / "ons" / "chaw_sample.csv", ons.CHAW.raw_name)
    before = dest.read_bytes()
    serve(b"<!DOCTYPE html><html><body>Just a moment...</body></html>")
    with pytest.raises(ValueError) as err:
        ons.fetch_ons(dest.parent)
    _assert_rejected(dest, before, err, "ONS CSV")
    assert ons.load_ons(dest.parent).values["1988-04"] == "105.8"


def test_header_only_sdmx_is_refused(tmp_path, serve):
    dest = _stored(tmp_path, EUROSTAT_RAW)
    before = dest.read_bytes()
    serve(EUROSTAT_RAW.read_bytes().splitlines(keepends=True)[0])
    with pytest.raises(ValueError) as err:
        common.download("https://x/eurostat", dest, _eurostat_months)
    _assert_rejected(dest, before, err, "no record")


def test_empty_body_is_refused(tmp_path, serve):
    dest = _stored(tmp_path, EUROSTAT_RAW)
    before = dest.read_bytes()
    serve(b"")
    with pytest.raises(ValueError) as err:
        common.download("https://x/eurostat", dest, _eurostat_months)
    _assert_rejected(dest, before, err, "empty response")


def test_snapshot_with_fewer_months_than_stored_is_refused(tmp_path, serve):
    dest = _stored(tmp_path, EUROSTAT_RAW)
    before = dest.read_bytes()
    serve(b"".join(before.splitlines(keepends=True)[:-1]))  # last month dropped
    with pytest.raises(ValueError) as err:
        common.download("https://x/eurostat", dest, _eurostat_months)
    _assert_rejected(dest, before, err, "3 records, fewer than the 4 of the stored file")


def test_shrink_ok_accepts_a_rolling_page(tmp_path, serve):
    dest = _stored(tmp_path, EUROSTAT_RAW)
    shorter = b"".join(EUROSTAT_RAW.read_bytes().splitlines(keepends=True)[:-1])
    serve(shorter)
    common.download("https://x/eurostat", dest, _eurostat_months, shrink_ok=True)
    assert dest.read_bytes() == shorter


def _insee_bodies() -> dict[str, bytes]:
    """The stored INSEE responses by URL part, the history URLs first (they contain the idbank too)."""
    hist = {f"{i}?includeHistory": p.read_bytes() for i in insee.SERIES.values()
            if (p := insee.history_path(FIX / "insee", i)).exists()}
    return hist | {i: insee.raw_path(FIX / "insee", i).read_bytes() for i in insee.SERIES.values()}


def test_insee_quality_change_alone_replaces_the_stored_file(tmp_path, serve):
    """PROV to DEF with the same value: the build reads OBS_QUAL, so the stored PROV file must go."""
    raw = tmp_path / "insee"
    shutil.copytree(FIX / "insee", raw)
    dest = raw / "011814056.xml"
    served = dest.read_bytes()
    feb = b'OBS_VALUE="100.2" OBS_STATUS="A" OBS_QUAL='
    dest.write_bytes(served.replace(feb + b'"DEF"', feb + b'"PROV"'))
    serve(_insee_bodies())
    insee.fetch(raw)
    assert dest.read_bytes() == served


def test_insee_series_with_another_base_never_replaces_the_stored_file(tmp_path, serve):
    raw = tmp_path / "insee"
    shutil.copytree(FIX / "insee", raw)
    dest = raw / "011814056.xml"
    before = dest.read_bytes()
    bodies = _insee_bodies()
    bodies["011814056"] = before.replace(b"Base 2025", b"Base 2030")
    serve(bodies)
    with pytest.raises(ValueError, match="title says base 2030=100, expected 2025=100") as err:
        insee.fetch(raw)
    _assert_rejected(dest, before, err, "base 2030")


def test_mof_changed_index_page_replaces_the_stored_one(tmp_path, serve):
    pytest.importorskip("xlrd")
    xls = "Ekeisuu20260910.xls"
    bodies = {"coefficient.htm": f'<a href="./{xls}">'.encode(), xls: (FIX / "mof" / xls).read_bytes(),
              ".pdf": b"%PDF-1.4", "index.htm": b"<html>old</html>"}
    serve(bodies)
    mof.fetch(tmp_path)
    bodies["index.htm"] = b"<html>new</html>"
    mof.fetch(tmp_path)
    assert (tmp_path / "index.htm").read_bytes() == b"<html>new</html>"


def _fx(value: str, retrieved_on: str = "2026-12-01") -> Fixing:
    return Fixing("FRCPI_XT", "2026-02", "2025=100", value, "final", 0, "INSEE", "", "insee-bdm-011814056",
                  retrieved_on)


def test_revision_compares_decimal_values_and_keeps_the_stored_string():
    merged, stats = merge_fixings([_fx("100.20")], [_fx("100.2", "2026-12-03")])
    assert stats == {"new": 0, "unchanged": 1, "revised": 0}
    assert [f.value for f in merged] == ["100.20"]
    merged, stats = merge_fixings(merged, [_fx("100.21", "2026-12-03")])
    assert stats["revised"] == 1 and [(f.value, f.revision) for f in merged] == [("100.20", 0), ("100.21", 1)]


def test_flash_and_final_of_one_month_are_two_rows():
    """Row identity is (index_id, ref_month, base, publisher, vintage, revision), as in FixingStore::add:
    a stored flash r0 does not stand for the final r0 of the month, with the same value or another."""
    flash = replace(_fx("100.2"), vintage="flash")
    for final in (_fx("100.2", "2026-12-03"), _fx("100.3", "2026-12-03")):
        merged, stats = merge_fixings([flash], [final])
        assert stats == {"new": 1, "unchanged": 0, "revised": 0}
        assert merged == [flash, final]
    merged, stats = merge_fixings(merged, [_fx("100.4", "2026-12-04"), replace(_fx("100.1"), vintage="flash")])
    assert stats == {"new": 0, "unchanged": 0, "revised": 2}
    assert [(f.vintage, f.revision, f.value) for f in merged] == [
        ("flash", 0, "100.2"), ("final", 0, "100.3"), ("flash", 1, "100.1"), ("revised", 1, "100.4")]


def _treasury_page(n: int, pages: int, rows: list[dict]) -> bytes:
    return json.dumps({"data": rows, "meta": {"total-count": len(rows) * pages, "total-pages": pages},
                       "links": {"self": f"&page%5Bnumber%5D={n}&page%5Bsize%5D=10000"}}).encode()


TREASURY_FIX = FIX / "treasury"


def _treasury_rows(ds: str) -> list[dict]:
    return [r for p in sorted((TREASURY_FIX / ds).glob("page-*.json")) for r in json.loads(p.read_bytes())["data"]]


def test_treasury_keeps_stored_pages_when_the_new_set_is_shorter(tmp_path, serve):
    raw = tmp_path / "treasury"
    ds = treasury.SUMMARY
    tips = _treasury_rows(ds)[0]  # a CUSIP may have several identical rows (reopenings)
    for n in (1, 2):
        p = treasury.page_path(raw, ds, n)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_treasury_page(n, 2, [tips] * 2))
    before = treasury.raw_sha256(raw, ds)
    serve(_treasury_page(1, 1, [tips] * 3))
    with pytest.raises(ValueError, match="3 rows received, fewer than the 4 stored"):
        treasury.fetch_dataset(ds, raw)
    assert treasury.raw_sha256(raw, ds) == before

    serve(_treasury_page(1, 1, [tips] * 5))
    assert treasury.fetch_dataset(ds, raw) == (5, 5, [])
    assert [p.name for p in treasury.page_files(raw, ds)] == ["page-0001.json"]
    assert sorted(p.name for p in raw.iterdir()) == [ds]


def test_treasury_keeps_stored_pages_when_installing_the_new_set_fails(tmp_path, serve, monkeypatch):
    raw = tmp_path / "treasury"
    shutil.copytree(TREASURY_FIX, raw)
    ds = treasury.SUMMARY
    before = treasury.raw_sha256(raw, ds)
    rows = _treasury_rows(ds)
    serve(_treasury_page(1, 1, rows + rows[:1]))  # a good, longer set
    real = treasury.os.replace

    def replace(src, dst):
        if Path(dst) == raw / ds and Path(src).name == ds:
            raise OSError("disk full")
        return real(src, dst)

    monkeypatch.setattr(treasury.os, "replace", replace)
    with pytest.raises(OSError, match="disk full"):
        treasury.fetch_dataset(ds, raw)
    assert treasury.raw_sha256(raw, ds) == before
    assert sorted(p.name for p in raw.iterdir()) == sorted(p.name for p in TREASURY_FIX.iterdir())


def test_treasury_keeps_the_backup_when_install_and_restore_both_fail(tmp_path, serve, monkeypatch):
    raw = tmp_path / "treasury"
    shutil.copytree(TREASURY_FIX, raw)
    ds = treasury.SUMMARY
    rows = _treasury_rows(ds)
    serve(_treasury_page(1, 1, rows + rows[:1]))
    real = treasury.os.replace

    def replace(src, dst):
        if Path(dst) == raw / ds:  # the install and the restore both write there
            raise OSError("permission denied")
        return real(src, dst)

    monkeypatch.setattr(treasury.os, "replace", replace)
    with pytest.raises(OSError, match="permission denied"):
        treasury.fetch_dataset(ds, raw)
    [backup] = raw.glob(".part-*/.old")
    assert sorted(p.name for p in backup.rglob("*.json")) == sorted(p.name for p in (TREASURY_FIX / ds).rglob("*.json"))


def test_treasury_run_removes_only_its_own_staging(tmp_path, serve):
    """Another run's staging directory on the same raw directory is left alone."""
    raw = tmp_path / "treasury"
    shutil.copytree(TREASURY_FIX, raw)
    other = raw / ".part" / treasury.SUMMARY / "page-0001.json"
    other.parent.mkdir(parents=True)
    other.write_text("{}")
    serve(_treasury_page(1, 1, _treasury_rows(treasury.SUMMARY)))
    assert treasury.fetch_dataset(treasury.SUMMARY, raw)[2] == []
    assert other.exists()
    assert sorted(p.name for p in raw.iterdir()) == sorted([".part", *(p.name for p in TREASURY_FIX.iterdir())])


@pytest.mark.parametrize("ds, field", [(treasury.DETAIL, "ref_cpi"), (treasury.DETAIL, "index_ratio"),
                                       (treasury.SUMMARY, "ref_cpi_on_dated_date")])
def test_treasury_keeps_stored_pages_when_a_row_lacks_a_value(tmp_path, serve, ds, field):
    """Same number of rows as the stored pages, but one row without the value the golden build
    reads: the stored pages stay."""
    raw = tmp_path / "treasury"
    shutil.copytree(TREASURY_FIX, raw)
    before = treasury.raw_sha256(raw, ds)
    rows = _treasury_rows(ds)
    del rows[1][field]
    serve(_treasury_page(1, 1, rows))
    with pytest.raises(ValueError, match=f"content rejected.*{field}"):
        treasury.fetch_dataset(ds, raw)
    assert treasury.raw_sha256(raw, ds) == before
    assert len(treasury.load_rows(raw, ds)) == len(rows)


def test_treasury_keeps_stored_pages_when_two_cusips_disagree_on_a_ref_cpi(tmp_path, serve):
    """Every (CUSIP, date) is unique, but two CUSIPs publish another Ref CPI for one date: the golden
    build would refuse that set, so the stored pages stay."""
    raw = tmp_path / "treasury"
    shutil.copytree(TREASURY_FIX, raw)
    before = treasury.raw_sha256(raw, treasury.DETAIL)
    rows = _treasury_rows(treasury.DETAIL)
    other = next(r for r in rows[1:] if r["index_date"] == rows[0]["index_date"])
    other["ref_cpi"] = "999.00000"
    serve(_treasury_page(1, 1, rows))
    with pytest.raises(ValueError, match="content rejected.*Ref CPI differs"):
        treasury.fetch_dataset(treasury.DETAIL, raw)
    assert treasury.raw_sha256(raw, treasury.DETAIL) == before


@pytest.mark.parametrize("cusip", [912828123, "  "])
def test_treasury_keeps_stored_pages_when_a_cusip_is_not_a_nonempty_string(tmp_path, serve, cusip):
    raw = tmp_path / "treasury"
    shutil.copytree(TREASURY_FIX, raw)
    before = treasury.raw_sha256(raw, treasury.DETAIL)
    rows = _treasury_rows(treasury.DETAIL)
    rows[1]["cusip"] = cusip
    serve(_treasury_page(1, 1, rows))
    with pytest.raises(ValueError, match=f"content rejected.*CUSIP {cusip!r}"):
        treasury.fetch_dataset(treasury.DETAIL, raw)
    assert treasury.raw_sha256(raw, treasury.DETAIL) == before


def test_download_retries_transient_errors(tmp_path, monkeypatch):
    import urllib.error
    from iice.ingest import common

    calls = []

    class Resp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"a\n1\n"

    def fake(req, timeout, context):
        calls.append(req.full_url)
        if len(calls) < 3:
            raise urllib.error.URLError(TimeoutError("timed out"))
        return Resp()

    monkeypatch.setattr(common.urllib.request, "urlopen", fake)
    monkeypatch.setattr(common, "RETRY_DELAYS_S", (0, 0))
    dest = tmp_path / "f.csv"
    common.download("https://x.test/f.csv", dest, lambda p: p.read_text().split()[1:])
    assert len(calls) == 3 and dest.read_bytes() == b"a\n1\n"


def test_download_gives_up_and_hides_the_bls_key(tmp_path, monkeypatch):
    import urllib.error
    from iice.ingest import common

    def fake(req, timeout, context):
        raise urllib.error.URLError(TimeoutError("timed out"))

    monkeypatch.setattr(common.urllib.request, "urlopen", fake)
    monkeypatch.setattr(common, "RETRY_DELAYS_S", (0, 0))
    with pytest.raises(OSError) as e:
        common.download("https://x.test/f?registrationkey=SECRET&a=1", tmp_path / "f", lambda p: [1])
    assert "SECRET" not in str(e.value) and "registrationkey=***" in str(e.value)


def test_download_does_not_retry_a_client_error(tmp_path, monkeypatch):
    import urllib.error
    from iice.ingest import common

    calls = []

    def fake(req, timeout, context):
        calls.append(1)
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr(common.urllib.request, "urlopen", fake)
    monkeypatch.setattr(common, "RETRY_DELAYS_S", (0, 0))
    with pytest.raises(OSError) as e:
        common.download("https://x.test/f?registrationkey=SECRET", tmp_path / "f", lambda p: [1])
    assert calls == [1]
    assert str(e.value) == "https://x.test/f?registrationkey=***: HTTP Error 404: Not Found"


def test_download_names_the_url_of_a_server_error_that_persists(tmp_path, monkeypatch):
    import urllib.error
    from iice.ingest import common

    calls = []

    def fake(req, timeout, context):
        calls.append(1)
        raise urllib.error.HTTPError(req.full_url, 500, "Internal Server Error", {}, None)

    monkeypatch.setattr(common.urllib.request, "urlopen", fake)
    monkeypatch.setattr(common, "RETRY_DELAYS_S", (0, 0))
    with pytest.raises(OSError, match=r"^https://x\.test/f: HTTP Error 500: Internal Server Error$"):
        common.download("https://x.test/f", tmp_path / "f", lambda p: [1])
    assert calls == [1, 1, 1]


class _Curl:
    """Fake subprocess.run for the curl fallback: each call answers the next (exit code, stdout)."""

    def __init__(self, *answers: tuple[int, bytes]):
        self.answers, self.calls = list(answers), []

    def __call__(self, cmd, input, check, capture_output):
        import subprocess
        self.calls.append((cmd, input))
        code, out = self.answers.pop(0)
        return subprocess.CompletedProcess(cmd, code, out, b"curl: (6) Could not resolve host")


def test_curl_fallback_keeps_the_url_out_of_argv_and_errors(monkeypatch):
    curl = _Curl((22, b"404"))
    monkeypatch.setattr(common.subprocess, "run", curl)
    with pytest.raises(OSError) as e:
        common._curl("https://x.test/f?registrationkey=SECRET", 5)
    cmd, stdin = curl.calls[0]
    assert not any("SECRET" in part for part in cmd)
    assert b'url = "https://x.test/f?registrationkey=SECRET"' in stdin
    assert "SECRET" not in str(e.value) and "registrationkey=***" in str(e.value) and e.value.__cause__ is None


@pytest.mark.parametrize("status", [b"206", b"404", b"301"])
def test_curl_fallback_accepts_only_http_200(monkeypatch, status):
    curl = _Curl((0, b"partial body" + status))
    monkeypatch.setattr(common.subprocess, "run", curl)
    with pytest.raises(OSError, match=f"HTTP {status.decode()}"):
        common._curl("https://x.test/f", 5)
    assert len(curl.calls) == 1


def test_curl_fallback_retries_transient_failures(monkeypatch):
    curl = _Curl((28, b"000"), (0, b"busy503"), (0, b"a\n1\n200"))
    monkeypatch.setattr(common.subprocess, "run", curl)
    monkeypatch.setattr(common, "RETRY_DELAYS_S", (0, 0))
    assert common._curl("https://x.test/f", 5) == b"a\n1\n"
    assert len(curl.calls) == 3


def test_download_retries_a_truncated_body(tmp_path, monkeypatch):
    import http.client

    calls = []

    class Resp(_Response):
        def read(self):
            calls.append(1)
            if len(calls) < 3:
                raise http.client.IncompleteRead(b"a\n", 10)
            return b"a\n1\n"

    monkeypatch.setattr(common.urllib.request, "urlopen", lambda req, timeout, context: Resp(b""))
    monkeypatch.setattr(common, "RETRY_DELAYS_S", (0, 0))
    dest = tmp_path / "f.csv"
    common.download("https://x.test/f.csv", dest, lambda p: p.read_text().split()[1:])
    assert len(calls) == 3 and dest.read_bytes() == b"a\n1\n"


def test_concurrent_downloads_of_one_name_use_their_own_temporary_file(tmp_path, serve):
    """Two downloads in flight for the same file name (two data dirs sharing a raw dir, or two runs)
    must not write into one temporary file; the extension stays for parsers that read it."""
    dest = tmp_path / "raw" / EUROSTAT_RAW.name
    seen = []

    def validate(p: Path) -> list:
        seen.append(p)
        if len(seen) == 1:  # the first download is still in flight while the second one runs
            common.download("https://x/eurostat", dest, validate)
        return _eurostat_months(p)

    serve(EUROSTAT_RAW.read_bytes())
    common.download("https://x/eurostat", dest, validate)
    temps = [p for p in seen if p != dest]
    assert len(set(temps)) == 2 and all(p.suffix == ".csv" and p.parent.name == ".part" for p in temps)
    assert dest.read_bytes() == EUROSTAT_RAW.read_bytes() and not (dest.parent / ".part").exists()


def test_downloads_from_one_host_are_a_second_apart(tmp_path, serve, monkeypatch):
    clock, waits = [100.0], []
    monkeypatch.setattr(common.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(common.time, "sleep", lambda s: (waits.append(s), clock.__setitem__(0, clock[0] + s)))
    monkeypatch.setattr(common, "_last_request", {})
    serve(EUROSTAT_RAW.read_bytes())
    for i, host in enumerate(["a.test", "a.test", "b.test"]):
        common.download(f"https://{host}/f", tmp_path / f"{i}.csv", _eurostat_months)
        clock[0] += 0.25
    assert waits == [0.75]  # the second a.test download waited; b.test did not


def _fiscal(*dates: str) -> bytes:
    return json.dumps({"data": [{"index_date": d, "ref_cpi": "238.13200"} for d in dates],
                       "meta": {"total-count": len(dates), "total-pages": 1}}).encode()


@pytest.mark.parametrize("body, reason", [(b"{}", "no record"),
                                          (_fiscal("2016-05-01"), "1 records, fewer than the 2")])
def test_fiscal_attestation_refuses_an_empty_or_shorter_answer(tmp_path, serve, body, reason):
    dest = tmp_path / "raw" / "ref_cpi_1st_2016-05-01_2016-06-01.json"
    dest.parent.mkdir()
    dest.write_bytes(_fiscal("2016-05-01", "2016-06-01"))
    before = dest.read_bytes()
    serve(body)
    with pytest.raises(ValueError) as err:
        bls.fetch_fiscal(["2016-02", "2016-03"], dest.parent)
    _assert_rejected(dest, before, err, reason)


def test_fiscal_attestation_asks_only_for_dates_the_dataset_serves(tmp_path, monkeypatch):
    """Fiscal Data has no Ref CPI before 2008-05-01 nor for the current month: those batches would
    answer with no row, so they are not requested."""
    import datetime as dt

    asked = []
    monkeypatch.setattr(bls, "download", lambda url, dest, validate: asked.append(dest.name))
    monkeypatch.setattr(bls.time, "sleep", lambda s: None)
    months = [bls.month_add("1913-01", i) for i in range(12 * 114)]  # 1913-01 .. 2026-12
    bls.fetch_fiscal(months, tmp_path, today_=dt.date(2026, 12, 3))
    assert asked[0] == "ref_cpi_1st_2006-08-01_2009-11-01.json"  # batches stay aligned on 1913-04-01
    assert asked[-1] == "ref_cpi_1st_2026-08-01_2026-11-01.json"
    assert len(asked) == 7


def test_bls_refusal_message_hides_the_registration_key():
    refused = json.dumps({"status": "REQUEST_NOT_PROCESSED", "Results": {},
                          "message": ["invalid key: https://api.bls.gov/x?registrationkey=SECRET"]})
    with pytest.raises(ValueError) as e:
        bls.parse_bls_json(refused)
    assert "SECRET" not in str(e.value) and "registrationkey=***" in str(e.value)


FA_FILE = next(iter(finanzagentur.ARCHIVES))


@pytest.mark.parametrize("blank", ["every value", "one ratio"])
def test_finanzagentur_archive_with_blank_values_keeps_the_stored_one(tmp_path, serve, blank):
    """Same ISINs and dates as the stored archive, but values left blank: fewer golden rows, so the
    stored archive stays and no golden file is written."""
    pytest.importorskip("openpyxl")
    from test_ingest_golden import ROWS, make_archive

    raw, out = tmp_path / "raw", tmp_path / "golden"
    raw.mkdir()
    make_archive(raw / FA_FILE, ROWS)
    before = (raw / FA_FILE).read_bytes()
    if blank == "every value":
        rows = [(d, None, None, None) for d, *_ in ROWS]
    else:
        rows = [ROWS[0], (ROWS[1][0], ROWS[1][1], None, ROWS[1][3]), ROWS[2]]
    make_archive(tmp_path / "new.xlsx", rows)
    serve((tmp_path / "new.xlsx").read_bytes())
    with pytest.raises(ValueError) as err:
        finanzagentur.run(out, raw, offline=False, retrieved_on="2026-12-04", instruments_dir=None)
    _assert_rejected(raw / FA_FILE, before, err, "")
    assert not out.exists()


MEF_SLUG = "coefficienti_indicizzazione_15_11_23_10anni"
MEF_BOND = mef.INDEX_PAGE + MEF_SLUG + "/"
MEF_LISTING = f'<a href="/it/debito_pubblico/dati_statistici/coefficienti_di_indicizzazione_btpei/{MEF_SLUG}/">x</a>'
MEF_TITLE = "<title>Coefficienti di indicizzazione con base 15&#46;11&#46;23 - MEF Dipartimento del Tesoro</title>"
MEF_YEAR = '<option value="2026"><option value="2025"><a href="/c/{y}-01.csv">gen</a><a href="/c/{y}-02.csv">feb</a>'


def _mef_site(bond_page: str, year_page: str = MEF_YEAR) -> dict[str, bytes]:
    """Responses of the MEF site, most specific URL first (the bond pages sit under the index page)."""
    return {mef.ARCHIVE_PAGE: MEF_LISTING.encode(), "selezione-anno=2025": year_page.format(y=2025).encode(),
            "selezione-anno=2026": year_page.format(y=2026).encode(), MEF_BOND: bond_page.encode(),
            mef.INDEX_PAGE: MEF_LISTING.encode()}


@pytest.fixture
def mef_site(serve, monkeypatch):
    monkeypatch.setattr(mef.time, "sleep", lambda s: None)
    monkeypatch.setattr(common, "MIN_INTERVAL_S", 0.0)
    return lambda *a: serve(_mef_site(*a))


@pytest.mark.parametrize("page", [
    "<html><head><title>Manutenzione - MEF</title></head><body>Sito in manutenzione</body></html>",
    "<html><head><title>Errore 404 - MEF</title></head></html>",
])
def test_mef_bond_page_without_its_years_keeps_the_stored_one(tmp_path, mef_site, page):
    """A bond page served with HTTP 200 that no longer lists the years (a maintenance page, or the
    site's 404 page for a bond that listed years): the stored page stays and the fetch fails."""
    raw = tmp_path / "mef"
    mef_site(MEF_TITLE + MEF_YEAR)
    first = mef.inventory(raw)
    assert [len(b.csv_urls) for b in first] == [4, 4]
    stored = raw / "pages" / MEF_SLUG / "index.html"
    before = stored.read_bytes()
    mef_site(page)
    with pytest.raises(ValueError) as err:
        mef.inventory(raw)
    _assert_rejected(stored, before, err, "")


def test_mef_unknown_page_is_refused_but_the_site_404_is_kept(tmp_path, mef_site):
    """With no stored page, the site's « Errore 404 » page (a bond of the archive whose page is gone)
    is kept and lists no file; any other page without years is refused."""
    mef_site("<title>Errore 404 - MEF</title>")
    assert [b.csv_urls for b in mef.inventory(tmp_path / "a")] == [[], []]
    mef_site("<title>Manutenzione - MEF</title>")
    with pytest.raises(ValueError, match="rejected"):
        mef.inventory(tmp_path / "b")


def test_mef_year_page_with_fewer_files_keeps_the_stored_one(tmp_path, mef_site):
    raw = tmp_path / "mef"
    mef_site(MEF_TITLE + MEF_YEAR)
    mef.inventory(raw)
    stored = raw / "pages" / MEF_SLUG / "2025.html"
    before = stored.read_bytes()
    mef_site(MEF_TITLE + MEF_YEAR, '<option value="2026"><option value="2025"><a href="/c/{y}-01.csv">gen</a>')
    with pytest.raises(ValueError) as err:
        mef.inventory(raw)
    _assert_rejected(stored, before, err, "fewer than")


def test_mef_inventory_that_loses_a_csv_file_is_not_saved(tmp_path, mef_site):
    """The outstanding listing may shrink (bonds mature), but a bond and its files must not vanish
    from the inventory the golden build reads."""
    raw = tmp_path / "mef"
    mef_site(MEF_TITLE + MEF_YEAR)
    mef._save_inventory(raw, mef.inventory(raw))
    before = (raw / "inventory.json").read_bytes()
    lost = [replace(b, csv_urls=b.csv_urls[1:]) for b in mef._load_inventory(raw)]
    with pytest.raises(ValueError, match="kept"):
        mef._save_inventory(raw, lost)
    assert (raw / "inventory.json").read_bytes() == before


def test_finanzagentur_unknown_retrieval_leaves_every_golden_file_unchanged(tmp_path):
    """Offline build of archives no fetch recorded: the retrieval date lookup fails before any golden
    file is written, so the stored set stays whole."""
    pytest.importorskip("openpyxl")
    from test_ingest_golden import ROWS, make_archive

    raw, out = tmp_path / "raw", tmp_path / "golden"
    raw.mkdir()
    out.mkdir()
    for fname in finanzagentur.ARCHIVES:
        make_archive(raw / fname, ROWS)
    stored = {csv_name: f"stored {csv_name}\n" for csv_name, _, _ in finanzagentur.ARCHIVES.values()}
    for name, text in stored.items():
        (out / name).write_text(text)
    with pytest.raises(Exception, match="fetch it again"):
        finanzagentur.run(out, raw, offline=True, retrieved_on="2026-12-06", instruments_dir=None)
    assert {p.name: p.read_text() for p in out.iterdir()} == stored


def test_finanzagentur_dates_the_bytes_it_keeps_not_the_values_it_confirms(tmp_path, serve):
    """A republished archive whose records equal the stored ones, in other bytes (here the zip entry
    times): the stored file stays, and so does the day it was retrieved. The same bytes received
    again are a retrieval of that content, dated the day of the run."""
    pytest.importorskip("openpyxl")
    import csv
    import zipfile
    from test_ingest_golden import ROWS, make_archive

    from iice.golden import retrieval
    from iice.ingest.common import sha256_file

    raw, out = tmp_path / "raw", tmp_path / "golden"
    raw.mkdir()
    make_archive(tmp_path / "a.xlsx", ROWS)  # once: two builds a second apart differ in their zip times
    stored = (tmp_path / "a.xlsx").read_bytes()
    for fname in finanzagentur.ARCHIVES:
        (raw / fname).write_bytes(stored)
        retrieval.record(raw, fname, sha256_file(raw / fname), "2026-12-01")
    other = tmp_path / "other.xlsx"
    with zipfile.ZipFile(raw / FA_FILE) as src, zipfile.ZipFile(other, "w") as dst:
        for info in src.infolist():
            info.date_time = (2026, 12, 6, 9, 0, 0)
            dst.writestr(info, src.read(info))
    assert other.read_bytes() != stored

    def dates():
        with open(out / "manifest.csv", newline="", encoding="utf-8") as fh:
            return {r["file"]: r["retrieved_on"] for r in csv.DictReader(fh)}

    serve(other.read_bytes())
    finanzagentur.run(out, raw, offline=False, retrieved_on="2026-12-06", instruments_dir=None)
    assert (raw / FA_FILE).read_bytes() == stored
    assert set(dates().values()) == {"2026-12-01"}

    serve(stored)
    finanzagentur.run(out, raw, offline=False, retrieved_on="2026-12-06", instruments_dir=None)
    assert set(dates().values()) == {"2026-12-06"}


def test_finanzagentur_replaces_undated_bytes_with_the_response_it_dates(tmp_path, serve):
    """A cached archive with no retrieval date anywhere (no record, no manifest row), and a response
    with equal records in other bytes: the response replaces it and is dated, so the fetch succeeds
    instead of failing the same way on every retry."""
    pytest.importorskip("openpyxl")
    import csv
    import zipfile
    from test_ingest_golden import ROWS, make_archive

    from iice.ingest.common import sha256_file

    raw, out = tmp_path / "raw", tmp_path / "golden"
    raw.mkdir()
    for fname in finanzagentur.ARCHIVES:
        make_archive(raw / fname, ROWS)
    other = tmp_path / "other.xlsx"
    with zipfile.ZipFile(raw / FA_FILE) as src, zipfile.ZipFile(other, "w") as dst:
        for info in src.infolist():
            info.date_time = (2026, 12, 6, 9, 0, 0)
            dst.writestr(info, src.read(info))
    serve(other.read_bytes())
    finanzagentur.run(out, raw, offline=False, retrieved_on="2026-12-06", instruments_dir=None)
    assert (raw / FA_FILE).read_bytes() == other.read_bytes()
    with open(out / "manifest.csv", newline="", encoding="utf-8") as fh:
        rows = {r["file"]: (r["retrieved_on"], r["sha256"]) for r in csv.DictReader(fh)}
    assert rows[FA_FILE] == ("2026-12-06", sha256_file(other))


def test_finanzagentur_dates_each_archive_the_day_it_is_received(tmp_path, serve, monkeypatch):
    """A fetch that passes midnight between the two archives: each gets the day of its own download."""
    pytest.importorskip("openpyxl")
    import csv
    from test_ingest_golden import ROWS, make_archive

    from iice.ingest import registry

    make_archive(tmp_path / "a.xlsx", ROWS)
    serve((tmp_path / "a.xlsx").read_bytes())
    days = iter(["2026-12-06", "2026-12-07"])
    monkeypatch.setattr(finanzagentur, "today", lambda: next(days))
    monkeypatch.setattr(registry, "today", lambda: "2026-12-06")  # the day the run started
    registry.SOURCES["finanzagentur"](tmp_path)
    with open(tmp_path / "golden" / "finanzagentur" / "manifest.csv", newline="", encoding="utf-8") as fh:
        got = [r["retrieved_on"] for r in csv.DictReader(fh)]
    assert got == ["2026-12-06", "2026-12-07"]
