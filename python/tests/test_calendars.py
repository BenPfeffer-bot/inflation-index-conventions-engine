"""Python access to the business and publication calendars (SPEC §6.2)."""

import datetime as dt
from pathlib import Path

import pytest

import iice


@pytest.fixture(scope="module")
def eng(frozen_data: Path) -> iice.Engine:
    return iice.Engine.from_data_dir(frozen_data)


def test_business_calendar_lookup(eng):
    assert {"TARGET2", "US_FED", "US_SIFMA", "UK_EW"} <= set(eng.calendars)
    t2 = eng.calendar("TARGET2")
    assert t2.id == "TARGET2"
    assert t2.coverage == (dt.date(2023, 1, 1), dt.date(2040, 12, 31))
    assert t2.is_business_day(dt.date(2026, 4, 2)) is True  # Thursday before Good Friday
    assert t2.is_business_day(dt.date(2026, 4, 3)) is False  # Good Friday
    assert t2.is_business_day("2026-04-06") is False  # Easter Monday, ISO string accepted
    assert t2.is_business_day(dt.date(2026, 5, 2)) is False  # Saturday
    assert t2.is_holiday(dt.date(2026, 5, 2)) is False  # weekends are not holidays
    assert t2.is_holiday(dt.date(2026, 5, 1)) is True


def test_us_calendars_differ_on_independence_day_2026(eng):
    day = dt.date(2026, 7, 3)  # Friday; 4 July is a Saturday
    assert eng.calendar("US_FED").is_business_day(day) is True
    assert eng.calendar("US_SIFMA").is_business_day(day) is False


def test_uk_calendar_lists_holidays(eng):
    uk = eng.calendar("UK_EW")
    rows = uk.holidays()
    assert len(rows) == 75
    assert (dt.date(2026, 12, 28), "Boxing Day") in rows
    assert uk.weekend == [6, 7]


def test_query_outside_coverage_raises(eng):
    with pytest.raises(iice.CalendarCoverageError) as e:
        eng.calendar("US_SIFMA").is_business_day(dt.date(2027, 1, 4))
    assert e.value.code == "CalendarCoverageError"
    assert e.value.calendar == "US_SIFMA"
    assert e.value.coverage_to == "2027-01-01"
    with pytest.raises(iice.CalendarCoverageError):
        eng.calendar("UK_EW").is_holiday(dt.date(2020, 12, 25))


def test_unknown_calendar_raises(eng):
    with pytest.raises(iice.UnknownCalendar):
        eng.calendar("JP")


def test_publications_by_index_and_month(eng):
    assert {"HICPXT_EA", "FRCPI_XT", "UKRPI", "UKCPIH", "JPCPI_XFF"} <= set(eng.publication_calendars)
    hicp = eng.publications("HICPXT_EA")
    assert hicp.coverage == ("2024-12", "2027-11")
    assert len(hicp) == 72 == len(list(hicp)) == len(hicp.rows())
    flash, final = hicp.month("2026-10")  # the euro-area flash release, ADR-0020
    assert (flash.release, flash.release_date) == ("flash", dt.date(2026, 11, 4))
    assert (final.release, final.release_date) == ("final", dt.date(2026, 11, 18))
    assert (final.release_time, final.tz, final.source_key) == ("10:00", "UTC", "eurostat-calendar-hicp")
    assert hicp.release(dt.date(2026, 12, 15), "final").release_date == dt.date(2027, 1, 19)  # a date selects its month


def test_publication_times_come_from_the_source(eng):
    r = eng.publications("UKCPIH").release("2026-11", "final")
    assert (r.release_date, r.release_time, r.tz, r.status) == (dt.date(2026, 12, 16), "07:00", "UTC", "scheduled")
    fr = eng.publications("FRCPI_XT").release("2026-11", "provisional")
    assert (fr.release_time, fr.tz) == ("08:45", "Europe/Paris")


def test_publication_outside_coverage_raises(eng):
    with pytest.raises(iice.CalendarCoverageError) as e:
        eng.publications("UKRPI").month("2026-10")
    assert e.value.index == "UKRPI"
    assert e.value.coverage_from == "2026-11"
    # Inside the window, a missing kind is an argument error, not a coverage error.
    with pytest.raises(iice.InvalidArgument):
        eng.publications("UKRPI").release("2026-11", "flash")
    with pytest.raises(iice.InvalidArgument):
        eng.publications("UKRPI").release("2026-11", "second")


def test_index_without_publication_calendar_raises(eng):
    with pytest.raises(iice.UnknownCalendar) as e:
        eng.publications("USCPI_U_NSA")  # bls.gov refuses automated clients: no file
    assert e.value.index == "USCPI_U_NSA"


def test_every_class_of_the_stub_is_the_runtime_type_and_exported(eng):
    """`_core.pyi` is what type checkers trust: each class it declares is exported by iice and is the
    type of the objects the engine returns."""
    import re

    stub = (Path(iice.__file__).parent / "_core.pyi").read_text(encoding="utf-8")
    for name in re.findall(r"^class (\w+)\b", stub, flags=re.M):
        assert name in iice.__all__ and isinstance(getattr(iice, name), type), name
    hicp = eng.publications("HICPXT_EA")
    assert isinstance(eng.calendar("TARGET2"), iice.BusinessCalendar)
    assert isinstance(hicp, iice.PublicationCalendar)
    assert all(isinstance(r, iice.Release) for r in hicp.rows() + hicp.month("2026-10"))
    assert isinstance(hicp.release("2026-10", "final"), iice.Release)
    assert hicp.release("2026-10", "final") == hicp.month("2026-10")[1]  # compared by value, as before
