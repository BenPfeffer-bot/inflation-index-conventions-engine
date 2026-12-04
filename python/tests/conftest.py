from __future__ import annotations

import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
# data/calendars as built from fixtures/calendars as of 2026-12-01. The weekly freshness workflow
# rebuilds data/calendars for its own day before it runs the tests, so a test that asserts a
# release date, a status or a coverage reads this copy instead.
CALENDARS_SNAPSHOT = Path(__file__).resolve().parent / "fixtures" / "calendars_snapshot"
# The last reference month every index had published on 2026-12-01: a fixing the weekly fetch
# adds after it would move `iice status` past the snapshot's coverage.
SNAPSHOT_LAST_MONTH = "2026-10"


@pytest.fixture(scope="session")
def frozen_data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of the checkout data as of 2026-12-01: the calendar snapshot, and the fixings up to
    SNAPSHOT_LAST_MONTH. No golden files: the golden replay runs on the fresh checkout data."""
    data = tmp_path_factory.mktemp("frozen") / "data"
    top = lambda d, names: ["calendars", "golden"] if Path(d) == REPO / "data" else []  # noqa: E731
    shutil.copytree(REPO / "data", data, ignore=top)
    shutil.copytree(CALENDARS_SNAPSHOT, data / "calendars")
    for p in (data / "fixings").glob("*.csv"):
        header, *rows = p.read_text(encoding="utf-8").splitlines(keepends=True)
        p.write_text(header + "".join(r for r in rows if r.split(",")[1] <= SNAPSHOT_LAST_MONTH), encoding="utf-8")
    return data
