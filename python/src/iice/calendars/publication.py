"""Publication calendars: release dates of each index from the publisher's official calendar."""

from __future__ import annotations

import datetime as dt
import email.utils
import json
import re
import xml.etree.ElementTree as ET

from .common import FR_MONTHS, MONTHS, Release
from .htmlutil import strip_tags, tables

# ---- Eurostat (HICPXT_EA) ----------------------------------------------------------------

EUROSTAT_KEY = "eurostat-calendar-hicp"
_ES_FLASH = "Flash estimate inflation euro area"
_ES_FINAL = "Inflation (HICP)"
_ES_PERIOD = re.compile(r"^(\w+) (\d{4})$")


def _last_sunday(year: int, month: int) -> dt.date:
    d = dt.date(year, month + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def eu_summer_time(day: dt.date) -> bool:
    """EU summer time, last Sunday of March to last Sunday of October, for a daytime hour of `day`.
    No zoneinfo: Windows has no system time zone database."""
    return _last_sunday(day.year, 3) <= day < _last_sunday(day.year, 10)


def eurostat_release_time(day: dt.date) -> str:
    """Euro indicators come out at 11:00 Luxembourg time (ADR-0020), written in UTC: 09:00 under EU
    summer time, 10:00 otherwise."""
    return "09:00" if eu_summer_time(day) else "10:00"


def parse_eurostat_events(raw: str, index_id: str = "HICPXT_EA", flash: bool = False) -> list[Release]:
    """Euro indicators events of the release calendar feed. « Flash estimate » is the flash
    release; « Inflation (HICP) » is the full release (final). The feed gives the title and the
    reference period as separate fields, and a placeholder time for all-day events, so the time is
    Eurostat's euro indicators hour (`eurostat_release_time`). The flash estimate is kept only with
    `flash=True` (index definition `in_flash`): HICPXT_EA records the euro-area flash release,
    which publishes no HICPxT figure but is the event HICPxT trades on (ADR-0020)."""
    out: list[Release] = []
    for e in json.loads(raw):
        if not e.get("euroind"):
            continue
        for title, kind in ((_ES_FLASH, "flash"), (_ES_FINAL, "final")):
            if e["title"] != title or (kind == "flash" and not flash):
                continue
            m = _ES_PERIOD.match(e.get("period", ""))
            if not m:
                raise ValueError(f"Eurostat: cannot read period {e.get('period')!r} of {title}")
            month = MONTHS[m.group(1).lower()]
            ref = f"{int(m.group(2)):04d}-{month:02d}"
            day = dt.date.fromisoformat(e["start"][:10])
            time = eurostat_release_time(day) if e.get("allDay") else e["start"][11:16]  # the feed asks for UTC
            out.append(Release(index_id, ref, kind, day, time, "UTC", EUROSTAT_KEY))
    kinds: dict[str, set[str]] = {}
    for r in out:
        kinds.setdefault(r.ref_month, set()).add(r.release)
    # Months at the edge of the feed's window may lack a release: they are dropped.
    want = {"flash", "final"} if flash else {"final"}
    return [r for r in out if kinds[r.ref_month] == want]


# ---- ONS (UKRPI, UKCPIH) -----------------------------------------------------------------

ONS_KEY = "ons-calendar-cpi"
_ONS_TITLE = re.compile(r"^Consumer price inflation, UK: (\w+) (\d{4})$")


def _ics_events(text: str) -> list[dict[str, str]]:
    lines: list[str] = []
    for ln in text.splitlines():
        if ln[:1] in (" ", "\t") and lines:
            lines[-1] += ln[1:]
        else:
            lines.append(ln)
    events, cur = [], None
    for ln in lines:
        if ln == "BEGIN:VEVENT":
            cur = {}
        elif ln == "END:VEVENT":
            if cur is not None:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in ln:
            k, v = ln.split(":", 1)
            cur.setdefault(k.split(";")[0], v)
    return events


def parse_ons_ics(text: str, index_id: str) -> list[Release]:
    """The CPI, CPIH and RPI figures come out in one bulletin, « Consumer price inflation, UK »;
    the time series dataset events (« ... time series ») are not the bulletin."""
    out: list[Release] = []
    for e in _ics_events(text):
        m = _ONS_TITLE.match(e.get("SUMMARY", ""))
        if not m or e.get("STATUS") not in ("Confirmed", "Provisional"):
            continue
        start = e["DTSTART"]
        if not start.endswith("Z"):
            raise ValueError(f"ONS: DTSTART {start!r} is not UTC")
        ref = f"{int(m.group(2)):04d}-{MONTHS[m.group(1).lower()]:02d}"
        out.append(Release(index_id, ref, "final", dt.datetime.strptime(start[:8], "%Y%m%d").date(),
                           f"{start[9:11]}:{start[11:13]}", "UTC", ONS_KEY))
    return out


# ---- INSEE (FRCPI_XT) --------------------------------------------------------------------

INSEE_KEY = "insee-agenda-ipc"
INSEE_FEED = "https://www.insee.fr/fr/flux/3"  # RSS « Publications conjoncturelles », /fr/information/2381941
_INSEE_IPC_ITEM = re.compile(r"^En \w+ \d{4}, les prix à la consommation ")
_INSEE_BULLETIN = re.compile(r"^https://www\.insee\.fr/fr/statistiques/\d+$")
_INSEE_NEXT = re.compile(
    r"Prochaine publication des résultats (provisoires|définitifs) \(sur le mois de (\w+)\) : "
    r"le (\d{1,2}) (\w+) (\d{4}), à (\d{1,2})h(\d{2})"
)
_INSEE_TITLE = re.compile(r"Indice des prix à la consommation - résultats définitifs \(IPC\) - (\w+) (\d{4})")
_INSEE_PARU = re.compile(r"Paru le : Paru le (\d{2})/(\d{2})/(\d{4})")


def insee_ipc_bulletins(feed_xml: str) -> list[str]:
    """Links of the IPC Informations Rapides in the RSS feed, newest first. Provisional and definitive
    bulletins share the headline form (« En octobre 2026, les prix à la consommation augmentent de 3,4 %
    sur un an »), so only the page says which one it is."""
    items = []
    for item in ET.fromstring(feed_xml).iter("item"):
        if not _INSEE_IPC_ITEM.match(item.findtext("title", "")):
            continue
        link = item.findtext("link", "").strip()
        if not _INSEE_BULLETIN.match(link):
            raise ValueError(f"INSEE feed: unexpected IPC bulletin link {link!r}")
        items.append((email.utils.parsedate_to_datetime(item.findtext("pubDate", "")), link))
    return [link for _, link in sorted(items, key=lambda x: x[0], reverse=True)]


def parse_insee_ipc(page_html: str, index_id: str = "FRCPI_XT") -> list[Release]:
    """The Informations Rapides page of the latest definitive IPC release (found through
    `insee_ipc_bulletins`): its own date and the two next-release statements. The full agenda (agenda
    de diffusion) is a script-driven search that a plain GET does not return, so only these dates are
    sourced."""
    text = strip_tags(page_html)
    out: list[Release] = []
    t = _INSEE_TITLE.search(text)
    p = _INSEE_PARU.search(text)
    if not t or not p:
        raise ValueError("INSEE: title or « Paru le » not found")
    ref = f"{int(t.group(2)):04d}-{FR_MONTHS[t.group(1)]:02d}"
    out.append(Release(index_id, ref, "final", dt.date(int(p.group(3)), int(p.group(2)), int(p.group(1))), "",
                       "Europe/Paris", INSEE_KEY))
    nexts = list(dict.fromkeys(_INSEE_NEXT.findall(text)))  # the page repeats each statement
    if len(nexts) != 2:
        raise ValueError(f"INSEE: expected two next-release statements, found {len(nexts)}")
    year_of_ref = int(t.group(2))
    for kind_fr, month_fr, day, month_name, year, hh, mm in nexts:
        ref_month = FR_MONTHS[month_fr]
        ref_year = year_of_ref + (1 if ref_month < FR_MONTHS[t.group(1)] else 0)
        out.append(Release(index_id, f"{ref_year:04d}-{ref_month:02d}",
                           "provisional" if kind_fr == "provisoires" else "final",
                           dt.date(int(year), FR_MONTHS[month_name], int(day)), f"{int(hh):02d}:{mm}",
                           "Europe/Paris", INSEE_KEY))
    return out


# ---- Statistics Bureau of Japan (JPCPI_XFF) ----------------------------------------------

STATJP_KEY = "statjp-calendar-cpi"
_SURVEY = re.compile(r"^([A-Za-z]+)(?:, (\d{4}))?$")
_RELEASE = re.compile(r"^([A-Za-z]+) (\d{1,2})(?:, (\d{4}))?$")


def parse_statjp_schedule(page_html: str, index_id: str = "JPCPI_XFF") -> list[Release]:
    """« Schedule of Release », Japan columns (nationwide CPI; the Ku-area of Tokyo columns are the
    preliminary figures of another series). Years are written once and implied afterwards."""
    tab = next((t for t in tables(page_html) if any(r and r[0] == "Survey month" for r in t)), None)
    if tab is None:
        raise ValueError("Statistics Bureau: schedule table not found")
    out: list[Release] = []
    year: int | None = None
    prev_month = 0
    for row in tab:
        if len(row) < 2 or row[0] in ("Japan", "Survey month"):
            continue
        sm = _SURVEY.match(row[0])
        rm = _RELEASE.match(row[1])
        if not sm or not rm:
            raise ValueError(f"Statistics Bureau: cannot read row {row[:2]}")
        month = MONTHS[sm.group(1).lower()]
        if sm.group(2):
            year = int(sm.group(2))
        elif year is None:
            raise ValueError("Statistics Bureau: first survey month has no year")
        elif month <= prev_month:
            year += 1
        prev_month = month
        rel_month = MONTHS[rm.group(1).lower()]
        rel_year = year + (1 if rel_month < month else 0)
        if rm.group(3) and int(rm.group(3)) != rel_year:
            raise ValueError(f"Statistics Bureau: release year {rm.group(3)} differs from the inferred {rel_year}")
        out.append(Release(index_id, f"{year:04d}-{month:02d}", "final",
                           dt.date(rel_year, rel_month, int(rm.group(2))), "", "Asia/Tokyo", STATJP_KEY))
    if not out:
        raise ValueError("Statistics Bureau: no release row")
    if "Last Update" not in strip_tags(page_html):
        raise ValueError("Statistics Bureau: page has no 'Last Update'")
    return out
