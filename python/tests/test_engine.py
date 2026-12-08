"""Binding tests: Decimal values, exception mapping, traces, parity with the C++ suite.

The mini data set is the synthetic fixture used by the C++ tests
(cpp/tests/fixtures/mini_data); the expected numbers are the same as in
cpp/tests/edge_cases/test_edge_cases.cpp.
"""

from __future__ import annotations

import datetime as dt
import gc
import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

import iice

REPO = Path(__file__).resolve().parents[2]
MINI = REPO / "cpp" / "tests" / "fixtures" / "mini_data"
BOND = "TEST00000001"


@pytest.fixture(scope="module")
def mini() -> iice.Engine:
    return iice.Engine.from_data_dir(str(MINI))


@pytest.fixture(scope="module")
def shipped() -> iice.Engine:
    return iice.Engine.from_data_dir(str(REPO / "data"))


# ---- values ---------------------------------------------------------------------


def test_values_are_decimal(mini: iice.Engine) -> None:
    ref = mini.reference_index(BOND, dt.date(2026, 3, 2))
    ratio = mini.index_ratio(BOND, dt.date(2026, 3, 2))
    assert type(ref.value) is Decimal
    assert type(ratio.value) is Decimal
    assert not isinstance(ratio.value, float)


def test_parity_with_cpp_rebasing_case(mini: iice.Engine) -> None:
    # Same numbers as EdgeCases.RebasingBetweenBaseDateAndSettlement (C++).
    assert mini.index_ratio(BOND, dt.date(2026, 3, 1)).value == Decimal("1.09091")
    ref = mini.reference_index(BOND, dt.date(2026, 3, 2))
    assert str(ref.value) == "99.98387"
    assert ref.base == "B2"
    assert ref.index == "TESTIDX"
    assert str(mini.index_ratio(BOND, dt.date(2026, 3, 2)).value) == "1.09073"
    assert str(mini.index_ratio(BOND, dt.date(2026, 3, 2), base="B1").value) == "1.09073"


def test_published_precision_is_kept(mini: iice.Engine) -> None:
    # 120.00 / 110.00000 on the anchor date: the result carries five decimals.
    assert str(mini.reference_index(BOND, dt.date(2026, 3, 1)).value) == "120.00000"


def test_dates_as_iso_strings(mini: iice.Engine) -> None:
    assert mini.index_ratio(BOND, "2026-03-02").value == mini.index_ratio(BOND, dt.date(2026, 3, 2)).value


def test_datetime_is_refused(mini: iice.Engine) -> None:
    with pytest.raises(iice.InvalidArgument):
        mini.index_ratio(BOND, dt.datetime(2026, 3, 2, 12, 0))
    with pytest.raises(iice.InvalidArgument):
        mini.fixings.get("TESTIDX", dt.datetime(2026, 1, 1))


def test_from_data_dir_accepts_a_path() -> None:
    assert len(iice.Engine.from_data_dir(MINI).fixings) == 8


def test_redemption_ratio_is_decimal(shipped: iice.Engine) -> None:
    r = shipped.redemption_ratio("DE0001030500", trace=True)  # matured 2016-04-15
    assert type(r.value) is Decimal
    assert r.value >= 1
    assert any(s["kind"] == "floor" for s in r.trace.steps)


# ---- shipped data -----------------------------------------------------------------


def test_default_data_dir_loads_the_shipped_data(shipped: iice.Engine) -> None:
    assert "DBR_EI" in shipped.conventions
    assert "DE0001030559" in shipped.instruments
    assert shipped.instrument_family("DE0001030559") == "DBR_EI"


def test_finanzagentur_rows(shipped: iice.Engine) -> None:
    # Rows of data/golden/finanzagentur: the first line of each archive.
    r = shipped.reference_index("DE0001030500", dt.date(2016, 3, 1), base="2015=100", allow_unverified=True)
    assert str(r.value) == "100.16000"
    r = shipped.index_ratio("DE0001030559", dt.date(2026, 3, 1), base="2025=100", allow_unverified=True)
    assert str(r.value) == "1.29987"


def test_fixing_store_policies(mini: iice.Engine) -> None:
    first = mini.fixings.get("TESTIDX", "2025-12", base="B1")
    assert first.published == "120.00"
    assert first.value == Decimal("120.00")
    assert first.vintage == "final"
    assert first.revision == 0
    assert first.published_on == dt.date(2026, 1, 16)
    latest = mini.fixings.get("TESTIDX", "2025-12", base="B1", policy="latest_including_flash")
    assert latest.published == "120.05"
    assert latest.vintage == "revised"
    assert len(mini.fixings.rows("TESTIDX", "2025-12", base="B1")) == 2
    assert len(mini.fixings) == 8


def test_fixing_without_base_uses_the_current_base(mini: iice.Engine) -> None:
    # TESTIDX current_base = B2; 2026-01 is 119.40 in B1 and 99.50 in B2.
    assert mini.fixings.get("TESTIDX", "2026-01").published == "99.50"
    assert mini.fixings.get("TESTIDX", "2026-01", policy="final").base == "B2"
    with pytest.raises(iice.UnknownIndex):
        mini.fixings.get("NOPE", "2026-01")


def test_fixings_view_outlives_its_engine() -> None:
    view = iice.Engine.from_data_dir(str(REPO / "data")).fixings
    gc.collect()
    _ = [bytearray(1 << 16) for _ in range(2000)]  # reuse the freed memory if the engine died
    assert view.get("HICPXT_EA", "2026-03", base="2025=100").value == Decimal("101.96")


# ---- exceptions ---------------------------------------------------------------------


def test_exception_hierarchy() -> None:
    for name in (
        "MissingFixing",
        "UnverifiedConvention",
        "RebasingRuleMissing",
        "CalendarCoverageError",
        "UnknownInstrument",
        "OutsideInstrumentLife",
        "DataFormat",
        "IoError",
        "Overflow",
    ):
        cls = getattr(iice, name)
        assert issubclass(cls, iice.Error)
    assert issubclass(iice.Error, Exception)


def test_unknown_instrument_payload(mini: iice.Engine) -> None:
    with pytest.raises(iice.UnknownInstrument) as e:
        mini.index_ratio("XX0000000000", dt.date(2026, 3, 2))
    assert e.value.code == "UnknownInstrument"
    assert e.value.instrument == "XX0000000000"
    assert e.value.payload == {"instrument": "XX0000000000"}


def test_date_outside_instrument_life(shipped: iice.Engine) -> None:
    # US91282CDC29 (TIPS 2026) accrues from 2021-10-15.
    with pytest.raises(iice.OutsideInstrumentLife) as e:
        shipped.index_ratio("US91282CDC29", dt.date(2000, 1, 3))
    assert e.value.instrument == "US91282CDC29"
    assert e.value.dated_date == "2021-10-15"
    with pytest.raises(iice.OutsideInstrumentLife):
        shipped.reference_index("US91282CDC29", dt.date(2000, 1, 3))


@pytest.mark.parametrize(("isin", "before", "first"), [
    ("ES00000126A4", dt.date(2016, 3, 1), dt.date(2016, 3, 2)),  # spgbei.toml: base-2005 series until 2016-03-01
    ("DE0001030500", dt.date(2016, 2, 29), dt.date(2016, 3, 1)),  # finanzagentur-archiv-bj2015 from 2016-03-01
    ("IT0003745541", dt.date(2016, 2, 29), dt.date(2016, 3, 1)),  # mef-rebase-2015: « dal 1° Marzo 2016 in poi »
])
def test_the_base_2005_era_is_refused_not_computed_in_base_2015(shipped: iice.Engine, isin, before, first) -> None:
    """Before the 2016 switch the issuers computed on HICPxT 2005=100, which the store does not hold:
    a base-2015 ratio there is not the issuer's figure (ES00000126A4 on 2015-06-15: 1.00163, Tesoro
    1.00213), so it is refused."""
    with pytest.raises(iice.MissingFixing) as e:
        shipped.index_ratio(isin, before)
    assert e.value.base == "2005=100"
    shipped.index_ratio(isin, first)


def test_the_oat_ei_base_2005_era_is_refused_too(shipped: iice.Engine) -> None:
    """The AFT computed OAT€i in base 2005 until 1 March 2016 (aft-oatei-coef-2005). OAT€i ratios
    need 2025=100 base references, so the reference index is what reaches that era."""
    with pytest.raises(iice.MissingFixing) as e:
        shipped.reference_index("FR0011008705", dt.date(2016, 3, 1))
    assert e.value.base == "2005=100"
    shipped.reference_index("FR0011008705", dt.date(2016, 3, 2))


@pytest.mark.parametrize(("isin", "date", "source"), [
    ("DE0001030500", dt.date(2016, 3, 15), "finanzagentur-archiv-bj2015"),
    ("DE0001030559", dt.date(2026, 6, 15), "bund-ilb-page"),
    ("IT0003745541", dt.date(2016, 3, 15), "mef-rebase-2015"),
    ("ES00000126A4", dt.date(2016, 3, 15), "tesoro-coef-b2005"),
    ("FR0010585901", dt.date(2010, 6, 15), None),  # OATi before its 1998->2015 switch: no rebase step
])
def test_the_rebase_step_cites_the_source_of_its_own_switch(shipped: iice.Engine, isin, date, source) -> None:
    """The 2016 switch is not documented by the note on the 2026 rebasing: each switch cites its own."""
    r = shipped.index_ratio(isin, date, trace=True)
    steps = [s for s in r.trace.steps if s["kind"] == "rebase"]
    assert [s["fields"]["source"] for s in steps] == ([source] if source else [])


def test_the_coupon_floor_field_does_not_change_any_number(tmp_path: Path) -> None:
    """coupon_floor is UNVERIFIED for some families and the engine does not use it (CHANGELOG)."""
    data = tmp_path / "data"
    for d in ("indices", "conventions", "instruments", "fixings", "sources"):
        shutil.copytree(REPO / "data" / d, data / d)
    shutil.copy(REPO / "data" / "sources.toml", data / "sources.toml")
    conv = data / "conventions" / "BTP_EI.toml"
    text = conv.read_text(encoding="utf-8")
    before = iice.Engine.from_data_dir(str(data))
    flipped = text.replace('[coupon_floor]\nvalue = "none"', '[coupon_floor]\nvalue = "coupon_floor"', 1)
    assert flipped != text
    conv.write_text(flipped, encoding="utf-8")
    after = iice.Engine.from_data_dir(str(data))
    for d in (dt.date(2021, 6, 15), dt.date(2026, 6, 15)):
        assert after.index_ratio("IT0005138828", d).value == before.index_ratio("IT0005138828", d).value
    assert after.redemption_ratio("IT0004243512").value == before.redemption_ratio("IT0004243512").value


def test_missing_fixing_names_the_month(mini: iice.Engine) -> None:
    with pytest.raises(iice.MissingFixing) as e:
        mini.reference_index(BOND, dt.date(2026, 6, 10))
    assert e.value.month == "2026-03"
    assert e.value.index == "TESTIDX"
    assert e.value.base == "B2"
    assert isinstance(e.value, iice.Error)


def test_removed_vintage_cut_api(mini: iice.Engine) -> None:
    assert not hasattr(iice, "FixingNotYetPublished")
    assert not hasattr(mini, "fixing_for_swap")
    with pytest.raises(TypeError):
        mini.reference_index(BOND, dt.date(2026, 3, 2), as_of=dt.date(2026, 2, 20))
    with pytest.raises(iice.InvalidArgument):
        mini.fixings.get("TESTIDX", "2025-12", base="B1", policy="latest_as_of")


def test_rebasing_rule_missing(tmp_path: Path) -> None:
    data = tmp_path / "data"
    shutil.copytree(MINI, data)
    ins = data / "instruments" / "TEST00000001.toml"
    text = ins.read_text()
    ins.write_text(text.replace('  { base = "B2", value = "91.66667", source = "test-rebase" },\n', ""))
    eng = iice.Engine.from_data_dir(str(data))
    with pytest.raises(iice.RebasingRuleMissing) as e:
        eng.index_ratio(BOND, dt.date(2026, 3, 2))
    assert e.value.base == "B2"


def test_unverified_convention_refused_then_allowed(tmp_path: Path) -> None:
    data = tmp_path / "data"
    shutil.copytree(MINI, data)
    conv = data / "conventions" / "TEST_EI.toml"
    text = conv.read_text()
    conv.write_text(
        text.replace(
            'ratio_inputs = { value = "rounded_ref", source = "test-terms", status = "VERIFIED" }',
            'ratio_inputs = { value = "rounded_ref", source = "test-terms", status = "UNVERIFIED" }',
        )
    )
    eng = iice.Engine.from_data_dir(str(data))
    assert eng.unverified_fields("TEST_EI", "index_ratio") == ["ratio_inputs"]
    assert eng.unverified_fields("TEST_EI", "ref_index") == []
    with pytest.raises(iice.UnverifiedConvention) as e:
        eng.index_ratio(BOND, dt.date(2026, 3, 2))
    assert e.value.fields == "ratio_inputs"
    r = eng.index_ratio(BOND, dt.date(2026, 3, 2), allow_unverified=True, trace=True)
    assert r.value == Decimal("1.09073")
    assert "allow_unverified" in r.explain()


def test_data_format_on_unknown_convention_key(tmp_path: Path) -> None:
    data = tmp_path / "data"
    shutil.copytree(MINI, data)
    conv = data / "conventions" / "TEST_EI.toml"
    conv.write_text(conv.read_text() + 'rebased_inputs = { value = "x", source = "s", status = "UNVERIFIED" }\n')
    with pytest.raises(iice.DataFormat) as e:
        iice.Engine.from_data_dir(str(data))
    assert e.value.key == "rebased_inputs"


def test_io_error_on_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(iice.IoError):
        iice.Engine.from_data_dir(str(tmp_path / "nope"))


def test_io_error_on_a_directory_that_is_not_data() -> None:
    with pytest.raises(iice.IoError):
        iice.Engine.from_data_dir("/usr")


def test_invalid_date_argument(mini: iice.Engine) -> None:
    with pytest.raises(iice.InvalidArgument):
        mini.index_ratio(BOND, "2026-02-30")
    with pytest.raises(iice.InvalidArgument):
        mini.fixings.get("TESTIDX", "2025-12", base="B1", policy="latest")


# ---- trace ----------------------------------------------------------------------------


def test_trace_explain_and_dict(mini: iice.Engine) -> None:
    r = mini.index_ratio(BOND, dt.date(2026, 3, 2), trace=True)
    text = r.explain()
    assert text.startswith("index_ratio(TEST00000001, 2026-03-02)")
    assert "1/31" in text
    d = r.trace.to_dict()
    assert json.loads(json.dumps(d)) == d
    assert json.loads(r.trace.to_json()) == d
    kinds = [s["kind"] for s in d["steps"]]
    for k in ("convention", "rebase", "fixing", "weight", "interpolate", "round", "base_index", "ratio"):
        assert k in kinds
    fixings = [s["fields"] for s in d["steps"] if s["kind"] == "fixing"]
    assert [f["value"] for f in fixings] == ["100.00", "99.50"]


def test_no_trace_by_default(mini: iice.Engine) -> None:
    r = mini.index_ratio(BOND, dt.date(2026, 3, 2))
    assert r.trace is None
    assert "trace=True" in r.explain()
