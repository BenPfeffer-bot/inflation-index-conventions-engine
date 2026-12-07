"""Japan CPI, all items less fresh food (全国 生鮮食品を除く総合), from the Statistics Bureau CSV files.

Source page: https://www.stat.go.jp/data/cpi/1.html (集計結果). The national monthly CSV of each base is
served without any key, in CP932:

    2025=100  https://www.stat.go.jp/data/cpi/2025/csv/zmi2025aa.csv   2025-01 ..
    2020=100  https://www.stat.go.jp/data/cpi/2020/csv/zmi2020aa.csv   2020-01 ..
    2015=100  https://www.stat.go.jp/data/cpi/2015/csv/zmi2015aa.csv   2015-01 .. 2021-06

Layout: rows 1-5 are headers (row 3 carries the item codes, the series is the column coded `0161`),
then one row per month (`YYYYMM`) with the index to 3 decimals.

The Statistics Bureau publishes the official index to ONE decimal and the 3-decimal figures as
reference values (« 公式の数値については、従来と同様、指数と変化率は小数第1位までの表章とします。 »,
https://www.stat.go.jp/data/cpi/1.html). The MoF Ref Index of the 10th is the 1-decimal figure: all
the MoF files of data/raw/mof agree with the 3-decimal value rounded half up to one decimal
(evidence: `python -m iice.golden.mof ratio-inputs`). The fixings store therefore holds the 1-decimal figure, derived by
that rounding; `tie_cases` in the report counts the months whose 3-decimal value ends in 50, the
only ones where the rounding could differ from the Bureau's own.

Usage:
    python -m iice.ingest.statjp fetch --out data/raw/statjp
    python -m iice.ingest.statjp build --data data
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
import time
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from iice.ingest.common import Fixing, download, merge_fixings, read_fixings, repo_root, sha256_file, today, write_fixings

INDEX_ID = "JPCPI_XFF"
PUBLISHER = "Statistics Bureau of Japan"
ITEM_CODE = "0161"  # 生鮮食品を除く総合 / All items, less fresh food
BASE_URL = "https://www.stat.go.jp/data/cpi/{b}/csv/zmi{b}aa.csv"


@dataclass(frozen=True)
class BaseSpec:
    base: str  # "2020=100"
    year: int
    source_key: str

    @property
    def file(self) -> str:
        return f"zmi{self.year}aa.csv"

    @property
    def url(self) -> str:
        return BASE_URL.format(b=self.year)


BASES = (
    BaseSpec("2015=100", 2015, "statjp-zmi2015"),
    BaseSpec("2020=100", 2020, "statjp-zmi2020"),
    BaseSpec("2025=100", 2025, "statjp-zmi2025"),
)


def parse_zmi(data: bytes, where: str = "zmi") -> dict[str, str]:
    """{ 'YYYY-MM': value string as served } for the item coded 0161."""
    rows = list(csv.reader(io.StringIO(data.decode("cp932"))))
    if len(rows) < 6 or not rows[2] or not rows[2][0].startswith("類・品目符号"):
        raise ValueError(f"{where}: unexpected header (row 3 = {rows[2][:2] if len(rows) > 2 else None})")
    cols = [i for i, c in enumerate(rows[2]) if c.strip() == ITEM_CODE]
    if len(cols) != 1:
        raise ValueError(f"{where}: item code {ITEM_CODE} found in {len(cols)} columns")
    col = cols[0]
    if "less fresh food" not in rows[1][col]:
        raise ValueError(f"{where}: column {col} is {rows[1][col]!r}, not « All items, less fresh food »")
    out: dict[str, str] = {}
    for r in rows[3:]:
        if not r or not r[0].strip().isdigit() or len(r[0].strip()) != 6:
            continue
        ym = r[0].strip()
        month = f"{ym[:4]}-{ym[4:]}"
        v = r[col].strip()
        if v in ("", "-"):
            continue
        d = Decimal(v)  # raises on junk
        if d <= 0:
            raise ValueError(f"{where}: {month} value {v}")
        if month in out:
            raise ValueError(f"{where}: duplicate month {month}")
        out[month] = v
    if not out:
        raise ValueError(f"{where}: no data row")
    return out


def one_decimal(value: str) -> str:
    return str(Decimal(value).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def is_tie(value: str) -> bool:
    """True when the 3-decimal figure ends in 50 (rounding to one decimal is a tie decision)."""
    d = Decimal(value)
    return (d * 100) % 10 == 5 and d == d.quantize(Decimal("0.01"))


def raw_path(raw_dir: Path, spec: BaseSpec) -> Path:
    return raw_dir / spec.file


def fetch(raw_dir: Path) -> list[str]:
    lines = []
    for i, spec in enumerate(BASES):
        if i:
            time.sleep(1.2)
        data = download(spec.url, raw_path(raw_dir, spec),
                        lambda p, spec=spec: parse_zmi(p.read_bytes(), spec.file))
        s = parse_zmi(data, spec.file)
        months = sorted(s)
        lines.append(f"{spec.base}: {spec.file} {raw_path(raw_dir, spec).stat().st_size} bytes sha256 {sha256_file(raw_path(raw_dir, spec))} "
                     f"{len(months)} months {months[0]}..{months[-1]}")
    return lines


def load_all(raw_dir: Path) -> dict[str, dict[str, str]]:
    return {s.base: parse_zmi(raw_path(raw_dir, s).read_bytes(), s.file) for s in BASES}


def build_snapshot(series: dict[str, dict[str, str]], retrieved_on: str) -> list[Fixing]:
    rows: list[Fixing] = []
    for spec in BASES:
        for month, v in sorted(series[spec.base].items()):
            rows.append(Fixing(INDEX_ID, month, spec.base, one_decimal(v), "final", 0, PUBLISHER, "",
                               spec.source_key, retrieved_on))
    return rows


def report(series: dict[str, dict[str, str]]) -> str:
    lines = []
    for spec in BASES:
        s = series[spec.base]
        months = sorted(s)
        ties = [m for m in months if is_tie(s[m])]
        lines.append(f"{spec.base}: {len(months)} months {months[0]}..{months[-1]}; tie_cases={len(ties)}"
                     + (f" ({', '.join(f'{m} {s[m]}' for m in ties)})" if ties else ""))
    return "\n".join(lines) + "\n"


def update_fixings(data_dir: Path, retrieved_on: str | None = None) -> tuple[dict, str]:
    series = load_all(data_dir / "raw" / "statjp")
    out = data_dir / "fixings" / f"{INDEX_ID}.csv"
    snapshot = build_snapshot(series, retrieved_on or today())
    merged, stats = merge_fixings(read_fixings(out), snapshot)
    write_fixings(out, merged)
    stats["rows"] = len(merged)
    return stats, report(series)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", choices=["fetch", "build"])
    p.add_argument("--out", default=str(repo_root() / "data" / "raw" / "statjp"), help="fetch: raw directory")
    p.add_argument("--data", default=str(repo_root() / "data"), help="build: data directory")
    p.add_argument("--retrieved-on", default=None)
    a = p.parse_args(argv)
    if a.command == "fetch":
        print("\n".join(fetch(Path(a.out))))
        return 0
    stats, text = update_fixings(Path(a.data), a.retrieved_on)
    print(text + f"{INDEX_ID}: new={stats['new']} unchanged={stats['unchanged']} revised={stats['revised']} "
          f"total_rows={stats['rows']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
