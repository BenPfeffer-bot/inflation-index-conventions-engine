"""Business calendars: TARGET2, US_FED, US_SIFMA, UK_EW (SPEC §4.7).

Weekends are a calendar attribute of the loader, so only holidays are written.
"""

from __future__ import annotations

import datetime as dt
import json
import re

from .common import MONTHS, Holiday
from .htmlutil import clean, strip_tags, tables

# ---- TARGET2 (ECB) -----------------------------------------------------------------------

ECB_T2_KEY = "ecb-t2-hours"
# The ECB page states rules, not dates. The rules are checked verbatim against the saved page.
ECB_T2_RULE = (
    "T2 is open from Monday to Friday and closed on Saturday and Sunday. For euro settlement, "
    "T2 is also closed on: • 1 January (New Year's Day) • Good Friday • Easter Monday • 1 May "
    "(Labour Day) • 25 December (Christmas Day) • 26 December (Boxing Day)"
)


def easter_sunday(year: int) -> dt.date:
    """Gregorian Easter (anonymous Gregorian algorithm, Meeus/Jones/Butcher)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month, day = divmod(h + ell - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def check_ecb_rule(page_html: str) -> None:
    text = strip_tags(page_html)
    if ECB_T2_RULE not in text:
        raise ValueError("the ECB T2 page no longer states the closing-day rule the generator encodes")


def target2_holidays(first_year: int, last_year: int) -> list[Holiday]:
    out: list[Holiday] = []
    for y in range(first_year, last_year + 1):
        easter = easter_sunday(y)
        for d, name in (
            (dt.date(y, 1, 1), "New Year's Day"),
            (easter - dt.timedelta(days=2), "Good Friday"),
            (easter + dt.timedelta(days=1), "Easter Monday"),
            (dt.date(y, 5, 1), "Labour Day"),
            (dt.date(y, 12, 25), "Christmas Day"),
            (dt.date(y, 12, 26), "Boxing Day"),
        ):
            out.append(Holiday(d, name, ECB_T2_KEY))
    return out


# ---- US_FED (Federal Reserve K.8) --------------------------------------------------------

_MD = re.compile(r"^([A-Za-z]+) (\d{1,2})(\*{0,2})$")
_FOOT_DATES = re.compile(r"([A-Z][a-z]+) (\d{1,2}), (\d{4})")


def _footnote_dates(text: str) -> set[dt.date]:
    return {dt.date(int(y), MONTHS[m.lower()], int(d)) for m, d, y in _FOOT_DATES.findall(text)}


def parse_fed_k8(page_html: str) -> tuple[tuple[dt.date, dt.date], list[Holiday]]:
    """K.8 table → holidays on which the Reserve Banks are closed.

    Saturday holidays (``*``): the Banks are open the preceding Friday, so no weekday closes.
    Sunday holidays (``**``): all offices are closed the following Monday, written as observed.
    Both rules are stated on the page and the Monday dates are checked against its footnote.
    """
    tab = next((t for t in tables(page_html) if len(t) > 1 and len(t[0]) == 6 and not t[0][0].isdigit()
                and all(re.fullmatch(r"\d{4}", y) for y in t[0][1:])), None)
    if tab is None:
        raise ValueError("K.8 holiday table not found: expected five year columns")
    years = [int(y) for y in tab[0][1:]]
    if years != list(range(years[0], years[0] + 5)):
        raise ValueError(f"K.8: expected consecutive years, got {years}")
    key = f"fed-k8-{years[0]}-{years[-1]}"
    text = strip_tags(page_html)
    sunday_note = re.search(r"\*\* Sunday - (.*?\d{4})\.", text)
    sat_note = re.search(r"\* Saturday - (.*?) \*\* Sunday", text)
    if not sunday_note or not sat_note:
        raise ValueError("K.8 footnotes not found")
    observed_monday = _footnote_dates(sunday_note.group(1))
    out: list[Holiday] = []
    seen_monday: set[dt.date] = set()
    for row in tab[1:]:
        if len(row) != 6 or not row[0]:
            raise ValueError(f"K.8: expected a holiday and five dates, got {row}")
        name, *cells = row
        for year, cell in zip(years, cells):
            m = _MD.match(cell)
            if not m:
                raise ValueError(f"K.8: cannot read {cell!r} ({name} {year})")
            d = dt.date(year, MONTHS[m.group(1).lower()], int(m.group(2)))
            marks = m.group(3)
            wd = d.isoweekday()
            if (marks == "*") != (wd == 6) or (marks == "**") != (wd == 7):
                raise ValueError(f"K.8: footnote mark {marks!r} does not match weekday of {d} ({name})")
            if wd == 6:
                continue
            if wd == 7:
                mon = d + dt.timedelta(days=1)
                seen_monday.add(mon)
                out.append(Holiday(mon, f"{name} (observed)", key))
            else:
                out.append(Holiday(d, name, key))
    if seen_monday != observed_monday:
        raise ValueError(f"K.8: observed Mondays {sorted(seen_monday)} differ from the footnote {sorted(observed_monday)}")
    return (dt.date(years[0], 1, 1), dt.date(years[-1], 12, 31)), out


# ---- US_SIFMA ----------------------------------------------------------------------------

_CARD = re.compile(
    r"<h3[^>]*>(?P<name>[^<]*)</h3>\s*<span[^>]*>(?P<date>[^<]*)</span>\s*<p[^>]*>(?P<early>[^<]*)</p>", re.S
)
_LONG_DATE = re.compile(r"^(\w+), (\w+) (\d{1,2}), (\d{4})$")
_NEW_YEAR = re.compile(r"(New Year['’]s Day) (\d{4})/(\d{4})")
_SIFMA_HOLIDAYS = {
    "Martin Luther King Day", "Presidents Day", "Good Friday", "Memorial Day",
    "Juneteenth", "U.S. Independence Day", "Labor Day", "Columbus Day",
    "Veterans Day", "Thanksgiving Day", "Christmas Day",
}


def _sifma_date(text: str) -> dt.date | None:
    if not text:
        return None
    d = _LONG_DATE.fullmatch(text)
    if not d or d.group(2).lower() not in MONTHS:
        raise ValueError(f"SIFMA: cannot read date {text!r}")
    day = dt.date(int(d.group(4)), MONTHS[d.group(2).lower()], int(d.group(3)))
    if day.strftime("%A") != d.group(1):
        raise ValueError(f"SIFMA: weekday of {text!r} is wrong")
    return day


def _new_year_close(jan1: dt.date) -> dt.date | None:
    if jan1.isoweekday() == 6:
        return None
    return jan1 + dt.timedelta(days=1) if jan1.isoweekday() == 7 else jan1


def _good_friday_early_close(year: int, note: str) -> bool:
    friday = easter_sunday(year) - dt.timedelta(days=2)
    expected = f"Friday, {friday:%B} {friday.day}, {year}"
    return re.match(rf"Early Close(?: Only)?(?: \([^)]*\))?: {expected}\b", note) is not None


def parse_sifma_us(page_html: str) -> tuple[tuple[dt.date, dt.date], list[Holiday]]:
    """New Year cards bound the U.S. edition, even when a Saturday has no full close."""
    a = page_html.find("U.S. Holiday Recommendations")
    b = page_html.find("U.K. Holiday Recommendations")
    if a < 0 or b < a:
        raise ValueError("SIFMA US section not found")
    cards = [(clean(m["name"]), _sifma_date(clean(m["date"])), clean(m["early"]))
             for m in _CARD.finditer(page_html[a:b])]
    if not cards:
        raise ValueError("SIFMA: no holiday found")
    last = _NEW_YEAR.fullmatch(cards[-1][0])
    if not last:
        raise ValueError("SIFMA: unexpected scope, missing final New Year's Day card")
    year = int(last[2])
    lo, jan1 = dt.date(year, 1, 1), dt.date(year + 1, 1, 1)
    key = f"sifma-holidays-{year}"
    missing = _SIFMA_HOLIDAYS.copy()
    if year < 2022:  # First listed in the 2022 U.S. schedule.
        missing.remove("Juneteenth")
    rows: list[Holiday] = []
    for i, (name, day, early) in enumerate(cards):
        title = _NEW_YEAR.fullmatch(name)
        if i == 0 or i == len(cards) - 1:
            boundary = lo if i == 0 else jan1
            if (not title or (int(title[2]), int(title[3])) != (boundary.year - 1, boundary.year)
                    or day != _new_year_close(boundary)):
                raise ValueError(f"SIFMA: unexpected scope, expected New Year's Day for {boundary.year}, "
                                 f"got {name} ({day})")
            name = title[1]
        elif title or (day and day.year != year):
            raise ValueError(f"SIFMA: unexpected scope for {name} ({day})")
        else:
            holiday = name.removesuffix(" (observed)")
            if (day or (holiday == "Good Friday" and _good_friday_early_close(year, early))
                    or (holiday == "Veterans Day" and dt.date(year, 11, 11).isoweekday() == 6)):
                missing.discard(holiday)
        if day:
            if day.isoweekday() > 5:
                raise ValueError(f"SIFMA: weekend closure for {name} on {day}")
            rows.append(Holiday(day, name, key))
    if missing:
        raise ValueError(f"SIFMA: missing closure for {', '.join(sorted(missing))} in {year}")
    if len({h.date for h in rows}) != len(rows):
        raise ValueError("SIFMA: duplicate holiday")
    return (lo, _new_year_close(jan1) or jan1), rows


# ---- UK_EW (gov.uk) ----------------------------------------------------------------------

GOVUK_KEY = "govuk-bank-holidays"


def parse_govuk_bank_holidays(raw: str) -> tuple[tuple[dt.date, dt.date], list[Holiday]]:
    events = json.loads(raw)["england-and-wales"]["events"]
    out = [Holiday(dt.date.fromisoformat(e["date"]), e["title"], GOVUK_KEY) for e in events]
    years = sorted({h.date.year for h in out})
    if years != list(range(years[0], years[-1] + 1)):
        raise ValueError(f"gov.uk: gap in years {years}")
    return (dt.date(years[0], 1, 1), dt.date(years[-1], 12, 31)), out
