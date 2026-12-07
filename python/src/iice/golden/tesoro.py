"""Tesoro Público golden files: daily index ratios (coeficientes de indexación) of the SPGB€i.

Source, as observed on 2026-12-01 (tesoro.es, HTTP 200):

  page  https://www.tesoro.es/deuda-publica/valores-del-tesoro/emisiones-indexadas
  files /documents/d/tesoro/coef_index-xlsx                          base 2025=100, 2014-11-30 -> 2027-01-01
        /documents/d/tesoro/serie_historica_b2015_coef_index-xlsx    base 2015=100, 2014-05-01 -> 2026-03-01
        /documents/d/tesoro/serie_historica_b2005_coef_index-xlsx    base 2005=100, until 2016-03-01
        /documents/d/tesoro/bonosindexados-pdf, 20260211_hipc-nota-web-pdf   (conventions, rebasing)

XLSX layout (sheet « Hoja 1 »): column A = day, column B = daily reference index, then one column per
bond. Header rows, relative to the row whose bond cells read « BONO€i »: +1 real coupon (0.00 %), +2
maturity, +4 start of accrual of the first coupon (= base date), +6 base reference index (the Índice
Base in the base of the file). Data rows follow; the day is a date or, in the last rows of coef_index,
the text dd/mm/yyyy.

The files carry no ISIN. They come from the ECB list of eligible marketable assets (issuer « Central
government: Kingdom of Spain »), matched on (coupon, maturity): the ECB shows the maturity rolled to
the next business day when 30 November is a weekend (« 02/12/2030 » for 30/11/2030), so the match
accepts the nominal maturity or up to 3 days after it, and must be unique. See ISINS below.

Golden rows: the base-2015 file up to 2026-03-01, the base-2025 file from 2026-03-02 (note Tesoro:
« Los Coeficientes de Indexación calculados para el periodo comprendido entre la fecha de emisión y el
1 de marzo de 2026 no se verán modificados »). The base-2025 file repeats the earlier coefficients;
they must equal the base-2015 ones and are counted as left out. The base-2005 file, and the rows of the
base-2015 file up to 2016-03-01 (the same coefficients, computed on 2005=100: the engine gives other
values for ES00000126A4 and ES00000127C8 on 2014-05-01..2016-02-29), are left out: the index has no
2005=100 series (data/fixings/HICPXT_EA.csv). Bonds without ISIN are left out and counted.

`fetch` downloads the three XLSX files (plain GET, 1 s apart) and records the day of each
(iice.golden.retrieval), which `golden` writes into the manifest. The ECB lists that `instruments` checks the
ISINs against are not fetched.

Usage:
    python -m iice.golden.tesoro fetch --raw data/raw/tesoro
    python -m iice.golden.tesoro instruments --raw data/raw/tesoro --out data/instruments
    python -m iice.golden.tesoro golden --raw data/raw/tesoro --out data/golden/tesoro
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import io
import sys
import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from iice.golden import retrieval
from iice.ingest.common import download, repo_root, sha256_file, today, writer_lock

ISSUER = "TESORO"
PAGE_URL = "https://www.tesoro.es/deuda-publica/valores-del-tesoro/emisiones-indexadas"
LICENCE = "Tesoro-AvisoLegal"  # docs/DATA_LICENCES.md
GOLDEN_HEADER = ["issuer", "instrument_id", "date", "quantity", "expected", "base", "source_key"]
MANIFEST_HEADER = ["issuer", "file", "url", "retrieved_on", "sha256", "licence"]
SWITCH_DATE = dt.date(2026, 3, 2)  # first day on the 2025=100 base (nota Tesoro)
# Last day of the coefficients computed on the 2005=100 base (page tesoro-emisiones-indexadas:
# « Serie Histórica Base 2005 - Coeficientes de Indexación hasta el 1 de marzo de 2016 »). The base-2015
# file repeats them; they cannot be recomputed without a 2005=100 index series.
BASE2005_END = dt.date(2016, 3, 1)
ISSUER_NAME = "Central government: Kingdom of Spain"
_Q5 = Decimal("0.00001")


@dataclass(frozen=True)
class FileSpec:
    name: str
    url: str
    source_key: str
    base: str


CURRENT = FileSpec("coef_index.xlsx", "https://www.tesoro.es/documents/d/tesoro/coef_index-xlsx",
                   "tesoro-coef-b2025", "2025=100")
B2015 = FileSpec("Serie_historica_B2015_coef_index.xlsx",
                 "https://www.tesoro.es/documents/d/tesoro/serie_historica_b2015_coef_index-xlsx",
                 "tesoro-coef-b2015", "2015=100")
B2005 = FileSpec("Serie_historica_B2005_coef_index.xlsx",
                 "https://www.tesoro.es/documents/d/tesoro/serie_historica_b2005_coef_index-xlsx",
                 "tesoro-coef-b2005", "2005=100")
FILES = (B2015, CURRENT, B2005)
# Bases with a series in data/fixings/HICPXT_EA.csv.
SUPPORTED_BASES = ("2015=100", "2025=100")

# (nominal maturity, coupon %) -> (ISIN, source key). ISINs from the ECB list of eligible assets,
# issuer « Central government: Kingdom of Spain », file ea_csv_261130 (bonds outstanding on
# 2026-11-30, key ecb-eligible-assets) or ea_csv_230301 (bonds matured since, key
# ecb-eligible-assets-2023-03-01). Re-checked against the raw files by `instruments`.
ISINS = {
    ("2027-11-30", "0.65"): ("ES00000128S2", "ecb-eligible-assets"),
    ("2030-11-30", "1.00"): ("ES00000127C8", "ecb-eligible-assets"),
    ("2033-11-30", "0.70"): ("ES0000012C12", "ecb-eligible-assets"),
    ("2036-11-30", "1.15"): ("ES0000012O18", "ecb-eligible-assets"),
    ("2039-11-30", "2.05"): ("ES0000012M69", "ecb-eligible-assets"),
    ("2048-11-30", "1.00"): ("ES0000012F19", "ecb-eligible-assets"),
    ("2049-11-30", "1.05"): ("ES0000012F27", "ecb-eligible-assets"),
    ("2050-11-30", "1.10"): ("ES0000012F35", "ecb-eligible-assets"),
    ("2023-11-30", "0.15"): ("ES0000012B70", "ecb-eligible-assets-2023-03-01"),
    ("2024-11-30", "1.80"): ("ES00000126A4", "ecb-eligible-assets-2023-03-01"),
}
ECB_FILES = {"ecb-eligible-assets": "ea_csv_261130.csv.gz",
             "ecb-eligible-assets-2023-03-01": "ea_csv_230301.csv.gz"}


@dataclass
class Bond:
    col: int  # 0-based column
    coupon: str
    maturity: dt.date
    dated: dt.date
    base_ref: str
    isin: str | None
    isin_source: str | None


@dataclass
class CoefFile:
    spec: FileSpec
    bonds: list[Bond]
    rows: list[tuple[dt.date, str | None, list[str | None]]]  # date, reference index, CI per bond
    ci_cells: int  # non-empty coefficient cells


def five_decimals(value: object, where: str) -> str:
    """Published number (display format 0.00000) as a 5-decimal string; refuses more decimals."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{where}: non-numeric cell {value!r}")
    d = Decimal(repr(value))
    q = d.quantize(_Q5)
    if q != d:
        raise ValueError(f"{where}: {value!r} has more than 5 decimals")
    return str(q)


def coupon_percent(rate: object, where: str) -> str:
    if isinstance(rate, bool) or not isinstance(rate, (int, float)):
        raise ValueError(f"{where}: coupon {rate!r}")
    pct = Decimal(repr(rate)) * 100
    out = pct.quantize(Decimal("0.01"))
    if out != pct:
        raise ValueError(f"{where}: coupon {rate!r} has more than 2 decimals in %")
    return str(out)


def _day(value: object, where: str) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, str):
        return dt.datetime.strptime(value.strip(), "%d/%m/%Y").date()
    raise ValueError(f"{where}: not a day: {value!r}")


def parse_coef(path: Path, spec: FileSpec, isins: dict | None = None) -> CoefFile:
    import openpyxl

    isins = ISINS if isins is None else isins
    ws = openpyxl.load_workbook(path, data_only=True).active
    grid = [list(r) for r in ws.iter_rows(values_only=True)]
    hdr = next((i for i, r in enumerate(grid) if any(c == "BONO€i" for c in r)), None)
    if hdr is None:
        raise ValueError(f"{path.name}: no « BONO€i » header row")
    cols = [c for c, v in enumerate(grid[hdr]) if v == "BONO€i"]
    if cols != list(range(cols[0], cols[0] + len(cols))) or cols[0] != 2:
        raise ValueError(f"{path.name}: bond columns are not contiguous from column C: {cols}")
    bonds: list[Bond] = []
    for c in cols:
        where = f"{path.name} col {c + 1}"
        cpn = coupon_percent(grid[hdr + 1][c], where + " coupon")
        mat = _day(grid[hdr + 2][c], where + " maturity")
        ded = _day(grid[hdr + 4][c], where + " dated")
        base_ref = five_decimals(grid[hdr + 6][c], where + " base")
        if mat is None or ded is None:
            raise ValueError(f"{where}: missing maturity or start of accrual")
        isin, src = isins.get((mat.isoformat(), cpn), (None, None))
        bonds.append(Bond(c, cpn, mat, ded, base_ref, isin, src))
    first = next(i for i in range(hdr + 7, len(grid)) if grid[i][0] is not None)
    rows: list[tuple[dt.date, str | None, list[str | None]]] = []
    ci_cells = 0
    prev = None
    for i in range(first, len(grid)):
        r = grid[i]
        if r[0] is None:
            if any(v is not None for v in r):
                raise ValueError(f"{path.name} row {i + 1}: data without a day")
            continue
        d = _day(r[0], f"{path.name} row {i + 1}")
        if prev is not None and d != prev + dt.timedelta(days=1):
            raise ValueError(f"{path.name} row {i + 1}: {d} does not follow {prev}")
        prev = d
        ref = None  # column B (daily reference index) is not read: some rows keep unrounded decimals
        cis: list[str | None] = []
        for b in bonds:
            v = r[b.col]
            if v is None:
                cis.append(None)
                continue
            cis.append(five_decimals(v, f"{path.name} row {i + 1} col {b.col + 1}"))
            ci_cells += 1
        stray = [c for c, v in enumerate(r) if v is not None and c > 1 and c not in cols]
        if stray:
            raise ValueError(f"{path.name} row {i + 1}: cells outside the bond columns {stray}")
        rows.append((d, ref, cis))
    return CoefFile(spec, bonds, rows, ci_cells)


def golden_rows(files: list[CoefFile]) -> tuple[list[list[str]], dict[str, int]]:
    """Golden rows per ISIN and the counts of the cells left out, by reason."""
    left = {"no ISIN": 0, "base 2005 (no index series)": 0, "repeat of base-2015 file (equal)": 0,
            "base-2005 era in the base-2015 file (until 2016-03-01)": 0}
    by_spec = {cf.spec.name: cf for cf in files}
    old = {(b.isin, d): ci
           for cf in [by_spec[B2015.name]] for b in cf.bonds if b.isin
           for d, _, cis in cf.rows for ci in [cis[cf.bonds.index(b)]] if ci is not None}
    out: list[list[str]] = []
    for cf in files:
        for k, b in enumerate(cf.bonds):
            for d, _, cis in cf.rows:
                ci = cis[k]
                if ci is None:
                    continue
                if not b.isin:
                    left["no ISIN"] += 1
                    continue
                if cf.spec.base not in SUPPORTED_BASES:
                    left["base 2005 (no index series)"] += 1
                    continue
                if cf.spec is B2015 and d <= BASE2005_END:
                    left["base-2005 era in the base-2015 file (until 2016-03-01)"] += 1
                elif cf.spec is B2015 and d < SWITCH_DATE or cf.spec is CURRENT and d >= SWITCH_DATE:
                    out.append([ISSUER, b.isin, d.isoformat(), "index_ratio", ci, cf.spec.base,
                                cf.spec.source_key])
                elif cf.spec is CURRENT:  # before the switch: must repeat the base-2015 file
                    if old.get((b.isin, d)) != ci:
                        raise ValueError(f"{b.isin} {d}: {ci} differs from the base-2015 file "
                                         f"({old.get((b.isin, d))})")
                    left["repeat of base-2015 file (equal)"] += 1
                else:  # B2015 on the switch date or later: not published
                    raise ValueError(f"{b.isin} {d}: base-2015 coefficient after the switch")
    out.sort(key=lambda r: (r[1], r[2]))
    return out, left


@dataclass
class InstrumentRecord:
    isin: str
    isin_source: str
    coupon: str
    maturity: dt.date
    dated: dt.date
    base_refs: list[tuple[str, str, str]] = field(default_factory=list)


def merge_instruments(files: list[CoefFile]) -> list[InstrumentRecord]:
    recs: dict[str, InstrumentRecord] = {}
    for cf in files:
        if cf.spec.base not in SUPPORTED_BASES:
            continue
        for b in cf.bonds:
            if not b.isin:
                continue
            rec = recs.get(b.isin)
            if rec is None:
                rec = recs[b.isin] = InstrumentRecord(b.isin, b.isin_source or "", b.coupon, b.maturity, b.dated)
            elif (rec.coupon, rec.maturity, rec.dated) != (b.coupon, b.maturity, b.dated):
                raise ValueError(f"{b.isin}: header differs between files")
            rec.base_refs.append((cf.spec.base, b.base_ref, cf.spec.source_key))
    for rec in recs.values():
        rec.base_refs.sort()
    return sorted(recs.values(), key=lambda r: r.isin)


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def instrument_toml(rec: InstrumentRecord) -> str:
    name = f"SPGB€i {rec.coupon.replace('.', ',')} % {rec.maturity.isoformat()}"
    lines = [
        "# Generated by iice.golden.tesoro from the Tesoro coefficient files; do not edit by hand.",
        "# dated_date = start of accrual of the first coupon (header row 5 of the files, « fecha de inicio",
        "# de devengo del primer cupón »); base_reference_index = row 7, the Índice Base in the base of",
        "# each file (tesoro-coef-b2015: 2015=100, tesoro-coef-b2025: 2025=100).",
        f"# ISIN from {rec.isin_source}, matched on (maturity {rec.maturity.isoformat()}, coupon {rec.coupon} %),",
        "# a pair that is unique among the Kingdom of Spain bonds of that list.",
        f"id = {_toml_str(rec.isin)}",
        'family = "SPGB_EI"',
        f"name = {_toml_str(name)}",
        f"dated_date = {_toml_str(rec.dated.isoformat())}",
        f"maturity_date = {_toml_str(rec.maturity.isoformat())}",
        f"coupon_percent = {_toml_str(rec.coupon)}",
        f"source = {_toml_str(rec.base_refs[0][2])}",
    ]
    for base, value, src in rec.base_refs:
        lines += ["", "[[base_reference_index]]", f"base = {_toml_str(base)}", f"value = {_toml_str(value)}",
                  f"source = {_toml_str(src)}"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- ECB cross-check of ISINS

def ecb_candidates(ecb_csv: bytes, maturity: dt.date, coupon: str) -> list[tuple[str, dt.date]]:
    """Kingdom of Spain lines of an ECB list with this coupon and a maturity of `maturity` + 0..3 days."""
    text = ecb_csv.decode("utf-16")
    out = []
    for row in csv.DictReader(io.StringIO(text), delimiter="\t"):
        if row["ISSUER_NAME"] != ISSUER_NAME or not row["COUPON_RATE (%)"]:
            continue
        if Decimal(row["COUPON_RATE (%)"]) != Decimal(coupon):
            continue
        m = dt.datetime.strptime(row["MATURITY_DATE"][:10], "%d/%m/%Y").date()
        if 0 <= (m - maturity).days <= 3:
            out.append((row["ISIN_CODE"], m))
    return out


def check_isins(raw_dir: Path) -> None:
    """Every ISINS entry is the unique match in its ECB file; a missing ECB file is an error."""
    cache: dict[str, bytes] = {}
    for (mat, cpn), (isin, key) in ISINS.items():
        name = ECB_FILES[key]
        if name not in cache:
            cache[name] = gzip.decompress((raw_dir / name).read_bytes())
        found = ecb_candidates(cache[name], dt.date.fromisoformat(mat), cpn)
        if [i for i, _ in found] != [isin]:
            raise ValueError(f"{mat} {cpn} %: ECB list {name} gives {found}, table has {isin}")


# ---------------------------------------------------------------- commands

def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def _records(cf: CoefFile) -> list:
    return cf.bonds + cf.rows


def fetch(raw_dir: Path, manifest: Path | None = None) -> list[CoefFile]:
    """Download every file; `manifest` (the golden manifest) gives the day of a kept file (retrieval)."""
    for i, spec in enumerate(FILES):
        if i:
            time.sleep(1.0)
        with writer_lock(raw_dir):  # through the record: see retrieval.record_download
            data = download(spec.url, raw_dir / spec.name, lambda p, spec=spec: _records(parse_coef(p, spec)))
            retrieval.record_download(raw_dir, spec.name, raw_dir / spec.name, data, today(), manifest)
    return load_files(raw_dir)


def load_files(raw_dir: Path) -> list[CoefFile]:
    return [parse_coef(raw_dir / s.name, s) for s in FILES]


def run_instruments(out_dir: Path, raw_dir: Path) -> int:
    check_isins(raw_dir)
    files = load_files(raw_dir)
    recs = merge_instruments(files)
    out_dir.mkdir(parents=True, exist_ok=True)
    for rec in recs:
        (out_dir / f"{rec.isin}.toml").write_text(instrument_toml(rec), encoding="utf-8")
    titles = {(b.maturity, b.coupon) for cf in files for b in cf.bonds}
    no_isin = sorted({f"{b.coupon}% {b.maturity}" for cf in files for b in cf.bonds if not b.isin})
    print(f"bonds in the files: {len(titles)}; instruments written: {len(recs)}")
    if no_isin:
        print(f"bonds without ISIN (matured before the oldest ECB list, ea_csv_220301 is the earliest "
              f"archive), excluded: {no_isin}")
    return 0


def run_golden(out_dir: Path, raw_dir: Path) -> int:
    files = load_files(raw_dir)
    rows, left = golden_rows(files)
    total = sum(cf.ci_cells for cf in files)
    date = retrieval.dates(raw_dir, out_dir / "manifest.csv")
    shas = [sha256_file(raw_dir / s.name) for s in FILES]
    manifest = [[ISSUER, s.name, s.url, date(s.name, h), h, LICENCE] for s, h in zip(FILES, shas)]
    _write_csv(out_dir / f"{ISSUER.lower()}_spgbei.csv", GOLDEN_HEADER, rows)
    manifest.sort(key=lambda r: r[1])
    _write_csv(out_dir / "manifest.csv", MANIFEST_HEADER, manifest)
    ok = len(rows) + sum(left.values()) == total
    print(f"coefficient cells in the 3 files: {total}; golden rows written: {len(rows)}; left out: {left}"
          f" ({'OK' if ok else 'MISMATCH'})")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download the coefficient files into the raw directory")
    f.add_argument("--raw", default=str(root / "data" / "raw" / "tesoro"))
    f.add_argument("--manifest", default=str(root / "data" / "golden" / "tesoro" / "manifest.csv"),
                   help="golden manifest that dates the stored files")
    for name, default_out in (("instruments", "instruments"), ("golden", "golden/tesoro")):
        s = sub.add_parser(name)
        s.add_argument("--raw", default=str(root / "data" / "raw" / "tesoro"))
        s.add_argument("--out", default=str(root / "data" / default_out))
    a = p.parse_args(argv)
    if a.cmd == "fetch":
        files = fetch(Path(a.raw), Path(a.manifest))
        print("\n".join(f"{cf.spec.name}: {len(cf.bonds)} bonds, {len(cf.rows)} days, {cf.ci_cells} coefficients"
                        for cf in files))
        return 0
    fn = run_instruments if a.cmd == "instruments" else run_golden
    return fn(Path(a.out), Path(a.raw))


if __name__ == "__main__":
    sys.exit(main())
