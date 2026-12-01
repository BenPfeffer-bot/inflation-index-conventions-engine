"""AFT golden files and instruments of the OATi (OATs indexed on the French CPI excluding tobacco).

Source page: https://www.aft.gouv.fr/en/oatis-key-figures (consulted 2026-12-01). The site refuses
automated clients, so this module never downloads: the files were saved by hand from the page into
data/raw/aft-oati/ and are parsed offline.

  2026-11_coef_oati-janvier27.xls  XLSX content despite the .xls name (opened through io.BytesIO),
                                   sheet Coeff_FR, the 5 OATis alive on 2026-12-01, daily rows
                                   1998-07-25 .. 2027-01-01, references restated in base 2025.
  coef_oati_histo_1998_2016.xls    real XLS (xlrd), sheet Coeff_FR, 7 bonds (one BTANi), daily rows
                                   1998-07-25 .. 2016-03-01, base 1998.

Coeff_FR layout, as observed in both files (A1:A9 and B1:B9 are merged labels; B1 ends with the
base of the reference column, "base 2025" or "base 1998"):
  row 2   "OATi" / "BTANi" per bond column (C..)
  row 3   coupon rate (fraction, format 0.00%)
  row 4   maturity date
  row 6   dated date (date de jouissance of the first issue)
  row 8   référence de base, in the base of the file (format 0.00000)
  rows 10.. A = date, B = daily inflation reference, C.. = indexation coefficient (empty when the
          bond is not alive)
Every number has at most 5 decimals (checked), so the 0.00000 display string is exact.

Golden rows (data/golden/aft-oati/):
  coef_oati_janvier_2027.csv     current file, dates >= 2026-03-02 (first coefficients computed in
                                 base 2025, aft-oati-rebase-2026); earlier rows are restated or
                                 base-2015 values whose référence de base is not published.
  coef_oati_histo_1998_2016.csv  historical file, base 1998, every date.
ref_index: one row per date with a live bond that has an ISIN; index_ratio: every non-empty cell of
a bond with an ISIN. Cells left out are counted by reason and printed.

ISINs are not in the files: they come from the ECB list of eligible marketable assets, matched on
(maturity date, coupon), each pair unique in the list. Bonds absent from the list get no ISIN and
no instrument: they are excluded and counted, never guessed.

Usage:
    python -m iice.golden.aft_oati instruments --out data/instruments
    python -m iice.golden.aft_oati golden --out data/golden/aft-oati
    python -m iice.golden.aft_oati ratio-inputs     (ADR-0011 evidence, needs data/fixings/FRCPI_XT.csv)
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from iice.ingest.common import repo_root, sha256_file

ISSUER = "AFT"
PAGE_URL = "https://www.aft.gouv.fr/en/oatis-key-figures"
RETRIEVED_ON = "2026-12-01"
LICENCE = "UNVERIFIED"  # no licence statement found on the page
SWITCH_2025 = dt.date(2026, 3, 2)  # first coefficient computed in base 2025 (aft-oati-rebase-2026)


@dataclass(frozen=True)
class FileSpec:
    name: str  # file name in data/raw/aft-oati
    source_key: str
    base: str  # base of the reference column and of the référence de base (row 8)
    golden_csv: str
    golden_from: dt.date | None  # first date written as golden, None = every date


CURRENT = FileSpec("2026-11_coef_oati-janvier27.xls", "aft-oati-coef", "2025=100",
                   "coef_oati_janvier_2027.csv", SWITCH_2025)
HISTO = FileSpec("coef_oati_histo_1998_2016.xls", "aft-oati-histo", "1998=100",
                 "coef_oati_histo_1998_2016.csv", None)
FILES = (CURRENT, HISTO)

# (maturity, coupon %) -> (ISIN, source key). ecb-eligible-assets: ea_csv_261130 (data/sources/
# oatei.toml), issuer "Central government: French Republic"; each pair is unique in that list.
ISINS = {
    ("2028-03-01", "0.10"): ("FR0013238268", "ecb-eligible-assets"),
    ("2029-07-25", "3.40"): ("FR0000186413", "ecb-eligible-assets"),
    ("2032-03-01", "0.10"): ("FR0014003N51", "ecb-eligible-assets"),
    ("2036-03-01", "0.10"): ("FR0013524014", "ecb-eligible-assets"),
    ("2039-03-01", "0.55"): ("FR001400IKW5", "ecb-eligible-assets"),
}
# Bonds matured before 2026-11-30, found in the archived ECB list ea_csv_230301
# (ecb-eligible-assets-2023-03-01, data/sources/oati.toml), same matching rule.
ARCHIVED_ISINS = {
    ("2023-07-25", "2.10"): ("FR0010585901", "ecb-eligible-assets-2023-03-01"),
    ("2025-03-01", "0.10"): ("FR0012558310", "ecb-eligible-assets-2023-03-01"),
}
USE_ARCHIVED_ISINS = True


def isin_table() -> dict[tuple[str, str], tuple[str, str]]:
    return {**ISINS, **ARCHIVED_ISINS} if USE_ARCHIVED_ISINS else dict(ISINS)


GOLDEN_HEADER = ["issuer", "instrument_id", "date", "quantity", "expected", "base", "source_key"]
MANIFEST_HEADER = ["issuer", "file", "url", "retrieved_on", "sha256", "licence"]
_Q5 = Decimal("0.00001")
_NUMBER_FORMATS = ("0.00000", "General")


@dataclass
class Bond:
    col: int  # 0-based column
    kind: str  # "OATi" or "BTANi"
    coupon: str  # percent, 2 decimals
    maturity: dt.date
    dated: dt.date
    base_ref: str
    isin: str | None
    isin_source: str | None


@dataclass
class CoefFile:
    spec: FileSpec
    bonds: list[Bond]
    rows: list[tuple[dt.date, str, list[str | None]]]  # date, reference, coefficient per bond
    nonempty_cells: int  # reference + coefficient cells of the daily rows
    stray_cells: list[tuple[int, int, object]] = field(default_factory=list)  # outside bond columns


def five_decimals(value: object, number_format: str, where: str) -> str:
    """Published number as a 5-decimal string; refuses a value the display would round."""
    if number_format not in _NUMBER_FORMATS:
        raise ValueError(f"{where}: unexpected number format {number_format!r}")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{where}: non-numeric cell {value!r}")
    d = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    q = d.quantize(_Q5)
    if q != d:
        raise ValueError(f"{where}: {value!r} has more than 5 decimals")
    return str(q)


def coupon_percent(rate: object, number_format: str, where: str) -> str:
    if number_format != "0.00%" or isinstance(rate, bool) or not isinstance(rate, (int, float)):
        raise ValueError(f"{where}: coupon {rate!r} ({number_format})")
    pct = Decimal(repr(rate)) * 100
    out = pct.quantize(Decimal("0.01"))
    if out != pct:
        raise ValueError(f"{where}: coupon {rate!r} has more than 2 decimals in %")
    return str(out)


class _Grid:
    """Uniform 0-based (value, number_format) access to an XLSX or XLS sheet; dates as dt.date."""

    def __init__(self, path: Path):
        data = path.read_bytes()
        # The extension is not trusted (the current file is XLSX named .xls): sniff the content.
        if data[:4] == b"PK\x03\x04":
            kind = "xlsx"
        elif data[:8] == bytes.fromhex("d0cf11e0a1b11ae1"):
            kind = "xls"
        else:
            raise ValueError(f"{path.name}: neither XLSX (zip) nor XLS (OLE2) content")
        if kind == "xlsx":
            import openpyxl  # optional dependency (extra `ingest`)

            ws = openpyxl.load_workbook(io.BytesIO(data))["Coeff_FR"]
            self.nrows, self.ncols = ws.max_row, ws.max_column
            self._cells = [[(c.value, c.number_format) for c in row]
                           for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=ws.max_column)]
        elif kind == "xls":
            import xlrd  # optional dependency (extra `ingest`)

            book = xlrd.open_workbook(file_contents=data, formatting_info=True)
            sh = book.sheet_by_name("Coeff_FR")
            self.nrows, self.ncols = sh.nrows, sh.ncols
            self._cells = []
            for r in range(sh.nrows):
                row = []
                for c in range(sh.ncols):
                    cell = sh.cell(r, c)
                    fmt = book.format_map[book.xf_list[cell.xf_index].format_key].format_str
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        v: object = xlrd.xldate_as_datetime(cell.value, book.datemode)
                    elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                        v = None
                    elif cell.ctype == xlrd.XL_CELL_TEXT and cell.value == "":
                        v = None
                    else:
                        v = cell.value
                    row.append((v, fmt))
                self._cells.append(row)

    def value(self, r: int, c: int) -> object:
        return self._cells[r][c][0] if c < len(self._cells[r]) else None

    def fmt(self, r: int, c: int) -> str:
        return self._cells[r][c][1] if c < len(self._cells[r]) else "General"

    def date(self, r: int, c: int) -> dt.date:
        v = self.value(r, c)
        if not isinstance(v, dt.datetime):
            raise ValueError(f"cell ({r + 1},{c + 1}): expected a date, got {v!r}")
        return v.date()


def parse_coef(path: Path, spec: FileSpec, isins: dict | None = None) -> CoefFile:
    isins = isin_table() if isins is None else isins
    g = _Grid(path)
    a1, b1 = str(g.value(0, 0)), str(g.value(0, 1))
    expected_base = "base " + spec.base.split("=")[0]
    if not a1.startswith("jour") or "référence" not in b1 or not b1.rstrip().endswith(expected_base):
        raise ValueError(f"{path.name}: unexpected A1/B1 headers {a1!r} / {b1!r}")
    bonds: list[Bond] = []
    for c in range(2, g.ncols):
        kind = g.value(1, c)
        if kind is None:
            continue
        if kind not in ("OATi", "BTANi"):
            raise ValueError(f"{path.name}: column {c + 1} row 2 is {kind!r}")
        coupon = coupon_percent(g.value(2, c), g.fmt(2, c), f"{path.name} column {c + 1}")
        maturity, dated = g.date(3, c), g.date(5, c)
        base_ref = five_decimals(g.value(7, c), g.fmt(7, c), f"{path.name} row 8 column {c + 1}")
        hit = isins.get((maturity.isoformat(), coupon))
        bonds.append(Bond(c, kind, coupon, maturity, dated, base_ref, hit[0] if hit else None,
                          hit[1] if hit else None))
    if not bonds:
        raise ValueError(f"{path.name}: no bond column")
    bond_cols = {b.col for b in bonds}
    for r in (4, 6, 8):
        if any(g.value(r, c) is not None for c in bond_cols):
            raise ValueError(f"{path.name}: row {r + 1} is not empty")

    rows = []
    nonempty = 0
    stray: list[tuple[int, int, object]] = []
    for r in range(9, g.nrows):
        d = g.date(r, 0)
        ref = five_decimals(g.value(r, 1), g.fmt(r, 1), f"{path.name} B{r + 1}")
        nonempty += 1
        coefs: list[str | None] = []
        for b in bonds:
            v = g.value(r, b.col)
            if v is None:
                coefs.append(None)
            else:
                coefs.append(five_decimals(v, g.fmt(r, b.col), f"{path.name} row {r + 1} column {b.col + 1}"))
                nonempty += 1
        for c in range(2, g.ncols):
            if c not in bond_cols and g.value(r, c) is not None:
                stray.append((r + 1, c + 1, g.value(r, c)))
        rows.append((d, ref, coefs))
    dates = [d for d, _, _ in rows]
    if any((b - a).days != 1 for a, b in zip(dates, dates[1:])):
        raise ValueError(f"{path.name}: dates are not consecutive calendar days")
    return CoefFile(spec, bonds, rows, nonempty, stray)


def golden_rows(cf: CoefFile) -> tuple[list[list[str]], dict[str, int]]:
    """Golden rows and the counts of published cells left out, by reason."""
    spec = cf.spec
    out: list[list[str]] = []
    skipped = {"ref_index_before_golden_start": 0, "ref_index_no_live_bond_with_isin": 0,
               "index_ratio_before_golden_start": 0, "index_ratio_no_isin": 0}
    for d, ref, coefs in cf.rows:
        in_period = spec.golden_from is None or d >= spec.golden_from
        alive = [b for b, v in zip(cf.bonds, coefs) if v is not None and b.isin]
        if not in_period:
            skipped["ref_index_before_golden_start"] += 1
        elif not alive:
            skipped["ref_index_no_live_bond_with_isin"] += 1
        else:
            out.append([ISSUER, alive[0].isin, d.isoformat(), "ref_index", ref, spec.base, spec.source_key])
        for b, v in zip(cf.bonds, coefs):
            if v is None:
                continue
            if b.isin is None:
                skipped["index_ratio_no_isin"] += 1
            elif not in_period:
                skipped["index_ratio_before_golden_start"] += 1
            else:
                out.append([ISSUER, b.isin, d.isoformat(), "index_ratio", v, spec.base, spec.source_key])
    return out, skipped


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


@dataclass
class InstrumentRecord:
    isin: str
    isin_source: str
    kind: str
    coupon: str
    maturity: dt.date
    dated: dt.date
    dated_source: str
    base_refs: list[tuple[str, str, str]]  # (base, value, source key)


def merge_instruments(files: list[CoefFile]) -> list[InstrumentRecord]:
    """One record per ISIN across the files; header fields must agree where a bond appears twice."""
    recs: dict[str, InstrumentRecord] = {}
    for cf in files:
        for b in cf.bonds:
            if not b.isin:
                continue
            entry = (cf.spec.base, b.base_ref, cf.spec.source_key)
            rec = recs.get(b.isin)
            if rec is None:
                recs[b.isin] = InstrumentRecord(b.isin, b.isin_source or "", b.kind, b.coupon, b.maturity,
                                                b.dated, cf.spec.source_key, [entry])
                continue
            if (rec.kind, rec.coupon, rec.maturity, rec.dated) != (b.kind, b.coupon, b.maturity, b.dated):
                raise ValueError(f"{b.isin}: header differs between files")
            if any(e[0] == entry[0] for e in rec.base_refs):
                raise ValueError(f"{b.isin}: two référence de base for {entry[0]}")
            rec.base_refs.append(entry)
    for rec in recs.values():
        rec.base_refs.sort(key=lambda e: e[0])
    return sorted(recs.values(), key=lambda r: r.isin)


def instrument_toml(rec: InstrumentRecord) -> str:
    """data/instruments/<ISIN>.toml (SPEC §4.5)."""
    name = f"{rec.kind} {rec.coupon.replace('.', ',')} % {rec.maturity.isoformat()}"
    lines = [
        "# Generated by iice.golden.aft_oati from the Coeff_FR headers; do not edit by hand.",
        "# dated_date = row 6 (date de jouissance of the first issue); base_reference_index = row 8 of",
        "# each AFT file, in the base of that file (aft-oati-histo: 1998=100, aft-oati-coef: 2025=100).",
        "# The base-2015 référence de base is not published, so the engine refuses base-2015 computations.",
        f"# ISIN from {rec.isin_source}, matched on (maturity {rec.maturity.isoformat()}, coupon {rec.coupon} %),",
        "# a pair that is unique among the French Republic bonds of that list.",
        f"id = {_toml_str(rec.isin)}",
        'family = "OATI"',
        f"name = {_toml_str(name)}",
        f"dated_date = {_toml_str(rec.dated.isoformat())}",
        f"maturity_date = {_toml_str(rec.maturity.isoformat())}",
        f"coupon_percent = {_toml_str(rec.coupon)}",
        f"source = {_toml_str(rec.dated_source)}",
    ]
    for base, value, src in rec.base_refs:
        lines += ["", "[[base_reference_index]]", f"base = {_toml_str(base)}", f"value = {_toml_str(value)}",
                  f"source = {_toml_str(src)}"]
    return "\n".join(lines) + "\n"


def load_files(raw_dir: Path) -> list[CoefFile]:
    return [parse_coef(raw_dir / s.name, s) for s in FILES]


def run_instruments(out_dir: Path, raw_dir: Path) -> int:
    files = load_files(raw_dir)
    recs = merge_instruments(files)
    out_dir.mkdir(parents=True, exist_ok=True)
    for rec in recs:
        (out_dir / f"{rec.isin}.toml").write_text(instrument_toml(rec), encoding="utf-8")
    titles = {(b.maturity, b.coupon) for cf in files for b in cf.bonds}
    no_isin = sorted({f"{b.kind} {b.coupon}% {b.maturity}" for cf in files for b in cf.bonds if not b.isin})
    print(f"bonds in the two files: {len(titles)}; instruments written: {len(recs)}")
    if no_isin:
        print(f"bonds without ISIN (absent from the ECB list used), excluded: {no_isin}")
    return 0


def run_golden(out_dir: Path, raw_dir: Path) -> int:
    ok = True
    manifest = []
    for spec in FILES:
        raw = raw_dir / spec.name
        cf = parse_coef(raw, spec)
        rows, skipped = golden_rows(cf)
        _write_csv(out_dir / spec.golden_csv, GOLDEN_HEADER, rows)
        manifest.append([ISSUER, spec.name, PAGE_URL, RETRIEVED_ON, sha256_file(raw), LICENCE])
        accounted = len(rows) + sum(skipped.values())
        ok &= accounted == cf.nonempty_cells
        print(f"{spec.name}: non-empty data cells={cf.nonempty_cells} -> {spec.golden_csv}: rows written="
              f"{len(rows)}, left out={skipped} ({'OK' if accounted == cf.nonempty_cells else 'MISMATCH'})")
        if cf.stray_cells:
            print(f"  cells outside the bond columns, ignored: {cf.stray_cells}")
    _write_csv(out_dir / "manifest.csv", MANIFEST_HEADER, manifest)
    return 0 if ok else 1


# ---------------------------------------------------------------- ADR-0011 evidence

def ratio_inputs_report(data: Path) -> tuple[dict[str, int], list[str]]:
    """Each golden index_ratio against T6R5(published reference / référence de base) (rounded_ref)
    and T6R5(unrounded reference from FRCPI_XT fixings / référence de base) (raw_ref)."""
    from fractions import Fraction

    from iice.golden.ratio_inputs import raw_ref, t6r5
    from iice.ingest.common import read_fixings

    try:
        import tomllib
    except ModuleNotFoundError:  # Python < 3.11
        import tomli as tomllib  # type: ignore[no-redef]

    fix = {(f.ref_month, f.base): f.value
           for f in read_fixings(data / "fixings" / "FRCPI_XT.csv") if f.revision == 0}
    basis: dict[tuple[str, str], str] = {}
    for p in (data / "instruments").glob("FR*.toml"):
        with open(p, "rb") as fh:
            d = tomllib.load(fh)
        if d.get("family") != "OATI":
            continue
        for b in d.get("base_reference_index", []):
            basis[(d["id"], b["base"])] = b["value"]
    counts = {"index_ratio_rows": 0, "match_rounded_ref": 0, "match_raw_ref": 0, "match_both": 0,
              "match_none": 0, "formulas_differ": 0, "skipped": 0}
    details: list[str] = []
    for path in sorted((data / "golden" / "aft-oati").glob("*.csv")):
        if path.name == "manifest.csv":
            continue
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        ref_pub = {(r["date"], r["base"]): r["expected"] for r in rows if r["quantity"] == "ref_index"}
        for r in rows:
            if r["quantity"] != "index_ratio":
                continue
            counts["index_ratio_rows"] += 1
            d, base, isin = dt.date.fromisoformat(r["date"]), r["base"], r["instrument_id"]
            pub, b, raw = ref_pub.get((r["date"], base)), basis.get((isin, base)), raw_ref(d, fix, base)
            if pub is None or b is None or raw is None:
                counts["skipped"] += 1
                continue
            bf = Fraction(Decimal(b))
            a, c = t6r5(Fraction(Decimal(pub)) / bf), t6r5(raw / bf)
            exp = Decimal(r["expected"])
            ma, mc = a == exp, c == exp
            counts["match_rounded_ref"] += ma
            counts["match_raw_ref"] += mc
            counts["match_both"] += ma and mc
            counts["match_none"] += not ma and not mc
            if a != c:
                counts["formulas_differ"] += 1
                details.append(f"{path.name} {r['date']} {isin} {base}: published={r['expected']} rounded_ref={a} "
                               f"raw_ref={c} ref_pub={pub} référence de base={b} -> "
                               f"{'rounded_ref' if ma else 'raw_ref' if mc else 'neither'}")
    return counts, details


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("instruments", help="write data/instruments/<ISIN>.toml for the OATis")
    pi.add_argument("--out", default=str(root / "data" / "instruments"))
    pg = sub.add_parser("golden", help="write data/golden/aft-oati/*.csv and manifest.csv")
    pg.add_argument("--out", default=str(root / "data" / "golden" / "aft-oati"))
    for sp in (pi, pg):
        sp.add_argument("--raw", default=str(root / "data" / "raw" / "aft-oati"))
    pr = sub.add_parser("ratio-inputs", help="ADR-0011 evidence for OATI.ratio_inputs")
    pr.add_argument("--data", default=str(root / "data"))
    a = p.parse_args(argv)
    if a.cmd == "instruments":
        return run_instruments(Path(a.out), Path(a.raw))
    if a.cmd == "golden":
        return run_golden(Path(a.out), Path(a.raw))
    counts, details = ratio_inputs_report(Path(a.data))
    for k, v in counts.items():
        print(f"{k} = {v}")
    print(f"rows where the two formulas differ ({len(details)}):")
    print("\n".join(details) or "(none)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
