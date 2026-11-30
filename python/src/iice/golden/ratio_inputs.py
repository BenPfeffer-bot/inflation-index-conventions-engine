"""Discriminate the two readings of `ratio_inputs` for DBR€i/OBL€i against the Finanzagentur archives.

For every golden `index_ratio` row (ISIN, date D, base b), with B = the instrument's Basisindex in
base b and T6R5 = truncate to 6 decimals then HalfUp to 5:

  rounded_ref : ratio = T6R5(Ref_published(D) / B), Ref_published = the archive's ref_index of D;
  raw_ref     : ratio = T6R5(Ref_raw(D) / B), Ref_raw = unrounded daily interpolation recomputed
                from the first-publication fixings (revision 0) in base b:
                Ref_raw = H(m-3) + (d - 1) / D_m x (H(m-2) - H(m-3)).

Both are compared with the published ratio. All arithmetic is exact (fractions), no float.
The result is information for the convention owner; the convention field is not changed here.

Usage:
    python -m iice.golden.ratio_inputs [--data data] [--report <path>]

The report is printed on stdout; --report also writes it to a file.
"""

from __future__ import annotations

import argparse
import calendar
import csv
import datetime as dt
import sys
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]

from iice.golden.crosscheck import INDEX_ID, month_minus
from iice.ingest.common import read_fixings, repo_root


def t6r5(x: Fraction) -> Decimal:
    """Truncate toward zero to 6 decimals, then round HalfUp to 5 (x > 0 here)."""
    if x < 0:
        raise ValueError("negative value")
    six = Decimal(int(x * 10**6)).scaleb(-6)
    return six.quantize(Decimal("1e-5"), rounding=ROUND_HALF_UP)


def raw_ref(d: dt.date, fix: dict[tuple[str, str], str], base: str) -> Fraction | None:
    h3 = fix.get((month_minus(d, 3), base))
    h2 = fix.get((month_minus(d, 2), base))
    if h3 is None or h2 is None:
        return None
    h3f, h2f = Fraction(Decimal(h3)), Fraction(Decimal(h2))
    return h3f + Fraction(d.day - 1, calendar.monthrange(d.year, d.month)[1]) * (h2f - h3f)


def analyse(data: Path) -> tuple[dict[str, int], list[str], list[str]]:
    fix = {(f.ref_month, f.base): f.value
           for f in read_fixings(data / "fixings" / f"{INDEX_ID}.csv") if f.revision == 0}
    basis: dict[tuple[str, str], str] = {}
    for p in (data / "instruments").glob("*.toml"):
        with open(p, "rb") as fh:
            d = tomllib.load(fh)
        for b in d.get("base_reference_index", []):
            basis[(d["id"], b["base"])] = b["value"]

    counts = {"index_ratio_rows": 0, "match_rounded_ref": 0, "match_raw_ref": 0, "match_both": 0,
              "match_none": 0, "formulas_differ": 0, "skipped_no_ref": 0, "skipped_no_fixing": 0,
              "skipped_no_basisindex": 0, "published_ref_ne_T6R5_raw": 0}
    details: list[str] = []
    skipped: list[str] = []
    for path in sorted((data / "golden" / "finanzagentur").glob("archiv_*.csv")):
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        ref_pub = {(r["date"], r["base"]): r["expected"] for r in rows if r["quantity"] == "ref_index"}
        for r in rows:
            if r["quantity"] != "index_ratio":
                continue
            counts["index_ratio_rows"] += 1
            d, base, isin = dt.date.fromisoformat(r["date"]), r["base"], r["instrument_id"]
            pub = ref_pub.get((r["date"], base))
            b = basis.get((isin, base))
            raw = raw_ref(d, fix, base)
            if pub is None:
                counts["skipped_no_ref"] += 1
                continue
            if b is None:
                counts["skipped_no_basisindex"] += 1
                continue
            if raw is None:
                counts["skipped_no_fixing"] += 1
                skipped.append(f"{path.name} {r['date']} {isin} {base}: fixing "
                               f"{month_minus(d, 3)} or {month_minus(d, 2)} not in the store")
                continue
            if t6r5(raw) != Decimal(pub):
                counts["published_ref_ne_T6R5_raw"] += 1
            bf = Fraction(Decimal(b))
            a = t6r5(Fraction(Decimal(pub)) / bf)
            c = t6r5(raw / bf)
            exp = Decimal(r["expected"])
            ma, mc = a == exp, c == exp
            counts["match_rounded_ref"] += ma
            counts["match_raw_ref"] += mc
            counts["match_both"] += ma and mc
            counts["match_none"] += not ma and not mc
            if a != c:
                counts["formulas_differ"] += 1
                details.append(
                    f"{path.name} {r['date']} {isin} {base}: published={r['expected']} "
                    f"rounded_ref={a} raw_ref={c} ref_pub={pub} ref_raw={Decimal(raw.numerator) / Decimal(raw.denominator):.10f} "
                    f"basisindex={b} -> {'rounded_ref' if ma else 'raw_ref' if mc else 'neither'}")
    return counts, details, skipped


def render(counts: dict[str, int], details: list[str], skipped: list[str]) -> str:
    lines = [
        "ratio_inputs discrimination, DBR€i/OBL€i, Finanzagentur archives bj2015 + bj2025",
        "rounded_ref: ratio = T6R5(published ref_index / Basisindex)",
        "raw_ref    : ratio = T6R5(unrounded ref recomputed from revision-0 fixings / Basisindex)",
        "",
    ]
    lines += [f"{k} = {v}" for k, v in counts.items()]
    lines += ["", f"rows where the two formulas differ ({len(details)}):"]
    lines += details or ["(none)"]
    lines += ["", f"rows skipped for lack of a fixing ({len(skipped)}):"]
    lines += skipped or ["(none)"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data", default=str(root / "data"))
    p.add_argument("--report", default=None, help="also write the report to this file")
    a = p.parse_args(argv)
    counts, details, skipped = analyse(Path(a.data))
    text = render(counts, details, skipped)
    if a.report:
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        Path(a.report).write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
