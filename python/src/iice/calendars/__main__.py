"""``python -m iice.calendars fetch|build --data data``."""

from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import sys
import tempfile
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from ..ingest.common import download, sha256_file, writer_lock
from . import business as biz
from . import publication as pub
from .common import prepare_business, write_publication

def _ok(check: Callable[[str], object]) -> Callable[[Path], list]:
    """Validate the source format here. The build compares dates with the saved calendars."""
    def records(path: Path) -> list:
        text = path.read_text(encoding="utf-8")
        out = check(text)
        if out is None:
            return [text]
        return [out[0], *out[1]] if isinstance(out, tuple) else list(out)
    return records


def _eurostat_url(year: int) -> str:
    """Include next January's release of the December final."""
    return (
        "https://ec.europa.eu/eurostat/o/calendars/eventsJson?start=2024-01-01T00:00:00Z"
        f"&end={year + 1}-12-31T00:00:00Z&timeZone=UTC&theme=0&category=0&keywords=&isEuroindicator="
        "&authorInclude=&authorExclude="
    )


# Saved file -> (URL, validator).
RAW_FILES = {
    "ecb_t2.html": ("https://www.ecb.europa.eu/paym/target/t2/html/index.en.html", _ok(biz.check_ecb_rule)),
    "fed_k8.html": ("https://www.federalreserve.gov/aboutthefed/k8.htm", _ok(biz.parse_fed_k8)),
    "sifma_holidays.html": ("https://www.sifma.org/resources/general/holiday-schedule/", _ok(biz.parse_sifma_us)),
    "govuk_bank_holidays.json": ("https://www.gov.uk/bank-holidays.json", _ok(biz.parse_govuk_bank_holidays)),
    "ons_release_calendar.ics": ("https://www.ons.gov.uk/calendar/releasecalendar",
                                 _ok(lambda t: pub.parse_ons_ics(t, "UKRPI"))),
    "eurostat_events.json": (
        _eurostat_url(dt.datetime.now(dt.timezone.utc).year),
        _ok(lambda t: pub.parse_eurostat_events(t) + pub.parse_eurostat_events(t, flash=True)),
    ),
    "insee_conjoncture_rss.xml": (pub.INSEE_FEED, _ok(pub.insee_ipc_bulletins)),
    "insee_ir_ipc.html": (None, _ok(pub.parse_insee_ipc)),  # URL read from the feed, see fetch_insee_bulletin
    "statjp_cpi_schedule.html": ("https://www.stat.go.jp/english/data/cpi/1582.html", _ok(pub.parse_statjp_schedule)),
}

TARGET2_COVERAGE = (2023, 2040)
PUBLICATION_INDICES_BLOCKED = {
    "USCPI_U_NSA": "https://www.bls.gov/schedule/news_release/cpi.htm (HTTP 403 to a plain GET on 2026-12-01; not circumvented, to be saved by hand)",
}


def fetch_insee_bulletin(feed: Path, dest: Path) -> str:
    """Save the latest definitive IPC Informations Rapides listed in the saved feed; return its URL.
    INSEE publishes a provisional then a definitive bulletin each month, so the latest definitive one
    is one of the two newest IPC bulletins; a provisional page fails the parser and is not saved."""
    check = RAW_FILES[dest.name][1]
    refused = []
    for url in pub.insee_ipc_bulletins(feed.read_text(encoding="utf-8"))[:2]:
        try:
            download(url, dest, check, shrink_ok=True)
            return url
        except ValueError as e:
            refused.append(str(e))
    raise ValueError(f"INSEE: no definitive IPC bulletin among the two newest of {feed}: {refused}")


@contextmanager
def _staged(data: Path) -> Iterator[Callable[[Path], Path]]:
    """Work on copies. Keep the originals available until every replacement succeeds."""
    root = Path(tempfile.mkdtemp(dir=data / "raw" / "calendars", prefix=".update-"))
    files: dict[Path, tuple[Path, Path]] = {}

    def stage(dest: Path) -> Path:
        relative = dest.relative_to(data)
        new, old = root / "new" / relative, root / "old" / relative
        new.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            old.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, old)
            shutil.copy2(old, new)
        files[dest] = new, old
        return new

    keep_backup = False
    try:
        yield stage
        try:
            for dest, (new, _) in files.items():
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.replace(new, dest)
        except BaseException:
            keep_backup = True
            failed = []
            for dest, (new, old) in reversed(files.items()):
                if new.exists():
                    continue
                try:
                    if old.exists():
                        os.replace(old, dest)
                    else:
                        dest.unlink()
                except OSError:
                    failed.append(str(dest))
            if failed:
                print(f"Could not restore {', '.join(failed)}. Recovery files kept in {root}", file=sys.stderr)
            else:
                keep_backup = False
            raise
    finally:
        if not keep_backup:
            shutil.rmtree(root, ignore_errors=True)


def fetch(data: Path, *, build_as_of: dt.date | None = None) -> int:
    raw = data / "raw" / "calendars"
    with writer_lock(raw), _staged(data) as stage:
        for name in RAW_FILES:
            stage(raw / name)
        staged = stage(raw / "SHA256SUMS").parent
        _fetch(staged)
        if build_as_of is not None:
            _build(data, build_as_of, stage, staged, None)
    return 0


def _fetch(raw: Path) -> None:
    sums = []
    for name, (url, check) in RAW_FILES.items():
        dest = raw / name
        if url is None:
            url = fetch_insee_bulletin(raw / "insee_conjoncture_rss.xml", dest)
        else:
            download(url, dest, check, shrink_ok=True)
        sums.append(f"{sha256_file(dest)}  {name}")
        print(f"fetched {name} ({dest.stat().st_size} bytes) from {url}")
        time.sleep(1.0)
    (raw / "SHA256SUMS").write_text("\n".join(sorted(sums, key=lambda s: s.split("  ")[1])) + "\n", encoding="utf-8")


def in_flash(data: Path, index: str) -> bool:
    """True when the index definition says the flash estimate covers the index."""
    with open(data / "indices" / f"{index}.toml", "rb") as fh:
        return tomllib.load(fh).get("in_flash") is True


def build(data: Path, as_of: dt.date, *, confirm_removal: list[str] | None = None, raw: Path | None = None) -> int:
    saved = data / "raw" / "calendars"
    with writer_lock(saved), _staged(data) as stage:
        _build(data, as_of, stage, raw or saved, confirm_removal)
    return 0


def _build(data: Path, as_of: dt.date, stage: Callable[[Path], Path], raw: Path,
           confirm_removal: list[str] | None) -> None:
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
    confirmed: dict[str, set[dt.date]] = {cal: set() for cal in calendars}
    for spec in confirm_removal or []:
        cal, _, text_date = spec.partition(":")
        if cal not in calendars:
            raise ValueError(f"unknown business calendar in --confirm-removal {spec}")
        day = dt.date.fromisoformat(text_date)
        if text_date != day.isoformat() or day in confirmed[cal]:
            raise ValueError(f"invalid or duplicate --confirm-removal {spec}")
        confirmed[cal].add(day)

    updates = [
        prepare_business(stage(data / "calendars" / "business" / f"{cal}.csv"), coverage, rows,
                         confirmed_removals=confirmed[cal])
        for cal, (coverage, rows) in sorted(calendars.items())
    ]
    for update in updates:
        update.write()
        lo, hi = update.coverage
        print(f"business {update.path.stem}: {len(update.holidays)} holidays, coverage {lo}..{hi}")

    ons = text("ons_release_calendar.ics")
    releases = {
        "HICPXT_EA": pub.parse_eurostat_events(text("eurostat_events.json"), flash=in_flash(data, "HICPXT_EA")),
        "FRCPI_XT": pub.parse_insee_ipc(text("insee_ir_ipc.html")),
        "UKRPI": pub.parse_ons_ics(ons, "UKRPI"),
        "UKCPIH": pub.parse_ons_ics(ons, "UKCPIH"),
        "JPCPI_XFF": pub.parse_statjp_schedule(text("statjp_cpi_schedule.html")),
    }
    for index, rows in sorted(releases.items()):
        lo, hi = write_publication(stage(data / "calendars" / "publication" / f"{index}.csv"), rows, as_of)
        print(f"publication {index}: {len(rows)} rows from the source, reference months {lo}..{hi}")
    for index, why in PUBLICATION_INDICES_BLOCKED.items():
        print(f"publication {index}: no file ({why})")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m iice.calendars")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download the official files into data/raw/calendars")
    f.add_argument("--data", type=Path, default=Path("data"))
    b = sub.add_parser("build", help="write data/calendars/{business,publication} from the saved files")
    b.add_argument("--data", type=Path, default=Path("data"))
    b.add_argument("--as-of", type=dt.date.fromisoformat, default=None,
                   help="date from which a release counts as scheduled (default: today)")
    b.add_argument("--confirm-removal", action="append", metavar="CALENDAR:YYYY-MM-DD",
                   help="confirm one removed holiday, using the old date for a move (repeat for each date)")
    ns = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if ns.cmd == "fetch":
        return fetch(ns.data)
    try:
        return build(ns.data, ns.as_of or dt.date.today(), confirm_removal=ns.confirm_removal)
    except ValueError as exc:
        b.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
