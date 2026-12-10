"""Calendar generators: rules, parsers on the saved official files, and the files they wrote."""

import csv
import datetime as dt
import shutil
from pathlib import Path

import pytest

from iice.calendars import (
    easter_sunday,
    parse_eurostat_events,
    parse_fed_k8,
    parse_govuk_bank_holidays,
    parse_insee_ipc,
    parse_ons_ics,
    parse_sifma_us,
    parse_statjp_schedule,
    target2_holidays,
)
from iice.calendars.common import Holiday, Release, write_business, write_publication

DATA = Path(__file__).resolve().parents[2] / "data"
RAW = Path(__file__).resolve().parent / "fixtures" / "calendars"
CALENDARS_SNAPSHOT = Path(__file__).resolve().parent / "fixtures" / "calendars_snapshot"  # RAW built as of 2026-12-01
needs_raw = pytest.mark.skipif(not RAW.exists(), reason="fixtures/calendars not present")


def raw(name: str) -> str:
    return (RAW / name).read_text(encoding="utf-8")


# Dates of Western Easter Sunday, from the Astronomical Society's table (1990-2030 sample).
EASTER = {
    1991: (3, 31), 2000: (4, 23), 2008: (3, 23), 2011: (4, 24), 2016: (3, 27), 2019: (4, 21),
    2024: (3, 31), 2025: (4, 20), 2026: (4, 5), 2027: (3, 28), 2028: (4, 16), 2030: (4, 21),
    2038: (4, 25),
}


@pytest.mark.parametrize("year,md", sorted(EASTER.items()))
def test_easter_gregorian(year, md):
    assert easter_sunday(year) == dt.date(year, *md)


def test_target2_rules():
    rows = {h.date: h.name for h in target2_holidays(2026, 2026)}
    assert rows == {
        dt.date(2026, 1, 1): "New Year's Day",
        dt.date(2026, 4, 3): "Good Friday",
        dt.date(2026, 4, 6): "Easter Monday",
        dt.date(2026, 5, 1): "Labour Day",
        dt.date(2026, 12, 25): "Christmas Day",
        dt.date(2026, 12, 26): "Boxing Day",
    }


@needs_raw
def test_fed_k8_saturday_and_sunday_rules():
    (lo, hi), rows = parse_fed_k8(raw("fed_k8.html"))
    assert (lo, hi) == (dt.date(2026, 1, 1), dt.date(2030, 12, 31))
    days = {h.date: h.name for h in rows}
    assert days[dt.date(2027, 7, 5)] == "Independence Day (observed)"
    assert days[dt.date(2029, 11, 12)] == "Veterans Day (observed)"
    assert dt.date(2026, 7, 4) not in days and dt.date(2026, 7, 3) not in days  # Saturday: Banks open Friday
    assert all(d.isoweekday() <= 5 for d in days)
    assert len(days) == 50


@needs_raw
def test_sifma_us_skips_early_close_only_cards():
    (lo, hi), rows = parse_sifma_us(raw("sifma_holidays.html"))
    days = {h.date for h in rows}
    assert (lo, hi) == (dt.date(2026, 1, 1), dt.date(2027, 1, 1))
    assert dt.date(2026, 7, 3) in days and dt.date(2026, 6, 19) in days
    assert dt.date(2026, 4, 3) not in days  # Good Friday: early close only
    assert dt.date(2026, 12, 24) not in days


@needs_raw
def test_govuk_bank_holidays():
    (lo, hi), rows = parse_govuk_bank_holidays(raw("govuk_bank_holidays.json"))
    assert (lo, hi) == (dt.date(2021, 1, 1), dt.date(2029, 12, 31))
    assert len(rows) == 75


@needs_raw
def test_eurostat_events_flash_only_when_the_index_has_one():
    rows = parse_eurostat_events(raw("eurostat_events.json"), flash=True)
    by = {(r.ref_month, r.release): r.release_date for r in rows}
    assert by[("2026-10", "flash")] == dt.date(2026, 11, 4)
    assert by[("2026-10", "final")] == dt.date(2026, 11, 18)
    assert len(rows) == 72 and {(r.release_time, r.tz) for r in rows} == {("09:00", "UTC"), ("10:00", "UTC")}
    final_only = parse_eurostat_events(raw("eurostat_events.json"))
    assert len(final_only) == 36 and {r.release for r in final_only} == {"final"}


@needs_raw
def test_ons_ics_takes_the_bulletin_not_the_time_series():
    rows = parse_ons_ics(raw("ons_release_calendar.ics"), "UKRPI")
    assert [(r.ref_month, r.release_date.isoformat(), r.release_time) for r in rows] == [
        ("2026-11", "2026-12-16", "07:00"), ("2026-12", "2027-01-20", "07:00"), ("2027-01", "2027-02-17", "07:00"),
    ]


@needs_raw
def test_insee_next_release_statements():
    rows = parse_insee_ipc(raw("insee_ir_ipc.html"))
    assert [(r.ref_month, r.release, r.release_date.isoformat(), r.release_time) for r in rows] == [
        ("2026-10", "final", "2026-11-13", ""),
        ("2026-11", "provisional", "2026-11-27", "08:45"),
        ("2026-11", "final", "2026-12-11", "08:45"),
    ]


INSEE = "https://www.insee.fr/fr/statistiques/"


def test_insee_feed_lists_the_ipc_bulletins_newest_first():
    from iice.calendars.publication import insee_ipc_bulletins

    assert insee_ipc_bulletins(raw("insee_conjoncture_rss.xml")) == [
        INSEE + "9161375", INSEE + "9131332", INSEE + "9107965", INSEE + "9080209"]


@pytest.fixture
def offline(monkeypatch):
    """serve({url: body}): the bodies the next downloads receive; returns the list of requested URLs."""
    from iice.calendars import __main__ as cal
    from iice.ingest import common

    asked: list[str] = []

    def install(bodies: dict[str, bytes]) -> list[str]:
        monkeypatch.setattr(common, "_fetch", lambda url, timeout: asked.append(url) or bodies[url])
        return asked

    monkeypatch.setattr(common, "MIN_INTERVAL_S", 0.0)
    monkeypatch.setattr(cal.time, "sleep", lambda s: None)
    return install


def test_fetch_takes_the_latest_definitive_ipc_bulletin_from_the_feed(tmp_path, offline):
    """The newest IPC bulletin of the feed is the November provisional one: it is refused, and the
    October definitive one, which states the November release dates, is saved and built."""
    from iice.calendars import __main__ as cal

    bodies = {url: (RAW / name).read_bytes() for name, (url, _) in cal.RAW_FILES.items() if url}
    bodies[INSEE + "9161375"] = (RAW / "insee_ir_ipc_provisoire.html").read_bytes()
    bodies[INSEE + "9131332"] = (RAW / "insee_ir_ipc.html").read_bytes()
    asked = offline(bodies)
    shutil.copytree(DATA / "indices", tmp_path / "indices")
    assert cal.fetch(tmp_path) == 0
    assert [u for u in asked if u.startswith(INSEE)] == [INSEE + "9161375", INSEE + "9131332"]
    saved = tmp_path / "raw" / "calendars"
    assert (saved / "insee_ir_ipc.html").read_bytes() == bodies[INSEE + "9131332"]
    assert "insee_conjoncture_rss.xml" in (saved / "SHA256SUMS").read_text()
    cal.build(tmp_path, dt.date(2026, 12, 4))
    text = (tmp_path / "calendars" / "publication" / "FRCPI_XT.csv").read_text()
    assert "FRCPI_XT,2026-11,final,2026-12-11,08:45,Europe/Paris,scheduled" in text


def test_fetch_refuses_an_older_definitive_bulletin(tmp_path, offline):
    """When neither of the two newest IPC bulletins is a definitive one, an older one would leave the
    calendar behind: the fetch stops and the saved bulletin stays."""
    from iice.calendars import __main__ as cal

    feed = tmp_path / "insee_conjoncture_rss.xml"
    feed.write_bytes((RAW / "insee_conjoncture_rss.xml").read_bytes())
    dest = tmp_path / "insee_ir_ipc.html"
    dest.write_bytes(b"stored")
    provisional = (RAW / "insee_ir_ipc_provisoire.html").read_bytes()
    asked = offline({INSEE + "9161375": provisional, INSEE + "9131332": provisional,
                     INSEE + "9107965": (RAW / "insee_ir_ipc.html").read_bytes()})
    with pytest.raises(ValueError, match="no definitive IPC bulletin among the two newest"):
        cal.fetch_insee_bulletin(feed, dest)
    assert asked == [INSEE + "9161375", INSEE + "9131332"]
    assert dest.read_bytes() == b"stored"


@needs_raw
def test_statjp_infers_years_and_checks_explicit_ones():
    rows = parse_statjp_schedule(raw("statjp_cpi_schedule.html"))
    assert len(rows) == 15
    by = {r.ref_month: r.release_date for r in rows}
    assert by["2025-12"] == dt.date(2026, 1, 23)  # December survey is released in January
    assert by["2026-12"] == dt.date(2027, 1, 22)
    assert by["2026-08"] == dt.date(2026, 9, 18)


def test_writers_refuse_unsourced_gaps_and_dates_outside_coverage(tmp_path):
    with pytest.raises(ValueError, match="outside coverage"):
        write_business(tmp_path / "X.csv", (dt.date(2026, 1, 1), dt.date(2026, 12, 31)),
                       [Holiday(dt.date(2027, 1, 1), "n", "k")])
    r = lambda m: Release("X", m, "final", dt.date(2026, 12, 1), "", "UTC", "k")  # noqa: E731
    with pytest.raises(ValueError, match="no release"):
        write_publication(tmp_path / "X.csv", [r("2026-01"), r("2026-03")], dt.date(2026, 12, 1))


def test_status_is_a_clean_split_at_as_of(tmp_path):
    rel = lambda m, d: Release("X", m, "final", dt.date.fromisoformat(d), "", "UTC", "k")  # noqa: E731
    write_publication(tmp_path / "X.csv", [rel("2026-01", "2026-11-30"), rel("2026-02", "2026-12-01")],
                      dt.date(2026, 12, 1))
    rows = list(csv.DictReader(line for line in (tmp_path / "X.csv").read_text().splitlines() if line[0] != "#"))
    assert [r["status"] for r in rows] == ["published", "scheduled"]  # the as-of day itself is not yet published


@needs_raw
def test_build_reproduces_the_frozen_snapshot():
    """Building from the stored fixtures reproduces the frozen snapshot exactly (conftest)."""
    from iice.calendars.__main__ import build

    import shutil
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        shutil.copytree(RAW, data / "raw" / "calendars")
        shutil.copytree(DATA / "indices", data / "indices")
        build(data, dt.date(2026, 12, 1))
        for kind in ("business", "publication"):
            for p in sorted((CALENDARS_SNAPSHOT / kind).glob("*.csv")):
                assert (data / "calendars" / kind / p.name).read_text() == p.read_text(), p.name


def test_validate_refuses_flash_for_an_index_without_in_flash(tmp_path):
    from iice.ingest.validate import Report, check_calendars

    pub = tmp_path / "calendars" / "publication"
    pub.mkdir(parents=True)
    (pub / "X.csv").write_text(
        "# coverage: 2026-01..2026-01\n"
        "index_id,ref_month,release,release_date,release_time,tz,status,source_key,source_url\n"
        "X,2026-01,flash,2026-02-03,,UTC,published,k,\n"
    )
    rep = Report()
    check_calendars(tmp_path, rep, {"X": {"id": "X"}})
    assert any("in_flash" in e for e in rep.errors)
    rep = Report()
    check_calendars(tmp_path, rep, {"X": {"id": "X", "in_flash": True}})
    assert not rep.errors
