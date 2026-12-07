"""When each raw file of a fetched golden source was actually retrieved.

A fetch records each download right after it, under the name the golden manifest gives the file, as
one file of `<raw dir>/retrieved_on/` (file, retrieved_on, sha256): two fetches writing at once never
rewrite each other's dates. The manifest takes each file's date from there, or else from the previous
manifest row of the same file and content: a file read from the cache keeps its stored date. A file
neither knows raises, so a manifest never claims a retrieval that did not happen.
"""

from __future__ import annotations

import csv
import hashlib
import os
import tempfile
from pathlib import Path
from typing import Callable

RECORDS = "retrieved_on"
HEADER = ["file", "retrieved_on", "sha256"]


def _read(path: Path) -> dict[tuple[str, str], str]:
    if not path.is_file():
        return {}
    with open(path, newline="", encoding="utf-8") as fh:
        return {(r["file"], r["sha256"]): r["retrieved_on"] for r in csv.DictReader(fh)}


def record(raw_dir: Path, file: str, sha256: str, day: str) -> None:
    """Note that `file` was downloaded on `day` with content `sha256`."""
    d = raw_dir / RECORDS
    d.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(f"{file}\n{sha256}".encode()).hexdigest() + ".csv"
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh, lineterminator="\n").writerows([HEADER, [file, day, sha256]])
    os.replace(tmp, d / name)


def record_download(raw_dir: Path, file: str, dest: Path, received: bytes, day: str,
                    manifest: Path | None = None) -> None:
    """Note `day` for `file`, whose download (checked by `download`) brought `received`.

    A stored file that the download kept for its equal records (other bytes) keeps the day it was
    itself retrieved, from the records or `manifest`. If it has none, `received` replaces it and is
    dated: undated bytes would otherwise fail every later build the same way. The caller holds
    `iice.ingest.common.writer_lock(raw_dir)` from the download through this call: another command
    installing the file in between would otherwise look like an undated cache and be replaced."""
    sha = hashlib.sha256(received).hexdigest()
    stored = hashlib.sha256(dest.read_bytes()).hexdigest()
    if stored != sha:
        try:
            dates(raw_dir, manifest or raw_dir / RECORDS / "no-manifest")(file, stored)
            return
        except ValueError:
            fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".tmp")
            with os.fdopen(fd, "wb") as fh:
                fh.write(received)
            os.replace(tmp, dest)
    record(raw_dir, file, sha, day)


def dates(raw_dir: Path, manifest: Path) -> Callable[[str, str], str]:
    """`date(file, sha256)`: when that content of `file` was retrieved, from the record of `raw_dir`,
    else from the stored `manifest`."""
    known = _read(manifest)
    for p in sorted((raw_dir / RECORDS).glob("*.csv")):
        known |= _read(p)

    def date(file: str, sha256: str) -> str:
        d = known.get((file, sha256))
        if d is None:
            raise ValueError(f"{file}: no retrieval date for this content (sha256 {sha256[:12]}): not in"
                             f" {raw_dir / RECORDS}/, nor in {manifest}; fetch it again")
        return d

    return date
