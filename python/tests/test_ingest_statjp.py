"""Statistics Bureau CPI parser (JPCPI_XFF) on stored cuts of the national CSV files.

Fixtures (python/tests/fixtures/statjp/): the four header rows plus the columns « 類・品目 », « 総合 », « 食料 »
and the item 0161 (« All items, less fresh food »), a few months of each base, CP932 as served.
"""

import sys
from decimal import Decimal
from pathlib import Path

try:
    import iice.ingest.statjp  # noqa: F401
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from iice.ingest import statjp as m  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "statjp"


def _load(year: int) -> dict[str, str]:
    return m.parse_zmi((FIX / f"zmi{year}aa_sample.csv").read_bytes(), f"zmi{year}")


def test_parse_selects_item_0161_as_served():
    assert _load(2020) == {"2021-06": "99.502", "2026-06": "113.127", "2026-09": "113.803"}
    assert _load(2025) == {"2026-06": "101.721", "2026-10": "102.939"}
    assert _load(2015) == {"2021-06": "101.727"}


def test_one_decimal_is_half_up_of_the_three_decimal_value():
    assert m.one_decimal("113.127") == "113.1"
    assert m.one_decimal("99.502") == "99.5"
    assert m.one_decimal("99.250") == "99.3"  # tie: half up
    assert m.one_decimal("102.939") == "102.9"
    assert m.is_tie("99.250") and m.is_tie("100.750") and not m.is_tie("99.251") and not m.is_tie("99.502")


def test_parse_rejects_a_wrong_item_column_or_header():
    data = (FIX / "zmi2020aa_sample.csv").read_bytes().decode("cp932")
    with pytest.raises(ValueError, match="item code 0161"):
        m.parse_zmi(data.replace("0161", "0162").encode("cp932"), "x")
    with pytest.raises(ValueError, match="unexpected header"):
        m.parse_zmi(b"a,b\r\n1,2\r\n", "x")
    with pytest.raises(ValueError, match="not « All items, less fresh food »"):
        m.parse_zmi(data.replace("All items, less fresh food", "All items").encode("cp932"), "x")


def test_snapshot_rows_are_final_revision_zero_in_their_base():
    series = {"2015=100": _load(2015), "2020=100": _load(2020), "2025=100": _load(2025)}
    rows = m.build_snapshot(series, "2026-12-01")
    assert len(rows) == 6
    got = {(r.base, r.ref_month): (r.value, r.vintage, r.revision, r.source_key) for r in rows}
    assert got[("2020=100", "2026-06")] == ("113.1", "final", 0, "statjp-zmi2020")
    assert got[("2025=100", "2026-06")] == ("101.7", "final", 0, "statjp-zmi2025")
    assert got[("2015=100", "2021-06")] == ("101.7", "final", 0, "statjp-zmi2015")
    assert all(r.index_id == "JPCPI_XFF" and Decimal(r.value) == Decimal(r.value).quantize(Decimal("0.1")) for r in rows)


def test_report_counts_months_and_ties():
    series = {s.base: _load(int(s.year)) for s in m.BASES}
    text = m.report(series)
    assert "2020=100: 3 months 2021-06..2026-09; tie_cases=0" in text
    assert "2025=100: 2 months 2026-06..2026-10; tie_cases=0" in text
