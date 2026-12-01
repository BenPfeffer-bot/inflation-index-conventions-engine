"""MoF JGBi coefficient files: parser and golden selection, on stored cuts of the Excel files.

Fixtures (python/tests/fixtures/mof/) are cuts of files downloaded on 2026-12-01 from
https://www.mof.go.jp/english/policy/jgbs/topics/bond/10year_inflation/coefficient.htm, same rows 1-5, three
consecutive days each, written as XLS:
  Ekeisuu20260810.xls   2026-09-08 .. 09-10, last day of the August file (Ref Index in base 2020)
  Ekeisuu20260910.xls   2026-09-10 .. 09-12, first day of the September file (Ref Index in base 2025)
  Ekeisuu20241010.xls   2024-10-10 .. 10-12, row 3 without the « Indexation Coefficient » label, with the MoF note
The ISINs below are placeholders of the tests, not data.
"""

import datetime as dt
import sys
from pathlib import Path

try:
    import iice.golden.mof  # noqa: F401
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

pytest.importorskip("xlrd")

from iice.golden import mof as m  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "mof"
AUG, SEP, OCT24 = (FIX / n for n in ("Ekeisuu20260810.xls", "Ekeisuu20260910.xls", "Ekeisuu20241010.xls"))
FAKE = m.IsinTable({i: (f"XX{i:010d}", "test") for i in range(17, 32)})


def test_parse_header_issues_and_reference_cpi():
    p = m.parse_period(AUG)
    assert (p.first, p.last) == (dt.date(2026, 9, 8), dt.date(2026, 9, 10))
    assert p.issues == list(range(22, 32))
    assert p.reference_cpi == {22: "99.8", 23: "100.7", 24: "101.4", 25: "102.2", 26: "101.1",
                               27: "100.0", 28: "104.1", 29: "106.4", 30: "109.6", 31: "112.2"}
    day, ref, coefs = p.rows[-1]
    assert (day, ref) == (dt.date(2026, 9, 10), "113.1")
    assert coefs[0] == "1.15832" and coefs[5] == "1.131"  # issue 27 = 1.13100, shortest string kept
    assert p.cells == 3 * (1 + 10)


def test_file_without_coefficient_label_and_with_note_parses():
    p = m.parse_period(OCT24)
    assert p.issues[0] == 20 and p.issues[-1] == 29 and len(p.rows) == 3
    assert p.rows[0][:2] == (dt.date(2024, 10, 10), "108.3")


def test_switch_day_ref_index_is_in_base_2020_then_2025():
    assert m.ref_base_of(dt.date(2026, 9, 10), dt.date(2026, 8, 10)) == "2020=100"
    assert m.ref_base_of(dt.date(2026, 9, 10), dt.date(2026, 9, 10)) == "2025=100"
    assert m.base_of(dt.date(2026, 9, 10)) == "2020=100" and m.base_of(dt.date(2026, 9, 11)) == "2025=100"
    pa, ps = m.parse_period(AUG), m.parse_period(SEP)
    assert pa.rows[-1][1] == "113.1" and ps.rows[0][1] == "101.7"
    assert pa.rows[-1][2] == ps.rows[0][2]  # the coefficients of the shared day agree


def test_golden_keeps_both_ref_index_rows_of_the_shared_day_and_each_ratio_once():
    rows, skipped = m.golden_rows([m.parse_period(AUG), m.parse_period(SEP)], FAKE)
    ref = [(r[2], r[4], r[5]) for r in rows if r[3] == "ref_index"]
    assert ref == [("2026-09-08", "113.094", "2020=100"), ("2026-09-09", "113.097", "2020=100"),
                   ("2026-09-10", "113.100", "2020=100"), ("2026-09-10", "101.700", "2025=100"),
                   ("2026-09-11", "101.713", "2025=100"), ("2026-09-12", "101.727", "2025=100")]
    ratios = [r for r in rows if r[3] == "index_ratio"]
    assert len(ratios) == 5 * 10  # 09-08, 09-09, 09-10 (once), 09-11, 09-12
    assert len({(r[1], r[2]) for r in ratios}) == len(ratios)
    assert {r[5] for r in ratios if r[2] <= "2026-09-10"} == {"2020=100"}
    assert {r[5] for r in ratios if r[2] > "2026-09-10"} == {"2025=100"}
    assert skipped == {"issue_before_22": 0, "issue_without_instrument": 0, "ref_index_no_live_issue_with_isin": 0}


def test_golden_counts_what_it_leaves_out():
    partial = m.IsinTable({i: (f"XX{i:010d}", "test") for i in range(22, 30)})
    rows, skipped = m.golden_rows([m.parse_period(OCT24)], partial)
    assert skipped["issue_before_22"] == 2 * 3  # issues 20 and 21, three days
    assert skipped["issue_without_instrument"] == 0
    assert all(r[1] != "XX0000000020" for r in rows)
    none = m.IsinTable({})
    rows, skipped = m.golden_rows([m.parse_period(OCT24)], none)
    assert rows == [] and skipped["issue_without_instrument"] == 8 * 3 and skipped["ref_index_no_live_issue_with_isin"] == 3


def test_number_string_refuses_more_than_five_decimals():
    assert m.number_string(1.0, "x") == "1.0" and m.number_string(113.1, "x") == "113.1"
    with pytest.raises(ValueError, match="more than 5 decimals"):
        m.number_string(1.0000001, "x")
    with pytest.raises(ValueError, match="non-numeric"):
        m.number_string("1.0", "x")


def test_fixed_pads_to_the_engine_decimals():
    assert m.fixed("1.036", 5) == "1.03600" and m.fixed("103.6", 3) == "103.600" and m.fixed("1.15832", 5) == "1.15832"
    with pytest.raises(ValueError):
        m.fixed("1.036001", 5 - 3)
