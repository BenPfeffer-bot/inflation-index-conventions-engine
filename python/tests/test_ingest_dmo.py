"""DMO (UK index-linked gilts, 3-month lag) parsers, golden selection and instruments, on stored extracts.

Fixtures (python/tests/fixtures/dmo/) are cuts of the files saved by hand on 2026-12-01 into
data/raw/dmo/ (dmo.gov.uk refuses automated clients):
  d10c_head.xml             report D10C, same element layout: the first 4 daily rows of the 0 1/8 % IL 2031
                            (GB00BNNGP551) and of the 1 1/4 % IL 2017 (GB00B0V3WQ75)
  annex_a_page.txt          page 30 of infmemadd100326.pdf (Annex A), text layer as read by pypdf
  prospectus_pages_1_4.txt  pages 1-4 of prosp240626a.pdf, text layer as read by pypdf
The rows of the 1 1/4 % IL 2017 tail and of the 0 1/8 % IL 2019 used below are copied from the same D10C.
"""

import datetime as dt
import shutil
import sys
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

try:
    import iice.golden.dmo  # noqa: F401
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]

from iice.golden import dmo as m  # noqa: E402
from iice.ingest import validate  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "dmo"
ROOT = Path(__file__).resolve().parents[2]
D10C = FIX / "d10c_head.xml"
ISIN_2031 = "GB00BNNGP551"
ISIN_2017 = "GB00B0V3WQ75"


def _d(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def _annex():
    return m.parse_annex_a((FIX / "annex_a_page.txt").read_text(encoding="utf-8"))


def _tail_2017() -> m.Gilt:
    """First row and the last 11 rows of the 1 1/4 % IL 2017, as published (the middle is not needed)."""
    g = m.Gilt(ISIN_2017, "1¼% Index-linked Treasury Gilt 2017")
    g.rows = [(_d("2006-02-08"), "1.00000", "193.72500"),
              (_d("2017-11-12"), "1.41875", "274.84667"), (_d("2017-11-13"), "1.41882", "274.86000"),
              (_d("2017-11-14"), "1.41943", "274.87333"), (_d("2017-11-15"), "1.41943", "274.88667"),
              (_d("2017-11-16"), "1.41943", "274.90000"), (_d("2017-11-17"), "1.41943", "274.91333"),
              (_d("2017-11-18"), "1.41943", "274.92667"), (_d("2017-11-19"), "1.41943", "274.94000"),
              (_d("2017-11-20"), "1.41943", "274.95333"), (_d("2017-11-21"), "1.41943", "274.96667"),
              (_d("2017-11-22"), "1.41943", "274.98000")]
    return g


# ---------------------------------------------------------------- titles and numbers

@pytest.mark.parametrize("text,expected", [("0⅛", Fraction(1, 8)), ("1⅞", Fraction(15, 8)), ("4⅛", Fraction(33, 8)),
                                           ("0 1/8", Fraction(1, 8)), ("1 7/8", Fraction(15, 8)),
                                           ("0¾", Fraction(3, 4)), ("2", Fraction(2)), ("1 1/8", Fraction(9, 8))])
def test_coupon_fraction(text, expected):
    assert m.coupon_fraction(text) == expected


def test_coupon_fraction_refuses_garbage():
    with pytest.raises(ValueError):
        m.coupon_fraction("abc")


def test_coupon_percent_exact():
    assert m.coupon_percent(Fraction(1, 8)) == "0.125"
    assert m.coupon_percent(Fraction(2)) == "2"
    with pytest.raises(ValueError):
        m.coupon_percent(Fraction(1, 3))


def test_title_key_same_for_both_spellings():
    assert m.title_key("0 1/8% Index-linked Treasury Gilt 2031") == (Fraction(1, 8), 2031)
    assert m.title_key("0⅛% Index-linked Treasury Gilt 2031") == (Fraction(1, 8), 2031)
    assert m.title_key("0 1/8% Index-Linked Treasury Gilt 2056") == (Fraction(1, 8), 2056)  # capital L in D10C
    assert m.title_key("4⅛% Index-linked Treasury Stock 2030") == (Fraction(33, 8), 2030)


def test_round5_ties_up_and_exact():
    assert m.round5(Fraction(173774193548387, 10**12)) == Decimal("173.77419")
    assert m.round5(Fraction(1000005, 10**6)) == Decimal("1.00001")  # tie goes up
    assert m.round5(Fraction(1000004999, 10**9)) == Decimal("1.00000")
    with pytest.raises(ValueError):
        m.round5(Fraction(-1))


def test_dmo_worked_example_20_july_2001():
    # dmo-formulae Annex B p.25: 173.1 + 19/31 x (174.2 - 173.1) = 173.77419 (April and May 2001 RPI)
    fix = {"2001-04": Fraction(Decimal("173.1")), "2001-05": Fraction(Decimal("174.2"))}
    raw = m.raw_reference(_d("2001-07-20"), fix)
    assert m.round5(raw) == Decimal("173.77419")


def test_raw_reference_first_day_needs_only_m_minus_3():
    fix = {"2026-10": Fraction(Decimal("424.5"))}  # November 2026 not published yet
    assert m.raw_reference(_d("2027-01-01"), fix) == Fraction(Decimal("424.5"))
    assert m.raw_reference(_d("2027-01-02"), fix) is None


# ---------------------------------------------------------------- D10C

def test_parse_d10c_head():
    gilts = m.parse_d10c(D10C)
    assert [g.isin for g in gilts] == [ISIN_2031, ISIN_2017]
    g = gilts[0]
    assert g.name == "0 1/8% Index-linked Treasury Gilt 2031"
    assert g.first == (_d("2021-01-28"), "1.00000", "293.60323")
    assert g.last == (_d("2021-01-31"), "0.99974", "293.52581")
    assert len(g.rows) == 4 and len(gilts[1].rows) == 4


def _xml(rows: list[tuple[str, str, str]], name: str = "0 1/8% Index-linked Treasury Gilt 2031",
         isin: str = ISIN_2031) -> bytes:
    body = "".join(
        f'<GILTS INSTRUMENT_NAME="{name}" ISIN_CODE="{isin}" SETTLEMENT_DATE="{d}T00:00:00" '
        f'INDEX_RATIO_OR_RPI="{r}"><REFERENCE_RPI REFERENCE_RPI="{f}" /></GILTS>' for d, r, f in rows)
    return f"<Data>{body}</Data>".encode()


def _parse(raw: bytes):
    import io
    return m.parse_d10c(io.BytesIO(raw))


def test_parse_d10c_refuses_a_gap_between_days():
    with pytest.raises(ValueError, match="jumps"):
        _parse(_xml([("2021-01-28", "1.00000", "293.60323"), ("2021-01-30", "0.99982", "293.55161")]))


def test_parse_d10c_refuses_a_first_ratio_other_than_one():
    with pytest.raises(ValueError, match="not 1.00000"):
        _parse(_xml([("2021-01-28", "0.99991", "293.60323")]))


def test_parse_d10c_refuses_a_number_that_is_not_five_decimals():
    with pytest.raises(ValueError, match="5-decimal"):
        _parse(_xml([("2021-01-28", "1.0000", "293.60323")]))


def test_parse_d10c_refuses_unexpected_structure():
    raw = b'<Data><GILTS INSTRUMENT_NAME="x" ISIN_CODE="GB0000000001" SETTLEMENT_DATE="2021-01-28T00:00:00" ' \
          b'INDEX_RATIO_OR_RPI="1.00000"/></Data>'
    with pytest.raises(ValueError, match="unexpected structure"):
        _parse(raw)


def test_parse_d10c_refuses_two_names_for_one_isin():
    rows = _xml([("2021-01-28", "1.00000", "293.60323")]) + b""
    a = rows.decode().replace("</Data>", "")
    b = _xml([("2021-01-29", "0.99991", "293.57742")], name="other").decode().replace("<Data>", "")
    with pytest.raises(ValueError, match="two names"):
        _parse((a + b).encode())


# ---------------------------------------------------------------- Annex A and instruments

def test_annex_a_rows():
    rows = _annex()
    assert len(rows) == 35
    by = {(r.coupon, r.year): r for r in rows}
    r = by[(Fraction(1, 8), 2031)]
    assert (r.maturity, r.first_issue, r.base_rpi, r.kind) == (_d("2031-08-10"), _d("2021-01-28"), "293.60323", "Gilt")
    s = by[(Fraction(33, 8), 2030)]  # 8-month lag stock: listed, but with no ISIN in D10C
    assert (s.kind, s.maturity, s.first_issue, s.base_rpi) == ("Stock", _d("2030-07-22"), _d("1992-06-12"), "135.10000")
    assert by[(Fraction(2), 2035)].base_rpi == "173.60000"


def test_annex_a_refuses_a_page_without_rows():
    with pytest.raises(ValueError, match="no Annex A row"):
        m.parse_annex_a("Annex A\nIndex-linked Stocks - showing Base RPI\n")


def test_build_instruments_from_the_head_cut():
    rep = m.build_instruments(m.parse_d10c(D10C), _annex())
    assert rep.mismatches == []
    by = {r.isin: r for r in rep.records}
    a = by[ISIN_2031]
    assert (a.coupon, a.first_issue, a.maturity, a.maturity_origin, a.base_ref) == (
        "0.125", _d("2021-01-28"), _d("2031-08-10"), "annex-a", "293.60323")
    b = by[ISIN_2017]  # matured gilt, absent from Annex A: maturity from its last D10C row
    assert (b.coupon, b.maturity_origin, b.maturity) == ("1.25", "last-d10c-row", _d("2006-02-11"))
    assert len(rep.annex_unmatched) == 34  # the other Annex A rows have no gilt in this cut


def test_build_instruments_reports_a_disagreement_with_annex_a():
    gilts = m.parse_d10c(D10C)
    gilts[0].rows[0] = (gilts[0].rows[0][0], "1.00000", "293.60324")  # base differs from Annex A
    rep = m.build_instruments(gilts, _annex())
    assert len(rep.mismatches) == 1 and "293.60324" in rep.mismatches[0]


def test_instrument_toml_passes_the_validator(tmp_path):
    data = tmp_path / "data"
    for sub in ("indices", "conventions", "sources"):
        shutil.copytree(ROOT / "data" / sub, data / sub)
    if (ROOT / "data" / "sources.toml").exists():
        shutil.copy(ROOT / "data" / "sources.toml", data / "sources.toml")
    (data / "instruments").mkdir()
    rep = m.build_instruments(m.parse_d10c(D10C), _annex())
    for rec in rep.records:
        (data / "instruments" / f"{rec.isin}.toml").write_text(m.instrument_toml(rec), encoding="utf-8")
    doc = tomllib.loads((data / "instruments" / f"{ISIN_2031}.toml").read_text(encoding="utf-8"))
    assert doc["family"] == "GILT_3M" and doc["maturity_date"] == "2031-08-10"
    assert doc["base_reference_index"] == [{"base": "1987-01=100", "value": "293.60323", "source": "dmo-d10c"}]
    report = validate.validate(data)
    assert report.errors == []


# ---------------------------------------------------------------- golden

def test_frozen_redemption_dates_are_the_final_run_before_the_last_day():
    g = _tail_2017()
    frozen = m.frozen_redemption_dates(g)
    # 2017-11-14 .. 2017-11-21: ratio repeated while the reference moves; the last day is consistent
    assert frozen == {_d("2017-11-14") + dt.timedelta(i) for i in range(8)}


def test_an_inconsistent_row_outside_the_final_run_is_an_error():
    g = _tail_2017()
    g.rows[1] = (g.rows[1][0], "1.41800", g.rows[1][2])
    with pytest.raises(ValueError, match="disagree with their own reference"):
        m.frozen_redemption_dates(g)


def test_d10c_golden_rows_and_accounting():
    gilts = m.parse_d10c(D10C)
    years, acc, left_out = m.d10c_golden(gilts)
    assert left_out == []
    rows = years[2021] + years[2006]
    ref = [r for r in rows if r[3] == "ref_index"]
    ratio = [r for r in rows if r[3] == "index_ratio"]
    assert len(ref) == 8 and len(ratio) == 8  # 4 dates per gilt, the two gilts on different dates
    assert ["DMO", ISIN_2031, "2021-01-28", "ref_index", "293.60323", "1987-01=100", "dmo-d10c"] in ref
    assert ["DMO", ISIN_2031, "2021-01-29", "index_ratio", "0.99991", "1987-01=100", "dmo-d10c"] in ratio
    assert acc["ratio_cells"] == 8 and acc["ratio_rows"] == 8 and acc["ref_rows"] == 8


def test_d10c_golden_one_ref_row_per_date_and_left_out_cells():
    g1 = _tail_2017()
    g2 = m.Gilt("GB00B3Y1JG82", "0 1/8% Index-linked Treasury Gilt 2029")
    g2.rows = [(_d("2017-11-21"), "1.00000", "274.96667"), (_d("2017-11-22"), "1.00005", "274.98000")]
    years, acc, left_out = m.d10c_golden([g1, g2])
    rows = years[2017]
    assert [r for r in rows if r[2] == "2017-11-21" and r[3] == "ref_index"] == [
        ["DMO", ISIN_2017, "2017-11-21", "ref_index", "274.96667", "1987-01=100", "dmo-d10c"]]
    assert len(left_out) == 8 and left_out[0] == f"{ISIN_2017},2017-11-14,1.41943,274.87333"
    assert acc["ratio_cells_frozen_redemption_ratio"] == 8
    assert not any(r[1] == ISIN_2017 and r[2] == "2017-11-14" and r[3] == "index_ratio" for r in rows)


def test_d10c_golden_refuses_gilts_that_disagree_on_the_reference_rpi():
    g1 = m.Gilt("GB0000000001", "0 1/8% Index-linked Treasury Gilt 2031")
    g1.rows = [(_d("2021-01-28"), "1.00000", "293.60323")]
    g2 = m.Gilt("GB0000000002", "0 1/8% Index-linked Treasury Gilt 2032")
    g2.rows = [(_d("2021-01-28"), "1.00000", "293.60324")]
    with pytest.raises(ValueError, match="disagree on the reference RPI"):
        m.d10c_golden([g1, g2])


def test_prospectus_row():
    text = (FIX / "prospectus_pages_1_4.txt").read_text(encoding="utf-8")
    g = m.Gilt(ISIN_2031, "0 1/8% Index-linked Treasury Gilt 2031")
    g.rows = [(_d("2021-01-28"), "1.00000", "293.60323")]
    assert m.prospectus_row(text, [g]) == [
        "DMO", ISIN_2031, "2026-07-02", "index_ratio", "1.41153", "1987-01=100", "dmo-prosp-2031"]


def test_prospectus_row_refuses_a_first_issue_date_that_differs():
    text = (FIX / "prospectus_pages_1_4.txt").read_text(encoding="utf-8")
    g = m.Gilt(ISIN_2031, "0 1/8% Index-linked Treasury Gilt 2031")
    g.rows = [(_d("2021-01-29"), "1.00000", "293.60323")]
    with pytest.raises(ValueError, match="first issue"):
        m.prospectus_row(text, [g])


def test_manifest_matches_sha256sums(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    sums = []
    for name in m.FILE_URLS:
        (raw / name).write_bytes(name.encode())
        sums.append(f"{m.sha256_file(raw / name)}  {name}")
    (raw / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    rows = m.manifest_rows(raw)
    assert [r[1] for r in rows] == list(m.FILE_URLS)
    assert all(r[0] == "DMO" and r[3] == "2026-12-01" and len(r[4]) == 64 for r in rows)
    (raw / m.PROSPECTUS_FILE).write_bytes(b"changed")
    with pytest.raises(ValueError, match="differs from SHA256SUMS"):
        m.manifest_rows(raw)


# ---------------------------------------------------------------- ADR-0011 evidence

def _fixings() -> dict[str, Fraction]:
    from iice.ingest.common import read_fixings

    return {f.ref_month: Fraction(Decimal(f.value)) for f in read_fixings(ROOT / "data" / "fixings" / "UKRPI.csv")
            if f.revision == 0 and f.base == m.BASE}


def test_ratio_inputs_discriminating_row_is_settled_by_rounded_ref():
    # GB00BBDR7T29 on 2015-04-02, published by the DMO: reference 255.44333, ratio 1.02256 over a base of
    # 249.80645; the unrounded reference 255.4433333.. / 249.80645 rounds to 1.02257 (raw_ref), the
    # published reference / base to 1.02256 (rounded_ref).
    g = m.Gilt("GB00BBDR7T29", "0 1/8% Index-linked Treasury Gilt 2019")
    g.rows = [(_d("2013-08-21"), "1.00000", "249.80645"), (_d("2015-04-02"), "1.02256", "255.44333")]
    counts, details = m.ratio_inputs_report([g], _fixings())
    assert counts["index_ratio_rows"] == 2 and counts["ref_differs_from_R5_raw"] == 0
    assert counts["readings_differ"] == 1 and counts["readings_differ_rounded_ref_right"] == 1
    assert counts["readings_differ_raw_ref_right"] == 0 and counts["match_none"] == 0
    assert "rounded_ref=1.02256 raw_ref=1.02257" in details[0]
    assert m.verdict(counts).startswith("rounded_ref: right on all 1 rows")


def test_ratio_inputs_skips_the_frozen_final_run():
    counts, _ = m.ratio_inputs_report([_tail_2017()], _fixings())
    assert counts["skipped_frozen_redemption_ratio"] == 8 and counts["match_none"] == 0


def test_verdict_variants():
    base = {"readings_differ": 0, "readings_differ_rounded_ref_right": 0, "readings_differ_raw_ref_right": 0,
            "readings_differ_neither_right": 0}
    assert m.verdict(base).startswith("INDETERMINATE")
    assert m.verdict({**base, "readings_differ": 2, "readings_differ_raw_ref_right": 2}).startswith("raw_ref")
    mixed = {**base, "readings_differ": 2, "readings_differ_rounded_ref_right": 1, "readings_differ_raw_ref_right": 1}
    assert m.verdict(mixed).startswith("MIXED")


def test_stored_convention_matches_the_verdict():
    doc = tomllib.loads((ROOT / "data" / "conventions" / "GILT_3M.toml").read_text(encoding="utf-8"))
    assert doc["ratio_inputs"]["value"] == "rounded_ref" and doc["ratio_inputs"]["status"] == "VERIFIED"
    assert doc["interpolation"]["value"] == "daily_linear" and doc["lag_months"]["value"] == 3
    doc8 = tomllib.loads((ROOT / "data" / "conventions" / "GILT_8M.toml").read_text(encoding="utf-8"))
    assert doc8["interpolation"]["value"] == "flat_monthly" and doc8["lag_months"]["value"] == 8
    assert doc8["index_ratio_rounding"]["status"] == "UNVERIFIED"
