"""Shared output helpers for the calendar generators."""

from __future__ import annotations

import csv
import datetime as dt
import os
import re
import secrets
from collections.abc import Iterator, Set
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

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


@contextmanager
def _calendar_output(path: Path) -> Iterator[TextIO]:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{secrets.token_hex(16)}.tmp"
    fh = tmp.open("x", newline="", encoding="utf-8")
    try:
        with fh:
            if path.exists():
                tmp.chmod(path.stat().st_mode & 0o777)
            yield fh
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read_business(path: Path) -> tuple[tuple[dt.date, dt.date], list[Holiday], str]:
    with path.open(newline="", encoding="utf-8") as fh:
        match = re.fullmatch(r"# coverage: (\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})", fh.readline().rstrip())
        if not match:
            raise ValueError(f"{path.name}: invalid coverage header")
        lo, hi = map(dt.date.fromisoformat, match.groups())
        reader = csv.reader(fh, strict=True)
        header = next(reader, None)
        weekend = ""
        if header and header[0].startswith("# weekend:"):
            weekend = ",".join(header)
            if not re.fullmatch(r"# weekend: *[1-7](?: *, *[1-7])* *", weekend):
                raise ValueError(f"{path.name}: invalid weekend header")
            header = next(reader, None)
        if lo > hi or header != BUSINESS_HEADER:
            raise ValueError(f"{path.name}: invalid business calendar header")
        rows: list[Holiday] = []
        for date, name, key in reader:
            day = dt.date.fromisoformat(date)
            if not lo <= day <= hi or not name or not key or (rows and day <= rows[-1].date):
                raise ValueError(f"{path.name}: invalid holiday at {date}")
            rows.append(Holiday(day, name, key))
    return (lo, hi), rows, weekend


@dataclass(frozen=True)
class BusinessUpdate:
    path: Path
    coverage: tuple[dt.date, dt.date]
    weekend: str
    holidays: dict[dt.date, Holiday]

    def write(self) -> None:
        lo, hi = self.coverage
        with _calendar_output(self.path) as fh:
            fh.write(f"# coverage: {lo}..{hi}\n")
            if self.weekend:
                fh.write(self.weekend + "\n")
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(BUSINESS_HEADER)
            for d, holiday in sorted(self.holidays.items()):
                w.writerow([d.isoformat(), holiday.name, holiday.source_key])


def prepare_business(path: Path, coverage: tuple[dt.date, dt.date], rows: list[Holiday],
                     *, confirmed_removals: Set[dt.date] = frozenset()) -> BusinessUpdate:
    """Check all calendars before replacing any of them (ADR-0025)."""
    lo, hi = coverage
    if lo > hi:
        raise ValueError(f"{path.name}: invalid coverage {lo}..{hi}")
    seen: dict[dt.date, Holiday] = {}
    for h in rows:
        if not lo <= h.date <= hi:
            raise ValueError(f"{path.name}: {h.date} outside coverage {lo}..{hi}")
        if h.date in seen:
            raise ValueError(f"{path.name}: duplicate date {h.date}")
        seen[h.date] = h
    weekend = ""
    removed: set[dt.date] = set()
    if path.exists():
        (old_lo, old_hi), old, weekend = _read_business(path)
        if hi < old_hi:
            raise ValueError(f"{path.name}: coverage end would move back from {old_hi} to {hi}")
        if (lo - old_hi).days > 1:
            raise ValueError(
                f"{path.name}: coverage gap between {old_lo}..{old_hi} and {lo}..{hi}. "
                "Rebuild from the missing official editions first, oldest to newest, then retry."
            )
        seen.update((h.date, h) for h in old if h.date < lo)
        removed = {h.date for h in old if h.date not in seen}
        lo = min(lo, old_lo)
    if removed != confirmed_removals:
        problems = []
        if missing := removed - confirmed_removals:
            problems.append("unconfirmed holiday removals: " + ", ".join(map(str, sorted(missing))))
        if unused := confirmed_removals - removed:
            problems.append("no removal to confirm: " + ", ".join(map(str, sorted(unused))))
        raise ValueError(f"{path.name}: " + ". ".join(problems))
    return BusinessUpdate(path, (lo, hi), weekend, seen)


def write_business(path: Path, coverage: tuple[dt.date, dt.date], rows: list[Holiday],
                   *, confirmed_removals: Set[dt.date] = frozenset()) -> tuple[dt.date, dt.date]:
    update = prepare_business(path, coverage, rows, confirmed_removals=confirmed_removals)
    update.write()
    return update.coverage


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
        raise ValueError(
            f"{path.name}: reference months with no release inside {lo}..{hi}: {missing}. "
            "Rebuild from the missing official editions first, oldest to newest, then retry."
        )
    keys = [(r.ref_month, r.release) for r in rows]
    if len(set(keys)) != len(keys):
        raise ValueError(f"{path.name}: duplicate (ref_month, release)")
    order = {"flash": 0, "provisional": 1, "final": 2}
    with _calendar_output(path) as fh:
        fh.write(f"# coverage: {lo}..{hi}\n")
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(PUBLICATION_HEADER)
        for r in sorted(rows, key=lambda r: (r.ref_month, order[r.release])):
            w.writerow([r.index_id, r.ref_month, r.release, r.release_date.isoformat(), r.release_time,
                        r.tz, r.status(as_of), r.source_key, r.source_url])
    return lo, hi
