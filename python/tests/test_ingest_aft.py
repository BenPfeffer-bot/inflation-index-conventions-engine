"""AFT (OAT€i) coefficient parser, golden selection and cross-check, on stored samples of the AFT files.

Fixtures (python/tests/fixtures/aft/) are cuts of the files saved from
https://www.aft.gouv.fr/en/oateuroi-key-figures on 2026-12-01, same sheet, layout and formats:
  switch/   Coeff_ZE rows 2026-02-27 .. 2026-03-03 (base change), Ind_ZE months 2015-11/12, 2025-11/12,
            2026-01, 2026-04 (hand-entered cells only)
  na_2043/  Coeff_ZE rows 2023-07-23 .. 2023-07-26 ("#N/A" in the 2043 column before its dated date)
"""

import csv
import datetime as dt
import shutil
import sys
from pathlib import Path

try:
    import iice.golden.aft  # noqa: F401
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

openpyxl = pytest.importorskip("openpyxl")

from iice.golden import aft  # noqa: E402
from iice.ingest import validate  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
FIX = Path(__file__).resolve().parent / "fixtures" / "aft"
SWITCH = FIX / "switch" / aft.COEF_FILE
NA = FIX / "na_2043" / aft.COEF_FILE


def _bond(cf, maturity, coupon):
    return next(b for b in cf.bonds if b.maturity.isoformat() == maturity and b.coupon == coupon)


def test_header_and_isins():
    cf = aft.parse_coef(SWITCH)
    assert len(cf.bonds) == 14
    assert [b.isin for b in cf.bonds if b.isin is None] == [None]  # only the matured 0.10% 1 March 2026
    b = _bond(cf, "2038-07-25", "0.10")
    assert (b.isin, b.dated, b.base_ref) == ("FR001400AQH0", dt.date(2021, 7, 25), "83.45015")
    b = _bond(cf, "2037-03-01", "2.10")
    assert (b.isin, b.dated, b.base_ref) == ("FR001401B0I4", dt.date(2026, 3, 1), "100.61000")
    assert sorted(b.isin for b in cf.bonds if b.isin) == sorted(aft.ISINS.values())


def test_rows_and_published_strings():
    cf = aft.parse_coef(SWITCH)
    assert [d for d, _, _ in cf.rows] == [dt.date(2026, 2, 27) + dt.timedelta(days=i) for i in range(5)]
    by_date = {d: (ref, coefs) for d, ref, coefs in cf.rows}
    ref, coefs = by_date[dt.date(2026, 3, 1)]
    assert ref == "100.61000"
    i2026 = next(i for i, b in enumerate(cf.bonds) if b.isin is None)
    i2037 = next(i for i, b in enumerate(cf.bonds) if b.isin == "FR001401B0I4")
    assert coefs[i2026] == "1.22601" and coefs[i2037] == "1.00000"  # int 1, format General
    ref, coefs = by_date[dt.date(2026, 3, 2)]
    assert ref == "100.59065" and coefs[i2026] is None and coefs[i2037] == "0.99981"


def test_published_string():
    assert aft.published_string(1.2556, "General") == "1.25560"
    assert aft.published_string(100.61, "0.00000") == "100.61000"
    with pytest.raises(ValueError):
        aft.published_string(1.234567, "General")
    with pytest.raises(ValueError):
        aft.published_string(1.2, "0.00%")
    with pytest.raises(ValueError):
        aft.published_string("#N/A", "0.00000")


def test_golden_selection_around_the_base_change():
    cf = aft.parse_coef(SWITCH)
    rows, skipped = aft.golden_rows(cf)
    dates = {(r[2], r[3]) for r in rows}
    assert ("2026-02-28", "ref_index") not in dates and ("2026-02-28", "index_ratio") not in dates
    assert ("2026-03-01", "ref_index") in dates
    ratio_0301 = [r for r in rows if r[2] == "2026-03-01" and r[3] == "index_ratio"]
    assert [r[1] for r in ratio_0301] == ["FR001401B0I4"]  # only the bond dated 2026-03-01
    assert len([r for r in rows if r[2] == "2026-03-02" and r[3] == "index_ratio"]) == 13
    assert all(r[5] == "2025=100" and r[6] == "aft-oatei-coef" and r[0] == "AFT" for r in rows)
    assert len(rows) + sum(skipped.values()) == cf.nonempty_cells
    assert skipped["index_ratio_no_isin"] == 3  # 0.10% 2026 on 02-27, 02-28, 03-01


def test_na_before_dated_date_is_no_value():
    cf = aft.parse_coef(NA)
    i2043 = next(i for i, b in enumerate(cf.bonds) if b.isin == "FR001400QCA1")
    vals = {d: coefs[i2043] for d, _, coefs in cf.rows}
    assert vals[dt.date(2023, 7, 24)] is None and vals[dt.date(2023, 7, 25)] == "1.00000"
    assert cf.na_before_dated == 2  # 07-23, 07-24


def test_na_after_dated_date_is_an_error(tmp_path):
    p = tmp_path / aft.COEF_FILE
    shutil.copy(NA, p)
    wb = openpyxl.load_workbook(p)
    ws = wb["Coeff_ZE"]
    col = next(c for c in range(3, ws.max_column + 1) if ws.cell(4, c).value == dt.datetime(2043, 7, 25))
    ws.cell(ws.max_row, col).value = "#N/A"  # 2023-07-26, after the dated date
    wb.save(p)
    with pytest.raises(ValueError):
        aft.parse_coef(p)


def test_instrument_toml_is_valid():
    import tomllib

    cf = aft.parse_coef(SWITCH)
    d = tomllib.loads(aft.instrument_toml(_bond(cf, "2038-07-25", "0.10")))
    assert validate.check_instrument_keys(d) == []
    assert d["family"] == "OAT_EI" and d["dated_date"] == "2021-07-25" and d["coupon_percent"] == "0.10"
    assert d["base_reference_index"] == [{"base": "2025=100", "value": "83.45015", "source": "aft-oatei-coef"}]


def test_run_writes_golden_manifest_and_instruments(tmp_path):
    assert aft.run(tmp_path / "golden", FIX / "switch", tmp_path / "instruments") == 0
    with open(tmp_path / "golden" / aft.GOLDEN_CSV, newline="") as fh:
        r = csv.reader(fh)
        assert next(r) == aft.GOLDEN_HEADER
        assert len(list(r)) == 1 + 1 + 2 * (1 + 13)  # 03-01 ref + 2037; 03-02/03 ref + 13 bonds
    with open(tmp_path / "golden" / "manifest.csv", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["url"] == aft.PAGE_URL and len(rows[0]["sha256"]) == 64 and rows[0]["licence"] == "UNVERIFIED"
    assert len(list((tmp_path / "instruments").glob("FR*.toml"))) == 13


def test_crosscheck_on_sample():
    rep = aft.crosscheck(FIX / "switch", REPO / "data" / "fixings" / "HICPXT_EA.csv")
    assert rep["ipch_2015=100"]["identical"] == rep["ipch_2015=100"]["months"] == 3  # 2015-12, 2025-11, 2025-12
    # base-2025 column: 2026-04 reads 102.96 while the index column (the value used) reads 103.02
    assert rep["ipch_index_vs_2025_column"] == [("2026-04", "103.02", "102.96")]
    assert [m for m, *_ in rep["ipch_2025=100"]["diffs"]] == ["2026-04"]
    assert rep["ipch_index_column_2025"]["diffs"] == []
    assert rep["first_of_month"] == {**rep["first_of_month"], "checked": 1, "identical": 1, "diffs": []}


def test_ratio_inputs_evidence_on_repo_golden():
    if not (REPO / "data" / "golden" / "aft" / aft.GOLDEN_CSV).exists():
        pytest.skip("AFT golden not generated")
    counts, details = aft.ratio_inputs_report(REPO / "data")
    assert counts["match_none"] == 0 and counts["formulas_differ"] > 0
    assert all(line.endswith("-> rounded_ref") for line in details)


@pytest.mark.skipif(not (REPO / "data" / "raw" / "aft" / aft.COEF_FILE).exists(), reason="raw AFT file absent")
def test_repo_golden_is_reproducible(tmp_path):
    aft.run(tmp_path, REPO / "data" / "raw" / "aft", None)
    for name in (aft.GOLDEN_CSV, "manifest.csv"):
        assert (tmp_path / name).read_bytes() == (REPO / "data" / "golden" / "aft" / name).read_bytes()
