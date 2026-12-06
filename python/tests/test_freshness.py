"""Tests of iice.freshness.status on a small data directory (no engine, no network)."""

from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path

import pytest

from iice.freshness import IndexStatus, status

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "freshness"
H = "index_id,ref_month,base,value,vintage,revision,publisher,published_on,source_key,retrieved_on\n"
C = "index_id,ref_month,release,release_date,release_time,tz,status,source_key\n"


def _by_index(today: str, data: Path = FIXTURE) -> dict[str, IndexStatus]:
    return {s.index: s for s in status(data, dt.date.fromisoformat(today))}


def test_status_one_entry_per_index_definition() -> None:
    assert list(_by_index("2026-12-03")) == ["LATE", "NOCAL", "ONTIME", "UNCOVERED"]


def test_status_on_time_uses_the_final_release_and_ignores_substitutes() -> None:
    # ONTIME: last regular month 2026-10 (the 2026-11 row is a substitute); 2026-11 provisional on
    # 2026-11-27, final on Friday 2026-12-11.
    assert _by_index("2026-12-03")["ONTIME"] == IndexStatus("ONTIME", "2026-10", "2026-11", dt.date(2026, 12, 11), "ok")


@pytest.mark.parametrize("today,state", [
    ("2026-12-11", "ok"),    # release day
    ("2026-12-12", "ok"),    # weekend
    ("2026-12-14", "ok"),    # Monday: the one business day of margin
    ("2026-12-15", "late"),  # Tuesday
])
def test_status_late_after_one_business_day_of_margin(today: str, state: str) -> None:
    assert _by_index(today)["ONTIME"].state == state


def test_status_late_index() -> None:
    assert _by_index("2026-12-03")["LATE"] == IndexStatus("LATE", "2026-09", "2026-10", dt.date(2026, 11, 18), "late")


def test_status_no_calendar_and_calendar_not_covering_next_month() -> None:
    s = _by_index("2026-12-03")
    assert s["NOCAL"] == IndexStatus("NOCAL", "2026-10", "2026-11", None, "no_calendar")
    assert s["UNCOVERED"] == IndexStatus("UNCOVERED", "2026-10", "2026-11", None, "no_calendar")


def test_status_december_rolls_into_january(tmp_path: Path) -> None:
    (tmp_path / "indices").mkdir()
    (tmp_path / "indices" / "X.toml").write_text('id = "X"\n')
    (tmp_path / "fixings").mkdir()
    (tmp_path / "fixings" / "X.csv").write_text(H + "X,2026-12,b,1.0,final,0,T,,t,2027-01-20\n")
    (tmp_path / "calendars" / "publication").mkdir(parents=True)
    (tmp_path / "calendars" / "publication" / "X.csv").write_text(C + "X,2027-01,final,2027-02-17,,UTC,scheduled,t\n")
    assert _by_index("2027-02-01", tmp_path)["X"] == IndexStatus("X", "2026-12", "2027-01", dt.date(2027, 2, 17), "ok")


@pytest.mark.parametrize("today,due,state", [
    ("2027-01-18", None, "no_calendar"),                # December's final is out, its margin day is not over
    ("2027-01-19", dt.date(2027, 1, 15), "late"),      # past it: November, released before December, is late
])
def test_status_a_later_final_release_proves_next_is_late(tmp_path: Path, today: str, due, state: str) -> None:
    """The rolling calendar has moved past November (last fixing October); December's final release
    on Friday 2027-01-15 proves November late once its one business day of margin is over."""
    (tmp_path / "indices").mkdir()
    (tmp_path / "indices" / "X.toml").write_text('id = "X"\n')
    (tmp_path / "fixings").mkdir()
    (tmp_path / "fixings" / "X.csv").write_text(H + "X,2026-10,b,1.0,final,0,T,,t,2026-11-13\n")
    (tmp_path / "calendars" / "publication").mkdir(parents=True)
    (tmp_path / "calendars" / "publication" / "X.csv").write_text(
        C + "X,2026-12,final,2027-01-15,,UTC,published,t\nX,2027-01,final,2027-02-18,,UTC,scheduled,t\n")
    assert _by_index(today, tmp_path)["X"] == IndexStatus("X", "2026-10", "2026-11", due, state)


def test_status_index_without_fixings_is_late(tmp_path: Path) -> None:
    data = shutil.copytree(FIXTURE, tmp_path / "d")
    (data / "fixings" / "ONTIME.csv").unlink()
    assert _by_index("2026-12-03", data)["ONTIME"] == IndexStatus("ONTIME", None, None, None, "late")


def test_status_month_with_only_a_flash_is_still_due(tmp_path: Path) -> None:
    """A flash (or provisional) row is not the final release the calendar's due date is for."""
    data = shutil.copytree(FIXTURE, tmp_path / "d")
    with (data / "fixings" / "LATE.csv").open("a") as fh:
        fh.write("LATE,2026-10,2015=100,99.5,flash,0,TEST,,test,2026-12-01\n")
    assert _by_index("2026-12-03", data)["LATE"] == IndexStatus("LATE", "2026-09", "2026-10", dt.date(2026, 11, 18), "late")
