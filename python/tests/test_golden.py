"""Golden test through the Python binding: every row of data/golden/**/*.csv must
match exactly, as a string (SPEC §10). Same rules as the C++ runner
(cpp/tests/golden/test_golden.cpp): allow_unverified only for rows whose
computation reads an UNVERIFIED convention field (those fields are printed), the
`base` column passed as `base=`, and an empty golden directory is a failure.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib  # type: ignore[no-redef]

import iice

REPO = Path(__file__).resolve().parents[2]
GOLDEN = REPO / "data" / "golden"
SHOWN = 3


def golden_files() -> list[Path]:
    return sorted(p for p in GOLDEN.rglob("*.csv") if p.name != "manifest.csv")


def compute(eng: iice.Engine, row: dict[str, str], allow: bool, trace: bool = False) -> iice.Result:
    kwargs = dict(allow_unverified=allow, trace=trace, base=row["base"] or None)
    if row["quantity"] == "ref_index":
        return eng.reference_index(row["instrument_id"], row["date"], **kwargs)
    return eng.index_ratio(row["instrument_id"], row["date"], **kwargs)


def test_golden_rows_match_exactly() -> None:
    files = golden_files()
    assert files, f"no golden CSV under {GOLDEN}: the golden test cannot pass on an empty directory"
    eng = iice.Engine.from_data_dir(str(REPO / "data"))

    total = matched = 0
    unverified: set[str] = set()
    report: list[str] = []
    for path in files:
        with path.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        file_ok = 0
        for line, row in enumerate(rows, start=2):
            total += 1
            family = eng.instrument_family(row["instrument_id"])
            fields = eng.unverified_fields(family, row["quantity"])
            unverified.update(f"{family}.{f}" for f in fields)
            allow = bool(fields)
            try:
                got = str(compute(eng, row, allow).value)
            except iice.Error as e:  # a row that cannot be computed is a mismatch
                got = f"<{e}>"
            if got == row["expected"]:
                matched += 1
                file_ok += 1
            elif len(report) < SHOWN:
                try:
                    trace = compute(eng, row, allow, trace=True).explain()
                except iice.Error as e:
                    trace = str(e)
                report.append(
                    f"MISMATCH {path.name}:{line} {row['instrument_id']} {row['date']} {row['quantity']}"
                    f" base={row['base'] or '-'} expected {row['expected']} got {got}\n{trace}"
                )
        print(f"golden {path.name}: {file_ok}/{len(rows)} rows match")

    print("UNVERIFIED fields used (allow_unverified): " + (", ".join(sorted(unverified)) or "none"))
    print(f"golden total: {matched}/{total} rows match")
    assert total > 0, "golden files contain no rows"
    assert matched == total, f"{total - matched} golden rows differ:\n" + "\n\n".join(report)


def _anchor_day(instrument_id: str) -> int:
    """Anchor day of the instrument's convention: only day-1 anchors read a single month on the 1st."""
    ins = tomllib.loads((REPO / "data" / "instruments" / f"{instrument_id}.toml").read_text(encoding="utf-8"))
    conv = tomllib.loads((REPO / "data" / "conventions" / f"{ins['family']}.toml").read_text(encoding="utf-8"))
    return int(conv["anchor_day"]["value"])


def test_anchor_day_with_next_fixing_unpublished() -> None:
    """bj2025 publishes the Ref index for 2027-01-01 (depends on October 2026 only)
    while November 2026 is not in the fixings: weight 0, I1 must not be read."""
    eng = iice.Engine.from_data_dir(str(REPO / "data"))
    rows = []
    for path in golden_files():
        with path.open(newline="", encoding="utf-8") as fh:
            rows += [r for r in csv.DictReader(fh) if r["date"] == "2027-01-01" and _anchor_day(r["instrument_id"]) == 1]
    assert len(rows) >= 4
    for row in rows:
        r = compute(eng, row, allow=False, trace=True)
        assert str(r.value) == row["expected"], r.explain()
        months = [s["fields"]["ref_month"] for s in r.trace.steps if s["kind"] == "fixing"]
        assert months == ["2026-10"], r.explain()
