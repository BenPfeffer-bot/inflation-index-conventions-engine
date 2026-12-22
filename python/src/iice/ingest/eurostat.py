"""Eurostat HICP ingestion (SDMX 2.1 REST, SDMX-CSV format, no key).

Series (dataset `prc_hicp_minr`, dimensions freq.unit.coicop18.geo):
  - `M.I15.TOT_X_TBC.EA`: HICP all-items excluding tobacco, euro area, 2015=100
  - `M.I25.TOT_X_TBC.EA`: same, 2025=100 (current base since the January 2026 data)

Response layout (header + one line per month), as observed on 2026-11-30:

    DATAFLOW,LAST UPDATE,freq,unit,coicop18,geo,TIME_PERIOD,OBS_VALUE,OBS_FLAG,CONF_STATUS
    ESTAT:PRC_HICP_MINR(1.0),18/11/26 11:00:00,M,I25,TOT_X_TBC,EA,2026-10,104.78,,

`OBS_VALUE` is kept as the published string. `OBS_FLAG` (`b` = break in series, `d` = definition
differs) has no column in the fixings contract and is not stored. `LAST UPDATE` is the dataset
update time, not the publication date of a month: `published_on` is the UTC instant of the month's
final release, read from the Eurostat events feed fetched with the series (raw file
`eurostat_events.json`). Only first publications get it; revisions and the back-casts stay empty
(ADR-0020, ADR-0022). See `date_first_publications` for what proves a date.

First publications (ADR-0010). The API serves current values only. For DBR€i/OBL€i the
Finanzagentur reference index on the 1st of month M *is* the fixing of M-3 as first published
(interpolation weight 0). Read from the normalized golden files (data/golden/finanzagentur), each
such value must be exact at Eurostat precision (2 decimals: the published 5-decimal string ends in
"000"), otherwise the run stops and lists the cases. It is stored as `vintage=final, revision=0,
publisher=EUROSTAT, source_key=<archive key>`; a differing current API value follows as
`vintage=revised, revision=1`. When both agree, a single API row is kept. Each archive must attest
its own base on the 1st of every month of its fixed range (ARCHIVE_FIXINGS), otherwise the run stops
before any download or write. Months no archive covers keep the API value alone (revision 0, first
publication not attested) and are listed.

Usage:
    python -m iice.ingest.eurostat --out data/fixings [--raw data/raw/eurostat] [--offline]
        [--golden data/golden/finanzagentur]
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import os
import re
import shutil
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

from iice.calendars.__main__ import RAW_FILES
from iice.calendars.common import Release, read_publication
from iice.calendars.publication import eu_summer_time, parse_eurostat_events
from iice.golden.finanzagentur import ARCHIVES
from iice.ingest.common import (
    Fixing,
    download,
    fill_published_on,
    merge_fixings,
    read_fixings,
    repo_root,
    today,
    write_fixings,
    writer_lock,
)

API = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/{dataset}/{key}?format=SDMX-CSV"
DATASET = "prc_hicp_minr"
INDEX_ID = "HICPXT_EA"
PUBLISHER = "EUROSTAT"
SOURCE_KEY = "eurostat-hicp-api"
EVENTS = "eurostat_events.json"  # the release calendar feed, a key of calendars RAW_FILES
RELEASE_PAGES = "https://ec.europa.eu/eurostat/"  # source_url of a calendar row its own page attests

# unit code -> base id used in the fixings store and data/indices/HICPXT_EA.toml
SERIES = {
    "M.I15.TOT_X_TBC.EA": "2015=100",
    "M.I25.TOT_X_TBC.EA": "2025=100",
}

_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_VALUE = re.compile(r"^-?\d+(\.\d+)?$")
EXPECTED_HEADER = ["DATAFLOW", "LAST UPDATE", "freq", "unit", "coicop18", "geo", "TIME_PERIOD", "OBS_VALUE"]


def raw_filename(key: str) -> str:
    return f"{DATASET}_{key}.csv"


def parse_sdmx_csv(text: str, key: str, retrieved_on: str) -> list[Fixing]:
    """Parse one SDMX-CSV response into fixings for series `key`."""
    base = SERIES[key]
    freq, unit, coicop, geo = key.split(".")
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if header is None or header[: len(EXPECTED_HEADER)] != EXPECTED_HEADER:
        raise ValueError(f"unexpected SDMX-CSV header: {header}")
    col = {name: i for i, name in enumerate(header)}
    out: list[Fixing] = []
    seen: set[str] = set()
    for row in reader:
        if not row:
            continue
        if (row[col["freq"]], row[col["unit"]], row[col["coicop18"]], row[col["geo"]]) != (freq, unit, coicop, geo):
            raise ValueError(f"row does not belong to series {key}: {row}")
        month = row[col["TIME_PERIOD"]]
        value = row[col["OBS_VALUE"]]
        if not _MONTH.match(month):
            raise ValueError(f"bad TIME_PERIOD {month!r}")
        if value == "":
            continue  # not published (no observation)
        if not _VALUE.match(value):
            raise ValueError(f"bad OBS_VALUE {value!r} for {month}")
        if month in seen:
            raise ValueError(f"duplicate month {month} in {key}")
        seen.add(month)
        out.append(Fixing(INDEX_ID, month, base, value, "final", 0, PUBLISHER, "", SOURCE_KEY, retrieved_on))
    out.sort(key=lambda f: f.ref_month)
    return out


LAG_MONTHS = 3  # DBR€i/OBL€i: Ref(1st of M) = HICPxT(M-3), data/conventions/DBR_EI.toml lag_months
EUROSTAT_DECIMALS = 2


def _month_minus(d: dt.date, n: int) -> str:
    y, m = divmod(d.year * 12 + (d.month - 1) - n, 12)
    return f"{y:04d}-{m + 1:02d}"


def _month_index(m: str) -> int:
    return int(m[:4]) * 12 + int(m[5:]) - 1


def _month_str(i: int) -> str:
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


# Fixing months each Finanzagentur archive attests, fixed outside the archive: an archive that lost
# rows at either end would otherwise narrow its own expected range. 2015=100 from 2015-12 (the archive
# retrieved 2026-11-30, data/golden/finanzagentur/manifest.csv, starts on 2016-03-01) to the rebasing
# link month 2025-12 (data/indices/HICPXT_EA.toml, bund-ilb-page); 2025=100 from that link month, with
# no fixed end: the archive grows each month, and the API's newest month bounds it
# (`check_attested_through_api`).
ARCHIVE_FIXINGS = {"2015=100": ("2015-12", "2025-12"), "2025=100": ("2025-12", None)}


def attested_first_publications(golden_dir: Path, retrieved_on: str) -> list[Fixing]:
    """Fixings implied by issuer reference indices on the 1st of each month (ADR-0010).

    Each archive of `finanzagentur.ARCHIVES` must attest its own base on the 1st of every fixing month
    of `ARCHIVE_FIXINGS`, through the last month one of its rows (reference index or index ratio, any
    day) is interpolated from. Otherwise a month the archive should cover would be stored with the
    current API value as its first publication, which no later run can repair."""
    out: dict[tuple[str, str], Fixing] = {}
    errors = []
    for csv_name, _, archive_base in ARCHIVES.values():
        path = Path(golden_dir) / csv_name
        months: list[str] = []
        needed: set[int] = set()  # fixing months the archive's rows are computed from
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                d = dt.date.fromisoformat(row["date"])
                # Every row of the archive (reference index or index ratio) is computed from
                # HVPI(M-3) + (d-1)/D_M (HVPI(M-2) - HVPI(M-3)), data/conventions/DBR_EI.toml interpolation
                m = _month_index(row["date"][:7]) - LAG_MONTHS
                needed.update((m, m + 1) if d.day != 1 else (m,))
                if row["quantity"] != "ref_index":
                    continue
                exp, base = row["expected"], row["base"]
                if base != archive_base:
                    errors.append(f"{csv_name} {row['date']}: base {base!r}, the archive is {archive_base!r}")
                    continue
                if d.day != 1:
                    continue
                whole, _, frac = exp.partition(".")
                extra = frac[EUROSTAT_DECIMALS:]
                if extra.strip("0") != "":
                    errors.append(f"{csv_name} {row['date']} ({base}): {exp} not exact at {EUROSTAT_DECIMALS} decimals")
                    continue
                value = whole + ("." + frac[:EUROSTAT_DECIMALS] if EUROSTAT_DECIMALS else "")
                month = _month_minus(d, LAG_MONTHS)
                months.append(month)
                f = Fixing(INDEX_ID, month, base, value, "final", 0, PUBLISHER, "", row["source_key"], retrieved_on)
                prev = out.get((month, base))
                if prev is not None and prev.value != value:
                    errors.append(f"{month} {base}: archives disagree ({prev.value} vs {value})")
                out.setdefault((month, base), f)
        if not months:
            errors.append(f"{csv_name}: no reference index on the 1st of a month in base {archive_base}")
            continue
        have = {_month_index(m) for m in months}
        first, last = ARCHIVE_FIXINGS[archive_base]
        end = max(needed | ({_month_index(last)} if last else set()))
        gaps = [_month_str(i) for i in range(_month_index(first), end + 1) if i not in have]
        if gaps:
            errors.append(f"{csv_name}: no reference index on the 1st of the month for {', '.join(_ranges(gaps))}"
                          f" ({archive_base}, fixing months)")
    if errors:
        raise ValueError("attested first publications rejected (run finanzagentur again):\n  " + "\n  ".join(errors))
    return sorted(out.values(), key=lambda f: (f.base, f.ref_month))


def check_attested_through_api(api: list[Fixing], not_attested: list[tuple[str, str]]) -> None:
    """Every API month inside an archive's range of `ARCHIVE_FIXINGS` is attested, but the newest month
    the API serves in that base: Finanzagentur updates its archive after Eurostat's release.

    An archive with no fixed end cannot say where it should end, so a truncated one passes
    `attested_first_publications`; the API's newest month, outside the archive, gives that end.
    Otherwise a revised API value would be stored as the month's first publication."""
    newest: dict[str, str] = {}
    for f in api:
        newest[f.base] = max(newest.get(f.base, f.ref_month), f.ref_month)
    late: dict[str, list[str]] = {}
    for month, base in sorted(not_attested):
        first, last = ARCHIVE_FIXINGS.get(base, ("9999-99", None))
        if first <= month <= (last or "9999-99") and month != newest[base]:
            late.setdefault(base, []).append(month)
    if late:
        what = "; ".join(f"{', '.join(_ranges(months))} ({base})" for base, months in late.items())
        raise ValueError(f"the Finanzagentur archives do not attest {what}, which Eurostat published before its "
                         "newest month: run finanzagentur again")


def build_snapshot(api: list[Fixing], attested: list[Fixing]) -> tuple[list[Fixing], set[tuple[str, str, str]], list[tuple[str, str]]]:
    """Ordered snapshot for merge_fixings: attested first publication, then a differing API value.

    Returns (snapshot, keys of attested rows, months not attested)."""
    att = {(f.ref_month, f.base): f for f in attested}
    snap: list[Fixing] = []
    att_keys: set[tuple[str, str]] = set()
    not_attested = []
    api_keys = set()
    for f in api:
        k = (f.ref_month, f.base)
        api_keys.add(k)
        a = att.get(k)
        if a is None:
            not_attested.append(k)
        elif Decimal(a.value) != Decimal(f.value):
            snap.append(a)
            att_keys.add((k[0], k[1], a.source_key))
        snap.append(f)
    for k, a in att.items():  # attested month the API no longer serves
        if k not in api_keys:
            snap.append(a)
            att_keys.add((k[0], k[1], a.source_key))
    return snap, att_keys, not_attested


def observations(text: str, key: str) -> dict[str, tuple[str, str | None, str]]:
    """Month -> (value, OBS_FLAG, UTC instant of LAST UPDATE) of one checked SDMX-CSV response."""
    parse_sdmx_csv(text, key, "")
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        if row["OBS_VALUE"]:
            updated = dt.datetime.strptime(row["LAST UPDATE"], "%d/%m/%y %H:%M:%S")  # Luxembourg time
            updated -= dt.timedelta(hours=2 if eu_summer_time(updated.date()) else 1)
            out[row["TIME_PERIOD"]] = (row["OBS_VALUE"], row.get("OBS_FLAG"), updated.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return out


def fetch_raw(raw_dir: Path) -> None:
    """Download the events feed and both series, and replace the raw files only once all are checked:
    they date a month together, so a failure keeps every file of the previous fetch."""
    names = [EVENTS, *map(raw_filename, SERIES)]
    with writer_lock(raw_dir), tempfile.TemporaryDirectory(dir=raw_dir) as tmp:
        new = Path(tmp)
        for name in names:
            if (raw_dir / name).exists():
                shutil.copy2(raw_dir / name, new / name)  # `download` compares with the stored file
        url, check = RAW_FILES[EVENTS]
        download(url, new / EVENTS, check, shrink_ok=True)
        for key in SERIES:
            download(API.format(dataset=DATASET, key=key), new / raw_filename(key),
                     lambda p, key=key: list(observations(p.read_text(encoding="utf-8"), key).items()))
        for name in names:  # the feed first: cut short here, the series left are older and date nothing new
            os.replace(new / name, raw_dir / name)


def date_first_publications(rows: list[Fixing], raw_dir: Path, calendar: Path) -> list[Fixing]:
    """Fill an empty published_on of a first publication with the instant of the month's final release
    (ADR-0020). A stored date is never rewritten, so one is written only when proven, by either:
      - a calendar row with its own Eurostat release page (the months before the feed);
      - the one final the feed in `raw_dir` serves for the month, when the series beside it serves the
        row's value, not flagged as estimated, forecast or provisional, and was updated at or after
        that final. Eurostat updates the series at the release, so no date is later than the fetch.
    Any other month stays empty until a later fetch. The planned dates on disk prove nothing: Eurostat
    may have moved them since."""
    def instants(releases: list[Release]) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for r in releases:
            if r.release == "final":
                out.setdefault(r.ref_month, set()).add(f"{r.release_date}T{r.release_time}:00Z")
        return out

    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    pages = instants([r for r in read_publication(calendar) if r.source_url.startswith(RELEASE_PAGES)]
                     if calendar.exists() else [])
    feed = instants(parse_eurostat_events((raw_dir / EVENTS).read_text(encoding="utf-8"))
                    if (raw_dir / EVENTS).exists() else [])
    served = {base: observations((raw_dir / raw_filename(key)).read_text(encoding="utf-8"), key)
              for key, base in SERIES.items()}

    def instant(f: Fixing) -> str:
        # Base in force: a base's first month here is the link month, first published in the base before.
        link, last = ARCHIVE_FIXINGS[f.base]
        if not link < f.ref_month <= (last or "9999-99"):
            return ""
        finals, limit = pages.get(f.ref_month, set()), now
        if not finals and f.ref_month in served[f.base]:
            value, flag, updated = served[f.base][f.ref_month]
            # A row from the issuer's archive holds the first publication, whatever the series serves today.
            if flag is not None and not set(flag) & set("efp") and (
                    f.source_key != SOURCE_KEY or Decimal(value) == Decimal(f.value)):
                finals, limit = feed.get(f.ref_month, set()), min(now, updated)
        return max(finals) if len(finals) == 1 and max(finals) <= limit else ""

    return fill_published_on(rows, instant)


def update_fixings(out_dir: str | Path, raw_dir: str | Path | None = None, offline: bool = False,
                   retrieved_on: str | None = None, golden_dir: str | Path | None = None) -> dict:
    """Fetch both bases (unless `offline`), add attested first publications from `golden_dir`
    (default data/golden/finanzagentur), merge into `<out_dir>/HICPXT_EA.csv` and date the first
    publications (`date_first_publications`; the calendar is the one of the same data directory,
    `<out_dir>/../calendars/publication`). `offline` reads the raw files of the last fetch.

    Every golden file of the Finanzagentur archives must be there and cover its base (see
    `attested_first_publications`), otherwise nothing is fetched or written: a month its archive
    should attest would be stored with the current API value as its first publication."""
    out_dir = Path(out_dir)
    raw_dir = Path(raw_dir) if raw_dir else repo_root() / "data" / "raw" / "eurostat"
    golden_dir = Path(golden_dir) if golden_dir else repo_root() / "data" / "golden" / "finanzagentur"
    missing = [csv_name for csv_name, _, _ in ARCHIVES.values() if not (golden_dir / csv_name).is_file()]
    if missing:
        raise FileNotFoundError(f"{golden_dir} lacks {missing}: run finanzagentur first (first publications)")
    retrieved_on = retrieved_on or today()
    attested = attested_first_publications(golden_dir, retrieved_on)
    if not offline:
        fetch_raw(raw_dir)
    snapshot: list[Fixing] = []
    for key in SERIES:
        snapshot += parse_sdmx_csv((raw_dir / raw_filename(key)).read_text(encoding="utf-8"), key, retrieved_on)
    api_count = len(snapshot)
    api = snapshot
    snapshot, att_keys, not_attested = build_snapshot(api, attested)
    check_attested_through_api(api, not_attested)
    path = out_dir / f"{INDEX_ID}.csv"
    merged, stats = merge_fixings(read_fixings(path), snapshot, first_publication_keys=att_keys)
    merged = date_first_publications(merged, raw_dir, out_dir.parent / "calendars" / "publication" / path.name)
    write_fixings(path, merged)
    stats["rows"] = len(merged)
    stats["snapshot"] = api_count
    stats["attested"] = len(attested)
    stats["attested_differs"] = len(att_keys)
    stats["not_attested"] = not_attested
    return stats


def _ranges(months: list[str]) -> list[str]:
    """['2020-01','2020-02','2020-05'] -> ['2020-01..2020-02', '2020-05']"""
    idx = _month_index
    out, start, prev = [], months[0], months[0]
    for m in months[1:] + [None]:
        if m is not None and idx(m) == idx(prev) + 1:
            prev = m
            continue
        out.append(start if start == prev else f"{start}..{prev}")
        if m is not None:
            start = prev = m
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", default=str(repo_root() / "data" / "fixings"))
    p.add_argument("--raw", default=None, help="raw download dir (default data/raw/eurostat)")
    p.add_argument("--offline", action="store_true", help="parse the raw files already on disk")
    p.add_argument("--retrieved-on", default=None, help="override retrieved_on (YYYY-MM-DD)")
    p.add_argument("--golden", default=None, help="issuer golden dir (default data/golden/finanzagentur)")
    a = p.parse_args(argv)
    stats = update_fixings(a.out, a.raw, a.offline, a.retrieved_on, a.golden)
    print(f"{INDEX_ID}: api={stats['snapshot']} attested={stats['attested']} "
          f"(differs from API: {stats['attested_differs']}) new={stats['new']} unchanged={stats['unchanged']} "
          f"revised={stats['revised']} total_rows={stats['rows']}")
    na = stats["not_attested"]
    for base in sorted({b for _, b in na}):
        months = sorted(m for m, b in na if b == base)
        print(f"not attested ({base}): {len(months)} months: {', '.join(_ranges(months))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
