"""MoF golden files of the JGBi (Japanese 10-year inflation-indexed bonds).

Source page: https://www.mof.go.jp/english/policy/jgbs/topics/bond/10year_inflation/coefficient.htm. It
links one Excel file per period, Ekeisuu<YYYYMMDD>.xls, « Ref Indices and Indexation Coefficients from
<date> to <date> » (2023-05-10 to 2027-01-10 on 2026-12-01). The files are served without any key; they
are provisional figures « offered for your information only ».

Layout of the single sheet of each file (real XLS, read with xlrd; checked on the 44 files):
  A1      title
  row 3   B « Ref Index », C « Indexation Coefficient » (absent from some files)
  row 4   C.. « Issue No.NN » (the issues alive in the period; 10 or 12 columns)
  row 5   C.. « （Reference CPI: 99.8） » : the base reference of the issue, ONE decimal, in base 2015 for the
          issues 22-26 and in base 2020 for the issues 27-31 (mof-coef, mof-notice-77 art. 2)
  rows 6.. A = date (Excel serial), B = Ref Index (3 decimals), C.. = coefficient (empty when the issue
          is not alive), 5 decimals (3 decimals for the issues 17-20)
  last    the note « These figures are offered for your information only ... » (absent from some files)
The files carry no identifier, maturity or coupon: those come from the MoF auction pages (TERMS below).

Base of a published figure: 2020=100 up to 2026-09-10 and 2025=100 from 2026-09-11 for the
coefficients (mof-notice-77 art. 2). 2026-09-10 is the last day of the August file and the first of the
September file; the first prints the Ref Index in base 2020 (113.1), the second in base 2025 (101.7, « Ref
Index for the 10 th Sep 2026 (2025-base) », mof-coef note 1): the golden holds both rows, each with its
base. The coefficients of that day agree in the two files (base 2020).

Left out of the golden, counted and printed:
  - the issues 17 to 21: their coefficients are not reproduced by the current chain (`ratio-inputs`: 2,627 cells);
  - every cell of an issue without instrument (none for the issues 22-31).

Identifiers: a JGBi is identified by its MoF issue number, JGBI-<NNN> (the MoF pages carry no ISIN, ADR-0016).
Only the issues listed in TERMS have an instrument and golden rows; every other cell is counted and printed.
`--ids` replaces the default table by a CSV (issue,isin,source_key).

Usage:
    python -m iice.golden.mof fetch --out data/raw/mof
    python -m iice.golden.mof instruments --raw data/raw/mof --out data/instruments
    python -m iice.golden.mof golden --raw data/raw/mof --out data/golden/mof
    python -m iice.golden.mof ratio-inputs     (ADR-0011 evidence, needs data/fixings/JPCPI_XFF.csv)
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import re
import sys
import time
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from iice.golden import retrieval
from iice.ingest.common import download, repo_root, sha256_file, today, writer_lock

ISSUER = "MOF"
BASE_URL = "https://www.mof.go.jp/english/policy/jgbs/topics/bond/10year_inflation/"
PAGE_URL = BASE_URL + "coefficient.htm"
INDEX_URL = BASE_URL + "index.htm"
NOTICE_URL = "https://www.mof.go.jp/jgbs/reference/laws/KO-20040218-0077-14.pdf"
NOTICE_FILE = "KO-20040218-0077-14.pdf"
LICENCE = "PDL-1.0"  # docs/DATA_LICENCES.md
SOURCE_KEY = "mof-coef"
SWITCH_2025 = dt.date(2026, 9, 11)  # first day in base 2025 (mof-notice-77 art. 2)
FIRST_GOLDEN_ISSUE = 22  # issues 17-21 are not reproduced by the current chain
GOLDEN_HEADER = ["issuer", "instrument_id", "date", "quantity", "expected", "base", "source_key"]
MANIFEST_HEADER = ["issuer", "file", "url", "retrieved_on", "sha256", "licence"]
_LINK = re.compile(r'href="\./(Ekeisuu\d{8}\.xls)"')
_ISSUE = re.compile(r"Issue No\.(\d+)")
_REFCPI = re.compile(r"Reference CPI:\s*([0-9.]+)")


def base_of(day: dt.date) -> str:
    return "2025=100" if day >= SWITCH_2025 else "2020=100"


def ref_base_of(day: dt.date, period_first: dt.date) -> str:
    """Base of the Ref Index cell. On 2026-09-10 the file that ends on that day prints base 2020 and the
    one that starts on it prints base 2025 (mof-coef note 1); every other day follows `base_of`."""
    if day == SWITCH_2025 - dt.timedelta(days=1):
        return "2025=100" if period_first == day else "2020=100"
    return base_of(day)


def excel_date(serial: float) -> dt.date:
    return dt.date(1899, 12, 30) + dt.timedelta(days=int(serial))


def number_string(value: object, where: str) -> str:
    """A published number as the shortest decimal string; at most 5 decimals, else an error."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{where}: non-numeric cell {value!r}")
    d = Decimal(repr(value))
    if d != d.quantize(Decimal("0.00001")):
        raise ValueError(f"{where}: {value!r} has more than 5 decimals")
    return str(d)


@dataclass
class Period:
    name: str  # file name
    first: dt.date
    last: dt.date
    issues: list[int]  # issue numbers, column order
    reference_cpi: dict[int, str]  # issue -> base reference as printed (1 decimal)
    rows: list[tuple[dt.date, str, list[str | None]]]  # date, Ref Index, coefficient per issue
    cells: int = 0  # non-empty data cells (Ref Index + coefficients)


def parse_period(path: Path) -> Period:
    import xlrd  # ingest extra

    wb = xlrd.open_workbook(str(path))
    if wb.nsheets != 1:
        raise ValueError(f"{path.name}: {wb.nsheets} sheets, expected 1")
    s = wb.sheet_by_index(0)
    if s.nrows < 8 or s.ncols < 3:
        raise ValueError(f"{path.name}: sheet too small ({s.nrows}x{s.ncols})")
    if "Ref Index" not in str(s.cell_value(2, 1)):
        raise ValueError(f"{path.name}: unexpected row 3 {s.row_values(2)[:3]}")
    cols: list[tuple[int, int]] = []
    ref_cpi: dict[int, str] = {}
    for c in range(2, s.ncols):
        label = str(s.cell_value(3, c))
        if not label:
            continue
        m = _ISSUE.search(label)
        r = _REFCPI.search(str(s.cell_value(4, c)))
        if not m or not r:
            raise ValueError(f"{path.name}: column {c}: {label!r} / {s.cell_value(4, c)!r}")
        cols.append((c, int(m.group(1))))
        ref_cpi[int(m.group(1))] = r.group(1)
    rows: list[tuple[dt.date, str, list[str | None]]] = []
    cells = 0
    r = 5
    while r < s.nrows and isinstance(s.cell_value(r, 0), float):
        day = excel_date(s.cell_value(r, 0))
        where = f"{path.name} {day}"
        ref = number_string(s.cell_value(r, 1), where + " Ref Index")
        coefs: list[str | None] = []
        for c, issue in cols:
            v = s.cell_value(r, c)
            if v == "":
                coefs.append(None)
            else:
                coefs.append(number_string(v, f"{where} issue {issue}"))
                cells += 1
        for c in range(2, s.ncols):
            if c not in {x for x, _ in cols} and s.cell_value(r, c) != "":
                raise ValueError(f"{where}: value outside the issue columns at column {c}")
        rows.append((day, ref, coefs))
        cells += 1
        r += 1
    if not rows or (r < s.nrows and "offered for your information only" not in str(s.cell_value(r, 0))):
        raise ValueError(f"{path.name}: data rows end on an unexpected row {r + 1}")
    days = [d for d, _, _ in rows]
    if any((b - a).days != 1 for a, b in zip(days, days[1:])):
        raise ValueError(f"{path.name}: dates are not consecutive")
    return Period(path.name, days[0], days[-1], [i for _, i in cols], ref_cpi, rows, cells)


def load_periods(raw_dir: Path) -> list[Period]:
    files = sorted(raw_dir.glob("Ekeisuu*.xls"))
    if not files:
        raise FileNotFoundError(f"no Ekeisuu*.xls in {raw_dir}; run `python -m iice.golden.mof fetch`")
    periods = [parse_period(f) for f in files]
    # one value per (date, issue): consecutive files share their boundary day and must agree on it
    seen: dict[tuple[dt.date, int], str] = {}
    refs: dict[tuple[dt.date, str], str] = {}
    for p in periods:
        for day, ref, coefs in p.rows:
            key = (day, ref_base_of(day, p.first))
            if refs.setdefault(key, ref) != ref:
                raise ValueError(f"{p.name}: Ref Index of {day} ({key[1]}) differs between two files ({refs[key]} vs {ref})")
            for i, v in zip(p.issues, coefs):
                if v is not None and seen.setdefault((day, i), v) != v:
                    raise ValueError(f"{p.name}: coefficient of issue {i} on {day} differs between two files")
    return periods


def _text(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace")


def _period_records(path: Path) -> list:
    p = parse_period(path)
    return [(p.issues, p.reference_cpi)] + p.rows


def _complete_page(path: Path) -> list[str]:
    text = _text(path)
    return [text] if "</html>" in text.lower() else []


def fetch(out: Path, manifest: Path | None = None) -> list[str]:
    """Download the pages and periods into `out`; `manifest` (the golden manifest) gives the day of a
    kept file (iice.golden.retrieval)."""
    out.mkdir(parents=True, exist_ok=True)
    # The page lists the periods still offered: its link count may fall, so it is not compared.
    page = download(PAGE_URL, out / "coefficient.htm", lambda p: sorted(set(_LINK.findall(_text(p)))),
                    shrink_ok=True).decode("utf-8", errors="replace")
    time.sleep(1.2)
    download(INDEX_URL, out / "index.htm", _complete_page, shrink_ok=True)
    names = sorted(set(_LINK.findall(page)))
    for n in names:
        time.sleep(1.2)
        with writer_lock(out):  # through the record: see retrieval.record_download
            data = download(BASE_URL + n, out / n, _period_records)
            retrieval.record_download(out, n, out / n, data, today(), manifest)
    time.sleep(1.2)
    download(NOTICE_URL, out / NOTICE_FILE, lambda p: [p.read_bytes()] if p.read_bytes().startswith(b"%PDF") else [])
    return [f"files: {len(names)}  ({names[0]} .. {names[-1]})"] + report_lines(load_periods(out))


def report_lines(periods: list[Period]) -> list[str]:
    issues = sorted({i for p in periods for i in p.issues})
    cpi = {i: next(p.reference_cpi[i] for p in periods if i in p.reference_cpi) for i in issues}
    for p in periods:
        for i, v in p.reference_cpi.items():
            if cpi[i] != v:
                raise ValueError(f"{p.name}: Reference CPI of issue {i} changes ({cpi[i]} -> {v})")
    return [
        f"period: {periods[0].first} .. {periods[-1].last}; {len(periods)} files; "
        f"{sum(len(p.rows) for p in periods)} daily rows (boundary days repeated)",
        "issues: " + ", ".join(f"{i} (ref CPI {cpi[i]})" for i in issues),
    ]


# ------------------------------------------------------------------ ISINs, golden

@dataclass
class IsinTable:
    by_issue: dict[int, tuple[str, str]] = field(default_factory=dict)  # issue -> (isin, source key)


def load_isins(raw_dir: Path, ids: Path | None = None) -> IsinTable:
    path = ids or raw_dir / "isins.csv"
    t = IsinTable({i: (instrument_id(i), "mof-coef") for i in TERMS})
    if not path.exists():
        return t
    t = IsinTable()
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        if rd.fieldnames != ["issue", "isin", "source_key"]:
            raise ValueError(f"{path}: header {rd.fieldnames}")
        for r in rd:
            if int(r["issue"]) in t.by_issue:
                raise ValueError(f"{path}: duplicate issue {r['issue']}")
            t.by_issue[int(r["issue"])] = (r["isin"], r["source_key"])
    return t


def fixed(value: str, decimals: int) -> str:
    """The published figure written with the engine's number of decimals (« 1.036 » -> « 1.03600 »)."""
    d = Decimal(value)
    q = d.quantize(Decimal(1).scaleb(-decimals))
    if q != d:
        raise ValueError(f"{value} has more than {decimals} decimals")
    return str(q)


def golden_rows(periods: list[Period], isins: IsinTable) -> tuple[list[list[str]], dict[str, int]]:
    """Golden rows (each date once: boundary days are shared by two files) and the counts of cells left out."""
    out: list[list[str]] = []
    skipped = {"issue_before_22": 0, "issue_without_instrument": 0, "ref_index_no_live_issue_with_isin": 0}
    done: set[tuple[dt.date, str]] = set()
    for p in periods:
        for day, ref, coefs in p.rows:
            alive = [(i, v) for i, v in zip(p.issues, coefs) if v is not None]
            live = [i for i, _ in alive if i >= FIRST_GOLDEN_ISSUE and i in isins.by_issue]
            rbase = ref_base_of(day, p.first)
            if (day, "ref_index " + rbase) not in done:
                if live:
                    out.append([ISSUER, isins.by_issue[live[0]][0], day.isoformat(), "ref_index", fixed(ref, 3), rbase, SOURCE_KEY])
                    done.add((day, "ref_index " + rbase))
                else:
                    skipped["ref_index_no_live_issue_with_isin"] += 1
            for i, v in alive:
                if (day, str(i)) in done:
                    continue
                done.add((day, str(i)))
                if i < FIRST_GOLDEN_ISSUE:
                    skipped["issue_before_22"] += 1
                elif i not in isins.by_issue:
                    skipped["issue_without_instrument"] += 1
                else:
                    out.append([ISSUER, isins.by_issue[i][0], day.isoformat(), "index_ratio", fixed(v, 5), base_of(day), SOURCE_KEY])
    return out, skipped


def unknown_issues(periods: list[Period], isins: IsinTable) -> list[int]:
    """Issues from 22 on with a published coefficient and no instrument (a JGBi issued since the
    instrument definitions were written), sorted. `golden_rows` leaves their cells out."""
    return sorted({i for p in periods for _, _, coefs in p.rows for i, v in zip(p.issues, coefs)
                   if v is not None and i >= FIRST_GOLDEN_ISSUE and i not in isins.by_issue})


# ------------------------------------------------------------------ evidence: recompute the published figures

REFERENCE_CPI = {  # printed « Reference CPI » of each issue: (value, base of the value)
    22: ("99.8", "2015=100"), 23: ("100.7", "2015=100"), 24: ("101.4", "2015=100"), 25: ("102.2", "2015=100"),
    26: ("101.1", "2015=100"), 27: ("100.0", "2020=100"), 28: ("104.1", "2020=100"), 29: ("106.4", "2020=100"),
    30: ("109.6", "2020=100"), 31: ("112.2", "2020=100"),
}


def _half_up(x: Fraction, decimals: int) -> Fraction:
    n = x * 10 ** decimals
    fl = n.numerator // n.denominator
    return Fraction(fl + (1 if n - fl >= Fraction(1, 2) else 0), 10 ** decimals)


def _month_add(y: int, m: int, k: int) -> tuple[int, int]:
    t = y * 12 + m - 1 + k
    return t // 12, t % 12 + 1


class Recompute:
    """Ref Index and coefficient from the JPCPI_XFF fixings, with the rules of mof-coef and mof-notice-77
    (3 dp and 5 dp half up, interpolation between the 10ths, base chain 2015 -> 2020 -> 2025 through the
    Ref Index of 10 September 2021 and 2026 without intermediate rounding)."""

    def __init__(self, fixings_csv: Path):
        self.cpi: dict[tuple[str, str], Fraction] = {}
        with open(fixings_csv, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["index_id"] == "JPCPI_XFF" and r["revision"] == "0":
                    self.cpi[(r["base"], r["ref_month"])] = Fraction(Decimal(r["value"]))

    def _c(self, base: str, y: int, m: int) -> Fraction:
        return self.cpi[(base, f"{y}-{m:02d}")]

    def _r10(self, base: str, y: int, m: int) -> Fraction:
        return self._c(base, *_month_add(y, m, -3))

    def ref(self, day: dt.date, base: str, rounded: bool = True) -> Fraction:
        y, m, n = day.year, day.month, day.day
        if n == 10:
            v = self._r10(base, y, m)
        elif n > 10:
            y2, m2 = _month_add(y, m, 1)
            a, c = self._r10(base, y, m), self._r10(base, y2, m2)
            v = a + (c - a) * (n - 10) / (dt.date(y2, m2, 10) - dt.date(y, m, 10)).days
        else:
            y0, m0 = _month_add(y, m, -1)
            a, c = self._r10(base, y0, m0), self._r10(base, y, m)
            v = a + (c - a) * (day - dt.date(y0, m0, 10)).days / (dt.date(y, m, 10) - dt.date(y0, m0, 10)).days
        return _half_up(v, 3) if rounded else v

    def base_reference(self, issue: int, base: str) -> Fraction:
        value, own = REFERENCE_CPI[issue]
        v = Fraction(Decimal(value))
        if own == "2015=100" and base != "2015=100":
            v = v * self._c("2020=100", 2021, 6) / self._c("2015=100", 2021, 6)
        if base == "2025=100":
            v = v * self._c("2025=100", 2026, 6) / self._c("2020=100", 2026, 6)
        return v


def ratio_inputs_report(raw_dir: Path, fixings_csv: Path) -> tuple[dict[str, int], list[str]]:
    rc = Recompute(fixings_csv)
    counts = {"ref_cells": 0, "ref_ok": 0, "coef_cells": 0, "coef_rounded_ok": 0, "coef_raw_ok": 0,
              "issues_before_22_left_out": 0}
    bad: list[str] = []
    seen: set[tuple[dt.date, str, str]] = set()
    for p in load_periods(raw_dir):
        for day, ref, coefs in p.rows:
            rbase = ref_base_of(day, p.first)
            if (day, rbase, "ref") not in seen:
                seen.add((day, rbase, "ref"))
                counts["ref_cells"] += 1
                if rc.ref(day, rbase) == Fraction(Decimal(ref)):
                    counts["ref_ok"] += 1
                else:
                    bad.append(f"ref_index {day} {rbase}: published {ref}, recomputed {float(rc.ref(day, rbase))}")
            base = base_of(day)
            for i, v in zip(p.issues, coefs):
                if v is None or (day, base, str(i)) in seen:
                    continue
                seen.add((day, base, str(i)))
                if i < FIRST_GOLDEN_ISSUE:
                    counts["issues_before_22_left_out"] += 1
                    continue
                b = rc.base_reference(i, base)
                pub = Fraction(Decimal(v))
                counts["coef_cells"] += 1
                ok_r = _half_up(rc.ref(day, base) / b, 5) == pub
                ok_w = _half_up(rc.ref(day, base, rounded=False) / b, 5) == pub
                counts["coef_rounded_ok"] += ok_r
                counts["coef_raw_ok"] += ok_w
                if not ok_r:
                    bad.append(f"coefficient issue {i} {day}: published {v}, recomputed {float(rc.ref(day, base) / b):.7f}")
    return counts, bad


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def _need_isins(periods: list[Period], raw_dir: Path, ids: Path | None = None) -> IsinTable | None:
    isins = load_isins(raw_dir, ids)
    return isins


def run_golden(out_dir: Path, raw_dir: Path, ids: Path | None = None) -> int:
    periods = load_periods(raw_dir)
    isins = _need_isins(periods, raw_dir, ids)
    if isins is None:
        return 2
    rows, skipped = golden_rows(periods, isins)
    # A period the page no longer links stays in raw_dir: it keeps the day it was last retrieved.
    date = retrieval.dates(raw_dir, out_dir / "manifest.csv")
    shas = [sha256_file(raw_dir / p.name) for p in periods]
    manifest = [[ISSUER, p.name, BASE_URL + p.name, date(p.name, h), h, LICENCE] for p, h in zip(periods, shas)]
    _write_csv(out_dir / "ekeisuu_2023_2027.csv", GOLDEN_HEADER, rows)
    _write_csv(out_dir / "manifest.csv", MANIFEST_HEADER, manifest)
    print(f"golden rows written: {len(rows)}; left out: {skipped}")
    return 0


# Terms of the issues: issue date of the FIRST issue (the dated date), maturity, nominal coupon, source key.
# Issues 22-26: notice of the Minister of Finance announcing the terms of the first issue
# (data/raw/mof/kokuji/KO-*.pdf, keys mof-notice-<issue>); issues 27-31: MoF auction result page
# (data/raw/mof/auctions/eresul<auction date>.htm, keys mof-auction-<issue>).
TERMS = {  # issue -> (issue date, maturity, coupon %, source key)
    22: ("2017-04-13", "2027-03-10", "0.1", "mof-notice-22"),
    23: ("2018-05-11", "2028-03-10", "0.1", "mof-notice-23"),
    24: ("2019-05-13", "2029-03-10", "0.1", "mof-notice-24"),
    25: ("2020-08-07", "2030-03-10", "0.2", "mof-notice-25"),
    26: ("2022-02-09", "2031-03-10", "0.005", "mof-notice-26"),
    27: ("2023-02-10", "2032-03-10", "0.005", "mof-auction-27"),
    28: ("2023-05-24", "2033-03-10", "0.005", "mof-auction-28"),
    29: ("2024-05-21", "2034-03-10", "0.005", "mof-auction-29"),
    30: ("2025-05-23", "2035-03-10", "0.005", "mof-auction-30"),
    31: ("2026-05-07", "2036-03-10", "0.6", "mof-auction-31"),
}


def instrument_id(issue: int) -> str:
    return f"JGBI-{issue:03d}"


def instrument_toml(issue: int) -> str:
    issued, maturity, coupon, src = TERMS[issue]
    value, base = REFERENCE_CPI[issue]
    return (
        "# Generated by iice.golden.mof from the MoF notice or auction result page (terms) and the Ekeisuu files\n"
        "# (base reference = « Reference CPI », one decimal, in the base printed by the MoF).\n"
        f'id = "{instrument_id(issue)}"\nfamily = "JGBI"\n'
        f'name = "JGBi No.{issue} {coupon}% {maturity}"\n'
        f'dated_date = "{issued}"\nmaturity_date = "{maturity}"\ncoupon_percent = "{coupon}"\n'
        f'source = "{src}"\n\n[[base_reference_index]]\nbase = "{base}"\nvalue = "{value}"\nsource = "mof-coef"\n'
    )


def run_instruments(out_dir: Path, raw_dir: Path) -> int:
    periods = load_periods(raw_dir)
    alive = sorted({i for p in periods for i in p.issues if i >= FIRST_GOLDEN_ISSUE})
    out_dir.mkdir(parents=True, exist_ok=True)
    for i in sorted(TERMS):
        (out_dir / f"{instrument_id(i)}.toml").write_text(instrument_toml(i), encoding="utf-8")
    print(f"issues alive 22-31: {len(alive)}; instruments written: {len(TERMS)} {sorted(TERMS)}; "
          f"without terms (no instrument): {[i for i in alive if i not in TERMS]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    pf = sub.add_parser("fetch", help="download the MoF page, the Ekeisuu files and the notice")
    pf.add_argument("--out", default=str(root / "data" / "raw" / "mof"))
    pf.add_argument("--manifest", default=str(root / "data" / "golden" / "mof" / "manifest.csv"),
                    help="golden manifest that dates the stored files")
    for name, default in (("instruments", "instruments"), ("golden", "golden/mof")):
        sp = sub.add_parser(name)
        sp.add_argument("--raw", default=str(root / "data" / "raw" / "mof"))
        sp.add_argument("--out", default=str(root / "data" / default))
        sp.add_argument("--ids", default=None, help="issue,isin,source_key CSV (default: <raw>/isins.csv)")
    pr = sub.add_parser("ratio-inputs", help="recompute every published figure from the fixings")
    pr.add_argument("--raw", default=str(root / "data" / "raw" / "mof"))
    pr.add_argument("--fixings", default=str(root / "data" / "fixings" / "JPCPI_XFF.csv"))
    a = p.parse_args(argv)
    if a.cmd == "ratio-inputs":
        counts, bad = ratio_inputs_report(Path(a.raw), Path(a.fixings))
        print(counts)
        print(f"coefficients of the issues 22-31: rounded Ref {counts['coef_rounded_ok']}/{counts['coef_cells']}, "
              f"un-rounded Ref {counts['coef_raw_ok']}/{counts['coef_cells']}")
        print("\n".join(bad))
        return 0 if counts["coef_rounded_ok"] == counts["coef_cells"] else 1
    if a.cmd == "fetch":
        print("\n".join(fetch(Path(a.out), Path(a.manifest))))
        return 0
    if a.cmd == "instruments":
        return run_instruments(Path(a.out), Path(a.raw))
    return run_golden(Path(a.out), Path(a.raw), Path(a.ids) if a.ids else None)


if __name__ == "__main__":
    sys.exit(main())
