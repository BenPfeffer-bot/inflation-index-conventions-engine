"""US CPI-U NSA ingestion (BLS Public Data API v2, no key) with first publications attested by the
Treasury (Fiscal Data `tips_cpi_data_detail`) and the Treasury substitute for October 2025.

Series `CUUR0000SA0`: CPI for All Urban Consumers, U.S. city average, all items, not seasonally
adjusted, base 1982-84=100. Response layout, as observed on 2026-12-01:

    {"status":"REQUEST_SUCCEEDED", ..., "Results":{"series":[{"seriesID":"CUUR0000SA0","data":[
      {"year":"2025","period":"M10","periodName":"October","value":"-",
       "footnotes":[{"code":"X","text":"Data unavailable due to the 2025 lapse in appropriations"}]},
      {"year":"2025","period":"M09","periodName":"September","value":"324.800","footnotes":[{}]}, ...]}]}}

Without a key the API serves at most 10 years per request; the whole series (from 1913) is fetched
in 10-year chunks, 2 s apart, one raw JSON per chunk. `value` is kept as the published string
(3 decimals since 2007, 1 decimal before). A value "-" means not published: the month is skipped
and listed.

First publications (ADR-0010). The API serves current values only. The Treasury publishes the
Ref CPI for every day; on the 1st of month M it is the CPI of M-3 as used for TIPS, and TIPS use
the « previously reported (unrevised) CPI » (31 CFR 356 App. B §I.B.4(i)), so it *is* the first
publication. Fiscal Data prints it with 5 decimals (« 218.00900 »); the zeros beyond the BLS
precision of that month (the decimals of the BLS string) are dropped, and any non-zero digit
there stops the run. The attested value is stored as `vintage=final, revision=0, publisher=BLS,
source_key=fiscaldata-tips-detail`; a differing current BLS value follows as
`vintage=revised, revision=1`. Months that Fiscal Data does not cover keep the BLS value alone
(revision 0, source bls-cpi-u-api) and are listed.

October 2025 was never published by the BLS. The Treasury announced 325.604 (TreasuryDirect
CPI_20251218.pdf, « CPI-U (NSA) for: [...] October 2025 325.604 »), final and never replaced.
It is stored as a single `vintage=substitute, publisher=US_TREASURY` row (ADR-0007), never as a
BLS publication. The value is data from that document; the run checks that the Fiscal Data Ref
CPI on 2026-01-01 (weight 0 on October 2025) equals it.

Usage:
    python -m iice.ingest.bls fetch  [--raw data/raw/bls]
    python -m iice.ingest.bls attest [--raw data/raw/bls] [--attest-raw data/raw/treasury-attest]
                                     [--offline] [--report PATH]
    python -m iice.ingest.bls build  --out data/fixings/USCPI_U_NSA.csv [--offline] [...]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

from iice.ingest.common import Fixing, download, merge_fixings, read_fixings, redact, repo_root, today, write_fixings

SERIES_ID = "CUUR0000SA0"
INDEX_ID = "USCPI_U_NSA"
BASE = "1982-84=100"
PUBLISHER = "BLS"
BLS_SOURCE = "bls-cpi-u-api"
ATTEST_SOURCE = "fiscaldata-tips-detail"
BLS_API = "https://api.bls.gov/publicAPI/v2/timeseries/data/{sid}?startyear={a}&endyear={b}"


def _bls_url(a: int, b: int) -> str:
    # A free BLS registration key raises the daily quota (shared per IP without a key, e.g. on CI).
    url = BLS_API.format(sid=SERIES_ID, a=a, b=b)
    key = os.environ.get("BLS_API_KEY", "").strip()
    return f"{url}&registrationkey={key}" if key else url
FISCAL_API = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/tips_cpi_data_detail"
FIRST_YEAR = 1913
YEARS_PER_REQUEST = 10
BLS_PAUSE_S = 2.0
FISCAL_PAUSE_S = 1.0
FISCAL_BATCH = 40  # index dates per `in:(...)` filter (60 dates: HTTP 404, URL too long)
FISCAL_FIRST_DATE = "2008-05-01"  # first index_date of tips_cpi_data_detail (observed 2026-12-03)
LAG_MONTHS = 3  # Ref CPI on the 1st of M = CPI of M-3 (31 CFR 356 App. B §I.B.3)

# Treasury substitutes for months the BLS did not publish (ADR-0007): ref_month -> (value, source).
SUBSTITUTES = {"2025-10": ("325.604", "fiscaldata-tips-detail")}  # ref_cpi of 2026-01-01
SUBSTITUTE_PUBLISHER = "US_TREASURY"

_VALUE = re.compile(r"^\d+(\.\d+)?$")
_PERIOD = re.compile(r"^M(0[1-9]|1[0-2])$")


# --- BLS -----------------------------------------------------------------------------------------

@dataclass
class BlsSeries:
    values: dict[str, str] = field(default_factory=dict)  # ref_month -> published string
    missing: dict[str, str] = field(default_factory=dict)  # ref_month -> footnote text (value "-")


def chunks(first: int, last: int, size: int = YEARS_PER_REQUEST) -> list[tuple[int, int]]:
    return [(a, min(a + size - 1, last)) for a in range(first, last + 1, size)]


def raw_filename(a: int, b: int | str) -> str:
    return f"{SERIES_ID}_{a}-{b}.json"


def parse_bls_json(text: str, into: BlsSeries | None = None) -> BlsSeries:
    """Parse one API v2 response for SERIES_ID; months already in `into` must not repeat."""
    out = into if into is not None else BlsSeries()
    doc = json.loads(text)
    if doc.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(redact(f"BLS API: status {doc.get('status')!r}, message {doc.get('message')!r}"))
    series = doc.get("Results", {}).get("series", [])
    if len(series) != 1 or series[0].get("seriesID") != SERIES_ID:
        raise ValueError(f"BLS API: expected one series {SERIES_ID}, got {[s.get('seriesID') for s in series]}")
    for obs in series[0].get("data", []):
        period = obs.get("period", "")
        if period == "M13":  # annual average, not a monthly fixing
            continue
        if not _PERIOD.match(period) or not re.fullmatch(r"\d{4}", obs.get("year", "")):
            raise ValueError(f"BLS API: bad year/period {obs.get('year')!r}/{period!r}")
        month = f"{obs['year']}-{period[1:]}"
        if month in out.values or month in out.missing:
            raise ValueError(f"BLS API: duplicate month {month}")
        value = obs.get("value", "")
        if value == "-":
            notes = "; ".join(f"{n.get('code')}: {n.get('text')}" for n in obs.get("footnotes", []) if n)
            out.missing[month] = notes
            continue
        if not _VALUE.match(value):
            raise ValueError(f"BLS API: bad value {value!r} for {month}")
        out.values[month] = value
    return out


def load_bls(raw_dir: Path) -> BlsSeries:
    files = sorted(Path(raw_dir).glob(f"{SERIES_ID}_*.json"))
    if not files:
        raise FileNotFoundError(f"no {SERIES_ID}_*.json in {raw_dir} (run `fetch` first)")
    s = BlsSeries()
    for p in files:
        parse_bls_json(p.read_text(encoding="utf-8"), s)
    return s


def _chunk_months(path: Path) -> dict[str, str]:
    s = parse_bls_json(path.read_text(encoding="utf-8"))
    return s.values | {m: f"- {note}" for m, note in s.missing.items()}


def fetch_bls(raw_dir: Path, last_year: int | None = None) -> BlsSeries:
    last_year = last_year or dt.date.today().year
    for i, (a, b) in enumerate(chunks(FIRST_YEAR, last_year)):
        if i:
            time.sleep(BLS_PAUSE_S)
        dest = Path(raw_dir) / raw_filename(a, b)
        # The last chunk grows with the year (2023-2026 -> 2023-2027): the superseded file takes the
        # new name, so the download is compared with it and replaces it instead of duplicating months.
        for old in Path(raw_dir).glob(raw_filename(a, "*")):
            if not dest.exists():
                os.replace(old, dest)
            elif old != dest:
                old.unlink()
        download(_bls_url(a, b), dest, _chunk_months)  # a refusal stops here
    return load_bls(raw_dir)


# --- Treasury attestation ------------------------------------------------------------------------

def month_add(month: str, n: int) -> str:
    y, m = divmod(int(month[:4]) * 12 + int(month[5:]) - 1 + n, 12)
    return f"{y:04d}-{m + 1:02d}"


def index_date_for(month: str) -> str:
    """1st of month+3: the date whose Ref CPI is the CPI of `month`."""
    return month_add(month, LAG_MONTHS) + "-01"


def fiscal_url(dates: list[str]) -> str:
    q = {
        "fields": "index_date,ref_cpi",
        "filter": f"index_date:in:({','.join(dates)})",
        "sort": "index_date",
        "page[size]": "10000",
    }
    return FISCAL_API + "?" + urllib.parse.urlencode(q, safe=":(),")


def parse_fiscal_json(text: str) -> dict[str, set[str]]:
    """index_date -> distinct ref_cpi strings (several values for one date is an error later)."""
    doc = json.loads(text)
    meta = doc.get("meta", {})
    if meta.get("total-pages", 1) > 1:
        raise ValueError(f"Fiscal Data: partial page ({meta.get('total-count')} rows over {meta.get('total-pages')} pages)")
    out: dict[str, set[str]] = {}
    for row in doc.get("data", []):
        d, v = row.get("index_date", ""), row.get("ref_cpi", "")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) or not _VALUE.match(v or ""):
            raise ValueError(f"Fiscal Data: bad row {row}")
        out.setdefault(d, set()).add(v)
    return out


def load_fiscal(attest_dir: Path) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for p in sorted(Path(attest_dir).glob("ref_cpi_1st_*.json")):
        for d, vs in parse_fiscal_json(p.read_text(encoding="utf-8")).items():
            out.setdefault(d, set()).update(vs)
    return out


def fetch_fiscal(months: list[str], attest_dir: Path, today_: dt.date | None = None) -> None:
    """Download the Ref CPI on the index date of each month, in batches aligned on the first month.

    Only dates Fiscal Data serves are asked for: from FISCAL_FIRST_DATE to the 1st of the previous
    month (the dataset lists no future date and the current month arrives late). A response with no
    row is then refused like any empty download, and one with fewer dates than the stored file too."""
    last = month_add((today_ or dt.date.today()).strftime("%Y-%m"), -1) + "-01"
    dates = [index_date_for(m) for m in months]
    asked = False
    for i in range(0, len(dates), FISCAL_BATCH):
        batch = [d for d in dates[i:i + FISCAL_BATCH] if d <= last]
        if not batch or batch[-1] < FISCAL_FIRST_DATE:
            continue
        if asked:
            time.sleep(FISCAL_PAUSE_S)
        asked = True
        dest = Path(attest_dir) / f"ref_cpi_1st_{batch[0]}_{batch[-1]}.json"
        download(fiscal_url(batch), dest, lambda p: parse_fiscal_json(p.read_text(encoding="utf-8")))


def decimals(s: str) -> int:
    return len(s.partition(".")[2])


def trim_to(ref_cpi: str, n: int) -> str | None:
    """`ref_cpi` at n decimals if the dropped digits are all zeros, else None."""
    whole, _, frac = ref_cpi.partition(".")
    if frac[n:].strip("0"):
        return None
    return whole + ("." + frac[:n] if n else "")


@dataclass
class Attestation:
    attested: dict[str, str] = field(default_factory=dict)  # ref_month -> value at BLS precision
    equal: list[str] = field(default_factory=list)
    differs: list[tuple[str, str, str]] = field(default_factory=list)  # (month, treasury, bls)
    not_covered: list[str] = field(default_factory=list)  # BLS months without a Fiscal Data row
    substitutes: dict[str, str] = field(default_factory=dict)  # month -> Treasury Ref CPI (raw)
    errors: list[str] = field(default_factory=list)


def attest(bls: BlsSeries, fiscal: dict[str, set[str]]) -> Attestation:
    a = Attestation()
    for month in sorted(set(bls.values) | set(bls.missing)):
        vs = fiscal.get(index_date_for(month))
        if month in bls.missing:
            if month not in SUBSTITUTES:
                a.errors.append(f"{month}: not published by the BLS and no Treasury substitute is declared")
                continue
            sub = SUBSTITUTES[month][0]
            if not vs:
                a.errors.append(f"{month}: no Fiscal Data Ref CPI on {index_date_for(month)} to check the substitute")
            elif len(vs) != 1 or trim_to(next(iter(vs)), decimals(sub)) != sub:
                a.errors.append(f"{month}: Fiscal Data Ref CPI {sorted(vs)} on {index_date_for(month)} != substitute {sub}")
            else:
                a.substitutes[month] = next(iter(vs))
            continue
        if not vs:
            a.not_covered.append(month)
            continue
        if len(vs) != 1:
            a.errors.append(f"{month}: several Ref CPI on {index_date_for(month)}: {sorted(vs)}")
            continue
        raw = next(iter(vs))
        b = bls.values[month]
        t = trim_to(raw, decimals(b))
        if t is None:
            a.errors.append(f"{month}: Ref CPI {raw} not exact at the BLS precision ({decimals(b)} decimals, BLS {b})")
            continue
        a.attested[month] = t
        (a.equal.append(month) if t == b else a.differs.append((month, t, b)))
    seen = set(bls.values) | set(bls.missing)
    for month in SUBSTITUTES:
        if month in bls.values:
            a.errors.append(f"{month}: the BLS now publishes {bls.values[month]}; review the substitute")
        elif month not in seen and any(m > month for m in seen):
            a.errors.append(f"{month}: absent from the BLS series, which covers later months; the substitute cannot be checked")
    return a


# --- fixings -------------------------------------------------------------------------------------

def build_snapshot(bls: BlsSeries, att: Attestation, retrieved_on: str) -> tuple[list[Fixing], set[tuple[str, str, str]]]:
    """Ordered snapshot for merge_fixings and the keys of attested rows."""
    snap: list[Fixing] = []
    att_keys: set[tuple[str, str, str]] = set()
    for month in sorted(bls.values):
        if month in att.attested:
            snap.append(Fixing(INDEX_ID, month, BASE, att.attested[month], "final", 0, PUBLISHER, "",
                               ATTEST_SOURCE, retrieved_on))
            att_keys.add((month, BASE, ATTEST_SOURCE))
        snap.append(Fixing(INDEX_ID, month, BASE, bls.values[month], "final", 0, PUBLISHER, "", BLS_SOURCE,
                           retrieved_on))
    for month, (value, source) in sorted(SUBSTITUTES.items()):
        if month not in att.substitutes:  # the row cites Fiscal Data: only once its Ref CPI confirmed the value
            continue
        snap.append(Fixing(INDEX_ID, month, BASE, value, "substitute", 0, SUBSTITUTE_PUBLISHER, "", source,
                           retrieved_on))
    return snap, att_keys


def _ranges(months: list[str]) -> list[str]:
    if not months:
        return []
    out, start, prev = [], months[0], months[0]
    for m in months[1:] + [None]:
        if m is not None and m == month_add(prev, 1):
            prev = m
            continue
        out.append(start if start == prev else f"{start}..{prev}")
        if m is not None:
            start = prev = m
    return out


def attestation_report(bls: BlsSeries, att: Attestation) -> str:
    lines = [
        f"{INDEX_ID}: BLS months published {len(bls.values)}, not published {len(bls.missing)} "
        f"({', '.join(sorted(bls.missing)) or 'none'})",
        f"attested by Fiscal Data (Ref CPI on the 1st of m+3): {len(att.attested)} months "
        f"({', '.join(_ranges(sorted(att.attested)))})",
        f"equal to the current BLS value: {len(att.equal)}",
        f"differ from the current BLS value: {len(att.differs)}",
    ]
    lines += [f"  {m}: Treasury (first publication) {t}, BLS now {b}" for m, t, b in att.differs]
    lines.append(f"not covered by Fiscal Data: {len(att.not_covered)} months ({', '.join(_ranges(att.not_covered))})")
    for m, raw in sorted(att.substitutes.items()):
        lines.append(f"substitute {m}: {SUBSTITUTES[m][0]} ({SUBSTITUTES[m][1]}), Fiscal Data Ref CPI on "
                     f"{index_date_for(m)} = {raw}: consistent")
    if att.errors:
        lines.append(f"ERRORS: {len(att.errors)}")
        lines += [f"  {e}" for e in att.errors]
    return "\n".join(lines) + "\n"


def run_attest(raw_dir: Path, attest_dir: Path, offline: bool) -> tuple[BlsSeries, Attestation]:
    bls = load_bls(raw_dir)
    if not offline:
        fetch_fiscal(sorted(set(bls.values) | set(bls.missing)), attest_dir)
    return bls, attest(bls, load_fiscal(attest_dir))


def update_fixings(out: Path, raw_dir: Path, attest_dir: Path, offline: bool = True,
                   retrieved_on: str | None = None) -> dict:
    bls, att = run_attest(raw_dir, attest_dir, offline)
    if att.errors:
        raise ValueError("attestation rejected:\n  " + "\n  ".join(att.errors))
    snap, att_keys = build_snapshot(bls, att, retrieved_on or today())
    merged, stats = merge_fixings(read_fixings(Path(out)), snap, first_publication_keys=att_keys)
    write_fixings(Path(out), merged)
    by_vintage: dict[str, int] = {}
    for f in merged:
        if f.index_id == INDEX_ID:
            by_vintage[f.vintage] = by_vintage.get(f.vintage, 0) + 1
    stats.update(rows=len(merged), by_vintage=by_vintage, attested=len(att.attested), differs=len(att.differs),
                 not_covered=att.not_covered)
    return stats


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", choices=["fetch", "attest", "build"])
    p.add_argument("--raw", default=str(root / "data" / "raw" / "bls"))
    p.add_argument("--attest-raw", default=str(root / "data" / "raw" / "treasury-attest"))
    p.add_argument("--offline", action="store_true", help="attest/build: use the Fiscal Data files on disk")
    p.add_argument("--report", default=None, help="attest: also write the report to this file")
    p.add_argument("--out", default=str(root / "data" / "fixings" / f"{INDEX_ID}.csv"))
    p.add_argument("--retrieved-on", default=None)
    a = p.parse_args(argv)
    raw, attest_dir = Path(a.raw), Path(a.attest_raw)
    if a.command == "fetch":
        s = fetch_bls(raw)
        months = sorted(set(s.values) | set(s.missing))
        print(f"{SERIES_ID}: {len(months)} months ({len(s.values)} published), first {months[0]}, last {months[-1]}")
        for m, note in sorted(s.missing.items()):
            print(f"  {m}: value \"-\" ({note})")
        return 0
    if a.command == "attest":
        bls, att = run_attest(raw, attest_dir, a.offline)
        text = attestation_report(bls, att)
        print(text, end="")
        if a.report:
            Path(a.report).parent.mkdir(parents=True, exist_ok=True)
            Path(a.report).write_text(text, encoding="utf-8")
        return 1 if att.errors else 0
    stats = update_fixings(Path(a.out), raw, attest_dir, offline=True, retrieved_on=a.retrieved_on)
    print(f"{INDEX_ID}: attested={stats['attested']} (differs from BLS: {stats['differs']}) new={stats['new']} "
          f"unchanged={stats['unchanged']} revised={stats['revised']} total_rows={stats['rows']}")
    print("rows by vintage: " + ", ".join(f"{k}={v}" for k, v in sorted(stats["by_vintage"].items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
