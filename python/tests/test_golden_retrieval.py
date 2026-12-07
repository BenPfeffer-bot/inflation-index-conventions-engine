"""A golden manifest gives each raw file the day it was actually retrieved (no network)."""

import csv
import os
import shutil
from pathlib import Path

import pytest

from iice.golden import retrieval
from iice.ingest import registry

FIX = Path(__file__).resolve().parent / "fixtures"
MEF_FILES = ["Coefficienti-di-indicizzazione-BTPEi-10-anni-marzo-2026-base-15.11.2023.csv",
             "Coefficienti_di_indicizzazione_BTPEi_5_anni_luglio_2020_xbase_29.06.2020x.csv"]


def _manifest(path: Path) -> dict[str, str]:
    with open(path, newline="", encoding="utf-8") as fh:
        return {r["file"]: r["retrieved_on"] for r in csv.DictReader(fh)}


def test_dates_come_from_the_record_then_the_stored_manifest_else_raise(tmp_path):
    raw, manifest = tmp_path / "raw", tmp_path / "manifest.csv"
    manifest.write_text("issuer,file,url,retrieved_on,sha256,licence\n"
                        f"X,a.csv,u,2026-12-01,{'a' * 64},L\nX,b.csv,u,2026-12-01,{'b' * 64},L\n", encoding="utf-8")
    retrieval.record(raw, "b.csv", "c" * 64, "2026-12-05")
    retrieval.record(raw, "b.csv", "d" * 64, "2026-12-06")  # downloaded again, new content
    date = retrieval.dates(raw, manifest)
    assert date("a.csv", "a" * 64) == "2026-12-01"  # cached, as the stored manifest has it
    assert date("b.csv", "c" * 64) == "2026-12-05"  # each content keeps the day it was received
    assert date("b.csv", "d" * 64) == "2026-12-06"
    for file, sha in (("a.csv", "e" * 64), ("new.csv", "a" * 64)):
        with pytest.raises(ValueError, match="no retrieval date"):
            date(file, sha)


def test_mef_cached_csv_keeps_the_day_it_was_retrieved(tmp_path, monkeypatch):
    """`iice fetch mef` twice: the second run downloads only the new CSV. The cached one keeps the day
    of its download, not the day of the run that read it again."""
    from iice.golden import mef

    urls = [f"{mef.SITE}/export/sites/sitodt/series_{i}/{name}" for i, name in enumerate(MEF_FILES)]
    listed: list[str] = []
    downloads: list[str] = []

    def download(url, dest, validate, **kw):
        downloads.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(FIX / "mef" / url.rsplit("/", 1)[-1], dest)
        return dest.read_bytes()

    monkeypatch.setattr(mef, "inventory", lambda raw: [
        mef.BondPage("https://example.invalid/", "BTP€i", "outstanding", [2020, 2026], list(listed))])
    monkeypatch.setattr(mef, "download", download)
    monkeypatch.setattr(mef.time, "sleep", lambda s: None)
    out = tmp_path / "golden" / "mef"

    listed.append(urls[0])
    monkeypatch.setattr(mef, "today", lambda: "2026-12-01")
    registry.SOURCES["mef"](tmp_path)
    first = (out / "IT0005588881.csv").read_bytes()
    listed.append(urls[1])
    monkeypatch.setattr(mef, "today", lambda: "2026-12-06")
    registry.SOURCES["mef"](tmp_path)
    assert downloads == urls
    assert _manifest(out / "manifest.csv") == {f"series_0/{MEF_FILES[0]}": "2026-12-01",
                                               f"series_1/{MEF_FILES[1]}": "2026-12-06"}
    assert (out / "IT0005588881.csv").read_bytes() == first

    registry.SOURCES["mef"](tmp_path)  # nothing new: nothing downloaded, the manifest stays
    assert downloads == urls
    assert _manifest(out / "manifest.csv")[f"series_1/{MEF_FILES[1]}"] == "2026-12-06"

    # A cached file whose content no download recorded (a run stopped between the two): offline there
    # is no date to give it and the build stops; online it is downloaded again and dated that day.
    cached = mef.raw_path(tmp_path / "raw" / "mef", urls[0])
    cached.write_bytes(cached.read_bytes().replace(b"1,04072", b"1,04073"))
    with pytest.raises(ValueError, match="no retrieval date"):
        mef.run(out, tmp_path / "raw" / "mef", offline=True, retrieved_on="2026-12-07", instruments_dir=None)
    monkeypatch.setattr(mef, "today", lambda: "2026-12-07")
    registry.SOURCES["mef"](tmp_path)
    assert downloads == urls + urls[:1]
    assert _manifest(out / "manifest.csv")[f"series_0/{MEF_FILES[0]}"] == "2026-12-07"
    assert (out / "IT0005588881.csv").read_bytes() == first


def test_mof_period_the_page_no_longer_links_keeps_its_day(tmp_path, monkeypatch):
    """The coefficient page drops the oldest period; its file stays in raw/mof and in the golden
    build. The manifest keeps the day it was last downloaded, the others get the day of the fetch."""
    pytest.importorskip("xlrd")
    from iice.golden import mof

    periods = ["Ekeisuu20241010.xls", "Ekeisuu20260810.xls", "Ekeisuu20260910.xls"]
    listed = list(periods)

    def download(url, dest, validate, **kw):
        if url == mof.PAGE_URL:
            body = "".join(f'<a href="./{n}">x</a>' for n in listed).encode()
        elif url == mof.INDEX_URL:
            body = b"<html></html>"
        elif url == mof.NOTICE_URL:
            body = b"%PDF-1.4"
        else:
            body = (FIX / "mof" / url.rsplit("/", 1)[-1]).read_bytes()
        dest.write_bytes(body)
        return body

    monkeypatch.setattr(mof, "download", download)
    monkeypatch.setattr(mof.time, "sleep", lambda s: None)
    raw = tmp_path / "raw" / "mof"
    raw.mkdir(parents=True)
    (raw / "isins.csv").write_text("issue,isin,source_key\n" + "".join(
        f"{i},{mof.instrument_id(i)},mof-coef\n" for i in range(22, 30)), encoding="utf-8")
    out = tmp_path / "golden" / "mof"

    monkeypatch.setattr(mof, "today", lambda: "2026-12-01")
    registry.SOURCES["mof"](tmp_path)
    golden = (out / "ekeisuu_2023_2027.csv").read_bytes()
    listed.remove("Ekeisuu20241010.xls")
    monkeypatch.setattr(mof, "today", lambda: "2026-12-06")
    registry.SOURCES["mof"](tmp_path)
    assert _manifest(out / "manifest.csv") == {"Ekeisuu20241010.xls": "2026-12-01",
                                               "Ekeisuu20260810.xls": "2026-12-06",
                                               "Ekeisuu20260910.xls": "2026-12-06"}
    assert (out / "ekeisuu_2023_2027.csv").read_bytes() == golden


def test_concurrent_records_lose_no_date(tmp_path):
    """Two fetches writing to one raw directory at once: every recorded download keeps its date."""
    from concurrent.futures import ThreadPoolExecutor

    raw = tmp_path / "raw"
    entries = [(f"f{i:03d}.csv", f"{i:064x}") for i in range(200)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda e: retrieval.record(raw, e[0], e[1], "2026-12-06"), entries))
    date = retrieval.dates(raw, tmp_path / "no-manifest.csv")
    assert all(date(f, s) == "2026-12-06" for f, s in entries)


def test_mef_dates_each_csv_the_day_it_is_received(tmp_path, monkeypatch):
    """A fetch that runs past midnight: each CSV gets the day of its own download, not the day the run
    started."""
    from iice.golden import mef

    urls = [f"{mef.SITE}/export/sites/sitodt/series_{i}/{name}" for i, name in enumerate(MEF_FILES)]
    days = iter(["2026-12-06", "2026-12-07"])

    def download(url, dest, validate, **kw):
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(FIX / "mef" / url.rsplit("/", 1)[-1], dest)
        return dest.read_bytes()

    monkeypatch.setattr(mef, "inventory", lambda raw: [
        mef.BondPage("https://example.invalid/", "BTP€i", "outstanding", [2020, 2026], urls)])
    monkeypatch.setattr(mef, "download", download)
    monkeypatch.setattr(mef, "today", lambda: next(days))
    monkeypatch.setattr(mef.time, "sleep", lambda s: None)
    registry.SOURCES["mef"](tmp_path)
    assert _manifest(tmp_path / "golden" / "mef" / "manifest.csv") == {
        f"series_0/{MEF_FILES[0]}": "2026-12-06", f"series_1/{MEF_FILES[1]}": "2026-12-07"}


@pytest.mark.parametrize("source", ["tesoro", "mof"])
def test_fetch_command_keeps_a_file_the_stored_manifest_dates(tmp_path, monkeypatch, source):
    """`python -m iice.golden.<source> fetch` with its default directories: a response with equal
    records in other bytes leaves a stored file whose date the golden manifest holds, as `iice fetch`
    does, instead of replacing it as undated."""
    import importlib

    from iice.ingest.common import sha256_file

    m = importlib.import_module(f"iice.golden.{source}")
    raw, golden = tmp_path / "data" / "raw" / source, tmp_path / "data" / "golden" / source
    raw.mkdir(parents=True)
    golden.mkdir(parents=True)
    names = [spec.name for spec in m.FILES] if source == "tesoro" else ["Ekeisuu20260910.xls"]
    rows = []
    for n in names:
        (raw / n).write_bytes(b"stored " + n.encode())
        rows.append(f"X,{n},u,2026-11-30,{sha256_file(raw / n)},L\n")
    (golden / "manifest.csv").write_text("issuer,file,url,retrieved_on,sha256,licence\n" + "".join(rows),
                                         encoding="utf-8")

    def download(url, dest, validate, **kw):  # equal records, other bytes: the stored file is kept
        if dest.name == "coefficient.htm":
            return b'<a href="./Ekeisuu20260910.xls">'
        return b"other bytes"

    monkeypatch.setattr(m, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(m, "download", download)
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    monkeypatch.setattr(m, "load_files" if source == "tesoro" else "load_periods", lambda raw: [])
    if source == "mof":
        monkeypatch.setattr(m, "report_lines", lambda periods: [])
    m.main(["fetch"])
    assert {n: (raw / n).read_bytes() for n in names} == {n: b"stored " + n.encode() for n in names}


HOLD = """import sys
from pathlib import Path
from iice.ingest.common import writer_lock
with writer_lock(Path(sys.argv[1])):
    print("held", flush=True)
    sys.stdin.readline()
"""


@pytest.mark.parametrize("entry", ["download", "tesoro fetch"])
def test_a_writer_waits_for_another_command_writing_its_raw_dir(tmp_path, monkeypatch, entry):
    """Module commands (python -m iice.golden.tesoro fetch, ...) do not take iice fetch's lock. Another
    command writing the same raw directory between this one's check of the stored file and its last
    write (replace, then retrieval record) could make it replace newer content: it waits instead.
    The other command releases on a signal, and nothing is written before it."""
    import hashlib
    import subprocess
    import sys
    import threading

    from iice.ingest import common

    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr(common, "_pace", lambda url: None)
    monkeypatch.setattr(common, "_fetch", lambda url, timeout: b"a\nb\n")
    lines = lambda p: p.read_text().split()  # noqa: E731
    if entry == "download":
        name = "a.csv"
        write = lambda: common.download("https://example.test/a.csv", raw / name, lines)  # noqa: E731
    else:
        from iice.golden import tesoro

        spec = tesoro.FILES[0]
        name = spec.name
        monkeypatch.setattr(tesoro, "FILES", [spec])
        monkeypatch.setattr(tesoro, "today", lambda: "2026-12-07")
        monkeypatch.setattr(tesoro, "download", lambda url, dest, check: dest.write_bytes(b"a\nb\n") and b"a\nb\n")
        monkeypatch.setattr(tesoro, "load_files", lambda raw_dir: [])
        write = lambda: tesoro.fetch(raw)  # noqa: E731
    holder = subprocess.Popen([sys.executable, "-c", HOLD, str(raw)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True)
    errors: list[BaseException] = []

    def run() -> None:
        try:
            write()
        except BaseException as e:  # noqa: BLE001  (reported by the assert below)
            errors.append(e)

    writer = threading.Thread(target=run)
    try:
        assert holder.stdout.readline().strip() == "held"
        writer.start()
        writer.join(timeout=1.0)
        assert writer.is_alive() and not (raw / name).exists(), "wrote while another command held the lock"
        holder.stdin.write("release\n")
        holder.stdin.flush()
        writer.join(timeout=30)
    finally:
        holder.stdin.close()
        holder.wait(timeout=10)
    assert not writer.is_alive() and not errors, errors
    assert (raw / name).read_bytes() == b"a\nb\n"
    if entry == "tesoro fetch":  # the record was written under the same lock as the file
        assert retrieval.dates(raw, raw / "no-manifest")(name, hashlib.sha256(b"a\nb\n").hexdigest()) == "2026-12-07"


def test_two_threads_never_hold_the_writer_lock_at_once(tmp_path):
    """The lock is re-entrant for the thread that holds it, not for every thread of the process."""
    import threading

    from iice.ingest.common import writer_lock

    entered_a, release_a, entered_b = threading.Event(), threading.Event(), threading.Event()
    errors: list[BaseException] = []

    def a() -> None:
        try:
            with writer_lock(tmp_path):
                with writer_lock(tmp_path):  # re-entrant in its own thread
                    entered_a.set()
                    release_a.wait(10)
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    def b() -> None:
        try:
            with writer_lock(tmp_path):
                entered_b.set()
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    # daemon: a regression that deadlocks fails the asserts below without holding pytest at exit
    ta, tb = threading.Thread(target=a, daemon=True), threading.Thread(target=b, daemon=True)
    ta.start()
    assert entered_a.wait(10)
    tb.start()
    assert not entered_b.wait(0.5), "a second thread entered while the first held the lock"
    release_a.set()
    ta.join(10)
    tb.join(10)
    assert entered_b.is_set() and not errors, errors


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs fork")
def test_a_forked_child_waits_for_the_writer_lock_and_then_takes_it(tmp_path):
    """A child forked while another thread of its parent holds the lock inherits neither that hold
    nor its file: it waits for the parent to release, then takes the lock."""
    import signal
    import threading
    import warnings

    from iice.ingest.common import writer_lock

    entered, release = threading.Event(), threading.Event()

    def hold() -> None:
        with writer_lock(tmp_path):
            entered.set()
            release.wait(30)

    holder = threading.Thread(target=hold, daemon=True)
    holder.start()
    assert entered.wait(10)
    r, w = os.pipe()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)  # fork with threads: the case under test
        pid = os.fork()
    if pid == 0:  # child: exit 0 once it holds the lock, killed by the alarm if it never does
        os.close(r)
        signal.alarm(15)
        try:
            with writer_lock(tmp_path):
                os.write(w, b"in")
            os._exit(0)
        except BaseException:
            os._exit(3)
    os.close(w)
    try:
        import select

        assert select.select([r], [], [], 1.0)[0] == [], "the child took the lock while the parent held it"
        release.set()
        holder.join(10)
        _, status = os.waitpid(pid, 0)
        assert os.read(r, 2) == b"in" and os.waitstatus_to_exitcode(status) == 0
    finally:
        release.set()
        os.close(r)


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="needs POSIX permissions and a non-root user")
def test_the_writer_lock_needs_no_write_access_to_the_parent(tmp_path):
    """`--raw /mnt/cache` with /mnt read-only: the lock lives inside the directory written."""
    from iice.ingest.common import WRITER_LOCK, writer_lock

    raw = tmp_path / "ro" / "cache"
    raw.mkdir(parents=True)
    raw.parent.chmod(0o555)
    try:
        with writer_lock(raw):
            (raw / "a.csv").write_text("a\n")
    finally:
        raw.parent.chmod(0o755)
    assert sorted(p.name for p in raw.iterdir()) == [WRITER_LOCK, "a.csv"]


def test_a_waiting_writer_on_windows_keeps_waiting_past_msvcrt_retries(monkeypatch, tmp_path):
    """msvcrt.locking(LK_LOCK) gives up with EDEADLOCK (= EDEADLK on Windows) after ten one-second
    tries, shorter than a download held under the lock: the wait retries on that error only."""
    import errno
    import sys
    import types

    from iice.ingest import common

    calls: list[int] = []

    def locking(fd, mode, n):
        calls.append(mode)
        if len(calls) < 3:
            raise OSError(errno.EDEADLK, "Resource deadlock avoided")

    fake = types.SimpleNamespace(LK_LOCK=1, LK_NBLCK=2, LK_UNLCK=0, locking=locking)
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    monkeypatch.setattr(common.os, "name", "nt")
    with open(tmp_path / "lock", "w+b") as fh:
        common.lock(fh, wait=True)
        assert calls == [1, 1, 1]

        def denied(fd, mode, n):
            raise OSError(errno.EBADF, "Bad file descriptor")

        fake.locking = denied
        with pytest.raises(OSError, match="Bad file"):
            common.lock(fh, wait=True)
