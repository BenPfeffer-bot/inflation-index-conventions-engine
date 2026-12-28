import datetime as dt
import shutil

import pytest

import iice
from iice.swap_curve import project


@pytest.mark.parametrize("isin", ["FR001400JI88", "IT0005482994"])
@pytest.mark.parametrize(("stage", "with_flash"), [
    ("revised,1", False), ("revised,0", False), ("final,1", False), ("revised,1", True), ("final,2", True),
])
def test_revision_alone_cannot_set_the_index_ratio(frozen_data, tmp_path, isin, stage, with_flash):
    data = shutil.copytree(frozen_data, tmp_path / "data")
    path = data / "fixings" / "HICPXT_EA.csv"
    header = path.read_text(encoding="utf-8").splitlines()[0]
    flash = ""
    if with_flash:
        flash = "HICPXT_EA,2026-01,2025=100,99.99,flash,0,EUROSTAT,,eurostat-hicp-api,2026-11-30\n"
    path.write_text(
        f"{header}\n{flash}"
        "HICPXT_EA,2025-12,2025=100,100.61,final,0,EUROSTAT,,eurostat-hicp-api,2026-11-30\n"
        f"HICPXT_EA,2026-01,2025=100,100.02,{stage},EUROSTAT,,eurostat-hicp-api,2026-11-30\n",
        encoding="utf-8",
    )
    engine = iice.Engine.from_data_dir(data)
    latest = engine.fixings.get("HICPXT_EA", "2026-01", base="2025=100", policy="latest_including_flash")
    assert latest.published == "100.02"
    with pytest.raises(iice.MissingFixing, match="first publication") as exc:
        engine.index_ratio(isin, "2026-03-02")
    assert exc.value.month == "2026-01"
    assert exc.value.policy == "FirstPublication"


def test_publication_instant_preserves_utc_and_date(frozen_data):
    store = iice.Engine.from_data_dir(frozen_data).fixings
    fixing = store.get("HICPXT_EA", "2026-10", base="2025=100")
    assert fixing.published_on == dt.date(2026, 11, 18)
    assert fixing.published_at == dt.datetime(2026, 11, 18, 10, tzinfo=dt.timezone.utc)
    assert fixing.published_at.tzinfo is dt.timezone.utc


@pytest.mark.parametrize("stamp", ["", "2026-02-25", "2026-02-25T00:00:00Z", "2026-02-25T21:04:59Z"])
def test_publication_precision_in_rows(frozen_data, tmp_path, stamp):
    data = shutil.copytree(frozen_data, tmp_path / "data")
    path = data / "fixings" / "HICPXT_EA.csv"
    header = path.read_text(encoding="utf-8").splitlines()[0]
    path.write_text(
        f"{header}\nHICPXT_EA,2026-01,2025=100,100.01,final,0,EUROSTAT,{stamp},eurostat-hicp-api,2026-11-30\n",
        encoding="utf-8",
    )
    store = iice.Engine.from_data_dir(data).fixings
    fixing, = store.rows("HICPXT_EA", "2026-01", base="2025=100")
    assert fixing.published_on == (dt.date(2026, 2, 25) if stamp else None)
    assert fixing.published_at == (dt.datetime.fromisoformat(stamp) if "T" in stamp else None)


def test_revision_of_a_substitute_cannot_set_the_index_ratio(frozen_data, tmp_path):
    data = shutil.copytree(frozen_data, tmp_path / "data")
    path = data / "fixings" / "USCPI_U_NSA.csv"
    rows = path.read_text(encoding="utf-8").replace(",substitute,0,", ",substitute,1,")
    path.write_text(rows, encoding="utf-8")
    engine = iice.Engine.from_data_dir(data)
    with pytest.raises(iice.MissingFixing, match="first publication"):
        engine.index_ratio("US91282CDC29", "2026-01-01")


def test_only_eligible_publishers_participate_in_the_tie_break(frozen_data, tmp_path):
    data = shutil.copytree(frozen_data, tmp_path / "data")
    path = data / "fixings" / "HICPXT_EA.csv"
    header = path.read_text(encoding="utf-8").splitlines()[0]
    path.write_text(
        f"{header}\n"
        "HICPXT_EA,2026-01,2025=100,99.99,flash,0,EUROSTAT,,test,2026-11-30\n"
        "HICPXT_EA,2026-01,2025=100,100.01,final,1,EUROSTAT,,test,2026-11-30\n"
        "HICPXT_EA,2026-01,2025=100,100.02,final,1,AAA,,test,2026-11-30\n",
        encoding="utf-8",
    )
    store = iice.Engine.from_data_dir(data).fixings
    assert store.get("HICPXT_EA", "2026-01", base="2025=100").publisher == "EUROSTAT"


@pytest.mark.parametrize("isin", ["FR001400JI88", "IT0005482994"])
@pytest.mark.parametrize("stage", ["revised,1", "flash,0", "final,0", None])
def test_swap_curve_only_projects_an_unpublished_month(frozen_data, tmp_path, stage, isin):
    data = shutil.copytree(frozen_data, tmp_path / "data")
    path = data / "fixings" / "HICPXT_EA.csv"
    header = path.read_text(encoding="utf-8").splitlines()[0]
    rows = [header, "HICPXT_EA,2025-12,2025=100,100.61,final,0,EUROSTAT,,test,2026-02-25"]
    if stage:
        rows.append(f"HICPXT_EA,2026-01,2025=100,100.02,{stage},EUROSTAT,,test,2026-02-25")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    curve = tmp_path / "curve.csv"
    curve.write_text(
        "index_id,HICPXT_EA\ncurve_date,20260225\nbase_month,202512\nmaturity_years,zc_rate_percent\n1,2.00\n",
        encoding="utf-8",
    )
    engine = iice.Engine.from_data_dir(data, swap_curve=curve)
    projection = project(engine, curve)
    if stage in (None, "flash,0"):
        assert projection.first_month == "2026-01"
        assert engine.index_ratio(isin, "2026-03-02").projected
    elif stage == "final,0":
        assert projection.first_month == "2026-02"
        result = engine.index_ratio(isin, "2026-03-02")
        assert not result.projected
        assert result.value == iice.Engine.from_data_dir(data).index_ratio(isin, "2026-03-02").value
    else:
        with pytest.raises(iice.MissingFixing, match="first publication"):
            engine.index_ratio(isin, "2026-03-02")
        assert projection.first_month == "2026-02"
        assert len(projection.levels) == 11
        assert engine.index_ratio(isin, "2026-05-01").projected
        curve.write_text(curve.read_text(encoding="utf-8").replace("202512", "202601"), encoding="utf-8")
        with pytest.raises(iice.DataFormat, match="first publication"):
            iice.Engine.from_data_dir(data, swap_curve=curve)
