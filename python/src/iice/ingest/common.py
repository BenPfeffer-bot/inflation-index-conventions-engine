"""Shared helpers for the ingestion layer: HTTP download, hashing, and the fixings CSV store.

The fixings CSV contract (SPEC §4.3) is:

    index_id,ref_month,base,value,vintage,revision,publisher,published_on,source_key,retrieved_on

`value` is the string exactly as published. The store is append-only: a value that changed since
the last snapshot becomes a new row (`vintage = revised`, `revision + 1`); an existing row is never
rewritten.
"""

from __future__ import annotations

import csv
import datetime as dt
import errno
import hashlib
import http.client
import io
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, fields, replace
from pathlib import Path
from decimal import Decimal
from typing import IO, Callable, Iterable, Iterator, Sized

FIXINGS_HEADER = [
    "index_id",
    "ref_month",
    "base",
    "value",
    "vintage",
    "revision",
    "publisher",
    "published_on",
    "source_key",
    "retrieved_on",
]

VINTAGES = {"flash", "provisional", "final", "revised", "substitute"}

USER_AGENT = "iice-ingest/0.1"


def repo_root() -> Path:
    """Repository root, found from this file (python/src/iice/ingest/common.py)."""
    return Path(__file__).resolve().parents[4]


def today() -> str:
    return dt.date.today().isoformat()


# Standalone Python builds (uv) may ship without CA certificates; these are the usual system bundles.
_CA_BUNDLES = ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt")


def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if ctx.cert_store_stats().get("x509_ca", 0) == 0 and not os.environ.get("SSL_CERT_FILE"):
        for bundle in _CA_BUNDLES:
            if os.path.exists(bundle):
                ctx.load_verify_locations(cafile=bundle)
                break
    return ctx


def open_lock(path: Path) -> IO[bytes]:
    """Open (create) a lock file, refusing a symbolic link in its place: a link would create the file
    anywhere. O_NOFOLLOW where the OS has it; elsewhere (Windows) a check before opening."""
    if path.is_symlink():
        raise OSError(f"{path} is a symbolic link")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o644)
    return os.fdopen(fd, "r+b")


def lock(fh: IO[bytes], *, wait: bool) -> None:
    """Take the exclusive OS lock on an open lock file. Raises OSError if another process holds it and
    not `wait`. The OS releases it when the file is closed or the process ends."""
    if os.name == "nt":
        import msvcrt
        fh.seek(0)
        while True:
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
                return
            except OSError as e:
                # LK_LOCK gives up with EDEADLOCK (= EDEADLK) after ten one-second tries: keep waiting
                if not (wait and e.errno == errno.EDEADLK):
                    raise
    else:
        import fcntl
        fcntl.flock(fh, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))


def unlock(fh: IO[bytes]) -> None:
    if os.name == "nt":
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    # POSIX: closing the file releases the flock


WRITER_LOCK = ".writer.lock"  # in each raw directory written; dot-named, so no glob of it sees it


_held = threading.local()  # .dirs: the directories this thread holds the writer lock of
_lock_files: set[IO[bytes]] = set()  # every writer lock file open in this process


def _forget_locks_in_child() -> None:
    """A forked child holds none of its parent's locks: close the inherited lock files (their OS lock
    lasts while any copy stays open) and start with nothing held."""
    global _held
    for fh in _lock_files:
        try:
            fh.close()
        except OSError:
            pass
    _lock_files.clear()
    _held = threading.local()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forget_locks_in_child)


@contextmanager
def writer_lock(directory: Path) -> Iterator[None]:
    """One writer at a time in `directory`, across processes and threads, waiting for the other one.

    Every command that replaces a file there holds it from its check of the stored file to its last
    write: `download`, and the golden sources through the retrieval record. The module commands
    (python -m iice.golden.tesoro fetch, ...) do not take iice fetch's lock, so without it one could
    replace content another had just installed. Each hold opens the lock file anew, and the OS lock
    excludes another open file of the same process too, so threads wait like processes. Re-entrant
    for the thread holding it. The lock file is `WRITER_LOCK` inside the directory: writing there
    needs no right on its parent."""
    key = Path(directory).resolve()
    held = _held.__dict__.setdefault("dirs", set())
    if key in held:
        yield
        return
    key.mkdir(parents=True, exist_ok=True)
    fh = open_lock(key / WRITER_LOCK)
    _lock_files.add(fh)
    try:
        lock(fh, wait=True)
        held.add(key)
        try:
            yield
        finally:
            held.discard(key)
            unlock(fh)
    finally:
        _lock_files.discard(fh)
        fh.close()


def download(url: str, dest: Path, validate: Callable[[Path], Sized], *, shrink_ok: bool = False,
             timeout: float = 60.0) -> bytes:
    """Download `url` and replace `dest` only once the new content is checked; return the bytes received.

    The body goes to a file of its own in `<dest dir>/.part/` (unique, so two downloads never share
    it; same extension as `dest`, so parsers that look at it work; no glob over the raw directory
    sees it). `validate(path)` parses a file and returns its
    records (months of a series, rows of a table: everything the builds read from the file), raising
    on content it does not accept. The download is refused when the body is empty, when it holds no
    record, or, unless `shrink_ok` (pages whose coverage rolls forward), when it holds fewer records
    than the file already at `dest`. Refused: the temporary file is removed, `dest` is left untouched,
    and ValueError names the URL and the reason. When the records equal those of the stored file, the
    stored file is kept byte for byte (responses that differ only in a timestamp or a request id do not
    rewrite it), so the bytes returned may differ from those at `dest`. A stored file that no longer parses is replaced. HTTP
    errors and any status other than 200 raise before anything is written.
    """
    _pace(url)
    data = _fetch(url, timeout)
    with writer_lock(dest.parent):
        return _replace_checked(url, dest, validate, data, shrink_ok)


def _replace_checked(url: str, dest: Path, validate: Callable[[Path], Sized], data: bytes, shrink_ok: bool) -> bytes:
    """`download` once the body arrived, under the writer lock of `dest`'s directory."""
    while True:
        dest.parent.joinpath(".part").mkdir(parents=True, exist_ok=True)
        try:
            fd, name = tempfile.mkstemp(dir=dest.parent / ".part", prefix=dest.stem + ".", suffix=dest.suffix)
            break
        except FileNotFoundError:  # another download removed the empty .part in between
            continue
    tmp = Path(name)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    try:
        if not data:
            raise ValueError("empty response")
        try:
            new = validate(tmp)
        except Exception as e:  # noqa: BLE001 - any parser failure means the body is not accepted
            raise ValueError(f"{type(e).__name__}: {e}") from e
        if not new:
            raise ValueError("no record (header only)")
        try:
            old = validate(dest) if dest.exists() else None
        except Exception:  # noqa: BLE001 - a stored file that no longer parses is not worth keeping
            old = None
        if old is not None and not shrink_ok and len(new) < len(old):
            raise ValueError(f"{len(new)} records, fewer than the {len(old)} of the stored file")
        if old == new:
            tmp.unlink()
            return data
        os.replace(tmp, dest)
    except ValueError as e:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"{redact(url)}: rejected, {dest} kept: {e}") from e
    finally:
        try:
            tmp.parent.rmdir()
        except OSError:  # not empty: another file of the directory is in flight
            pass
    return data


RETRY_DELAYS_S = (2.0, 10.0)
MIN_INTERVAL_S = 1.0  # between two downloads from one host
_last_request: dict[str, float] = {}


def _pace(url: str) -> None:
    """Wait until MIN_INTERVAL_S has passed since the previous download from the host of `url`."""
    host = urllib.parse.urlsplit(url).hostname or ""
    wait = _last_request.get(host, float("-inf")) + MIN_INTERVAL_S - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_request[host] = time.monotonic()


def redact(url: str) -> str:
    """`url` with the value of any `registrationkey` parameter hidden, for messages and logs."""
    return re.sub(r"(registrationkey=)[^&]*", r"\1***", url)


_NETWORK_ERRORS = (urllib.error.URLError, TimeoutError, ConnectionError, http.client.IncompleteRead)


def _transient(e: Exception) -> bool:
    if isinstance(e, urllib.error.HTTPError):
        return e.code == 429 or e.code >= 500
    return isinstance(e, _NETWORK_ERRORS)


def _fetch(url: str, timeout: float) -> bytes:
    """GET `url`, retrying a timeout, a connection error, a truncated body, HTTP 429 or 5xx twice
    before giving up."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for delay in (*RETRY_DELAYS_S, None):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:  # noqa: S310
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status} for {redact(url)}")
                return resp.read()
        except _NETWORK_ERRORS as e:
            # Some hosts send an incomplete certificate chain that OpenSSL cannot complete, while the
            # system curl (macOS keychain / AIA fetching) can. Certificate checks stay on in both paths.
            if isinstance(getattr(e, "reason", None), ssl.SSLCertVerificationError) and shutil.which("curl"):
                return _curl(url, timeout)
            if delay is None or not _transient(e):
                raise OSError(f"{redact(url)}: {e}") from e
        time.sleep(delay)
    raise AssertionError("unreachable")


# curl exit codes worth a retry: DNS, connect, partial body, timeout, empty reply, send/receive error.
_CURL_TRANSIENT = {6, 7, 18, 28, 52, 55, 56}


def _curl(url: str, timeout: float) -> bytes:
    """GET `url` with the system curl; only HTTP 200 is accepted, transient failures are retried
    like in `_fetch`."""
    # The URL goes through a config on stdin, not argv, so a BLS key never shows in a process list.
    quoted = url.replace("\\", "\\\\").replace('"', '\\"')
    for delay in (*RETRY_DELAYS_S, None):
        proc = subprocess.run(
            ["curl", "-sS", "-L", "-A", USER_AGENT, "--max-time", str(int(timeout)), "-w", "%{http_code}",
             "-K", "-"],
            input=f'url = "{quoted}"\n'.encode(), check=False, capture_output=True,
        )
        body, code = proc.stdout[:-3], proc.stdout[-3:].decode("ascii", "replace")
        if proc.returncode == 0 and code == "200":
            return body
        if proc.returncode:
            why, transient = f"curl exit {proc.returncode}", proc.returncode in _CURL_TRANSIENT
        else:
            why, transient = f"HTTP {code}", code == "429" or code.startswith("5")
        if delay is None or not transient:
            raise OSError(f"{redact(url)}: {why}")
        time.sleep(delay)
    raise AssertionError("unreachable")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True)
class Fixing:
    index_id: str
    ref_month: str
    base: str
    value: str
    vintage: str
    revision: int
    publisher: str
    published_on: str
    source_key: str
    retrieved_on: str

    def to_row(self) -> list[str]:
        return [str(getattr(self, f.name)) for f in fields(self)]

    @classmethod
    def from_row(cls, row: dict[str, str]) -> "Fixing":
        return cls(
            index_id=row["index_id"],
            ref_month=row["ref_month"],
            base=row["base"],
            value=row["value"],
            vintage=row["vintage"],
            revision=int(row["revision"]),
            publisher=row["publisher"],
            published_on=row["published_on"],
            source_key=row["source_key"],
            retrieved_on=row["retrieved_on"],
        )


def read_fixings(path: Path) -> list[Fixing]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != FIXINGS_HEADER:
            raise ValueError(f"{path}: header {reader.fieldnames} != {FIXINGS_HEADER}")
        return [Fixing.from_row(r) for r in reader]


def write_fixings(path: Path, rows: Iterable[Fixing]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(FIXINGS_HEADER)
    for r in rows:
        w.writerow(r.to_row())
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(buf.getvalue(), encoding="utf-8")
    os.replace(tmp, path)


_STAGE = ("flash", "provisional", "final", "revised", "substitute")


def _sort_key(f: Fixing) -> tuple:
    return (f.index_id, f.base, f.ref_month, f.publisher, f.revision, _STAGE.index(f.vintage))


def _chain(f: Fixing) -> tuple:
    """Rows one publication chain shares: a row's identity is (index_id, ref_month, base, publisher,
    vintage, revision), as in FixingStore::add, and a final and its revisions (`revised`) are one chain."""
    return (f.index_id, f.ref_month, f.base, f.publisher, "final" if f.vintage == "revised" else f.vintage)


def merge_fixings(existing: list[Fixing], snapshot: list[Fixing],
                  first_publication_keys: set[tuple[str, str, str]] | None = None) -> tuple[list[Fixing], dict[str, int]]:
    """Merge a fresh snapshot into the existing store without ever rewriting a row.

    Rows are grouped by chain (`_chain`: index_id, ref_month, base, publisher, vintage, with `revised`
    in the chain of `final`), so a flash and a final of one month are two rows. For each snapshot value:
      - no row yet for the chain        -> appended as given (revision 0);
      - latest row has the same value   -> nothing written (values compare as decimals);
      - latest row has another value    -> appended with revision = latest + 1, vintage `revised` for a
                                           final, the snapshot's vintage otherwise.

    Rows whose (ref_month, base, source_key) is in `first_publication_keys` are attested first publications
    (ADR-0010): skipped when the store already holds a revision-0 row with that value; an error if
    the store holds another revision 0 (rebuild the store from scratch in that case).
    """
    first_publication_keys = first_publication_keys or set()
    latest: dict[tuple, Fixing] = {}
    for f in existing:
        k = _chain(f)
        if k not in latest or f.revision > latest[k].revision:
            latest[k] = f
    out = list(existing)
    stats = {"new": 0, "unchanged": 0, "revised": 0}
    for s in snapshot:
        k = _chain(s)
        prev = latest.get(k)
        if (s.ref_month, s.base, s.source_key) in first_publication_keys and prev is not None:
            rev0 = [f for f in out if _chain(f) == k and f.revision == 0]
            if rev0 and Decimal(rev0[0].value) == Decimal(s.value):
                stats["unchanged"] += 1
                continue
            raise ValueError(f"{k}: attested first publication {s.value} conflicts with stored revision 0 "
                             f"{rev0[0].value if rev0 else '?'}; rebuild the fixings store")
        if prev is None:
            out.append(s)
            latest[k] = s
            stats["new"] += 1
        elif Decimal(prev.value) == Decimal(s.value):  # "100.2" is "100.20": the stored string stays
            stats["unchanged"] += 1
        else:
            rev = Fixing(
                s.index_id, s.ref_month, s.base, s.value, "revised" if k[-1] == "final" else s.vintage,
                prev.revision + 1,
                s.publisher, s.published_on, s.source_key, s.retrieved_on,
            )
            out.append(rev)
            latest[k] = rev
            stats["revised"] += 1
    out.sort(key=_sort_key)
    return out, stats


def fill_published_on(rows: list[Fixing], instant: Callable[[Fixing], str]) -> list[Fixing]:
    """Fill an empty published_on of a first publication (final, revision 0) with `instant(row)`, the
    UTC instant of the release that published its value, or "" when unknown (ADR-0020, ADR-0021).
    Every other row is left as it is."""
    return [replace(f, published_on=instant(f))
            if not f.published_on and f.vintage == "final" and f.revision == 0 else f for f in rows]
