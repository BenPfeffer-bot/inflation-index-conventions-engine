"""``python -m iice.calendars fetch|build --data data``."""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from typing import Callable

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]
from pathlib import Path

from ..ingest.common import download, sha256_file
from . import business as biz
from . import publication as pub
from .common import write_business, write_publication

def _ok(check: Callable[[str], object]) -> Callable[[Path], list]:
    """Validator for `download`: the records the build reads from the page. Calendar pages roll
    forward, so only a page with none of the expected content is refused, never a shorter one."""
    def records(path: Path) -> list:
        text = path.read_text(encoding="utf-8")
        out = check(text)
        if out is None:
            return [text]
        return [out[0], *out[1]] if isinstance(out, tuple) else list(out)
    return records


# Saved file -> (URL, validator). Eurostat's calendar page draws its events from a JSON feed that
# the page itself requests; the feed is read with a plain GET.
RAW_FILES = {
    "ecb_t2.html": ("https://www.ecb.europa.eu/paym/target/t2/html/index.en.html", _ok(biz.check_ecb_rule)),
    "fed_k8.html": ("https://www.federalreserve.gov/aboutthefed/k8.htm", _ok(biz.parse_fed_k8)),
    "sifma_holidays.html": ("https://www.sifma.org/resources/general/holiday-schedule/", _ok(biz.parse_sifma_us)),
    "govuk_bank_holidays.json": ("https://www.gov.uk/bank-holidays.json", _ok(biz.parse_govuk_bank_holidays)),
    "ons_release_calendar.ics": ("https://www.ons.gov.uk/calendar/releasecalendar",
                                 _ok(lambda t: pub.parse_ons_ics(t, "UKRPI"))),
    "eurostat_events.json": (
        "https://ec.europa.eu/eurostat/o/calendars/eventsJson?start=2024-01-01T00:00:00Z"
        "&end=2027-12-31T00:00:00Z&timeZone=UTC&theme=0&category=0&keywords=&isEuroindicator="
        "&authorInclude=&authorExclude=",
        _ok(lambda t: pub.parse_eurostat_events(t) + pub.parse_eurostat_events(t, flash=True)),
    ),
    "insee_ir_ipc.html": ("https://www.insee.fr/fr/statistiques/9131332", _ok(pub.parse_insee_ipc)),
    "statjp_cpi_schedule.html": ("https://www.stat.go.jp/english/data/cpi/1582.html", _ok(pub.parse_statjp_schedule)),
}

TARGET2_COVERAGE = (2023, 2040)
PUBLICATION_INDICES_BLOCKED = {
    "USCPI_U_NSA": "https://www.bls.gov/schedule/news_release/cpi.htm (HTTP 403 to a plain GET on 2026-12-01; not circumvented, to be saved by hand)",
}


def fetch(data: Path) -> int:
    raw = data / "raw" / "calendars"
    sums = []
    for name, (url, check) in RAW_FILES.items():
        dest = raw / name
        download(url, dest, check, shrink_ok=True)
        sums.append(f"{sha256_file(dest)}  {name}")
        print(f"fetched {name} ({dest.stat().st_size} bytes)")
        time.sleep(1.0)
    (raw / "SHA256SUMS").write_text("\n".join(sorted(sums, key=lambda s: s.split("  ")[1])) + "\n", encoding="utf-8")
    return 0


def in_flash(data: Path, index: str) -> bool:
    """True when the index definition says the flash estimate covers the index."""
    with open(data / "indices" / f"{index}.toml", "rb") as fh:
        return tomllib.load(fh).get("in_flash") is True


def build(data: Path, as_of: dt.date) -> int:
    raw = data / "raw" / "calendars"

    def text(name: str) -> str:
        p = raw / name
        if not p.exists():
            raise SystemExit(f"missing {p}: run `python -m iice.calendars fetch --data {data}`")
        return p.read_text(encoding="utf-8")

    biz.check_ecb_rule(text("ecb_t2.html"))
    first, last = TARGET2_COVERAGE
    calendars = {
        "TARGET2": ((dt.date(first, 1, 1), dt.date(last, 12, 31)), biz.target2_holidays(first, last)),
        "US_FED": biz.parse_fed_k8(text("fed_k8.html")),
        "US_SIFMA": biz.parse_sifma_us(text("sifma_holidays.html")),
        "UK_EW": biz.parse_govuk_bank_holidays(text("govuk_bank_holidays.json")),
    }
    for cal, (coverage, rows) in sorted(calendars.items()):
        write_business(data / "calendars" / "business" / f"{cal}.csv", coverage, rows)
        print(f"business {cal}: {len(rows)} holidays, coverage {coverage[0]}..{coverage[1]}")

    ons = text("ons_release_calendar.ics")
    releases = {
        "HICPXT_EA": pub.parse_eurostat_events(text("eurostat_events.json"), flash=in_flash(data, "HICPXT_EA")),
        "FRCPI_XT": pub.parse_insee_ipc(text("insee_ir_ipc.html")),
        "UKRPI": pub.parse_ons_ics(ons, "UKRPI"),
        "UKCPIH": pub.parse_ons_ics(ons, "UKCPIH"),
        "JPCPI_XFF": pub.parse_statjp_schedule(text("statjp_cpi_schedule.html")),
    }
    for index, rows in sorted(releases.items()):
        lo, hi = write_publication(data / "calendars" / "publication" / f"{index}.csv", rows, as_of)
        print(f"publication {index}: {len(rows)} rows, reference months {lo}..{hi}")
    for index, why in PUBLICATION_INDICES_BLOCKED.items():
        print(f"publication {index}: no file ({why})")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m iice.calendars")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download the official files into data/raw/calendars")
    f.add_argument("--data", type=Path, default=Path("data"))
    b = sub.add_parser("build", help="write data/calendars/{business,publication} from the saved files")
    b.add_argument("--data", type=Path, default=Path("data"))
    b.add_argument("--as-of", type=dt.date.fromisoformat, default=None,
                   help="date from which a release counts as scheduled (default: today)")
    ns = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if ns.cmd == "fetch":
        return fetch(ns.data)
    return build(ns.data, ns.as_of or dt.date.today())


if __name__ == "__main__":
    sys.exit(main())
