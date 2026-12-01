"""DMO golden files and instruments of the UK index-linked gilts with a 3-month indexation lag.

Sources (data/raw/dmo/, saved by hand: dmo.gov.uk refuses automated clients, so this module never
downloads and is parsed offline):

  20261201 - Index Ratio Data for Index-linked Gilts with a 3-month Indexation Lag.xml   (report D10C)
      <Data><GILTS INSTRUMENT_NAME ISIN_CODE SETTLEMENT_DATE INDEX_RATIO_OR_RPI>
              <REFERENCE_RPI REFERENCE_RPI="..."/></GILTS>...</Data>
      one element per gilt and calendar day: the index ratio and the reference RPI, 5 decimals.
      The first element of a gilt is its first issue date (ratio 1.00000, reference RPI = base RPI).
      The name carries the year of maturity only.
  infmemadd100326.pdf   Information Memorandum of 10 March 2026, Annex A « Index-linked Stocks -
      showing Base RPI »: maturity date, date of first issue and Base RPI of the gilts alive on that
      date. It is the source of the maturity days and months. The text is read with pypdf (optional
      dependency); a stored text extract can be passed instead (--annex-a-text).
  prosp240626a.pdf      auction prospectus of the 0 1/8 % IL 2031: « The Index Ratio for 2 July 2026 is
      1.41153 » (key dmo-prosp-2031).

Gilts whose first issue precedes September 2005 (8-month lag, ISIN not published in the files
received) are not in D10C and get no instrument here.

Golden rows (data/golden/dmo/), issuer DMO, base 1987-01=100:
  d10c_<year>.csv            ref_index: one row per date (the gilts of one date agree, checked);
                             index_ratio: one row per ISIN and date.
  prospectus_examples.csv    the prospectus example, key dmo-prosp-2031.
  manifest.csv               sha256 of every file of data/raw/dmo.

Usage:
    python -m iice.golden.dmo instruments --raw data/raw/dmo --out data/instruments
    python -m iice.golden.dmo golden --raw data/raw/dmo --out data/golden/dmo
    python -m iice.golden.dmo ratio-inputs --raw data/raw/dmo --data data   (ADR-0011 evidence)
"""

from __future__ import annotations

import argparse
import calendar
import csv
import datetime as dt
import io
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path

from iice.ingest.common import repo_root, sha256_file

ISSUER = "DMO"
BASE = "1987-01=100"
RETRIEVED_ON = "2026-12-01"
LICENCE = "UNVERIFIED"  # no licence statement read on the files received
D10C_FILE = "20261201 - Index Ratio Data for Index-linked Gilts with a 3-month Indexation Lag.xml"
D4O_FILE = "20261201 - RPI Data.xls"
INFMEM_FILE = "infmemadd100326.pdf"
PROSPECTUS_FILE = "prosp240626a.pdf"
FORMULAE_FILE = "yldeqns_v4.pdf"
FILE_URLS = {
    D10C_FILE: "https://www.dmo.gov.uk/data/ExportReport?reportCode=D10C",
    D4O_FILE: "https://www.dmo.gov.uk/data/ExportReport?reportCode=D4O",
    FORMULAE_FILE: "https://www.dmo.gov.uk/media/334d05fo/yldeqns_v4.pdf",
    INFMEM_FILE: "https://www.dmo.gov.uk/media/zj2p0lab/infmemadd100326.pdf",
    PROSPECTUS_FILE: "https://www.dmo.gov.uk/media/qd2kimrk/prosp240626a.pdf",
}
GOLDEN_HEADER = ["issuer", "instrument_id", "date", "quantity", "expected", "base", "source_key"]
MANIFEST_HEADER = ["issuer", "file", "url", "retrieved_on", "sha256", "licence"]
D10C_KEY = "dmo-d10c"
IM_KEY = "dmo-im-2026"
PROSPECTUS_KEY = "dmo-prosp-2031"

_FIVE = re.compile(r"^\d+\.\d{5}$")
_UNICODE_FRACTIONS = {"¼": Fraction(1, 4), "½": Fraction(1, 2), "¾": Fraction(3, 4), "⅛": Fraction(1, 8),
                      "⅜": Fraction(3, 8), "⅝": Fraction(5, 8), "⅞": Fraction(7, 8)}
_TITLE = re.compile(r"^(?P<coupon>[^%]+)%\s+Index-linked Treasury (?P<kind>Gilt|Stock)\s+(?P<year>\d{4})$",
                    re.IGNORECASE)
_ANNEX_ROW = re.compile(
    r"^(?P<title>\S.*?%\s+Index-linked Treasury (?:Gilt|Stock)\s+\d{4})\s+"
    r"(?P<maturity>\d{1,2} [A-Za-z]+ \d{4})\s+(?P<first>\d{1,2} [A-Za-z]+ \d{4})\s+(?P<base>\d+\.\d{5})\s*$",
    re.IGNORECASE)


# ---------------------------------------------------------------- numbers and titles

def five_decimals(text: str, where: str) -> str:
    if not _FIVE.match(text):
        raise ValueError(f"{where}: {text!r} is not a 5-decimal number")
    return text


def coupon_fraction(text: str) -> Fraction:
    """Coupon of a title, in percent: « 0 1/8 », « 1⅞ », « 4⅛ », « 2 »."""
    s = text.strip()
    for ch, f in _UNICODE_FRACTIONS.items():
        if s.endswith(ch):
            whole = s[: -len(ch)].strip()
            return Fraction(int(whole) if whole else 0) + f
    m = re.fullmatch(r"(\d+)(?:\s+(\d+)/(\d+))?", s)
    if not m:
        raise ValueError(f"unreadable coupon {text!r}")
    return Fraction(int(m.group(1))) + (Fraction(int(m.group(2)), int(m.group(3))) if m.group(2) else 0)


def coupon_percent(f: Fraction) -> str:
    """Exact decimal string of a coupon that is a multiple of 1/8 %."""
    if (f * 8).denominator != 1:
        raise ValueError(f"coupon {f} is not a multiple of 1/8")
    d = Decimal(f.numerator) / Decimal(f.denominator)
    return format(d, "f")


def title_key(name: str) -> tuple[Fraction, int]:
    m = _TITLE.match(name.strip())
    if not m:
        raise ValueError(f"unreadable gilt title {name!r}")
    return coupon_fraction(m.group("coupon")), int(m.group("year"))


def long_date(text: str) -> dt.date:
    return dt.datetime.strptime(text.strip(), "%d %B %Y").date()


def round5(x: Fraction) -> Decimal:
    """Nearest 5th decimal, ties up (positive values), exact."""
    if x < 0:
        raise ValueError("negative value")
    n = (x * 10**5 * 2 + 1) // 2
    return (Decimal(int(n)) / Decimal(10**5)).quantize(Decimal("1e-5"))


# ---------------------------------------------------------------- D10C

@dataclass
class Gilt:
    isin: str
    name: str
    rows: list[tuple[dt.date, str, str]] = field(default_factory=list)  # date, ratio, reference RPI

    @property
    def first(self) -> tuple[dt.date, str, str]:
        return self.rows[0]

    @property
    def last(self) -> tuple[dt.date, str, str]:
        return self.rows[-1]


def parse_d10c(source: Path | io.BufferedIOBase) -> list[Gilt]:
    """Gilts in file order, daily rows checked: 5-decimal numbers, consecutive calendar days, first
    ratio 1.00000, one name per ISIN, exactly one REFERENCE_RPI child per row."""
    gilts: dict[str, Gilt] = {}
    n = 0
    for _, el in ET.iterparse(source):
        if el.tag != "GILTS":
            continue
        n += 1
        a = el.attrib
        where = f"GILTS element {n}"
        missing = {"INSTRUMENT_NAME", "ISIN_CODE", "SETTLEMENT_DATE", "INDEX_RATIO_OR_RPI"} - set(a)
        children = list(el)
        if missing or len(children) != 1 or children[0].tag != "REFERENCE_RPI" \
                or set(children[0].attrib) != {"REFERENCE_RPI"}:
            raise ValueError(f"{where}: unexpected structure (missing {sorted(missing)}, children "
                             f"{[c.tag for c in children]}, attributes {sorted(a)})")
        sd = a["SETTLEMENT_DATE"]
        if not sd.endswith("T00:00:00"):
            raise ValueError(f"{where}: SETTLEMENT_DATE {sd!r}")
        date = dt.date.fromisoformat(sd[:10])
        ratio = five_decimals(a["INDEX_RATIO_OR_RPI"], where)
        ref = five_decimals(children[0].attrib["REFERENCE_RPI"], where)
        g = gilts.setdefault(a["ISIN_CODE"], Gilt(a["ISIN_CODE"], a["INSTRUMENT_NAME"]))
        if g.name != a["INSTRUMENT_NAME"]:
            raise ValueError(f"{where}: two names for {g.isin}: {g.name!r}, {a['INSTRUMENT_NAME']!r}")
        if g.rows and (date - g.rows[-1][0]).days != 1:
            raise ValueError(f"{where}: {g.isin} jumps from {g.rows[-1][0]} to {date}")
        g.rows.append((date, ratio, ref))
        el.clear()
    out = list(gilts.values())
    if not out:
        raise ValueError("no GILTS element")
    for g in out:
        if g.first[1] != "1.00000":
            raise ValueError(f"{g.isin}: first ratio {g.first[1]} is not 1.00000")
    return out


def frozen_redemption_dates(g: Gilt) -> set[dt.date]:
    """Days before the last one on which D10C repeats the ratio of the last day while the reference RPI
    keeps moving: the contiguous run of rows just before the last whose ratio is the last ratio and is
    not R5(own reference RPI / base RPI). A row that disagrees with its own reference RPI anywhere else
    is an error, never silently dropped."""
    base = Fraction(Decimal(g.first[2]))
    inconsistent = {d for d, ratio, ref in g.rows if round5(Fraction(Decimal(ref)) / base) != Decimal(ratio)}
    frozen: set[dt.date] = set()
    for d, ratio, ref in reversed(g.rows[:-1]):
        if ratio != g.last[1]:
            break
        if d in inconsistent:
            frozen.add(d)
    if inconsistent != frozen:
        raise ValueError(f"{g.isin}: {len(inconsistent - frozen)} rows disagree with their own reference RPI "
                         f"outside the final run: {sorted(inconsistent - frozen)[:3]}")
    return frozen


# ---------------------------------------------------------------- Annex A of the Information Memorandum

@dataclass(frozen=True)
class AnnexRow:
    title: str
    coupon: Fraction
    year: int
    kind: str  # "Gilt" or "Stock"
    maturity: dt.date
    first_issue: dt.date
    base_rpi: str


def extract_annex_a_text(pdf: Path) -> str:
    """Text of the page that holds Annex A (pypdf, optional dependency)."""
    try:
        import pypdf  # optional dependency
    except ImportError as e:  # pragma: no cover - environment dependent
        raise SystemExit("pypdf is required to read the PDF (pip install pypdf), or pass --annex-a-text") from e
    for page in pypdf.PdfReader(str(pdf)).pages:
        text = page.extract_text() or ""
        if "showing Base RPI" in text and "Maturity Date" in text:
            return text
    raise ValueError(f"{pdf.name}: no page with « Index-linked Stocks - showing Base RPI »")


def parse_annex_a(text: str) -> list[AnnexRow]:
    rows = []
    for line in text.splitlines():
        m = _ANNEX_ROW.match(line.strip())
        if not m:
            continue
        t = _TITLE.match(m.group("title"))
        assert t is not None
        rows.append(AnnexRow(m.group("title"), coupon_fraction(t.group("coupon")), int(t.group("year")),
                             t.group("kind").capitalize(), long_date(m.group("maturity")),
                             long_date(m.group("first")), five_decimals(m.group("base"), line)))
    if not rows:
        raise ValueError("no Annex A row found")
    keys = [(r.coupon, r.year) for r in rows]
    if len(set(keys)) != len(keys):
        raise ValueError("two Annex A rows with the same (coupon, year)")
    return rows


# ---------------------------------------------------------------- instruments

@dataclass
class InstrumentRecord:
    isin: str
    name: str
    coupon: str
    first_issue: dt.date
    maturity: dt.date
    maturity_origin: str  # "annex-a" or "last-d10c-row"
    base_ref: str


@dataclass
class InstrumentReport:
    records: list[InstrumentRecord]
    annex_rows: int
    annex_unmatched: list[str]  # Annex A rows with no D10C gilt (8-month lag stocks, not in D10C)
    mismatches: list[str]  # D10C vs Annex A disagreements on first issue date or base RPI


def build_instruments(gilts: list[Gilt], annex: list[AnnexRow]) -> InstrumentReport:
    by_key = {(r.coupon, r.year): r for r in annex}
    used: set[tuple[Fraction, int]] = set()
    records: list[InstrumentRecord] = []
    mismatches: list[str] = []
    last_date = max(g.last[0] for g in gilts)
    for g in gilts:
        key = title_key(g.name)
        row = by_key.get(key)
        first_date, _, base = g.first
        if row is not None:
            used.add(key)
            if row.first_issue != first_date or row.base_rpi != base:
                mismatches.append(f"{g.isin} {g.name}: D10C first row {first_date} base {base}; "
                                  f"Annex A {row.first_issue} base {row.base_rpi}")
            maturity, origin = row.maturity, "annex-a"
            if g.last[0] != maturity and g.last[0] != last_date:
                mismatches.append(f"{g.isin} {g.name}: last D10C row {g.last[0]} != Annex A maturity {maturity}")
            if g.last[0] == last_date and maturity <= last_date:
                mismatches.append(f"{g.isin} {g.name}: D10C runs to {last_date} but Annex A maturity is {maturity}")
        else:
            if g.last[0] == last_date:
                mismatches.append(f"{g.isin} {g.name}: still live in D10C but absent from Annex A")
                continue
            maturity, origin = g.last[0], "last-d10c-row"
        records.append(InstrumentRecord(g.isin, g.name, coupon_percent(key[0]), first_date, maturity, origin, base))
    unmatched = [r.title for r in annex if (r.coupon, r.year) not in used]
    return InstrumentReport(sorted(records, key=lambda r: r.isin), len(annex), unmatched, mismatches)


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def instrument_toml(rec: InstrumentRecord) -> str:
    """data/instruments/<ISIN>.toml (SPEC §4.5)."""
    if rec.maturity_origin == "annex-a":
        mat = (f"# maturity_date = column « Maturity Date » of Annex A of the Information Memorandum "
               f"({IM_KEY}).")
    else:
        mat = ("# maturity_date = last day of the gilt in D10C (matured before the Information Memorandum "
               "of 10 March 2026: not in its Annex A).")
    lines = [
        "# Generated by iice.golden.dmo; do not edit by hand.",
        "# issue_date = dated_date = first row of the gilt in D10C (first issue date; the files received",
        "# give no separate dated date). base_reference_index = reference RPI of that row, as published",
        "# (5 decimals, January 1987 = 100); equal to the Base RPI of Annex A where the gilt is listed.",
        mat,
        f"id = {_toml_str(rec.isin)}",
        'family = "GILT_3M"',
        f"name = {_toml_str(rec.name)}",
        f"issue_date = {_toml_str(rec.first_issue.isoformat())}",
        f"dated_date = {_toml_str(rec.first_issue.isoformat())}",
        f"maturity_date = {_toml_str(rec.maturity.isoformat())}",
        f"coupon_percent = {_toml_str(rec.coupon)}",
        f"source = {_toml_str(D10C_KEY)}",
        "",
        "[[base_reference_index]]",
        f"base = {_toml_str(BASE)}",
        f"value = {_toml_str(rec.base_ref)}",
        f"source = {_toml_str(D10C_KEY)}",
    ]
    return "\n".join(lines) + "\n"


def load_annex(raw_dir: Path, annex_text: Path | None) -> list[AnnexRow]:
    text = annex_text.read_text(encoding="utf-8") if annex_text else extract_annex_a_text(raw_dir / INFMEM_FILE)
    return parse_annex_a(text)


def run_instruments(raw_dir: Path, out_dir: Path, annex_text: Path | None = None) -> int:
    gilts = parse_d10c(raw_dir / D10C_FILE)
    rep = build_instruments(gilts, load_annex(raw_dir, annex_text))
    out_dir.mkdir(parents=True, exist_ok=True)
    for rec in rep.records:
        (out_dir / f"{rec.isin}.toml").write_text(instrument_toml(rec), encoding="utf-8")
    origins = Counter(r.maturity_origin for r in rep.records)
    print(f"gilts in D10C: {len(gilts)}; instruments written: {len(rep.records)} "
          f"(maturity from Annex A: {origins['annex-a']}, from the last D10C row: {origins['last-d10c-row']})")
    print(f"Annex A rows: {rep.annex_rows}; not in D10C (no ISIN in the files received, excluded): "
          f"{rep.annex_unmatched}")
    print(f"D10C vs Annex A disagreements: {len(rep.mismatches)}")
    for m in rep.mismatches:
        print("  " + m)
    return 0 if not rep.mismatches else 1


# ---------------------------------------------------------------- golden

def _csv_text(header: list[str], rows: list[list[str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def d10c_golden(gilts: list[Gilt]) -> tuple[dict[int, list[list[str]]], dict[str, int], list[str]]:
    """Golden rows by calendar year, the accounting of the published cells, and the left-out ratio cells."""
    by_date: dict[dt.date, list[tuple[str, str, str]]] = {}
    frozen: dict[str, set[dt.date]] = {}
    for g in gilts:
        frozen[g.isin] = frozen_redemption_dates(g)
        for d, ratio, ref in g.rows:
            by_date.setdefault(d, []).append((g.isin, ratio, ref))
    years: dict[int, list[list[str]]] = {}
    ratio_rows = ref_rows = 0
    left_out: list[str] = []
    for d in sorted(by_date):
        cells = by_date[d]
        refs = {ref for _, _, ref in cells}
        if len(refs) != 1:
            raise ValueError(f"{d}: the gilts disagree on the reference RPI: {sorted(refs)}")
        out = years.setdefault(d.year, [])
        out.append([ISSUER, cells[0][0], d.isoformat(), "ref_index", cells[0][2], BASE, D10C_KEY])
        ref_rows += 1
        for isin, ratio, ref in cells:
            if d in frozen[isin]:
                left_out.append(f"{isin},{d.isoformat()},{ratio},{ref}")
                continue
            out.append([ISSUER, isin, d.isoformat(), "index_ratio", ratio, BASE, D10C_KEY])
            ratio_rows += 1
    cells_total = sum(len(g.rows) for g in gilts)
    return years, {"ratio_cells": cells_total, "ratio_rows": ratio_rows,
                   "ratio_cells_frozen_redemption_ratio": len(left_out), "reference_cells": cells_total,
                   "ref_rows": ref_rows, "reference_cells_duplicated_by_date": cells_total - ref_rows}, left_out


def prospectus_row(text: str, gilts: list[Gilt]) -> list[str]:
    """Golden row of the prospectus example, with the ISIN and the first issue date cross-checked."""
    flat = " ".join(text.split())
    isin = re.search(r"ISIN CODE (GB[0-9A-Z]{10})", flat)
    ex = re.search(r"The Index Ratio for (\d{1,2} [A-Za-z]+ \d{4}) is (\d\.\d{5})\.", flat)
    first = re.search(r"was first issued on (\d{1,2} [A-Za-z]+ \d{4})", flat)
    if not (isin and ex and first):
        raise ValueError("prospectus: ISIN, example ratio or first issue date not found")
    g = next((x for x in gilts if x.isin == isin.group(1)), None)
    if g is None:
        raise ValueError(f"prospectus ISIN {isin.group(1)} is not in D10C")
    if g.first[0] != long_date(first.group(1)):
        raise ValueError(f"prospectus first issue {first.group(1)} != D10C {g.first[0]}")
    return [ISSUER, g.isin, long_date(ex.group(1)).isoformat(), "index_ratio", ex.group(2), BASE, PROSPECTUS_KEY]


def extract_pdf_text(pdf: Path) -> str:
    try:
        import pypdf  # optional dependency
    except ImportError as e:  # pragma: no cover - environment dependent
        raise SystemExit("pypdf is required to read the PDF (pip install pypdf), or pass --prospectus-text") from e
    return "\n".join((p.extract_text() or "") for p in pypdf.PdfReader(str(pdf)).pages)


def read_sha256sums(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, name = line.split(None, 1)
            out[name.strip().lstrip("*")] = digest
    return out


def manifest_rows(raw_dir: Path) -> list[list[str]]:
    sums = read_sha256sums(raw_dir / "SHA256SUMS")
    rows = []
    for name, url in FILE_URLS.items():
        digest = sha256_file(raw_dir / name)
        if sums.get(name) != digest:
            raise ValueError(f"{name}: sha256 {digest} differs from SHA256SUMS ({sums.get(name)})")
        rows.append([ISSUER, name, url, RETRIEVED_ON, digest, LICENCE])
    return rows


def run_golden(raw_dir: Path, out_dir: Path, prospectus_text: Path | None = None,
               report: Path | None = None) -> int:
    gilts = parse_d10c(raw_dir / D10C_FILE)
    years, acc, left_out = d10c_golden(gilts)
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob("d10c_*.csv"):
        stale.unlink()
    written = 0
    for year, rows in sorted(years.items()):
        (out_dir / f"d10c_{year}.csv").write_text(_csv_text(GOLDEN_HEADER, rows), encoding="utf-8")
        written += len(rows)
    text = prospectus_text.read_text(encoding="utf-8") if prospectus_text else extract_pdf_text(raw_dir / PROSPECTUS_FILE)
    prow = prospectus_row(text, gilts)
    (out_dir / "prospectus_examples.csv").write_text(_csv_text(GOLDEN_HEADER, [prow]), encoding="utf-8")
    (out_dir / "manifest.csv").write_text(_csv_text(MANIFEST_HEADER, manifest_rows(raw_dir)), encoding="utf-8")
    nonempty = acc["ratio_cells"] + acc["reference_cells"]
    ok = written == acc["ratio_rows"] + acc["ref_rows"] and \
        written + acc["reference_cells_duplicated_by_date"] + acc["ratio_cells_frozen_redemption_ratio"] == nonempty
    print(f"D10C: gilts={len(gilts)}, non-empty cells={nonempty} (ratio {acc['ratio_cells']}, reference "
          f"{acc['reference_cells']}) -> d10c_<year>.csv x{len(years)}: rows written={written} (index_ratio "
          f"{acc['ratio_rows']}, ref_index {acc['ref_rows']}), left out: reference cells repeated for a date "
          f"already written={acc['reference_cells_duplicated_by_date']}, ratio cells of the final run of a "
          f"matured gilt (ratio frozen at the redemption-date ratio)={acc['ratio_cells_frozen_redemption_ratio']} "
          f"({'OK' if ok else 'MISMATCH'})")
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("isin,date,published_ratio,published_reference_rpi\n" + "\n".join(left_out) + "\n",
                          encoding="utf-8")
    print(f"prospectus example: {prow[1]} {prow[2]} index_ratio {prow[4]} ({PROSPECTUS_KEY}); "
          f"manifest: {len(FILE_URLS)} files")
    return 0 if ok else 1


# ---------------------------------------------------------------- ADR-0011 evidence

def _month_minus(d: dt.date, n: int) -> str:
    k = d.year * 12 + (d.month - 1) - n
    return f"{k // 12:04d}-{k % 12 + 1:02d}"


def raw_reference(d: dt.date, fix: dict[str, Fraction]) -> Fraction | None:
    """Unrounded reference RPI of D from the fixings: RPI(m-3) + (d-1)/D_m x (RPI(m-2) - RPI(m-3))."""
    h3 = fix.get(_month_minus(d, 3))
    if h3 is None:
        return None
    if d.day == 1:
        return h3
    h2 = fix.get(_month_minus(d, 2))
    if h2 is None:
        return None
    return h3 + Fraction(d.day - 1, calendar.monthrange(d.year, d.month)[1]) * (h2 - h3)


def ratio_inputs_report(gilts: list[Gilt], fix: dict[str, Fraction]) -> tuple[dict[str, int], list[str]]:
    """Each published ratio against R5(published ref / base) (rounded_ref) and R5(unrounded ref from the
    fixings / base) (raw_ref); the base is the published reference RPI of the first issue date."""
    counts = {"gilts": len(gilts), "index_ratio_rows": 0, "skipped_frozen_redemption_ratio": 0, "skipped_no_fixing": 0, "ref_equals_R5_raw": 0,
              "ref_differs_from_R5_raw": 0, "match_rounded_ref": 0, "match_raw_ref": 0, "match_both": 0,
              "match_none": 0, "readings_differ": 0, "readings_differ_rounded_ref_right": 0,
              "readings_differ_raw_ref_right": 0, "readings_differ_neither_right": 0}
    details: list[str] = []
    raw_cache: dict[dt.date, Fraction | None] = {}
    for g in gilts:
        base = Fraction(Decimal(g.first[2]))
        frozen = frozen_redemption_dates(g)
        for d, ratio, ref in g.rows:
            counts["index_ratio_rows"] += 1
            if d in frozen:
                counts["skipped_frozen_redemption_ratio"] += 1
                continue
            if d not in raw_cache:
                raw_cache[d] = raw_reference(d, fix)
            raw = raw_cache[d]
            if raw is None:
                counts["skipped_no_fixing"] += 1
                continue
            counts["ref_equals_R5_raw" if round5(raw) == Decimal(ref) else "ref_differs_from_R5_raw"] += 1
            a = round5(Fraction(Decimal(ref)) / base)
            b = round5(raw / base)
            exp = Decimal(ratio)
            ma, mb = a == exp, b == exp
            counts["match_rounded_ref"] += ma
            counts["match_raw_ref"] += mb
            counts["match_both"] += ma and mb
            counts["match_none"] += not ma and not mb
            if a != b:
                counts["readings_differ"] += 1
                counts["readings_differ_rounded_ref_right"] += ma
                counts["readings_differ_raw_ref_right"] += mb
                counts["readings_differ_neither_right"] += not ma and not mb
                details.append(f"{g.isin} {d}: published ratio={ratio} rounded_ref={a} raw_ref={b} ref_pub={ref} "
                               f"ref_raw={Decimal(raw.numerator) / Decimal(raw.denominator):.10f} base={g.first[2]}")
    return counts, details


def verdict(counts: dict[str, int]) -> str:
    n = counts["readings_differ"]
    if n == 0:
        return "INDETERMINATE: the two readings give the same ratio on every row"
    if counts["readings_differ_rounded_ref_right"] == n:
        return f"rounded_ref: right on all {n} rows where the readings differ, raw_ref wrong on all of them"
    if counts["readings_differ_raw_ref_right"] == n:
        return f"raw_ref: right on all {n} rows where the readings differ, rounded_ref wrong on all of them"
    return (f"MIXED: rounded_ref right on {counts['readings_differ_rounded_ref_right']}, raw_ref right on "
            f"{counts['readings_differ_raw_ref_right']}, neither on {counts['readings_differ_neither_right']} "
            f"of {n} rows where the readings differ")


def render_report(counts: dict[str, int], details: list[str], shown: int = 10) -> str:
    lines = ["ratio_inputs discrimination, UK gilts with a 3-month lag, DMO report D10C vs UKRPI fixings (ONS CHAW)",
             "rounded_ref: ratio = R5(published reference RPI / base RPI)",
             "raw_ref    : ratio = R5(unrounded reference RPI from the fixings / base RPI)",
             "R5 = nearest 5th decimal, ties up; base RPI = published reference RPI of the first issue date", ""]
    lines += [f"{k} = {v}" for k, v in counts.items()]
    lines += ["", f"verdict: {verdict(counts)}", "", f"rows where the readings differ ({len(details)}), first {shown}:"]
    lines += details[:shown] or ["(none)"]
    return "\n".join(lines) + "\n"


def run_ratio_inputs(raw_dir: Path, data: Path, report: Path | None) -> int:
    from iice.ingest.common import read_fixings

    fix = {f.ref_month: Fraction(Decimal(f.value)) for f in read_fixings(data / "fixings" / "UKRPI.csv")
           if f.revision == 0 and f.base == BASE}
    counts, details = ratio_inputs_report(parse_d10c(raw_dir / D10C_FILE), fix)
    text = render_report(counts, details)
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(text + "\n".join(details) + "\n", encoding="utf-8")
    sys.stdout.write(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("instruments", "golden", "ratio-inputs"):
        s = sub.add_parser(name)
        s.add_argument("--raw", default=str(root / "data" / "raw" / "dmo"))
        if name == "instruments":
            s.add_argument("--out", default=str(root / "data" / "instruments"))
            s.add_argument("--annex-a-text", default=None, help="stored text of Annex A instead of the PDF")
        elif name == "golden":
            s.add_argument("--out", default=str(root / "data" / "golden" / "dmo"))
            s.add_argument("--prospectus-text", default=None, help="stored prospectus text instead of the PDF")
            s.add_argument("--report", default=None, help="write the left-out ratio cells to this CSV")
        else:
            s.add_argument("--data", default=str(root / "data"))
            s.add_argument("--report", default=None, help="also write the full report to this file")
    a = p.parse_args(argv)
    raw = Path(a.raw)
    if a.cmd == "instruments":
        return run_instruments(raw, Path(a.out), Path(a.annex_a_text) if a.annex_a_text else None)
    if a.cmd == "golden":
        return run_golden(raw, Path(a.out), Path(a.prospectus_text) if a.prospectus_text else None,
                          Path(a.report) if a.report else None)
    return run_ratio_inputs(raw, Path(a.data), Path(a.report) if a.report else None)


if __name__ == "__main__":
    sys.exit(main())
