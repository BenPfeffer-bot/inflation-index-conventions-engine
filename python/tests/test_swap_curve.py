"""A desk's own zero-coupon swap curve (ADR-0023). Every rate below is invented."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from decimal import Context, Decimal, localcontext
from pathlib import Path

import pytest

import iice
from iice import cli

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "desk_curve.csv"
MINI = REPO / "cpp" / "tests" / "fixtures" / "mini_data"
BUND = "DE0001030559"
HEADER = "index_id,HICPXT_EA\ncurve_date,20261201\nbase_month,202609\nmaturity_years,zc_rate_percent\n"
BASE_LEVEL, LAST_PUBLISHED = Decimal("104.29"), Decimal("104.78")  # 2026-09 and 2026-10, first publications
DBR_LAG_MONTHS = 3


def _curve(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "my_curve.csv"
    path.write_text(text, encoding="utf-8")
    return path


def _engine(data: Path, curve: Path) -> iice.Engine:
    return iice.Engine.from_data_dir(data, swap_curve=curve)


def _projected(eng: iice.Engine, month: str) -> Decimal:
    year, m = int(month[:4]), int(month[5:]) + DBR_LAG_MONTHS
    date = f"{year + (m > 12)}-{(m - 1) % 12 + 1:02d}-01"
    result = eng.reference_index_for_convention("DBR_EI", date, trace=True)
    (fixing,) = [s["fields"] for s in result.trace.steps if s["kind"] == "fixing"]
    assert (fixing["ref_month"], fixing["vintage"]) == (month, "projected")
    return Decimal(fixing["value"])


def test_the_projected_fixings_give_back_every_input_rate(frozen_data: Path) -> None:
    eng = _engine(frozen_data, EXAMPLE)
    for years, percent in {1: "1.00", 2: "1.50", 3: "2.00", 5: "2.50", 10: "3.00"}.items():
        level = _projected(eng, f"{2026 + years}-09")
        rate = (level / BASE_LEVEL) ** (Decimal(1) / years) - 1
        assert abs(rate - Decimal(percent) / 100) < Decimal("0.000001"), years


def test_a_flat_two_percent_curve_by_hand(frozen_data: Path, tmp_path: Path) -> None:
    eng = _engine(frozen_data, _curve(tmp_path, HEADER + "1,2.00\n2,2.00\n"))
    one_year, two_years = BASE_LEVEL * Decimal("1.02"), BASE_LEVEL * Decimal("1.0404")
    assert _projected(eng, "2027-09") == one_year == Decimal("106.3758")
    assert _projected(eng, "2028-09") == two_years == Decimal("108.503316")
    half_way = (one_year * two_years).sqrt()
    assert _projected(eng, "2028-03") == round(half_way, 6) == Decimal("107.434292")
    ref, base_index = Decimal("108.50332"), Decimal("77.39993")
    assert eng.reference_index(BUND, "2028-12-01").value == round(two_years, 5) == ref
    assert eng.index_ratio(BUND, "2028-12-01").value == round(ref / base_index, 5) == Decimal("1.40185")


def test_the_first_segment_starts_at_the_last_published_fixing(frozen_data: Path, tmp_path: Path) -> None:
    eng = _engine(frozen_data, _curve(tmp_path, HEADER + "1,2.00\n"))
    months_from_2026_10_to_2027_09 = 11
    growth = (BASE_LEVEL * Decimal("1.02") / LAST_PUBLISHED) ** (Decimal(1) / months_from_2026_10_to_2027_09)
    assert _projected(eng, "2026-11") == round(LAST_PUBLISHED * growth, 6) == Decimal("104.924078")


def test_negative_rates(frozen_data: Path, tmp_path: Path) -> None:
    eng = _engine(frozen_data, _curve(tmp_path, HEADER + "2,-1.00\n"))
    assert _projected(eng, "2028-09") == BASE_LEVEL * Decimal("0.99") ** 2 == Decimal("102.214629")


def test_the_decimal_context_of_the_caller_changes_nothing(frozen_data: Path, tmp_path: Path) -> None:
    curve = _curve(tmp_path, HEADER + "1,2.12345678\n")
    want = _projected(_engine(frozen_data, curve), "2027-09")
    with localcontext(Context(prec=3)):
        assert _projected(_engine(frozen_data, curve), "2027-09") == want


def test_a_published_fixing_wins_over_the_curve(frozen_data: Path, tmp_path: Path) -> None:
    old = HEADER.replace("202609", "202406").replace("20261201", "20240901")
    eng = _engine(frozen_data, _curve(tmp_path, old + "1,9.00\n2,9.00\n3,2.00\n"))
    plain = iice.Engine.from_data_dir(frozen_data)
    for date in ("2026-09-01", "2026-09-20", "2027-01-01"):
        assert eng.index_ratio(BUND, date).value == plain.index_ratio(BUND, date).value
        assert eng.index_ratio(BUND, date).projected is False
    start = eng.fixings.get("HICPXT_EA", "2024-06").value
    assert abs(_projected(eng, "2027-06") - start * Decimal("1.02") ** 3) < Decimal("0.000001")


def test_a_fixing_missing_from_the_data_directory_is_projected(frozen_data: Path, tmp_path: Path) -> None:
    data = tmp_path / "data"
    shutil.copytree(frozen_data, data)
    fixings = data / "fixings" / "HICPXT_EA.csv"
    rows = fixings.read_text(encoding="utf-8").splitlines(keepends=True)
    fixings.write_text("".join(r for r in rows if not r.startswith("HICPXT_EA,2026-10,")), encoding="utf-8")
    result = _engine(data, EXAMPLE).index_ratio(BUND, "2027-01-01", trace=True)
    assert result.projected is True
    assert "HICPXT_EA 2026-10" in result.explain() and "not published" not in result.explain()
    assert _engine(frozen_data, EXAMPLE).index_ratio(BUND, "2027-01-01").projected is False


def test_nothing_is_projected_past_the_last_maturity(frozen_data: Path, tmp_path: Path) -> None:
    eng = _engine(frozen_data, _curve(tmp_path, HEADER + "1,2.00\n2,2.00\n"))
    with pytest.raises(iice.MissingFixing, match="projects nothing after 2028-09") as e:
        eng.index_ratio(BUND, "2028-12-02")
    assert (e.value.index, e.value.month) == ("HICPXT_EA", "2028-10")


@pytest.mark.parametrize("date, projected", [
    pytest.param("2026-03-15", False, id="two published fixings"),
    pytest.param("2027-01-01", False, id="one published fixing, weight 0"),
    pytest.param("2027-01-02", True, id="one published and one projected"),
    pytest.param("2029-03-15", True, id="two projected"),
])
def test_the_result_the_trace_and_the_cli_say_projected(frozen_data: Path, capsys, date: str, projected: bool) -> None:
    result = _engine(frozen_data, EXAMPLE).index_ratio(BUND, date, trace=True)
    assert result.projected is projected
    assert ("projected" in repr(result)) is projected
    vintages = [s["fields"]["vintage"] for s in result.trace.steps if s["kind"] == "fixing"]
    assert ("projected" in vintages) is projected
    assert ("(projected, no published fixing in the data directory)" in result.explain()) is projected
    assert ("swap curve of 2026-12-01, base month 2026-09, no seasonality" in result.explain()) is projected

    assert cli.main(["explain", BUND, date, "--data", str(frozen_data), "--curve", str(EXAMPLE)]) == 0
    first, rest = capsys.readouterr().out.split("\n", 1)
    assert first == f"index_ratio = {result.value}" + (" (projected)" if projected else "")
    assert rest == result.explain() + "\n"


def test_every_quantity_is_marked(frozen_data: Path) -> None:
    eng = _engine(frozen_data, EXAMPLE)
    assert eng.redemption_ratio(BUND).projected is True
    assert eng.reference_index(BUND, "2029-03-15").projected is True
    assert eng.reference_index_for_convention("DBR_EI", "2029-03-15").projected is True


def test_published_dates_do_not_change_with_a_curve(frozen_data: Path) -> None:
    plain, eng = iice.Engine.from_data_dir(frozen_data), _engine(frozen_data, EXAMPLE)
    compared = 0
    for instrument in plain.instruments:
        for date in ("2026-04-01", "2026-06-17", "2026-12-31"):
            try:
                want = plain.index_ratio(instrument, date, trace=True, allow_unverified=True)
            except iice.Error as e:
                with pytest.raises(type(e)) as got:
                    eng.index_ratio(instrument, date, allow_unverified=True)
                assert str(got.value) == str(e)
                continue
            got = eng.index_ratio(instrument, date, trace=True, allow_unverified=True)
            assert (got.value, got.projected, got.explain()) == (want.value, False, want.explain())
            compared += 1
    assert compared > 100


def test_the_fixing_store_never_returns_a_projection(frozen_data: Path) -> None:
    plain, eng = iice.Engine.from_data_dir(frozen_data), _engine(frozen_data, EXAMPLE)
    assert len(eng.fixings) == len(plain.fixings)
    assert eng.fixings.rows("HICPXT_EA", "2028-12") == []
    for policy in ("first_publication", "final", "latest_including_flash"):
        with pytest.raises(iice.MissingFixing):
            eng.fixings.get("HICPXT_EA", "2028-12", policy=policy)


def test_a_data_directory_cannot_hold_a_projected_fixing(tmp_path: Path) -> None:
    data = tmp_path / "data"
    shutil.copytree(MINI, data)
    with (data / "fixings" / "TESTIDX.csv").open("a", encoding="utf-8") as fh:
        fh.write("TESTIDX,2026-03,B2,100.40,projected,0,TEST,,test-fixings,2026-11-30\n")
    with pytest.raises(iice.DataFormat, match="vintage"):
        iice.Engine.from_data_dir(data)


def test_without_a_curve_a_future_date_is_still_missing(frozen_data: Path, capsys) -> None:
    with pytest.raises(iice.MissingFixing) as e:
        iice.Engine.from_data_dir(frozen_data).index_ratio(BUND, "2029-03-15")
    want = ("MissingFixing: no HICPXT_EA fixing for 2028-12 (2025=100): no row in the fixing store "
            "(index=HICPXT_EA, base=2025=100, month=2028-12, policy=FirstPublication)")
    assert str(e.value) == want
    assert cli.main(["explain", BUND, "2029-03-15", "--data", str(frozen_data)]) == 1
    assert capsys.readouterr().err == f"error: {want}\n"


def test_a_curve_changes_nothing_for_another_index(frozen_data: Path) -> None:
    tips = next(i for i in iice.Engine.from_data_dir(frozen_data).instruments if i.startswith("US") and i != "US91282CDC29")
    with pytest.raises(iice.MissingFixing) as e:
        _engine(frozen_data, EXAMPLE).index_ratio(tips, "2027-03-15")
    assert e.value.index == "USCPI_U_NSA" and "curve" not in str(e.value)


@pytest.mark.parametrize("command", [["verify-golden"], ["fetch", "all"], ["status"]])
def test_the_other_commands_take_no_curve(command: list[str], capsys) -> None:
    with pytest.raises(SystemExit) as e:
        cli.main([*command, "--curve", str(EXAMPLE)])
    assert e.value.code == 2
    assert "--curve" in capsys.readouterr().err


@pytest.mark.parametrize("text, line, column", [
    pytest.param(HEADER.replace("HICPXT_EA", "CPI777") + "1,7.77\n", 1, "index_id", id="unknown index"),
    pytest.param(HEADER.replace("HICPXT_EA", "USCPI_U_NSA") + "1,7.77\n", 1, "index_id", id="US CPI"),
    pytest.param(HEADER.replace("HICPXT_EA", "") + "1,7.77\n", 1, "index_id", id="no index"),
    pytest.param(HEADER.replace("20261201", "01/12/2026") + "1,7.77\n", 2, "curve_date", id="ambiguous date"),
    pytest.param(HEADER.replace("202609", "202611") + "1,7.77\n", 3, "base_month", id="base month not published yet"),
    pytest.param(HEADER.replace("HICPXT_EA", "JPCPI_XFF").replace("202609", "202406") + "1,7.77\n", 3, "base_month",
                 id="base month published in base 2020=100 only"),
    pytest.param(HEADER.replace("202609", "202613") + "1,7.77\n", 3, "base_month", id="month 13"),
    pytest.param(HEADER.replace("202609", "20260915") + "1,7.77\n", 3, "base_month", id="interpolated start"),
    pytest.param(HEADER.replace("202609", "sept-26") + "1,7.77\n", 3, "base_month", id="month rewritten by Excel"),
    pytest.param(HEADER + "1,7.77\n2,7.77\n1,7.77\n", 7, "maturity_years", id="duplicate maturity"),
    pytest.param(HEADER + "0,7.77\n", 5, "maturity_years", id="zero maturity"),
    pytest.param(HEADER + "-1,7.77\n", 5, "maturity_years", id="negative maturity"),
    pytest.param(HEADER + "1.5,7.77\n", 5, "maturity_years", id="fractional maturity"),
    pytest.param(HEADER + "18M,7.77\n", 5, "maturity_years", id="maturity in months"),
    pytest.param(HEADER + "2031,7.77\n", 5, "maturity_years", id="calendar year"),
    pytest.param(HEADER + "7.77,1\n", 5, "maturity_years", id="columns swapped"),
    pytest.param(HEADER + "1,7.77\n2,7.77x\n", 6, "zc_rate_percent", id="unreadable rate"),
    pytest.param(HEADER + "1,7.77%\n", 5, "zc_rate_percent", id="percent sign"),
    pytest.param(HEADER + "1,777\n", 5, "zc_rate_percent", id="rate of 100 percent or more"),
    pytest.param(HEADER + "1,-100\n", 5, "zc_rate_percent", id="rate of -100 percent"),
    pytest.param(HEADER + "1,7.77\n50,77.7\n", 6, "zc_rate_percent", id="level too large for the core"),
    pytest.param(HEADER + "1,-99." + "9" * 60 + "\n2,7.77\n", 5, "zc_rate_percent", id="rate a hair above -100 percent"),
    pytest.param(HEADER + "1," + "7" * 200_000 + "\n", 5, "zc_rate_percent", id="giant cell"),
    pytest.param(HEADER.replace("202609", "7" * 200_000), 3, "base_month", id="giant cell in the header"),
    pytest.param(HEADER + "1,\n", 5, "zc_rate_percent", id="no rate"),
    pytest.param(HEADER + "1,7,77\n", 5, "zc_rate_percent", id="decimal comma between commas"),
    pytest.param(HEADER, 5, "maturity_years", id="no maturity"),
    pytest.param("", 1, "index_id", id="empty file"),
    pytest.param("# only a comment\n\n", 1, "index_id", id="only a comment"),
    pytest.param("maturity_years,zc_rate_percent\n1,7.77\n", 1, "index_id", id="no header lines"),
    pytest.param(HEADER.replace("base_month,202609\n", "") + "1,7.77\n", 3, "base_month", id="no base month"),
])
def test_a_wrong_file_is_refused(frozen_data: Path, tmp_path: Path, capsys, text: str, line: int, column: str) -> None:
    path = _curve(tmp_path, text)
    with pytest.raises(iice.DataFormat) as e:
        _engine(frozen_data, path)
    assert (e.value.file, e.value.line, e.value.column) == (str(path), str(line), column)
    assert e.value.code == "DataFormat" and e.value.payload["file"] == str(path)
    assert e.value.__context__ is None and e.value.__cause__ is None  # they would keep the cell
    assert cli.main(["explain", BUND, "2029-03-15", "--data", str(frozen_data), "--curve", str(path)]) == 1
    err = capsys.readouterr().err
    assert err == f"error: {e.value}\n"
    assert f"(file={path}, line={line}, column={column})" in err
    assert "7.77" not in err and "777" not in err and "7,77" not in err


def test_an_unreadable_file_is_refused(frozen_data: Path, tmp_path: Path) -> None:
    with pytest.raises(iice.IoError) as e:
        _engine(frozen_data, tmp_path / "absent.csv")
    assert e.value.file == str(tmp_path / "absent.csv")
    workbook = tmp_path / "curve.xlsx"
    workbook.write_bytes(b"PK\x03\x04\xff\xfe\x00")
    with pytest.raises(iice.DataFormat, match="CSV") as e:
        _engine(frozen_data, workbook)
    assert e.value.file == str(workbook)


@pytest.mark.parametrize("encoding", ["utf-8-sig", "cp1252"])
def test_the_file_a_french_excel_saves(frozen_data: Path, tmp_path: Path, encoding: str) -> None:
    """CRLF, « ; », decimal commas, a quoted comment with accents and an empty row."""
    rows = EXAMPLE.read_text(encoding="utf-8").split("\n", 1)[1].replace(",", ";").replace(".", ",")
    path = tmp_path / "courbe.csv"
    path.write_bytes(f'"# Courbe inventée, décembre";\n{rows};\n'.replace("\n", "\r\n").encode(encoding))
    want, got = _engine(frozen_data, EXAMPLE), _engine(frozen_data, path)
    for date in ("2027-06-10", "2029-03-15", "2030-04-15"):
        assert got.index_ratio(BUND, date, trace=True).explain() == want.index_ratio(BUND, date, trace=True).explain()


def test_dashed_dates_and_quoted_decimal_commas(frozen_data: Path, tmp_path: Path) -> None:
    dashed = HEADER.replace("20261201", "2026-12-01").replace("202609", "2026-09")
    want = _engine(frozen_data, _curve(tmp_path, HEADER + "1,2.15\n"))
    got = _engine(frozen_data, _curve(tmp_path, dashed + '1,"2,15"\n'))
    assert _projected(got, "2027-09") == _projected(want, "2027-09") == BASE_LEVEL * Decimal("1.0215")


def _tree(root: Path) -> dict[str, tuple[int, str]]:
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_a_computation_with_a_curve_writes_nothing(frozen_data: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    desk = tmp_path / "desk"
    desk.mkdir()
    curve = shutil.copy(EXAMPLE, desk / "my_curve.csv")
    monkeypatch.chdir(desk)
    before = _tree(frozen_data), _tree(desk)
    _engine(frozen_data, curve).index_ratio(BUND, "2029-03-15", trace=True)
    assert cli.main(["explain", BUND, "2029-03-15", "--data", str(frozen_data), "--curve", str(curve)]) == 0
    with pytest.raises(iice.DataFormat):
        _engine(frozen_data, _curve(tmp_path, HEADER + "1,x\n"))
    assert (_tree(frozen_data), _tree(desk)) == before


@pytest.mark.skipif(not (REPO / ".git").exists(), reason="not a git checkout")
def test_git_ignores_the_desk_folder() -> None:
    ignored = subprocess.run(["git", "check-ignore", "-q", "desk/my_curve.csv"], cwd=REPO)
    assert ignored.returncode == 0
