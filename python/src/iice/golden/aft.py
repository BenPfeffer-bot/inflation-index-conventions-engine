"""AFT golden files: daily inflation reference and indexation coefficients of the OAT€i.

Source page: https://www.aft.gouv.fr/en/oateuroi-key-figures (consulted 2026-12-01). The site
refuses automated clients, so this module never downloads: the files are saved by hand from the
page into data/raw/aft/ and parsed offline.

  2026-11_coef_oatei_janvier_2027.xlsx  sheet Coeff_ZE, daily rows 2001-07-25 .. 2027-01-01
  2026-11_IPCH.xlsx                     sheet Ind_ZE, first-published HICPxT used by the AFT

Coeff_ZE layout, as observed (A1:A9 and B1:B9 are merged labels "jour / day" and "référence
quotidienne d'inflation / daily inflation reference"; the per-bond header rows carry no label):
  row 2   "OAT€i" per bond column (C..)
  row 3   coupon rate (fraction, format 0.00%)
  row 4   maturity date
  row 6   dated date (date de jouissance of the first issue)
  row 8   référence de base, base 2025=100 (format 0.00000)
  rows 10.. A = date, B = daily inflation reference, C.. = indexation coefficient (empty when the
          bond is not alive)
Every number is a float shown with format 0.00000; the parser checks that it has at most 5
decimals, so the displayed string is exact.

Base of the published values. The page states: « the coefficients calculated in the previous base,
up to the coefficients for 1 March 2026, are not modified. The new base only applies to the
coefficients calculated from 2 March 2026 onwards », and the reference column is restated in base
2025 for the whole history (converted with the key 100.61/128.89). Golden rows are therefore
written only where the published value is a base-2025 computation the engine can reproduce from
first-published base-2025 fixings and the base-2025 référence de base of row 8:
  - ref_index from 2026-03-01 (the reference of 1 March 2026 is the December 2025 index, 100.61 in
    base 2025);
  - index_ratio from 2026-03-02, and from the dated date for a bond whose dated date is on or after
    2026-03-01.
Earlier rows (restated references, base-2015 coefficients whose base-2015 référence de base is not
published in the file) are counted and checked by `crosscheck`, not written as golden rows.

ISINs are not in the file: they come from the ECB list of eligible marketable assets
(ecb-eligible-assets), matched on (maturity date, coupon), and every bond column must match.

Usage:
    python -m iice.golden.aft --out data/golden/aft [--raw data/raw/aft] [--instruments data/instruments]
    python -m iice.golden.aft --crosscheck [--fixings data/fixings/HICPXT_EA.csv]
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import sys
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path

from iice.ingest.common import repo_root, sha256_file

ISSUER = "AFT"
PAGE_URL = "https://www.aft.gouv.fr/en/oateuroi-key-figures"
RETRIEVED_ON = "2026-12-01"
LICENCE = "UNVERIFIED"  # no licence statement found on the page
COEF_FILE = "2026-11_coef_oatei_janvier_2027.xlsx"
COEF_SOURCE = "aft-oatei-coef"
IPCH_FILE = "2026-11_IPCH.xlsx"
GOLDEN_CSV = "coef_oatei_janvier_2027.csv"
BASE = "2025=100"
SWITCH = dt.date(2026, 3, 2)  # first coefficient computed in base 2025 (aft-oatei-page)
LINK_OLD, LINK_NEW = Decimal("128.89"), Decimal("100.61")  # key of the 2015 -> 2025 change (aft-oatei-page)

# (maturity, coupon %) -> ISIN, from ecb-eligible-assets (ea_csv_261130, issuer "Central
# government: French Republic"); each pair is unique in that list.
ISINS = {
    ("2027-07-25", "1.85"): "FR0011008705",
    ("2029-03-01", "0.10"): "FR0013410552",
    ("2030-07-25", "0.70"): "FR0011982776",
    ("2031-07-25", "0.10"): "FR0014001N38",
    ("2032-07-25", "3.15"): "FR0000188799",
    ("2034-07-25", "0.60"): "FR001400JI88",
    ("2036-07-25", "0.10"): "FR0013327491",
    ("2037-03-01", "2.10"): "FR001401B0I4",
    ("2038-07-25", "0.10"): "FR001400AQH0",
    ("2040-07-25", "1.80"): "FR0010447367",
    ("2043-07-25", "0.95"): "FR001400QCA1",
    ("2047-07-25", "0.10"): "FR0013209871",
    ("2053-07-25", "0.10"): "FR0014008181",
}

GOLDEN_HEADER = ["issuer", "instrument_id", "date", "quantity", "expected", "base", "source_key"]
MANIFEST_HEADER = ["issuer", "file", "url", "retrieved_on", "sha256", "licence"]
_Q5 = Decimal("0.00001")


@dataclass
class Bond:
    col: int  # 1-based column
    coupon: str  # percent, 2 decimals
    maturity: dt.date
    dated: dt.date
    base_ref: str  # base 2025=100
    isin: str | None  # None when the bond matured before the ECB list date


@dataclass
class CoefFile:
    bonds: list[Bond]
    rows: list[tuple[dt.date, str, list[str | None]]]  # date, reference, coefficient per bond
    nonempty_cells: int
    na_before_dated: int = 0  # "#N/A" text cells before a bond's dated date (column of the 2043)


def published_string(value: object, number_format: str) -> str:
    """Cell value as a 5-decimal string. Format 0.00000 displays exactly that; format General (columns
    of the 2053 and 2037 bonds) displays the float without trailing zeros, which is the same number
    once the value is checked to have at most 5 decimals."""
    if number_format not in ("0.00000", "General"):
        raise ValueError(f"unexpected number format {number_format!r}")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"non-numeric cell {value!r}")
    d = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    q = d.quantize(_Q5)
    if q != d:
        raise ValueError(f"{value!r} has more than 5 decimals; display would round it")
    return str(q)


def _date(v: object, where: str) -> dt.date:
    if not isinstance(v, dt.datetime):
        raise ValueError(f"{where}: expected a date, got {v!r}")
    return v.date()


def parse_coef(path: Path, today_isins: dict = ISINS) -> CoefFile:
    import openpyxl  # optional dependency (extra `ingest`)

    ws = openpyxl.load_workbook(path)["Coeff_ZE"]
    if not str(ws.cell(1, 1).value).startswith("jour") or "référence" not in str(ws.cell(1, 2).value):
        raise ValueError(f"{path.name}: unexpected A1/B1 headers")
    bonds: list[Bond] = []
    for c in range(3, ws.max_column + 1):
        if ws.cell(2, c).value is None:
            continue
        if ws.cell(2, c).value != "OAT€i":
            raise ValueError(f"{path.name}: column {c} row 2 is {ws.cell(2, c).value!r}")
        rate = ws.cell(3, c).value
        if ws.cell(3, c).number_format != "0.00%" or not isinstance(rate, (int, float)):
            raise ValueError(f"{path.name}: column {c} coupon {rate!r}")
        coupon = str((Decimal(repr(rate)) * 100).quantize(Decimal("0.01")))
        if Decimal(coupon) != Decimal(repr(rate)) * 100:
            raise ValueError(f"{path.name}: column {c} coupon {rate!r} has more than 2 decimals in %")
        maturity = _date(ws.cell(4, c).value, f"column {c} row 4")
        dated = _date(ws.cell(6, c).value, f"column {c} row 6")
        base_cell = ws.cell(8, c)
        base_ref = published_string(base_cell.value, base_cell.number_format)
        isin = today_isins.get((maturity.isoformat(), coupon))
        bonds.append(Bond(c, coupon, maturity, dated, base_ref, isin))
    for r in (5, 7, 9):
        if any(ws.cell(r, c).value is not None for c in range(3, ws.max_column + 1)):
            raise ValueError(f"{path.name}: row {r} is not empty")

    rows = []
    nonempty = 0
    na_before_dated = 0
    for r in range(10, ws.max_row + 1):
        d = _date(ws.cell(r, 1).value, f"A{r}")
        ref_cell = ws.cell(r, 2)
        ref = published_string(ref_cell.value, ref_cell.number_format)
        nonempty += 1
        coefs: list[str | None] = []
        for b in bonds:
            cell = ws.cell(r, b.col)
            if cell.value == "#N/A" and d < b.dated:
                na_before_dated += 1  # spreadsheet error text before the bond exists: no value
                coefs.append(None)
            elif cell.value is None:
                coefs.append(None)
            else:
                coefs.append(published_string(cell.value, cell.number_format))
                nonempty += 1
        rows.append((d, ref, coefs))
    dates = [d for d, _, _ in rows]
    if dates != sorted(set(dates)):
        raise ValueError(f"{path.name}: dates not strictly increasing")
    if any((b - a).days != 1 for a, b in zip(dates, dates[1:])):
        raise ValueError(f"{path.name}: missing calendar days")
    return CoefFile(bonds, rows, nonempty, na_before_dated)


def in_golden(quantity: str, d: dt.date, bond: Bond | None) -> bool:
    """True when the published value is a base-2025 computation (see module docstring)."""
    if quantity == "ref_index":
        return d >= SWITCH - dt.timedelta(days=1)
    assert bond is not None
    return d >= SWITCH or (bond.dated >= SWITCH - dt.timedelta(days=1) and d >= bond.dated)


def golden_rows(cf: CoefFile) -> tuple[list[list[str]], dict[str, int]]:
    """Golden rows and counts of the published cells left out (by reason)."""
    out: list[list[str]] = []
    skipped = {"ref_index_restated_before_2026-03-01": 0, "index_ratio_base_2015": 0,
               "index_ratio_no_isin": 0}
    for d, ref, coefs in cf.rows:
        alive = [b for b, v in zip(cf.bonds, coefs) if v is not None and b.isin]
        if in_golden("ref_index", d, None):
            if not alive:
                raise ValueError(f"{d}: reference published but no live bond with an ISIN")
            out.append([ISSUER, alive[0].isin, d.isoformat(), "ref_index", ref, BASE, COEF_SOURCE])
        else:
            skipped["ref_index_restated_before_2026-03-01"] += 1
        for b, v in zip(cf.bonds, coefs):
            if v is None:
                continue
            if b.isin is None:
                skipped["index_ratio_no_isin"] += 1
            elif in_golden("index_ratio", d, b):
                out.append([ISSUER, b.isin, d.isoformat(), "index_ratio", v, BASE, COEF_SOURCE])
            else:
                skipped["index_ratio_base_2015"] += 1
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


def instrument_toml(b: Bond) -> str:
    """data/instruments/<ISIN>.toml (SPEC §4.5) from the Coeff_ZE header of one bond."""
    assert b.isin
    return "\n".join([
        "# Generated by iice.golden.aft from the Coeff_ZE header; do not edit by hand.",
        "# dated_date = row 6 (date de jouissance of the first issue), base_reference_index = row 8",
        "# (référence de base restated in base 2025=100). The base-2015 référence de base is not",
        "# published in the file, so the engine refuses base-2015 computations for this bond.",
        "# ISIN from the ECB list of eligible assets (ecb-eligible-assets), matched on maturity and coupon.",
        f"id = {_toml_str(b.isin)}",
        'family = "OAT_EI"',
        f"dated_date = {_toml_str(b.dated.isoformat())}",
        f"maturity_date = {_toml_str(b.maturity.isoformat())}",
        f"coupon_percent = {_toml_str(b.coupon)}",
        f"source = {_toml_str(COEF_SOURCE)}",
        "",
        "[[base_reference_index]]",
        f"base = {_toml_str(BASE)}",
        f"value = {_toml_str(b.base_ref)}",
        f"source = {_toml_str(COEF_SOURCE)}",
        "",
    ])


def run(out_dir: Path, raw_dir: Path, instruments_dir: Path | None) -> int:
    raw = raw_dir / COEF_FILE
    cf = parse_coef(raw)
    rows, skipped = golden_rows(cf)
    _write_csv(out_dir / GOLDEN_CSV, GOLDEN_HEADER, rows)
    _write_csv(out_dir / "manifest.csv", MANIFEST_HEADER,
               [[ISSUER, COEF_FILE, PAGE_URL, RETRIEVED_ON, sha256_file(raw), LICENCE]])
    accounted = len(rows) + sum(skipped.values())
    print(f"{COEF_FILE}: non-empty data cells={cf.nonempty_cells} -> {GOLDEN_CSV}: rows written={len(rows)}, "
          f"left out={skipped}, '#N/A' cells before the dated date={cf.na_before_dated} "
          f"({'OK' if accounted == cf.nonempty_cells else 'MISMATCH'})")
    no_isin = [f"{b.coupon}% {b.maturity}" for b in cf.bonds if b.isin is None]
    if no_isin:
        print(f"bonds without ISIN (matured before the ECB list date): {no_isin}")
    if instruments_dir is not None:
        instruments_dir.mkdir(parents=True, exist_ok=True)
        n = 0
        for b in cf.bonds:
            if b.isin:
                (instruments_dir / f"{b.isin}.toml").write_text(instrument_toml(b), encoding="utf-8")
                n += 1
        print(f"instruments written: {n}")
    return 0 if accounted == cf.nonempty_cells else 1


# ---------------------------------------------------------------- cross-check (ADR-0010)

def _t6r5(x: Decimal) -> Decimal:
    return x.quantize(Decimal("1e-6"), ROUND_DOWN).quantize(_Q5, ROUND_HALF_UP)


def _minus3(d: dt.date) -> str:
    y, m = d.year, d.month - 3
    if m <= 0:
        y, m = y - 1, m + 12
    return f"{y:04d}-{m:02d}"


def load_first_publications(fixings: Path) -> dict[tuple[str, str], tuple[str, str]]:
    """(month, base) -> (value, source_key) for revision 0."""
    with open(fixings, newline="", encoding="utf-8") as fh:
        return {(r["ref_month"], r["base"]): (r["value"], r["source_key"])
                for r in csv.DictReader(fh) if r["revision"] == "0"}


def ipch_series(path: Path) -> dict[str, dict[str, Decimal]]:
    """Hand-entered (constant) cells of Ind_ZE: {"index"|"2025=100"|"2015=100": {month: value}}.
    Formula cells (back-conversions between bases) are ignored."""
    import openpyxl

    ws = openpyxl.load_workbook(path)["Ind_ZE"]
    cols = {2: "index", 4: "2025=100", 5: "2015=100"}
    if [ws.cell(2, c).value.split("\n")[-1] for c in (4, 5)] != ["2025", "2015"]:
        raise ValueError(f"{path.name}: unexpected base headers")
    out: dict[str, dict[str, Decimal]] = {v: {} for v in cols.values()}
    for r in range(3, ws.max_row + 1):
        m = ws.cell(r, 1).value
        if not isinstance(m, dt.datetime):
            continue
        for c, key in cols.items():
            v = ws.cell(r, c).value
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out[key][m.strftime("%Y-%m")] = Decimal(repr(v))
    return out


def crosscheck(raw_dir: Path, fixings: Path) -> dict:
    fp = load_first_publications(fixings)
    report: dict = {}
    # 1. IPCH.xlsx hand-entered values against revision-0 fixings, per base.
    ser = ipch_series(raw_dir / IPCH_FILE)
    for base in ("2015=100", "2025=100"):
        same, diffs, api_only = 0, [], []
        for m, v in sorted(ser[base].items()):
            f = fp.get((m, base))
            if f is None:
                diffs.append((m, str(v), "absent"))
                continue
            if Decimal(f[0]) == v:
                same += 1
            else:
                diffs.append((m, str(v), f[0], f[1]))
            if not f[1].startswith("finanzagentur"):
                api_only.append(m)
        report[f"ipch_{base}"] = {"months": len(ser[base]), "identical": same, "diffs": diffs,
                                  "not_attested_by_finanzagentur": api_only}
    # The "index" column (the value used) overrides the base-2025 column where it is hand-entered.
    report["ipch_index_vs_2025_column"] = [
        (m, str(v), str(ser["2025=100"].get(m))) for m, v in sorted(ser["index"].items())
        if ser["2025=100"].get(m) != v]
    same, diffs = 0, []
    for m, v in sorted(ser["index"].items()):
        f = fp.get((m, "2025=100"))
        if f and Decimal(f[0]) == v:
            same += 1
        else:
            diffs.append((m, str(v), f[0] if f else "absent"))
    report["ipch_index_column_2025"] = {"months": len(ser["index"]), "identical": same, "diffs": diffs}
    # 2. Reference of the 1st of each month against the first publication of m-3.
    cf = parse_coef(raw_dir / COEF_FILE)
    same, diffs, checked = 0, [], 0
    for d, ref, _ in cf.rows:
        m = _minus3(d)
        if d.day != 1 or m < "2016-01":
            continue  # before 2016-01 the AFT series was computed in base 2005 (not a base in data/indices)
        if d >= SWITCH:
            f = fp.get((m, "2025=100"))
            expect = Decimal(f[0]).quantize(_Q5) if f else None
        else:
            f = fp.get((m, "2015=100"))
            expect = _t6r5(Decimal(f[0]) * LINK_NEW / LINK_OLD) if f else None  # restated in base 2025
        if expect is None:
            continue
        checked += 1
        if str(expect) == ref:
            same += 1
        else:
            diffs.append((d.isoformat(), m, ref, str(expect), f[1]))
    report["first_of_month"] = {"checked": checked, "identical": same, "diffs": diffs,
                                "note": "before 2026-03-02: T6->R5(first publication 2015=100 x 100.61/128.89)"}
    return report


def ratio_inputs_report(data: Path) -> tuple[dict[str, int], list[str]]:
    """ADR-0011 evidence for OAT_EI.ratio_inputs on the AFT golden rows: each published coefficient
    against T6R5(published reference / référence de base) (rounded_ref) and T6R5(unrounded
    reference recomputed from revision-0 fixings / référence de base) (raw_ref). Same arithmetic as
    iice.golden.ratio_inputs (exact fractions)."""
    from fractions import Fraction

    from iice.golden.ratio_inputs import raw_ref, t6r5
    from iice.ingest.common import read_fixings

    try:
        import tomllib
    except ModuleNotFoundError:  # Python < 3.11
        import tomli as tomllib  # type: ignore[no-redef]

    fix = {(f.ref_month, f.base): f.value
           for f in read_fixings(data / "fixings" / "HICPXT_EA.csv") if f.revision == 0}
    basis: dict[tuple[str, str], str] = {}
    for p in (data / "instruments").glob("FR*.toml"):
        with open(p, "rb") as fh:
            d = tomllib.load(fh)
        for b in d.get("base_reference_index", []):
            basis[(d["id"], b["base"])] = b["value"]
    counts = {"index_ratio_rows": 0, "match_rounded_ref": 0, "match_raw_ref": 0, "match_both": 0,
              "match_none": 0, "formulas_differ": 0, "skipped": 0}
    details: list[str] = []
    for path in sorted((data / "golden" / "aft").glob("*.csv")):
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
    p.add_argument("--out", default=str(root / "data" / "golden" / "aft"))
    p.add_argument("--raw", default=str(root / "data" / "raw" / "aft"))
    p.add_argument("--instruments", default=str(root / "data" / "instruments"),
                   help="write data/instruments/<ISIN>.toml ('' to skip)")
    p.add_argument("--crosscheck", action="store_true", help="compare the AFT series with data/fixings")
    p.add_argument("--fixings", default=str(root / "data" / "fixings" / "HICPXT_EA.csv"))
    p.add_argument("--ratio-inputs", action="store_true",
                   help="ADR-0011 evidence for OAT_EI.ratio_inputs on data/golden/aft")
    p.add_argument("--data", default=str(root / "data"))
    a = p.parse_args(argv)
    if a.ratio_inputs:
        counts, details = ratio_inputs_report(Path(a.data))
        for k, v in counts.items():
            print(f"{k} = {v}")
        print(f"rows where the two formulas differ ({len(details)}):")
        print("\n".join(details) or "(none)")
        return 0
    if a.crosscheck:
        rep = crosscheck(Path(a.raw), Path(a.fixings))
        for k, v in rep.items():
            print(f"{k}: {v}")
        return 0
    return run(Path(a.out), Path(a.raw), Path(a.instruments) if a.instruments else None)


if __name__ == "__main__":
    sys.exit(main())
