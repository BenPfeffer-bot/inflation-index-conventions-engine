"""AFT (OATi) coefficient parser, golden selection and instruments, on stored samples of the AFT files.

Fixtures (python/tests/fixtures/aft_oati/) are cuts of the files saved from
https://www.aft.gouv.fr/en/oatis-key-figures on 2026-12-01, same sheet, header rows and number formats:
  current/      XLSX content under the .xls name, Coeff_FR rows 2026-02-28 .. 2026-03-03 (base 2025
                switch), with the stray text cell found outside the bond columns of the real file
  histo_start/  XLS (BIFF), Coeff_FR rows 1999-07-23 .. 1999-07-26 (dated date of the 3,40 % 2029)
  histo_end/    XLS (BIFF), Coeff_FR rows 2016-02-28 .. 2016-03-01 (last base-1998 day)
"""

import datetime as dt
import sys
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path

try:
    import iice.golden.aft_oati  # noqa: F401
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

pytest.importorskip("openpyxl")
pytest.importorskip("xlrd")

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]

from iice.golden import aft_oati as m  # noqa: E402
from iice.ingest import validate  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "aft_oati"
CURRENT = FIX / "current" / m.CURRENT.name
HISTO_START = FIX / "histo_start" / m.HISTO.name
HISTO_END = FIX / "histo_end" / m.HISTO.name
ISIN_2029 = "FR0000186413"


def _t6r5(x: Decimal) -> Decimal:
    return x.quantize(Decimal("1e-6"), ROUND_DOWN).quantize(Decimal("1e-5"), ROUND_HALF_UP)


def test_current_header_isins_and_base_refs():
    cf = m.parse_coef(CURRENT, m.CURRENT)
    got = [(b.kind, b.coupon, b.maturity.isoformat(), b.dated.isoformat(), b.base_ref, b.isin) for b in cf.bonds]
    assert got == [
        ("OATi", "0.10", "2028-03-01", "2016-03-01", "83.49197", "FR0013238268"),
        ("OATi", "3.40", "2029-07-25", "1999-07-25", "66.64518", ISIN_2029),
        ("OATi", "0.10", "2032-03-01", "2021-03-01", "86.87204", "FR0014003N51"),
        ("OATi", "0.10", "2036-03-01", "2020-03-01", "87.12242", "FR0013524014"),
        ("OATi", "0.55", "2039-03-01", "2023-03-01", "94.65873", "FR001400IKW5"),
    ]
    assert [d.isoformat() for d, _, _ in cf.rows] == ["2026-02-28", "2026-03-01", "2026-03-02", "2026-03-03"]
    assert cf.rows[1][1] == "99.95000"  # December 2025, base 2025 (reference of 1 March 2026)
    assert cf.rows[2][1:] == ("99.93774", ["1.19697", "1.49955", "1.15040", "1.14710", "1.05577"])
    assert cf.stray_cells == [(13, 10, "s")]


def test_current_golden_starts_on_switch_day():
    cf = m.parse_coef(CURRENT, m.CURRENT)
    rows, skipped = m.golden_rows(cf)
    assert {r[2] for r in rows} == {"2026-03-02", "2026-03-03"}
    assert {(r[5], r[6]) for r in rows} == {("2025=100", "aft-oati-coef")}
    assert sum(r[3] == "ref_index" for r in rows) == 2 and sum(r[3] == "index_ratio" for r in rows) == 10
    assert skipped["ref_index_before_golden_start"] == 2 and skipped["index_ratio_before_golden_start"] == 10
    assert len(rows) + sum(skipped.values()) == cf.nonempty_cells


def test_histo_xls_header_and_bonds_without_isin():
    cf = m.parse_coef(HISTO_END, m.HISTO)
    assert [b.kind for b in cf.bonds] == ["BTANi"] + ["OATi"] * 6
    assert [(b.coupon, b.maturity.isoformat()) for b in cf.bonds] == [
        ("0.45", "2016-07-25"), ("1.00", "2017-07-25"), ("1.30", "2019-07-25"), ("0.10", "2021-07-25"),
        ("2.10", "2023-07-25"), ("0.10", "2025-03-01"), ("3.40", "2029-07-25")]
    b2029 = cf.bonds[-1]
    assert (b2029.isin, b2029.dated, b2029.base_ref) == (ISIN_2029, dt.date(1999, 7, 25), "100.60000")
    assert [b.isin for b in cf.bonds[:-1]] == [None, None, None, None, "FR0010585901", "FR0012558310"]
    assert cf.rows[-1][:2] == (dt.date(2016, 3, 1), "126.03000")
    rows, skipped = m.golden_rows(cf)
    assert {r[1] for r in rows} == {ISIN_2029, "FR0010585901", "FR0012558310"}
    assert {(r[5], r[6]) for r in rows} == {("1998=100", "aft-oati-histo")}
    assert skipped["index_ratio_no_isin"] == 4 * len(cf.rows)
    assert len(rows) + sum(skipped.values()) == cf.nonempty_cells


def test_histo_ref_rows_need_a_live_bond_with_isin():
    cf = m.parse_coef(HISTO_START, m.HISTO)
    rows, skipped = m.golden_rows(cf)
    assert [(r[2], r[3], r[4]) for r in rows] == [
        ("1999-07-25", "ref_index", "100.60000"), ("1999-07-25", "index_ratio", "1.00000"),
        ("1999-07-26", "ref_index", rows[2][4]), ("1999-07-26", "index_ratio", rows[3][4])]
    assert skipped["ref_index_no_live_bond_with_isin"] == 2  # 1999-07-23 and 1999-07-24


@pytest.mark.parametrize("path,spec", [(CURRENT, m.CURRENT), (HISTO_START, m.HISTO), (HISTO_END, m.HISTO)])
def test_published_coefficient_is_t6r5_of_rounded_reference(path, spec):
    cf = m.parse_coef(path, spec)
    n = 0
    for _, ref, coefs in cf.rows:
        for b, v in zip(cf.bonds, coefs):
            if v is not None:
                assert _t6r5(Decimal(ref) / Decimal(b.base_ref)) == Decimal(v)
                n += 1
    assert n > 0


def test_wrong_base_header_is_refused():
    with pytest.raises(ValueError, match="A1/B1"):
        m.parse_coef(CURRENT, m.HISTO)


def test_more_than_five_decimals_is_refused():
    with pytest.raises(ValueError, match="more than 5 decimals"):
        m.five_decimals(1.234567, "0.00000", "x")
    assert m.five_decimals(1.0559, "General", "x") == "1.05590"


def test_instruments_merge_both_bases(tmp_path):
    files = [m.parse_coef(CURRENT, m.CURRENT), m.parse_coef(HISTO_END, m.HISTO)]
    recs = {r.isin: r for r in m.merge_instruments(files)}
    assert len(recs) == 7
    assert recs[ISIN_2029].base_refs == [("1998=100", "100.60000", "aft-oati-histo"),
                                         ("2025=100", "66.64518", "aft-oati-coef")]
    p = tmp_path / f"{ISIN_2029}.toml"
    p.write_text(m.instrument_toml(recs[ISIN_2029]), encoding="utf-8")
    with open(p, "rb") as fh:
        d = tomllib.load(fh)
    assert validate.check_instrument_keys(d) == []
    assert (d["family"], d["dated_date"], d["maturity_date"], d["coupon_percent"]) == \
        ("OATI", "1999-07-25", "2029-07-25", "3.40")


def test_archived_isins_carry_their_own_source_key():
    cf = m.parse_coef(HISTO_END, m.HISTO, isins=dict(m.ISINS))
    assert [b.isin for b in cf.bonds][4:] == [None, None, ISIN_2029]
    cf = m.parse_coef(HISTO_END, m.HISTO)
    assert [b.isin_source for b in cf.bonds][4:] == ["ecb-eligible-assets-2023-03-01"] * 2 + ["ecb-eligible-assets"]
