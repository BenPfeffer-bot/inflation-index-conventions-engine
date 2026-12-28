"""Cross-check the fixings store against the Finanzagentur reference indices (ADR-0010).

For DBR€i/OBL€i the daily reference index on the 1st of month m equals the HICPxT fixing of month
m-3 as first published (archive header: "der tägliche Referenzindex für den ersten Tag des Monats m
entspricht dem HVPI des Monats m-3"). Each golden `ref_index` row dated on the 1st is compared, as
a decimal number, in the row's `base`, with:

  - the revision-0 fixing of the store (self-consistency: the ingestion rule applied twice must give
    0 gaps; this decides the exit code);
  - the latest stored revision, i.e. the current Eurostat value (information: first publication
    vs. current value; reported, never corrected).

Usage:
    python -m iice.golden.crosscheck [--data data] [--report path]
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from decimal import Decimal
from pathlib import Path

from iice.ingest.common import read_fixings, repo_root

INDEX_ID = "HICPXT_EA"
LAG_MONTHS = 3
# golden source key -> base of the fixings it was computed from
BASE_BY_SOURCE = {
    "finanzagentur-archiv-bj2015": "2015=100",
    "finanzagentur-archiv-bj2025": "2025=100",
}


def month_minus(d: dt.date, n: int) -> str:
    y, m = divmod(d.year * 12 + (d.month - 1) - n, 12)
    return f"{y:04d}-{m + 1:02d}"


def crosscheck(data_dir: Path) -> tuple[list[dict], dict[str, int]]:
    fixings: dict[tuple[str, str], list] = {}
    for f in read_fixings(data_dir / "fixings" / f"{INDEX_ID}.csv"):
        if f.vintage != "substitute":
            fixings.setdefault((f.ref_month, f.base), []).append(f)
    results = []
    counts = {"checked": 0, "first_ok": 0, "first_gap": 0, "missing": 0, "current_differs": 0}
    for path in sorted((data_dir / "golden" / "finanzagentur").glob("archiv_*.csv")):
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row["quantity"] != "ref_index":
                    continue
                d = dt.date.fromisoformat(row["date"])
                if d.day != 1:
                    continue
                counts["checked"] += 1
                base = row["base"]
                month = month_minus(d, LAG_MONTHS)
                stored = sorted(fixings.get((month, base), []), key=lambda f: f.revision)
                exp = Decimal(row["expected"])
                if not stored:
                    counts["missing"] += 1
                    status, current = "missing", ""
                else:
                    first_ok = Decimal(stored[0].value) == exp
                    counts["first_ok" if first_ok else "first_gap"] += 1
                    status = "first_ok" if first_ok else "first_gap"
                    current = stored[-1].value
                    if Decimal(current) != exp:
                        counts["current_differs"] += 1
                results.append({
                    "file": path.name, "date": row["date"], "fixing_month": month, "base": base,
                    "finanzagentur": row["expected"],
                    "first_publication": stored[0].value if stored else "",
                    "first_source": stored[0].source_key if stored else "",
                    "eurostat_current": current, "status": status,
                    "current_differs": "yes" if current and Decimal(current) != exp else "no",
                })
    return results, counts


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data", default=str(repo_root() / "data"))
    p.add_argument("--report", default=None, help="write the full comparison as CSV")
    a = p.parse_args(argv)
    results, counts = crosscheck(Path(a.data))
    if a.report:
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        with open(a.report, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(results[0].keys()) if results else ["status"],
                               lineterminator="\n")
            w.writeheader()
            w.writerows(results)
    for r in results:
        if r["status"] != "first_ok":
            print(f"GAP {r['status']} {r['file']} {r['date']} fixing {r['fixing_month']} {r['base']}: "
                  f"finanzagentur={r['finanzagentur']} first_publication={r['first_publication'] or '-'}")
    for r in results:
        if r["current_differs"] == "yes":
            print(f"info first publication != current Eurostat: {r['fixing_month']} {r['base']} "
                  f"{r['first_publication']} -> {r['eurostat_current']}")
    gaps = counts["first_gap"] + counts["missing"]
    print(" ".join(f"{k}={v}" for k, v in counts.items()) + f" ecarts={gaps}")
    return 0 if counts["checked"] and gaps == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
