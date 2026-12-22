"""ADR-0020: data/calendars/publication/HICPXT_EA.csv is the one HICPxT release calendar, and the
HICPXT_EA fixings carry the UTC instant of their final release in `published_on`.

The calendar holds a flash row and a final row for every reference month from 2016-01, with the
time in UTC (`tz = UTC`) and the page that attests the date (`source_url`, last column). Eurostat
releases euro indicators at 11:00 Luxembourg time, so a row reads 10:00 UTC in winter and 09:00 UTC
in summer. Rows 2017-08..2024-11 come from inflation-trading-model's verified calendar
(data/release_calendar.csv, country EA); rows 2016-01..2017-07 were found with its method
(ADR-0022); rows from 2024-12 come from the Eurostat events feed.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

import iice
from iice.calendars.common import Release, month_range, write_publication
from iice.ingest import validate

ROOT = Path(__file__).resolve().parents[2]
CALENDAR = ROOT / "data" / "calendars" / "publication" / "HICPXT_EA.csv"
FIXINGS = ROOT / "data" / "fixings" / "HICPXT_EA.csv"
HEADER = ["index_id", "ref_month", "release", "release_date", "release_time", "tz", "status", "source_key",
          "source_url"]
FIRST = "2016-01"  # first month published in base 2015=100, the oldest base the store holds (ADR-0022)
HISTORY = month_range(FIRST, "2025-12")
INSTANT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
try:
    LUXEMBOURG = ZoneInfo("Europe/Luxembourg")
except ZoneInfoNotFoundError:  # Windows without the tzdata package
    LUXEMBOURG = None
ES = "https://ec.europa.eu/eurostat/web/products-euro-indicators/w/"


def calendar_rows(path: Path = CALENDAR) -> list[dict[str, str]]:
    return list(csv.DictReader(ln for ln in path.read_text(encoding="utf-8").splitlines() if not ln.startswith("#")))


def calendar() -> dict[tuple[str, str], dict[str, str]]:
    return {(r["ref_month"], r["release"]): r for r in calendar_rows()}


def instant(row: dict[str, str]) -> str:
    """The release as a UTC ISO 8601 instant, the form `published_on` takes in the fixings."""
    return f"{row['release_date']}T{row['release_time']}:00Z"


def fixings() -> list[dict[str, str]]:
    with open(FIXINGS, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def base_in_force(ref_month: str) -> str:
    """The base Eurostat published the month's final in: 2015=100 from the January 2016 data,
    2025=100 from the January 2026 data. The store holds no 2005=100 series, so every row before
    2016-01 is a back-cast (ADR-0022)."""
    return "2025=100" if ref_month >= "2026-01" else "2015=100" if ref_month >= FIRST else "2005=100"


def is_first_publication(row: dict[str, str]) -> bool:
    """The row holds the value the month's final release published: not a later revision, and not
    the 2025=100 back-cast of a month released in base 2015 (published in 2026, ADR-0020)."""
    return row["vintage"] == "final" and row["revision"] == "0" and row["base"] == base_in_force(row["ref_month"])


# ---- calendar ------------------------------------------------------------------------------


def test_calendar_header_ends_with_source_url():
    first, header = CALENDAR.read_text(encoding="utf-8").splitlines()[:2]
    assert first[:21] == f"# coverage: {FIRST}.."
    assert header.split(",") == HEADER


def test_every_month_since_2016_01_has_a_flash_and_a_final():
    cal = calendar()
    assert [(m, k) for m in HISTORY for k in ("flash", "final") if (m, k) not in cal] == []


def test_flash_comes_before_final():
    cal = calendar()
    late = [m for m in HISTORY if (m, "flash") in cal and (m, "final") in cal
            and not instant(cal[m, "flash"]) < instant(cal[m, "final"])]
    assert late == []


def test_every_time_is_11_00_luxembourg_written_in_utc():
    """Every row, feed rows included: tz is UTC and the time is 11:00 in Luxembourg on that day."""
    if LUXEMBOURG is None:
        pytest.skip("no time zone database")
    wrong = []
    for r in calendar_rows():
        day = dt.date.fromisoformat(r["release_date"])
        utc = dt.datetime.combine(day, dt.time(11), LUXEMBOURG).astimezone(dt.timezone.utc)
        if (r["tz"], r["release_time"]) != ("UTC", utc.strftime("%H:%M")):
            wrong.append((r["ref_month"], r["release"], r["release_time"], r["tz"]))
    assert wrong == []


def test_history_rows_cite_their_release_page_or_the_feed():
    """Rows imported from itm cite their Eurostat release page; rows of the events feed may leave
    source_url empty, the feed being their source_key."""
    cal = calendar()
    bad = [(m, k) for m in HISTORY for k in ("flash", "final")
           if not (cal.get((m, k), {}).get("source_url", "").startswith(ES)
                   or cal.get((m, k), {}).get("source_key") == "eurostat-calendar-hicp")]
    assert bad == []


# Copied from inflation-trading-model data/release_calendar.csv (verified=true, country EA); the
# time is 11:00 Luxembourg in UTC.
SPOT = [
    # 2016-01..2017-07: found with itm's method (ADR-0022).
    ("2016-01", "flash", "2016-01-29", "10:00", ES + "2-29012016-ap"),
    ("2016-01", "final", "2016-02-25", "10:00", ES + "2-25022016-ap"),
    ("2016-03", "final", "2016-04-14", "09:00", ES + "2-14042016-ap"),  # « Annual inflation up to 0.0% in both euro area and EU »
    ("2017-07", "flash", "2017-07-31", "09:00", ES + "2-31072017-bp"),
    ("2017-08", "flash", "2017-08-31", "09:00", ES + "2-31082017-bp"),  # summer time: 09:00 UTC
    ("2017-08", "final", "2017-09-18", "09:00", ES + "2-18092017-ap"),
    ("2018-10", "flash", "2018-10-31", "10:00", ES + "2-31102018-ap"),  # 3 days after the switch to winter time
    ("2018-10", "final", "2018-11-16", "10:00", ES + "2-16112018-ap"),
    ("2022-03", "flash", "2022-04-01", "09:00", ES + "2-01042022-ap"),  # 5 days after the switch to summer time
    ("2022-03", "final", "2022-04-21", "09:00", ES + "2-21042022-ap"),
]


@pytest.mark.parametrize("ref_month, release, day, time, url", SPOT)
def test_spot_check_against_itm(ref_month, release, day, time, url):
    r = calendar().get((ref_month, release))
    assert r is not None, f"no {release} row for {ref_month}"
    assert (r["release_date"], r["release_time"], r["tz"], r["status"], r.get("source_url")) == (
        day, time, "UTC", "published", url)


def test_engine_reads_the_flash_rows_and_the_history():
    cal = iice.Engine.from_data_dir(str(ROOT / "data")).publications("HICPXT_EA")
    assert cal.coverage[0] == FIRST
    r = cal.release("2022-03", "flash")
    assert (r.release_date, r.release_time, r.tz) == (dt.date(2022, 4, 1), "09:00", "UTC")


def test_a_rebuild_keeps_the_rows_the_feed_no_longer_serves(tmp_path):
    """`python -m iice.calendars build` (weekly freshness workflow) rewrites the file from the
    Eurostat feed window, which starts in 2024. Rows it does not produce must survive; a row it
    does produce replaces the one with the same (ref_month, release)."""
    path = tmp_path / "HICPXT_EA.csv"
    path.write_text(
        "# coverage: 2017-08..2017-09\n" + ",".join(HEADER) + "\n"
        f"HICPXT_EA,2017-08,flash,2017-08-31,09:00,UTC,published,k,{ES}2-31082017-bp\n"
        f"HICPXT_EA,2017-08,final,2017-09-18,09:00,UTC,published,k,{ES}2-18092017-ap\n"
        f"HICPXT_EA,2017-09,flash,2017-09-29,09:00,UTC,published,k,{ES}2-29092017-ap\n"
        f"HICPXT_EA,2017-09,final,2017-10-01,09:00,UTC,published,k,{ES}old\n",
        encoding="utf-8")
    write_publication(path, [Release("HICPXT_EA", "2017-09", "final", dt.date(2017, 10, 17), "09:00", "UTC", "k")],
                      dt.date(2026, 12, 10))
    rows = {(r["ref_month"], r["release"]): r for r in calendar_rows(path)}
    assert set(rows) == {("2017-08", "flash"), ("2017-08", "final"), ("2017-09", "flash"), ("2017-09", "final")}
    assert rows["2017-08", "final"]["source_url"] == ES + "2-18092017-ap"
    assert rows["2017-09", "final"]["release_date"] == "2017-10-17"
    assert path.read_text(encoding="utf-8").splitlines()[0] == "# coverage: 2017-08..2017-09"


# ---- fixings -------------------------------------------------------------------------------


def test_published_on_is_a_utc_instant_or_empty():
    bad = [(r["ref_month"], r["base"], r["published_on"]) for r in fixings()
           if r["published_on"] and not INSTANT.match(r["published_on"])]
    assert bad == []


def test_first_publications_since_2016_01_carry_their_final_release():
    """Every row whose value the final release published, from 2016-01 to the last released final,
    has published_on = that release's UTC instant (2017-08 before ADR-0022). The instant decides, not
    the calendar's status, which dates from the last calendar build."""
    cal = calendar()
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    wrong = [(r["ref_month"], r["base"], r["source_key"], r["published_on"]) for r in fixings()
             if is_first_publication(r)
             and (r["ref_month"], "final") in cal and instant(cal[r["ref_month"], "final"]) <= now
             and r["published_on"] != instant(cal[r["ref_month"], "final"])]
    assert wrong == []
    months = {r["ref_month"] for r in fixings() if r["published_on"]}
    assert set(HISTORY) <= months


def test_revisions_and_back_cast_rows_have_no_published_on():
    """Nothing gives the date of a revision or of the 2025=100 back-cast; the final's date would put
    those values in the past (look-ahead)."""
    dated = [(r["ref_month"], r["base"], r["vintage"], r["published_on"]) for r in fixings()
             if not is_first_publication(r) and r["published_on"]]
    assert dated == []


def test_spot_check_fixing_published_on():
    row = next(r for r in fixings() if (r["ref_month"], r["base"], r["vintage"]) == ("2017-08", "2015=100", "final"))
    assert (row["value"], row["published_on"]) == ("101.60", "2017-09-18T09:00:00Z")
    row = next(r for r in fixings() if (r["ref_month"], r["base"], r["vintage"]) == ("2018-10", "2015=100", "final"))
    assert row["published_on"] == "2018-11-16T10:00:00Z"
    row = next(r for r in fixings() if (r["ref_month"], r["base"], r["vintage"]) == ("2016-01", "2015=100", "final"))
    assert (row["value"], row["published_on"]) == ("98.67", "2016-02-25T10:00:00Z")
    before = [r["ref_month"] for r in fixings() if r["ref_month"] < FIRST and r["published_on"]]
    assert before == []  # the 2015=100 back-cast, released in February 2016 (ADR-0022)


def test_engine_keeps_the_utc_date_of_published_on():
    f = iice.Engine.from_data_dir(str(ROOT / "data")).fixings.get("HICPXT_EA", "2017-08", base="2015=100")
    assert (f.published, f.published_on) == ("101.60", dt.date(2017, 9, 18))


# ---- validator ---------------------------------------------------------------------------
# The shipped data must still validate clean: test_validate.py::test_shipped_data_has_no_error.


@pytest.mark.parametrize("published_on, ok", [
    ("2017-09-18", True),             # a date stays valid (sources that give only a day)
    ("2017-09-18T09:00:00Z", True),
    ("2017-09-18T11:00:00+02:00", False),  # UTC with Z only
    ("2017-09-18T09:00Z", False),
    ("2017-09-18 09:00:00Z", False),
])
def test_validator_accepts_a_date_or_a_utc_instant(tmp_path, published_on, ok):
    d = tmp_path / "data"
    for sub in ("indices", "conventions", "sources"):
        (d / sub).mkdir(parents=True)
        for p in (ROOT / "data" / sub).iterdir():
            (d / sub / p.name).write_bytes(p.read_bytes())
    (d / "sources.toml").write_bytes((ROOT / "data" / "sources.toml").read_bytes())
    (d / "fixings").mkdir()
    (d / "fixings" / "HICPXT_EA.csv").write_text(
        "index_id,ref_month,base,value,vintage,revision,publisher,published_on,source_key,retrieved_on\n"
        f"HICPXT_EA,2017-08,2015=100,101.60,final,0,EUROSTAT,{published_on},eurostat-hicp-api,2026-11-30\n",
        encoding="utf-8")
    errors = [e for e in validate.validate(d).errors if "published_on" in e]
    assert (errors == []) is ok, errors
