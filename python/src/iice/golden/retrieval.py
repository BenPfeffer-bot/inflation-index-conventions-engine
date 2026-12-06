"""When each raw file of a fetched golden source was actually retrieved.

A fetch records `<raw dir>/retrieved_on.csv` (file, retrieved_on, sha256) right after each download,
under the name the golden manifest gives the file. The manifest takes each file's date from there, or
else from the previous manifest row of the same file and content: a file read from the cache keeps its
stored date. A file neither knows raises, so a manifest never claims a retrieval that did not happen.
"""

from __future__ import annotations

import csv
import io
import os
from pathlib import Path
from typing import Callable

RECORD = "retrieved_on.csv"
HEADER = ["file", "retrieved_on", "sha256"]


def _read(path: Path) -> dict[tuple[str, str], str]:
    if not path.is_file():
        return {}
    with open(path, newline="", encoding="utf-8") as fh:
        return {(r["file"], r["sha256"]): r["retrieved_on"] for r in csv.DictReader(fh)}


def record(raw_dir: Path, file: str, sha256: str, day: str) -> None:
    """Note that `file` was downloaded on `day` with content `sha256` (kept: the latest per file)."""
    path = raw_dir / RECORD
    rows = {f: (d, s) for (f, s), d in _read(path).items()}
    rows[file] = (day, sha256)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(HEADER)
    w.writerows([f, d, s] for f, (d, s) in sorted(rows.items()))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(buf.getvalue(), encoding="utf-8")
    os.replace(tmp, path)


def dates(raw_dir: Path, manifest: Path) -> Callable[[str, str], str]:
    """`date(file, sha256)`: when that content of `file` was retrieved, from the record of `raw_dir`,
    else from the stored `manifest`."""
    known = _read(manifest) | _read(raw_dir / RECORD)

    def date(file: str, sha256: str) -> str:
        d = known.get((file, sha256))
        if d is None:
            raise ValueError(f"{file}: no retrieval date for this content (sha256 {sha256[:12]}): not in"
                             f" {raw_dir / RECORD}, nor in {manifest}; fetch it again")
        return d

    return date
