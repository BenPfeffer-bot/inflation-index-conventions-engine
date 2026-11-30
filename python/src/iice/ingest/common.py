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
import hashlib
import io
import os
import shutil
import ssl
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Iterable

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


def download(url: str, dest: Path, timeout: float = 60.0) -> bytes:
    """Download `url` to `dest` and return the bytes. Raises on any HTTP status other than 200."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:  # noqa: S310
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status} for {url}")
            data = resp.read()
    except urllib.error.URLError as e:
        # Some hosts send an incomplete certificate chain that OpenSSL cannot complete, while the
        # system curl (macOS keychain / AIA fetching) can. Certificate checks stay on in both paths.
        if not isinstance(e.reason, ssl.SSLCertVerificationError) or shutil.which("curl") is None:
            raise
        data = _curl(url, timeout)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, dest)
    return data


def _curl(url: str, timeout: float) -> bytes:
    proc = subprocess.run(
        ["curl", "-sS", "--fail", "-A", USER_AGENT, "--max-time", str(int(timeout)), url],
        check=True, capture_output=True,
    )
    return proc.stdout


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


def _sort_key(f: Fixing) -> tuple:
    return (f.index_id, f.base, f.ref_month, f.publisher, f.revision)


def merge_fixings(existing: list[Fixing], snapshot: list[Fixing],
                  first_publication_keys: set[tuple[str, str, str]] | None = None) -> tuple[list[Fixing], dict[str, int]]:
    """Merge a fresh snapshot into the existing store without ever rewriting a row.

    Rows are grouped by (index_id, ref_month, base, publisher). For each snapshot value:
      - no row yet for the group        -> appended as given (revision 0);
      - latest row has the same value   -> nothing written;
      - latest row has another value    -> appended with vintage `revised`, revision = latest + 1.

    Rows whose (ref_month, base, source_key) is in `first_publication_keys` are attested first publications
    (ADR-0010): skipped when the store already holds a revision-0 row with that value; an error if
    the store holds another revision 0 (rebuild the store from scratch in that case).
    """
    first_publication_keys = first_publication_keys or set()
    latest: dict[tuple, Fixing] = {}
    for f in existing:
        k = (f.index_id, f.ref_month, f.base, f.publisher)
        if k not in latest or f.revision > latest[k].revision:
            latest[k] = f
    out = list(existing)
    stats = {"new": 0, "unchanged": 0, "revised": 0}
    for s in snapshot:
        k = (s.index_id, s.ref_month, s.base, s.publisher)
        prev = latest.get(k)
        if (s.ref_month, s.base, s.source_key) in first_publication_keys and prev is not None:
            rev0 = [f for f in out if (f.index_id, f.ref_month, f.base, f.publisher) == k and f.revision == 0]
            if rev0 and rev0[0].value == s.value:
                stats["unchanged"] += 1
                continue
            raise ValueError(f"{k}: attested first publication {s.value} conflicts with stored revision 0 "
                             f"{rev0[0].value if rev0 else '?'}; rebuild the fixings store")
        if prev is None:
            out.append(s)
            latest[k] = s
            stats["new"] += 1
        elif prev.value == s.value:
            stats["unchanged"] += 1
        else:
            rev = Fixing(
                s.index_id, s.ref_month, s.base, s.value, "revised", prev.revision + 1,
                s.publisher, s.published_on, s.source_key, s.retrieved_on,
            )
            out.append(rev)
            latest[k] = rev
            stats["revised"] += 1
    out.sort(key=_sort_key)
    return out, stats
