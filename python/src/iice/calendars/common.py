"""Shared output helpers for the calendar generators."""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass
from pathlib import Path

BUSINESS_HEADER = ["date", "name", "source_key"]
PUBLICATION_HEADER = [
    "index_id", "ref_month", "release", "release_date", "release_time", "tz", "status", "source_key", "source_url",
]

MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["january", "february", "march", "april", "may", "june", "july", "august", "september",
         "october", "november", "december"]
    )
}
FR_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
         "octobre", "novembre", "décembre"]
    )
}


@dataclass(frozen=True)
class Holiday:
    date: dt.date
    name: str
    source_key: str


@dataclass(frozen=True)
class Release:
    index_id: str
    ref_month: str  # YYYY-MM
    release: str  # flash | provisional | final
    release_date: dt.date
    release_time: str  # HH:MM or ""
    tz: str
    source_key: str
    source_url: str = ""  # the page that attests this row; empty when source_key alone does

    def status(self, as_of: dt.date) -> str:
        """A date strictly before `as_of` has passed (published); otherwise it is scheduled."""
        return "published" if self.release_date < as_of else "scheduled"


def write_business(path: Path, coverage: tuple[dt.date, dt.date], rows: list[Holiday]) -> None:
    lo, hi = coverage
    seen: dict[dt.date, Holiday] = {}
    for h in rows:
        if not lo <= h.date <= hi:
            raise ValueError(f"{path.name}: {h.date} outside coverage {lo}..{hi}")
        if h.date in seen:
            raise ValueError(f"{path.name}: duplicate date {h.date}")
        seen[h.date] = h
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        fh.write(f"# coverage: {lo.isoformat()}..{hi.isoformat()}\n")
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(BUSINESS_HEADER)
        for d in sorted(seen):
            w.writerow([d.isoformat(), seen[d].name, seen[d].source_key])


def month_range(lo: str, hi: str) -> list[str]:
    y, m = int(lo[:4]), int(lo[5:])
    out = []
    while f"{y:04d}-{m:02d}" <= hi:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def read_publication(path: Path) -> list[Release]:
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln and not ln.startswith("#")]
    return [Release(r["index_id"], r["ref_month"], r["release"], dt.date.fromisoformat(r["release_date"]),
                    r["release_time"], r["tz"], r["source_key"], r.get("source_url") or "")
            for r in csv.DictReader(lines)]


def write_publication(path: Path, rows: list[Release], as_of: dt.date) -> tuple[str, str]:
    """Writes the file; the coverage is the span of reference months, which must have no gap.
    Rows of an existing file that `rows` does not replace (same ref_month and release) are kept:
    the sources serve a moving window, and history older than it must survive a rebuild (ADR-0020)."""
    if path.exists():
        new = {(r.ref_month, r.release) for r in rows}
        rows = [r for r in read_publication(path) if (r.ref_month, r.release) not in new] + list(rows)
    if not rows:
        raise ValueError(f"{path.name}: no rows")
    months = sorted({r.ref_month for r in rows})
    lo, hi = months[0], months[-1]
    missing = sorted(set(month_range(lo, hi)) - set(months))
    if missing:
        raise ValueError(f"{path.name}: reference months with no release inside {lo}..{hi}: {missing}")
    keys = [(r.ref_month, r.release) for r in rows]
    if len(set(keys)) != len(keys):
        raise ValueError(f"{path.name}: duplicate (ref_month, release)")
    order = {"flash": 0, "provisional": 1, "final": 2}
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        fh.write(f"# coverage: {lo}..{hi}\n")
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(PUBLICATION_HEADER)
        for r in sorted(rows, key=lambda r: (r.ref_month, order[r.release])):
            w.writerow([r.index_id, r.ref_month, r.release, r.release_date.isoformat(), r.release_time,
                        r.tz, r.status(as_of), r.source_key, r.source_url])
    return lo, hi
