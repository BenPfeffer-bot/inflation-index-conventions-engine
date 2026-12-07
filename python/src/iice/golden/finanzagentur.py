"""Finanzagentur golden files: daily reference index and index ratios of the inflation-linked Bunds.

Archives (XLSX, one sheet "Deutsch"), as observed on 2026-11-30:

  archiv_referenzindex_bj2015_dt.xlsx  HICPxT 2015=100, 2016-03-01 .. 2026-03-01, 9 ISINs
  archiv_referenzindex_bj2025_dt.xlsx  HICPxT 2025=100, 2026-03-01 .. 2027-01-01, 4 ISINs

Sheet layout (column A is empty):
  rows 4-8   title, method note, legal note (merged B8:..)
  row 10     B="Datum", C="Täglicher Referenzindex", D.. = "Index-Verhältniszahl <ISIN>"
  rows 11-17 per ISIN column: "Fälligkeit: dd.mm.yyyy", "Zinsen ab: dd.mm.yyyy", "Kupon: x,xx%",
             "1. Kupon: dd.mm.yyyy", "Basisindex: nnn,nnnnn", then two navigation labels
  rows 18..  B = date (Excel date), C = reference index, D.. = index ratio (empty when the bond
             is not alive on that date)
All numeric cells are floats with number format "0.00000" (5 decimals shown, German locale shows a
decimal comma). The published string is therefore the value shown with 5 decimals: 100.16 is
published as "100,16000" and normalized to "100.16000" (comma -> point, nothing else). Every float
in the archives has at most 5 decimals, so this formatting is exact; the parser checks it.

Usage:
    python -m iice.golden.finanzagentur --out data/golden/finanzagentur [--offline]
        [--instruments data/instruments]
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import re
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from iice.golden import retrieval
from iice.ingest.common import download, repo_root, sha256_file, today, writer_lock

ISSUER = "FINANZAGENTUR"
BASE_URL = "https://www.deutsche-finanzagentur.de/fileadmin/user_upload/Institutionelle-investoren/indexverhaeltnis/"
LICENCE = "Finanzagentur-Impressum"  # docs/DATA_LICENCES.md

# file -> (golden csv name, source key, index base)
ARCHIVES = {
    "archiv_referenzindex_bj2015_dt.xlsx": ("archiv_referenzindex_bj2015.csv", "finanzagentur-archiv-bj2015", "2015=100"),
    "archiv_referenzindex_bj2025_dt.xlsx": ("archiv_referenzindex_bj2025.csv", "finanzagentur-archiv-bj2025", "2025=100"),
}

GOLDEN_HEADER = ["issuer", "instrument_id", "date", "quantity", "expected", "base", "source_key"]
MANIFEST_HEADER = ["issuer", "file", "url", "retrieved_on", "sha256", "licence"]

_ISIN = re.compile(r"Index-Verhältniszahl\s+([A-Z]{2}[A-Z0-9]{9}\d)")
_META = {
    "Fälligkeit": "maturity_date",
    "Zinsen ab": "dated_date",
    "Kupon": "coupon",
    "1. Kupon": "first_coupon_date",
    "Basisindex": "base_index",
}
DECIMALS = 5
_Q = Decimal(1).scaleb(-DECIMALS)


@dataclass
class Column:
    isin: str
    col: int
    meta: dict[str, str] = field(default_factory=dict)


@dataclass
class Archive:
    file: str
    base: str
    source_key: str
    columns: list[Column]
    rows: list[tuple[dt.date, str | None, list[str | None]]]  # date, ref index, ratios per column
    nonempty_cells: int


def published_string(value: object, number_format: str) -> str:
    """Cell value as displayed by its number format (decimal point instead of comma)."""
    if number_format != "0.00000":
        raise ValueError(f"unexpected number format {number_format!r}")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"non-numeric cell {value!r}")
    d = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    q = d.quantize(_Q)
    if q != d:
        raise ValueError(f"{value!r} has more than {DECIMALS} decimals; display would round it")
    return str(q)


def _de_date(s: str) -> str:
    return dt.datetime.strptime(s.strip(), "%d.%m.%Y").date().isoformat()


def _de_number(s: str) -> str:
    s = s.strip().rstrip("%").strip()
    if not re.fullmatch(r"\d+(,\d+)?", s):
        raise ValueError(f"bad number {s!r}")
    return s.replace(",", ".")


def parse_archive(path: Path, base: str, source_key: str) -> Archive:
    import openpyxl  # optional dependency (extra `ingest`)

    wb = openpyxl.load_workbook(path)
    ws = wb.worksheets[0]
    header_row = None
    for r in range(1, 40):
        if ws.cell(r, 2).value == "Datum":
            header_row = r
            break
    if header_row is None:
        raise ValueError(f"{path.name}: no 'Datum' header in column B")
    if ws.cell(header_row, 3).value != "Täglicher Referenzindex":
        raise ValueError(f"{path.name}: column C header is {ws.cell(header_row, 3).value!r}")
    columns: list[Column] = []
    for c in range(4, ws.max_column + 1):
        h = ws.cell(header_row, c).value
        if h is None:
            continue
        m = _ISIN.fullmatch(str(h).strip())
        if not m:
            raise ValueError(f"{path.name}: unexpected header {h!r} in column {c}")
        col = Column(m.group(1), c)
        for r in range(header_row + 1, header_row + 10):
            v = ws.cell(r, c).value
            if not isinstance(v, str) or ":" not in v:
                continue
            label, _, val = v.partition(":")
            key = _META.get(label.strip())
            if key is None:
                continue
            if key == "base_index":
                col.meta[key] = _de_number(val)
            elif key == "coupon":
                col.meta[key] = _de_number(val)
            else:
                col.meta[key] = _de_date(val)
        missing = set(_META.values()) - set(col.meta)
        if missing:
            raise ValueError(f"{path.name}: {col.isin} lacks {sorted(missing)}")
        columns.append(col)

    rows = []
    nonempty = 0
    for r in range(header_row + 1, ws.max_row + 1):
        dcell = ws.cell(r, 2).value
        if not isinstance(dcell, dt.datetime):
            continue  # header block
        ref_cell = ws.cell(r, 3)
        ref = None
        if ref_cell.value is not None:
            ref = published_string(ref_cell.value, ref_cell.number_format)
            nonempty += 1
        ratios: list[str | None] = []
        for col in columns:
            cell = ws.cell(r, col.col)
            if cell.value is None:
                ratios.append(None)
            else:
                ratios.append(published_string(cell.value, cell.number_format))
                nonempty += 1
        rows.append((dcell.date(), ref, ratios))
    dates = [d for d, _, _ in rows]
    if dates != sorted(set(dates)):
        raise ValueError(f"{path.name}: dates not strictly increasing")
    return Archive(path.name, base, source_key, columns, rows, nonempty)


def _records(a: Archive) -> list:
    """What the builds read from an archive: its golden rows (one per published value, so blank
    cells count for nothing) and the instrument headers."""
    rows = golden_rows(a)
    if not rows:
        raise ValueError(f"{a.file}: no published value")
    return rows + [(c.isin, c.meta) for c in a.columns]


def golden_rows(a: Archive) -> list[list[str]]:
    """Normalized golden rows (base = base of the archive). A ref_index row is attached to the first
    ISIN alive that day."""
    out = []
    for d, ref, ratios in a.rows:
        alive = [c.isin for c, v in zip(a.columns, ratios) if v is not None]
        if ref is not None:
            if not alive:
                raise ValueError(f"{a.file}: {d} has a reference index but no live ISIN")
            out.append([ISSUER, alive[0], d.isoformat(), "ref_index", ref, a.base, a.source_key])
        for c, v in zip(a.columns, ratios):
            if v is not None:
                out.append([ISSUER, c.isin, d.isoformat(), "index_ratio", v, a.base, a.source_key])
    return out


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def instrument_toml(isin: str, per_base: list[tuple[Archive, Column]]) -> str:
    """data/instruments/<ISIN>.toml (SPEC §4.5) from the archive headers of every base."""
    meta = per_base[0][1].meta
    for a, c in per_base[1:]:
        for k in ("maturity_date", "dated_date", "coupon", "first_coupon_date"):
            if c.meta[k] != meta[k]:
                raise ValueError(f"{isin}: {k} differs between archives ({meta[k]} vs {c.meta[k]})")
    lines = [
        "# Generated by iice.golden.finanzagentur from the archive headers; do not edit by hand.",
        "# dated_date = archive header \"Zinsen ab\" (start of interest accrual). The archives give no",
        "# issue date, so issue_date is omitted.",
        f"id = {_toml_str(isin)}",
        'family = "DBR_EI"',
        f"dated_date = {_toml_str(meta['dated_date'])}",
        f"maturity_date = {_toml_str(meta['maturity_date'])}",
        f"coupon_percent = {_toml_str(meta['coupon'])}",
        f"first_coupon_date = {_toml_str(meta['first_coupon_date'])}",
        f"source = {_toml_str(per_base[0][0].source_key)}",
        "",
    ]
    for a, c in per_base:
        lines += [
            "[[base_reference_index]]",
            f"base = {_toml_str(a.base)}",
            f"value = {_toml_str(c.meta['base_index'])}",
            f"source = {_toml_str(a.source_key)}",
            "",
        ]
    return "\n".join(lines)


def run(out_dir: Path, raw_dir: Path, offline: bool, retrieved_on: str | None,
        instruments_dir: Path | None) -> dict[str, int]:
    # Every archive is downloaded and parsed before any golden file is written: eurostat reads them
    # together as the first publications, so a failed archive must leave the previous set whole.
    if not offline:
        for fname, (_, key, base) in ARCHIVES.items():
            with writer_lock(raw_dir):  # through the record: see retrieval.record_download
                data = download(BASE_URL + fname, raw_dir / fname,
                                lambda p, base=base, key=key: _records(parse_archive(p, base, key)))
                # Dated on receipt unless a day is given: a run may pass midnight between the archives.
                retrieval.record_download(raw_dir, fname, raw_dir / fname, data, retrieved_on or today(),
                                          out_dir / "manifest.csv")
    archives = [parse_archive(raw_dir / fname, base, key) for fname, (_, key, base) in ARCHIVES.items()]
    golden = [golden_rows(a) for a in archives]
    date = retrieval.dates(raw_dir, out_dir / "manifest.csv")
    hashes = {fname: sha256_file(raw_dir / fname) for fname in ARCHIVES}
    # Every date is resolved before the first write: a lookup that fails leaves the stored set whole.
    manifest = [[ISSUER, fname, BASE_URL + fname, date(fname, h), h, LICENCE] for fname, h in hashes.items()]
    stats: dict[str, int] = {}
    for (fname, (csv_name, _, _)), a, rows in zip(ARCHIVES.items(), archives, golden):
        _write_csv(out_dir / csv_name, GOLDEN_HEADER, rows)
        stats[fname] = a.nonempty_cells
        stats[csv_name] = len(rows)
        print(f"{fname}: non-empty data cells={a.nonempty_cells} -> {csv_name}: rows written={len(rows)}"
              f" ({'OK' if a.nonempty_cells == len(rows) else 'MISMATCH'})")
    _write_csv(out_dir / "manifest.csv", MANIFEST_HEADER, manifest)
    if instruments_dir is not None:
        by_isin: dict[str, list[tuple[Archive, Column]]] = {}
        for a in archives:
            for c in a.columns:
                by_isin.setdefault(c.isin, []).append((a, c))
        instruments_dir.mkdir(parents=True, exist_ok=True)
        for isin, per_base in sorted(by_isin.items()):
            (instruments_dir / f"{isin}.toml").write_text(instrument_toml(isin, per_base), encoding="utf-8")
        print(f"instruments written: {len(by_isin)}")
    return stats


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", default=str(root / "data" / "golden" / "finanzagentur"))
    p.add_argument("--raw", default=str(root / "data" / "raw" / "finanzagentur"))
    p.add_argument("--instruments", default=str(root / "data" / "instruments"),
                   help="write data/instruments/<ISIN>.toml ('' to skip)")
    p.add_argument("--offline", action="store_true", help="use the raw files already on disk")
    p.add_argument("--retrieved-on", default=None)
    a = p.parse_args(argv)
    stats = run(Path(a.out), Path(a.raw), a.offline, a.retrieved_on,
                Path(a.instruments) if a.instruments else None)
    ok = all(stats[f] == stats[ARCHIVES[f][0]] for f in ARCHIVES)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
