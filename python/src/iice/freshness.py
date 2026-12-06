"""Freshness of the fixings: is the last published month the one the publication calendar expects?

For each index of ``<data>/indices/*.toml``:

- ``last``: the latest ``ref_month`` of ``<data>/fixings/<INDEX>.csv`` with a ``final`` (or
  ``revised``) row: ``due`` is a final release, so a month with only a flash, a provisional or a
  substitute row is still due;
- ``next``: the month after ``last``;
- ``due``: the date of the ``final`` release of ``next`` in
  ``<data>/calendars/publication/<INDEX>.csv`` (the ingest modules store final values only);
- ``state``:
  - ``no_calendar`` when the index has no publication calendar or the calendar has no final
    release for ``next`` and none overdue for a later month;
  - ``late`` when ``today`` is after the first weekday that follows ``due`` (one business day of
    margin, weekends only: a release seen the day after it is out is still on time), when the
    calendar no longer lists ``next`` but the final release of a later month is past that margin
    (``due`` is then the earliest such release), or when the index has no final fixing at all;
  - ``ok`` otherwise.
"""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

State = Literal["ok", "late", "no_calendar"]
FINAL = {"final", "revised"}  # a revised row revises a final one


@dataclass(frozen=True)
class IndexStatus:
    index: str
    last: Optional[str]
    next: Optional[str]
    due: Optional[dt.date]
    state: State


def _rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(line for line in fh if not line.startswith("#")))


def _next_month(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y + m // 12}-{m % 12 + 1:02d}"


def _next_weekday(day: dt.date) -> dt.date:
    day += dt.timedelta(days=1)
    while day.weekday() >= 5:
        day += dt.timedelta(days=1)
    return day


def index_status(data: Path, index: str, today: dt.date) -> IndexStatus:
    months = [r["ref_month"] for r in _rows(data / "fixings" / f"{index}.csv") if r["vintage"] in FINAL]
    if not months:
        return IndexStatus(index, None, None, None, "late")
    last = max(months)
    nxt = _next_month(last)
    calendar = data / "calendars" / "publication" / f"{index}.csv"
    finals = [(r["ref_month"], dt.date.fromisoformat(r["release_date"]))
              for r in _rows(calendar) if r["release"] == "final"]
    due = next((d for m, d in finals if m == nxt), None)
    if due is None:
        # A rolling calendar may have moved past `next`; a later month's overdue final proves it late.
        overdue = [d for m, d in finals if m > nxt and today > _next_weekday(d)]
        if overdue:
            return IndexStatus(index, last, nxt, min(overdue), "late")
        return IndexStatus(index, last, nxt, None, "no_calendar")
    return IndexStatus(index, last, nxt, due, "late" if today > _next_weekday(due) else "ok")


def status(data: Path, today: dt.date) -> list[IndexStatus]:
    """One ``IndexStatus`` per index definition of ``data``, sorted by index id."""
    return [index_status(data, p.stem, today) for p in sorted((data / "indices").glob("*.toml"))]
