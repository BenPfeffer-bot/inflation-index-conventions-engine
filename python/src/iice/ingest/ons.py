"""UK RPI (ONS series CHAW) and CPIH (series L522) ingestion, both from dataset MM23.

Series: `chaw` = RPI All Items Index, Jan 1987=100 (UKRPI); `l522` = CPIH INDEX 00: ALL ITEMS
2015=100 (UKCPIH). The CPIH is described at the end of this docstring; the rest is the RPI.

The ONS CSV generator serves the whole series in one file, as observed on 2026-12-01:

    "Title","RPI All Items Index: Jan 1987=100"
    "CDID","CHAW"
    "Source dataset ID","MM23"
    ...
    "1987","101.9"            <- annual averages (rows before the quarters)
    "1987 Q1","..."           <- quarterly rows
    "1987 JAN","100.0"        <- monthly rows, the only ones kept
    ...
    "2026 OCT","424.5"

Values are kept as the published strings (1 decimal). The ONS never revises the RPI (policy page,
source ons-rpi-revisions), so the current value of a month is its first publication: each month is
stored as `vintage=final, revision=0, publisher=ONS`. Months before January 1987 are not in the
series. The raw file is stored with its sha256 in `chaw_mm23.csv.sha256`.

CPIH (L522): same file layout, first monthly row "1988 JAN", 1 decimal. The ONS may revise the CPIH
"in situations where the update is in the public interest" and did so twice (2015, 2017; source
ons-cpih-revisions), so a current value is NOT proven to be the first publication. Rows are stored
as `vintage=final, revision=0, publisher=ONS, published_on=` (empty): "final" says only that this is
the value the ONS serves on the retrieval date; a later change is appended as a revision.
"""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from iice.ingest.common import Fixing, download, merge_fixings, read_fixings, repo_root, sha256_file, today, write_fixings



@dataclass(frozen=True)
class SeriesSpec:
    series_id: str
    dataset_id: str
    index_id: str
    base: str
    source: str
    title: str
    csv_url: str
    json_url: str
    raw_name: str


_URL = "https://www.ons.gov.uk/economy/inflationandpriceindices/timeseries/{s}/mm23"
CHAW = SeriesSpec("CHAW", "MM23", "UKRPI", "1987-01=100", "ons-rpi-chaw", "RPI All Items Index: Jan 1987=100",
                  "https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/chaw/mm23",
                  _URL.format(s="chaw") + "/data", "chaw_mm23.csv")
L522 = SeriesSpec("L522", "MM23", "UKCPIH", "2015=100", "ons-cpih-l522", "CPIH INDEX 00: ALL ITEMS 2015=100",
                  "https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/l522/mm23",
                  _URL.format(s="l522") + "/data", "l522_mm23.csv")
SERIES = {"chaw": CHAW, "l522": L522}

# RPI aliases kept for the DMO attestation and existing callers
SERIES_ID, DATASET_ID, INDEX_ID, BASE = CHAW.series_id, CHAW.dataset_id, CHAW.index_id, CHAW.base
SOURCE, TITLE, CSV_URL, JSON_URL, RAW_NAME = CHAW.source, CHAW.title, CHAW.csv_url, CHAW.json_url, CHAW.raw_name
PUBLISHER = "ONS"

LAG = 3  # Ref RPI on the 1st of M = RPI of M-3 (DMO Information Memorandum 2026 §29)
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
_MONTH_ROW = re.compile(r"^(\d{4}) (" + "|".join(MONTHS) + r")$")
_VALUE = re.compile(r"^\d+\.\d$")  # 1 decimal as published


@dataclass
class OnsSeries:
    values: dict[str, str] = field(default_factory=dict)  # ref_month "YYYY-MM" -> published string
    title: str = ""
    cdid: str = ""
    dataset: str = ""
    release_date: str = ""


def month_add(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:7])
    k = y * 12 + (m - 1) + n
    return f"{k // 12:04d}-{k % 12 + 1:02d}"


def parse_ons_csv(text: str, spec: SeriesSpec = CHAW) -> OnsSeries:
    """Parse the ONS generator CSV: metadata rows, then annual, quarterly and monthly rows."""
    s = OnsSeries()
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 2:
            continue
        key, val = row[0].strip(), row[1].strip()
        if key == "Title":
            s.title = val
        elif key == "CDID":
            s.cdid = val
        elif key == "Source dataset ID":
            s.dataset = val
        elif key == "Release date":
            s.release_date = val
        m = _MONTH_ROW.match(key.upper())
        if not m:
            continue
        month = f"{m.group(1)}-{MONTHS.index(m.group(2)) + 1:02d}"
        if month in s.values:
            raise ValueError(f"ONS CSV: duplicate month {month}")
        if not _VALUE.match(val):
            raise ValueError(f"ONS CSV: bad value {val!r} for {month}")
        s.values[month] = val
    if s.cdid != spec.series_id or s.dataset != spec.dataset_id or s.title != spec.title:
        raise ValueError(f"ONS CSV: expected {spec.series_id}/{spec.dataset_id} {spec.title!r}, got "
                         f"{s.cdid!r}/{s.dataset!r} {s.title!r}")
    if not s.values:
        raise ValueError("ONS CSV: no monthly rows")
    months = sorted(s.values)
    gaps = [m for m in _span(months[0], months[-1]) if m not in s.values]
    if gaps:
        raise ValueError(f"ONS CSV: missing months {gaps[:5]}{'...' if len(gaps) > 5 else ''}")
    return s


def _span(first: str, last: str) -> list[str]:
    out, m = [], first
    while m <= last:
        out.append(m)
        m = month_add(m, 1)
    return out


def load_ons(raw_dir: Path, spec: SeriesSpec = CHAW) -> OnsSeries:
    p = Path(raw_dir) / spec.raw_name
    if not p.exists():
        raise FileNotFoundError(f"{p} not found (run `fetch` first)")
    return parse_ons_csv(p.read_text(encoding="utf-8"), spec)


def fetch_ons(raw_dir: Path, spec: SeriesSpec = CHAW) -> OnsSeries:
    dest = Path(raw_dir) / spec.raw_name
    data = download(spec.csv_url, dest)
    try:
        s = parse_ons_csv(data.decode("utf-8"), spec)
    except (UnicodeDecodeError, ValueError):
        dest.unlink(missing_ok=True)  # not a CSV (HTML, challenge page): do not keep it
        raise
    (Path(raw_dir) / (spec.raw_name + ".sha256")).write_text(f"{sha256_file(dest)}  {spec.raw_name}\n", encoding="utf-8")
    return s


def build_snapshot(s: OnsSeries, retrieved_on: str, spec: SeriesSpec = CHAW) -> list[Fixing]:
    return [Fixing(spec.index_id, m, spec.base, s.values[m], "final", 0, PUBLISHER, "", spec.source, retrieved_on)
            for m in sorted(s.values)]


def update_fixings(out: Path, raw_dir: Path, retrieved_on: str | None = None, spec: SeriesSpec = CHAW) -> dict:
    s = load_ons(raw_dir, spec)
    merged, stats = merge_fixings(read_fixings(Path(out)), build_snapshot(s, retrieved_on or today(), spec))
    write_fixings(Path(out), merged)
    months = sorted(s.values)
    stats.update(rows=len(merged), months=len(months), first=months[0], last=months[-1])
    return stats


# --- DMO attestation -----------------------------------------------------------------------------
# The DMO republishes the RPI: report D4O (« RPI Data », XLS: Month, RPI Jan 1974=100, RPI Jan
# 1987=100, Date Published) and report D10C (XML, one <GILTS ISIN_CODE SETTLEMENT_DATE> element per
# gilt and day with <REFERENCE_RPI REFERENCE_RPI="...">). On the 1st of month M the reference RPI of
# a 3-month gilt is the RPI of M-3 (DMO Information Memorandum 2026 §29), so every D10C line dated
# the 1st attests RPI(M-3) in 5 decimals. Nothing is rewritten: differences are reported.

D4O_GLOB = "*RPI Data.xls"
D10C_GLOB = "*Index Ratio Data for Index-linked Gilts with a 3-month Indexation Lag.xml"
D4O_CONVERSION = 3.945  # report note 2: conversion factor between the 1974 and 1987 bases
_EXCEL_EPOCH = 25569  # days from 1899-12-30 to 1970-01-01


def _excel_date(serial: float) -> str:
    import datetime as dt
    return (dt.date(1970, 1, 1) + dt.timedelta(days=int(serial) - _EXCEL_EPOCH)).isoformat()


def parse_d4o(path: Path) -> list[dict]:
    """Rows of the D4O sheet: {month, rpi_1974, rpi_1987, published}. Column layout is checked."""
    import xlrd
    sh = xlrd.open_workbook(str(path)).sheet_by_index(0)
    hdr = next((r for r in range(sh.nrows) if sh.row_values(r)[:1] == ["Month"]), None)
    if hdr is None or [str(c) for c in sh.row_values(hdr)] != [
            "Month", "RPI (Jan 1974=100)", "RPI (Jan 1987=100)", "Date Published"]:
        raise ValueError(f"{path.name}: unexpected D4O header")
    rows = []
    for r in range(hdr + 1, sh.nrows):
        v = sh.row_values(r)
        if not isinstance(v[0], float):
            break
        rows.append({"month": _excel_date(v[0])[:7], "rpi_1974": str(v[1]), "rpi_1987": str(v[2]),
                     "published": _excel_date(v[3])})
    if not rows:
        raise ValueError(f"{path.name}: no D4O data rows")
    return rows


def parse_d10c(path: Path) -> tuple[dict[str, dict[str, set[str]]], int]:
    """Reference RPI on the 1st of each month: {YYYY-MM-01 month -> {reference_rpi -> {isin}}}, line count."""
    out: dict[str, dict[str, set[str]]] = {}
    n = 0
    for _, el in ET.iterparse(str(path), events=("end",)):
        if el.tag != "GILTS":
            continue
        n += 1
        d = el.get("SETTLEMENT_DATE", "")
        ref = el.find("REFERENCE_RPI")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T00:00:00", d) or ref is None or not el.get("ISIN_CODE"):
            raise ValueError(f"{path.name}: bad GILTS element {el.attrib}")
        if d[8:10] == "01":
            out.setdefault(d[:7], {}).setdefault(ref.get("REFERENCE_RPI", ""), set()).add(el.get("ISIN_CODE"))
        el.clear()
    return out, n


@dataclass
class DmoAttestation:
    compared: list[tuple[str, str, str]] = field(default_factory=list)  # (ONS month, ONS, DMO)
    equal: int = 0
    differs: list[str] = field(default_factory=list)  # human-readable lines
    not_covered: list[str] = field(default_factory=list)  # D10C months with no ONS value
    lines: int = 0
    gilts: int = 0
    d4o: list[str] = field(default_factory=list)


def attest_dmo(s: OnsSeries, dmo_dir: Path) -> DmoAttestation:
    dmo_dir = Path(dmo_dir)
    att = DmoAttestation()
    d10c = sorted(dmo_dir.glob(D10C_GLOB))
    if not d10c:
        raise FileNotFoundError(f"no D10C file ({D10C_GLOB}) in {dmo_dir}")
    firsts, att.lines = parse_d10c(d10c[0])
    isins: set[str] = set()
    for month in sorted(firsts):
        by_value = firsts[month]
        for ids in by_value.values():
            isins |= ids
        src = month_add(month, -LAG)
        ons_v = s.values.get(src)
        if len(by_value) > 1:
            att.differs.append(f"{month}-01: gilts disagree among themselves: " +
                               "; ".join(f"{v} ({len(i)} gilts)" for v, i in sorted(by_value.items())))
        if ons_v is None:
            att.not_covered.append(f"{month}-01 (RPI {src})")
            continue
        for dmo_v in sorted(by_value):
            att.compared.append((src, ons_v, dmo_v))
            if abs(float(dmo_v) - float(ons_v)) < 1e-9:
                att.equal += 1
            else:
                att.differs.append(f"RPI {src}: ONS {ons_v}, D10C Ref RPI on {month}-01 {dmo_v} "
                                   f"({len(by_value[dmo_v])} gilts)")
    att.gilts = len(isins)
    for f in sorted(dmo_dir.glob(D4O_GLOB)):
        for row in parse_d4o(f):
            ons_v = s.values.get(row["month"])
            ok = ons_v is not None and float(row["rpi_1987"]) == float(ons_v)
            conv = abs(float(row["rpi_1974"]) - float(row["rpi_1987"]) * D4O_CONVERSION) < 5e-4
            att.d4o.append(f"D4O {row['month']} (published {row['published']}): RPI 1987=100 {row['rpi_1987']}, ONS "
                           f"{ons_v}: {'equal' if ok else 'DIFFERS'}; 1974 base {row['rpi_1974']} = 1987 x {D4O_CONVERSION}: "
                           f"{'yes' if conv else 'NO'}")
    return att


def attestation_report(att: DmoAttestation) -> str:
    months = sorted({m for m, _, _ in att.compared})
    lines = [f"{INDEX_ID}: D10C {att.lines} lines, {att.gilts} gilts; Ref RPI on the 1st of M compared with ONS RPI(M-{LAG})",
             f"{len(att.compared)} months compared ({months[0] if months else '-'}..{months[-1] if months else '-'}), "
             f"{att.equal} equal, {len(att.differs)} differences"]
    lines += [f"  {x}" for x in att.differs]
    if att.not_covered:
        lines.append(f"not compared (no ONS value): {', '.join(att.not_covered)}")
    lines += att.d4o
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", choices=["fetch", "build", "attest"])
    p.add_argument("--series", choices=sorted(SERIES), default="chaw", help="ONS series (default chaw = UKRPI)")
    p.add_argument("--out", default=None, help="fetch: raw directory (default data/raw/ons); "
                   "build: fixings CSV (default <data>/fixings/<index>.csv)")
    p.add_argument("--dmo", default=None, help="attest: directory of the DMO files (default <data>/raw/dmo)")
    p.add_argument("--report", default=None, help="attest: also write the report to this file")
    p.add_argument("--data", default=str(root / "data"))
    p.add_argument("--retrieved-on", default=None)
    a = p.parse_args(argv)
    spec = SERIES[a.series]
    raw = Path(a.out) if a.command == "fetch" and a.out else Path(a.data) / "raw" / "ons"
    if a.command == "fetch":
        s = fetch_ons(raw, spec)
        months = sorted(s.values)
        print(f"{spec.series_id}: {len(months)} months, first {months[0]}, last {months[-1]}, "
              f"release {s.release_date}, sha256 {sha256_file(raw / spec.raw_name)}")
        return 0
    if a.command == "attest":
        if spec is not CHAW:
            p.error("attest is only available for the RPI series (chaw)")
        text = attestation_report(attest_dmo(load_ons(raw), Path(a.dmo) if a.dmo else Path(a.data) / "raw" / "dmo"))
        print(text, end="")
        if a.report:
            Path(a.report).parent.mkdir(parents=True, exist_ok=True)
            Path(a.report).write_text(text, encoding="utf-8")
        return 0
    out = Path(a.out) if a.out else Path(a.data) / "fixings" / f"{spec.index_id}.csv"
    stats = update_fixings(out, raw, a.retrieved_on, spec)
    print(f"{spec.index_id}: {stats['months']} months ({stats['first']}..{stats['last']}) new={stats['new']} "
          f"unchanged={stats['unchanged']} revised={stats['revised']} total_rows={stats['rows']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
