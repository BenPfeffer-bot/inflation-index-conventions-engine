import shutil
from decimal import Decimal
from pathlib import Path

import pytest

import iice
from iice.golden import aft, ratio_inputs
from iice.ingest.validate import validate


def with_substitute(frozen_data, tmp_path, publisher, *, revision=0, final=False):
    data = shutil.copytree(frozen_data, tmp_path / "data")
    path = data / "fixings" / "HICPXT_EA.csv"
    header = path.read_text(encoding="utf-8").splitlines()[0]
    rows = [f"HICPXT_EA,2026-01,2025=100,100.00,substitute,{revision},{publisher},,test,2026-02-28"]
    if final:
        rows.append("HICPXT_EA,2026-01,2025=100,100.01,final,0,EUROSTAT,,test,2026-03-01")
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return iice.Engine.from_data_dir(data)


def test_only_italy_accepts_the_mef_substitute(frozen_data, tmp_path):
    engine = with_substitute(frozen_data, tmp_path, "MEF")
    result = engine.reference_index("IT0005482994", "2026-04-01", trace=True)
    assert result.value == Decimal("100.00000")
    fixing, = [s["fields"] for s in result.trace.steps if s["kind"] == "fixing"]
    assert (fixing["vintage"], fixing["publisher"]) == ("substitute", "MEF")
    with pytest.raises(iice.MissingFixing):
        engine.reference_index("FR001400JI88", "2026-04-01")


def test_italy_rejects_another_publisher(frozen_data, tmp_path):
    engine = with_substitute(frozen_data, tmp_path, "ISDA")
    with pytest.raises(iice.MissingFixing):
        engine.reference_index("IT0005482994", "2026-04-01")


def test_italy_uses_the_final_once_available(frozen_data, tmp_path):
    engine = with_substitute(frozen_data, tmp_path, "MEF", final=True)
    assert engine.reference_index("IT0005482994", "2026-04-01").value == Decimal("100.01000")


def test_italy_rejects_a_substitute_revision_without_the_original(frozen_data, tmp_path):
    engine = with_substitute(frozen_data, tmp_path, "MEF", revision=1)
    with pytest.raises(iice.MissingFixing, match="first publication"):
        engine.index_ratio("IT0005482994", "2026-04-01")


@pytest.fixture
def mef_data(frozen_data, tmp_path):
    data = shutil.copytree(frozen_data, tmp_path / "data")
    path = data / "fixings" / "HICPXT_EA.csv"
    with path.open("a", encoding="utf-8") as file:
        file.write("HICPXT_EA,2026-11,2025=100,103.50123,substitute,0,MEF,,mef-decree-101633,2026-12-01\n")
    return data


def test_mef_precision(mef_data):
    assert validate(mef_data).errors == []


@pytest.mark.parametrize("value", ["103.50123456789012345", "0.0000000000000000001", "10000.000000000000000"])
def test_mef_substitute_must_fit_the_engine_decimal(mef_data, value):
    path = mef_data / "fixings" / "HICPXT_EA.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("103.50123,", value + ","), encoding="utf-8")
    assert any("decimal range" in message for message in validate(mef_data).errors)


def test_a_shared_curve_cannot_continue_from_the_mef_substitute(mef_data, tmp_path):
    curve = tmp_path / "curve.csv"
    curve.write_text(
        "index_id,HICPXT_EA\ncurve_date,20261201\nbase_month,202609\nmaturity_years,zc_rate_percent\n1,1.00\n",
        encoding="utf-8",
    )
    engine = iice.Engine.from_data_dir(mef_data, swap_curve=curve)
    assert engine.reference_index("IT0005482994", "2027-01-15").value == Decimal("104.20249")
    assert engine.reference_index("IT0005482994", "2027-02-01").value == Decimal("103.50123")
    with pytest.raises(iice.MissingFixing, match="substitute"):
        engine.reference_index("IT0005482994", "2027-03-01")
    assert engine.reference_index("FR001400JI88", "2027-03-01").projected


def test_eurostat_precision_still_applies_to_the_final(mef_data):
    path = mef_data / "fixings" / "HICPXT_EA.csv"
    with path.open("a", encoding="utf-8") as file:
        file.write("HICPXT_EA,2026-11,2025=100,103.50123,final,0,EUROSTAT,,eurostat-hicp-api,2026-12-01\n")
    assert any("the index publishes 2" in message for message in validate(mef_data).errors)


def test_mef_substitute_does_not_change_french_or_german_reference_checks(tmp_path):
    data = shutil.copytree(Path(__file__).resolve().parents[2] / "data", tmp_path / "data")

    def counts():
        return aft.ratio_inputs_report(data)[0], ratio_inputs.analyse(data)[0]

    before = counts()
    with (data / "fixings" / "HICPXT_EA.csv").open("a", encoding="utf-8") as file:
        file.write("HICPXT_EA,2026-09,2025=100,103.50,substitute,0,MEF,,mef-decree-101633,2026-12-01\n")
    assert counts() == before


def test_unaccepted_row_cannot_hide_the_last_mef_substitute(mef_data):
    curve = Path(__file__).resolve().parents[2] / "examples" / "desk_curve.csv"
    path = mef_data / "fixings" / "HICPXT_EA.csv"
    with path.open("a", encoding="utf-8") as file:
        file.write("HICPXT_EA,2026-12,2025=100,105.34,substitute,0,ISDA,,test,2027-01-01\n")
    engine = iice.Engine.from_data_dir(mef_data, swap_curve=curve)
    with pytest.raises(iice.MissingFixing, match="MEF substitute"):
        engine.reference_index("IT0005482994", "2027-04-01")
    with path.open("a", encoding="utf-8") as file:
        file.write("HICPXT_EA,2026-12,2025=100,105.43,final,0,EUROSTAT,,test,2027-01-01\n")
    engine = iice.Engine.from_data_dir(mef_data, swap_curve=curve)
    assert engine.reference_index("IT0005482994", "2027-04-01").projected


@pytest.mark.parametrize(("month", "row"), [
    ("2026-01", "substitute,0,MEF"),
    ("2026-02", "substitute,0,MEF"),
    ("2026-01", "revised,1,EUROSTAT"),
])
def test_unusable_release_bounds_projections_without_anchoring_them(frozen_data, tmp_path, month, row):
    data = shutil.copytree(frozen_data, tmp_path / "data")
    path = data / "fixings" / "HICPXT_EA.csv"
    header = path.read_text(encoding="utf-8").splitlines()[0]
    path.write_text(
        f"{header}\n"
        "HICPXT_EA,2025-11,2025=100,100.43,final,0,EUROSTAT,,test,2026-03-01\n"
        "HICPXT_EA,2025-12,2025=100,100.61,final,0,EUROSTAT,,test,2026-03-01\n"
        f"HICPXT_EA,{month},2025=100,100.02,{row},,test,2026-03-01\n",
        encoding="utf-8",
    )
    curve = tmp_path / "curve.csv"
    curve.write_text(
        "index_id,HICPXT_EA\ncurve_date,20260301\nbase_month,202511\nmaturity_years,zc_rate_percent\n1,2.00\n",
        encoding="utf-8",
    )
    engine = iice.Engine.from_data_dir(data, swap_curve=curve)
    with pytest.raises(iice.MissingFixing):
        engine.index_ratio("FR001400JI88", "2026-03-02")
    if month == "2026-01":
        # February lies two months along the 11-month segment from December to November.
        result = engine.index_ratio("FR001400JI88", "2026-05-01")
        assert result.projected
        assert result.value == Decimal("1.11937")


@pytest.mark.parametrize(("extra_point", "months"), [("", 0), ("2,2.00\n", 11)])
def test_mef_bounds_the_projection_regardless_of_last_maturity(mef_data, tmp_path, extra_point, months):
    from iice.swap_curve import project

    path = mef_data / "fixings" / "HICPXT_EA.csv"
    rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(row for row in rows if not row.startswith("HICPXT_EA,2026-10,")), encoding="utf-8")
    curve = tmp_path / "curve.csv"
    curve.write_text(
        "index_id,HICPXT_EA\ncurve_date,20261201\nbase_month,202510\nmaturity_years,zc_rate_percent\n1,2.00\n" + extra_point,
        encoding="utf-8",
    )
    engine = iice.Engine.from_data_dir(mef_data, swap_curve=curve)
    for isin in ("FR001400JI88", "IT0005482994"):
        with pytest.raises(iice.MissingFixing):
            engine.index_ratio(isin, "2027-01-01")
    assert len(project(engine, curve).levels) == months


@pytest.mark.parametrize("kind", ["substitute,0,ISDA", "final,0,MEF"])
def test_precision_exception_requires_both_mef_and_substitute(mef_data, kind):
    path = mef_data / "fixings" / "HICPXT_EA.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("substitute,0,MEF", kind), encoding="utf-8")
    assert any("the index publishes 2" in message for message in validate(mef_data).errors)


def test_mef_interpolation_precision_limit(mef_data):
    path = mef_data / "fixings" / "HICPXT_EA.csv"
    rows = path.read_text(encoding="utf-8")
    path.write_text(rows.replace("103.50123,", "103.5012345678901237,"), encoding="utf-8")
    assert any("15 decimal places" in message for message in validate(mef_data).errors)
    path.write_text(rows.replace("103.50123,", "103.501234567890123,"), encoding="utf-8")
    assert validate(mef_data).errors == []
    engine = iice.Engine.from_data_dir(mef_data)
    assert engine.reference_index("IT0005482994", "2027-01-15").value == Decimal("104.20249")


def test_projection_error_identifies_the_month_of_the_substitute(mef_data):
    curve = Path(__file__).resolve().parents[2] / "examples" / "desk_curve.csv"
    engine = iice.Engine.from_data_dir(mef_data, swap_curve=curve)
    with pytest.raises(iice.MissingFixing, match="MEF substitute for 2026-11"):
        engine.reference_index("IT0005482994", "2028-05-01")


@pytest.mark.parametrize("substitute_first", [False, True])
def test_crosschecks_ignore_mef_in_either_row_order(tmp_path, substitute_first):
    pytest.importorskip("openpyxl")
    from iice.golden import crosscheck

    tests = Path(__file__).parent
    sample = tests / "fixtures" / "aft" / "switch"
    data = shutil.copytree(tests.parents[1] / "data", tmp_path / "data")
    path = data / "fixings" / "HICPXT_EA.csv"
    originals = aft.load_first_publications(path)
    french = aft.crosscheck(sample, path)
    german = crosscheck.crosscheck(data)
    rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
    rows.insert(1 if substitute_first else len(rows),
                "HICPXT_EA,2025-12,2025=100,103.50123,substitute,0,MEF,,mef-decree-101633,2026-01-01\n")
    path.write_text("".join(rows), encoding="utf-8")
    assert aft.load_first_publications(path) == originals
    assert aft.crosscheck(sample, path) == french
    assert crosscheck.crosscheck(data) == german


def test_mef_mantissa_leaves_room_for_a_31_day_interpolation(mef_data):
    path = mef_data / "fixings" / "HICPXT_EA.csv"
    rows = "".join(row for row in path.read_text(encoding="utf-8").splitlines(keepends=True)
                   if not row.startswith(("HICPXT_EA,2026-10,", "HICPXT_EA,2026-11,")))
    rows += "HICPXT_EA,2026-11,2025=100,104.09,final,0,EUROSTAT,,eurostat-hicp-api,2026-12-22\n"

    def store(mantissa):
        value = f"{str(mantissa)[:3]}.{str(mantissa)[3:]}"
        path.write_text(rows + f"HICPXT_EA,2026-10,2025=100,{value},substitute,0,MEF,,mef-decree-101633,2026-12-01\n",
                        encoding="utf-8")
        return validate(mef_data).errors, iice.Engine.from_data_dir(mef_data)

    largest = 2**63 // 31
    errors, engine = store(largest)
    assert errors == []
    for day in range(1, 32):  # January has 31 days and starts from the October level
        engine.reference_index("IT0005482994", f"2027-01-{day:02d}")
    errors, engine = store(largest + 1)
    assert any("decimal range" in message for message in errors)
    with pytest.raises(iice.Overflow):
        engine.reference_index("IT0005482994", "2027-01-15")


def test_a_later_mef_row_in_another_base_does_not_bound_the_projection(mef_data, tmp_path):
    path = mef_data / "fixings" / "HICPXT_EA.csv"
    rows = path.read_text(encoding="utf-8").replace("2026-11,2025=100,", "2026-11,2015=100,").splitlines(keepends=True)
    path.write_text("".join(row for row in rows if not row.startswith("HICPXT_EA,2026-10,")), encoding="utf-8")
    curve = tmp_path / "curve.csv"
    curve.write_text(
        "index_id,HICPXT_EA\ncurve_date,20261201\nbase_month,202510\nmaturity_years,zc_rate_percent\n1,2.00\n",
        encoding="utf-8",
    )
    engine = iice.Engine.from_data_dir(mef_data, swap_curve=curve)
    for isin, ratio in (("FR001400JI88", "1.13949"), ("IT0005482994", "1.22133")):
        result = engine.index_ratio(isin, "2027-01-01")
        assert (result.value, result.projected) == (Decimal(ratio), True)


def test_error_names_the_later_month_that_bounds_the_projection(mef_data):
    path = mef_data / "fixings" / "HICPXT_EA.csv"
    rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(row for row in rows if not row.startswith("HICPXT_EA,2026-10,")), encoding="utf-8")
    curve = Path(__file__).resolve().parents[2] / "examples" / "desk_curve.csv"
    engine = iice.Engine.from_data_dir(mef_data, swap_curve=curve)
    for date, month in (("2027-01-01", "2026-10"), ("2027-02-01", "2026-11")):
        with pytest.raises(iice.MissingFixing, match=f"for {month} .* the swap curve projects only after 2026-11"):
            engine.reference_index("FR001400JI88", date)


def test_a_mef_value_with_thousands_of_digits_is_reported(mef_data):
    path = mef_data / "fixings" / "HICPXT_EA.csv"
    rows = path.read_text(encoding="utf-8")
    path.write_text(rows.replace("103.50123,", "9" * 4301 + ","), encoding="utf-8")
    assert any("decimal range" in message for message in validate(mef_data).errors)
    path.write_text(rows.replace("103.50123,", "0" * 4300 + "104.30,"), encoding="utf-8")
    assert validate(mef_data).errors == []


def test_blocked_projection_also_names_the_end_of_a_shorter_curve(mef_data, tmp_path):
    path = mef_data / "fixings" / "HICPXT_EA.csv"
    rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(row for row in rows if not row.startswith("HICPXT_EA,2026-10,")), encoding="utf-8")
    curve = tmp_path / "curve.csv"
    curve.write_text(
        "index_id,HICPXT_EA\ncurve_date,20251201\nbase_month,202509\nmaturity_years,zc_rate_percent\n1,2.00\n",
        encoding="utf-8",
    )
    engine = iice.Engine.from_data_dir(mef_data, swap_curve=curve)
    with pytest.raises(iice.MissingFixing, match="only after 2026-11, .* and nothing after 2026-09"):
        engine.reference_index("FR001400JI88", "2027-01-01")
