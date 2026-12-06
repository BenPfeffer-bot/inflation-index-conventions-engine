"""Parsers and rules of iice.golden.tesoro on stored extracts of the Tesoro coefficient files."""

from __future__ import annotations

import datetime as dt
import gzip
from pathlib import Path

import pytest

pytest.importorskip("openpyxl")

from iice.golden import retrieval  # noqa: E402
from iice.golden import tesoro as T  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "tesoro"


def _current() -> T.CoefFile:
    return T.parse_coef(FIX / "coef_index_extract.xlsx", T.CURRENT)


def _old() -> T.CoefFile:
    return T.parse_coef(FIX / "b2015_extract.xlsx", T.B2015)


def test_header_and_isin_match() -> None:
    cf = _current()
    assert len(cf.bonds) == 8
    last = cf.bonds[-1]
    assert (last.coupon, last.maturity, last.dated, last.base_ref) == (
        "1.15", dt.date(2036, 11, 30), dt.date(2023, 11, 30), "96.82935")
    assert last.isin == "ES0000012O18"
    assert [b.isin for b in cf.bonds][0] == "ES00000127C8"


def test_rows_values_as_five_decimal_strings() -> None:
    cf = _current()
    d, _, cis = cf.rows[3]
    assert d == dt.date(2026, 3, 2)
    assert cis[-1] == "1.03884"
    assert cis[0] == "1.28437"
    assert cf.ci_cells == 6 * 8


def test_text_dates_in_the_last_rows() -> None:
    cf = T.parse_coef(FIX / "coef_index_text_dates.xlsx", T.CURRENT)
    assert [d for d, _, _ in cf.rows] == [dt.date(2026, 12, 30), dt.date(2026, 12, 31), dt.date(2027, 1, 1)]


def test_five_decimals_refuses_more_decimals_and_text() -> None:
    assert T.five_decimals(1.0001, "x") == "1.00010"
    with pytest.raises(ValueError):
        T.five_decimals(1.000012, "x")
    with pytest.raises(ValueError):
        T.five_decimals("1.0", "x")
    assert T.coupon_percent(0.0115, "x") == "1.15"
    with pytest.raises(ValueError):
        T.coupon_percent(0.01151, "x")


def test_non_consecutive_days_are_refused(tmp_path: Path) -> None:
    import openpyxl

    wb = openpyxl.load_workbook(FIX / "coef_index_extract.xlsx")
    ws = wb.active
    ws.delete_rows(12)  # drop 2026-03-01
    p = tmp_path / "gap.xlsx"
    wb.save(p)
    with pytest.raises(ValueError, match="does not follow"):
        T.parse_coef(p, T.CURRENT)


def test_golden_rows_split_on_the_switch_date_and_count_left_out() -> None:
    cur, old = _current(), _old()
    # base-2015 era rows up to 2016-03-01 are left out; the base-2025 file before 2026-03-02 would
    # have to repeat the base-2015 file, which this extract does not hold: the rule refuses it
    with pytest.raises(ValueError, match="differs from the base-2015 file"):
        T.golden_rows([old, cur])
    only_cur = T.CoefFile(cur.spec, cur.bonds, [r for r in cur.rows if r[0] >= T.SWITCH_DATE], 0)
    rows, left = T.golden_rows([old, only_cur])
    dates = {r[2] for r in rows if r[5] == "2025=100"}
    assert dates == {"2026-03-02", "2026-03-03", "2026-03-04"}
    assert all(r[0] == "TESORO" and r[3] == "index_ratio" for r in rows)
    assert left["base-2005 era in the base-2015 file (until 2016-03-01)"] > 0
    assert {r[1] for r in rows if r[5] == "2025=100"} == {b.isin for b in cur.bonds}
    assert {r[2] for r in rows if r[5] == "2015=100"} == {"2016-03-02", "2016-03-03"}


def test_instruments_carry_both_bases() -> None:
    recs = T.merge_instruments([_old(), _current()])
    by = {r.isin: r for r in recs}
    r = by["ES0000012C12"]  # 0.70 % 2033
    assert [b for b, _, _ in r.base_refs] == ["2015=100", "2025=100"]
    text = T.instrument_toml(r)
    assert 'family = "SPGB_EI"' in text and 'maturity_date = "2033-11-30"' in text
    assert 'value = "79.63976"' in text


def _ecb(rows: list[tuple[str, str, str, str]]) -> bytes:
    head = "ISIN_CODE\tMATURITY_DATE\tCOUPON_RATE (%)\tISSUER_NAME\n"
    body = "".join(f"{i}\t{m} 00:00:00\t{c}\t{n}\n" for i, m, c, n in rows)
    return (head + body).encode("utf-16")


def test_ecb_match_accepts_weekend_roll_and_ignores_other_issuers() -> None:
    data = _ecb([
        ("ES00000127C8", "02/12/2030", "1", T.ISSUER_NAME),  # 30/11/2030 is a Saturday
        ("FR0000000001", "02/12/2030", "1", "Central government: French Republic"),
        ("ES0000012XXX", "02/12/2030", "1.5", T.ISSUER_NAME),
    ])
    assert T.ecb_candidates(data, dt.date(2030, 11, 30), "1.00") == [("ES00000127C8", dt.date(2030, 12, 2))]
    assert T.ecb_candidates(data, dt.date(2031, 11, 30), "1.00") == []


def test_check_isins_detects_a_wrong_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ok = _ecb([("ES00000128S2", "30/11/2027", "0.65", T.ISSUER_NAME)])
    for name in T.ECB_FILES.values():
        (tmp_path / name).write_bytes(gzip.compress(ok))
    monkeypatch.setattr(T, "ISINS", {("2027-11-30", "0.65"): ("ES00000128S2", "ecb-eligible-assets")})
    T.check_isins(tmp_path)
    monkeypatch.setattr(T, "ISINS", {("2027-11-30", "0.65"): ("ES0000000000", "ecb-eligible-assets")})
    with pytest.raises(ValueError, match="ECB list"):
        T.check_isins(tmp_path)


def test_fetch_stores_the_three_files_and_keeps_them_on_a_bad_response(tmp_path, monkeypatch) -> None:
    from iice.ingest import common

    served = {T.CURRENT.url: (FIX / "coef_index_extract.xlsx").read_bytes(),
              T.B2015.url: (FIX / "b2015_extract.xlsx").read_bytes(),
              T.B2005.url: (FIX / "b2015_extract.xlsx").read_bytes()}

    class Resp:
        status = 200

        def __init__(self, body: bytes):
            self.body = body

        def read(self) -> bytes:
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(common.urllib.request, "urlopen",
                        lambda req, timeout=None, context=None: Resp(served[req.full_url]))
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    raw = tmp_path / "tesoro"
    files = T.fetch(raw)
    assert [cf.spec for cf in files] == list(T.FILES)
    assert (raw / T.CURRENT.name).read_bytes() == served[T.CURRENT.url]
    date = retrieval.dates(raw, tmp_path / "no-manifest.csv")
    assert {date(s.name, common.sha256_file(raw / s.name)) for s in T.FILES} == {common.today()}

    before = (raw / T.B2015.name).read_bytes()
    served[T.B2015.url] = b"<html>maintenance</html>"
    with pytest.raises(ValueError, match="rejected"):
        T.fetch(raw)
    assert (raw / T.B2015.name).read_bytes() == before
