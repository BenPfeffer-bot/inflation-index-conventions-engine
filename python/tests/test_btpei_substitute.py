import shutil
from decimal import Decimal

import pytest

import iice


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
