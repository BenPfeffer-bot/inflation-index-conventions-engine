from __future__ import annotations

import os
import tarfile
import zipfile
from pathlib import Path

import pytest

import iice

REPO = Path(__file__).resolve().parents[2]
PYPROJECT = REPO / "pyproject.toml"

# What the wheel ships under iice/data: the definitions. Fixings and golden files
# come from `iice fetch all`; raw downloads never ship.
DEFINITIONS = {"indices", "conventions", "instruments", "calendars", "sources"}
NOT_SHIPPED = {"fixings", "golden", "raw"}


@pytest.mark.skipif(not PYPROJECT.is_file(), reason="source checkout not available")
def test_version_matches_pyproject():
    try:
        import tomllib
    except ModuleNotFoundError:
        tomllib = pytest.importorskip("tomli")
    assert iice.__version__ == tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]


def test_engine_without_data_asks_to_fetch(tmp_path, monkeypatch):
    monkeypatch.setenv("IICE_DATA_DIR", str(tmp_path))
    with pytest.raises(iice.IoError, match="iice fetch all"):
        iice.Engine.from_data_dir()


@pytest.mark.skipif(not os.environ.get("IICE_WHEEL"), reason="IICE_WHEEL not set")
def test_wheel_ships_definitions_only():
    with zipfile.ZipFile(os.environ["IICE_WHEEL"]) as z:
        names = z.namelist()
    top = {n.split("/")[2] for n in names if n.startswith("iice/data/")}
    assert sorted(top & NOT_SHIPPED) == []
    assert sorted(DEFINITIONS - top) == []
    assert top == DEFINITIONS | {"sources.toml"}
    # BTP€i definitions are MEF data whose reuse is UNVERIFIED: `iice fetch mef` writes them.
    assert [n for n in names if n.startswith("iice/data/instruments/IT")] == []
    assert any(n.endswith(".dist-info/licenses/LICENSE") or n.endswith(".dist-info/LICENSE") for n in names)


@pytest.mark.skipif(not os.environ.get("IICE_SDIST"), reason="IICE_SDIST not set")
def test_sdist_keeps_the_repo_data():
    with tarfile.open(os.environ["IICE_SDIST"]) as t:
        names = t.getnames()
    root = names[0].split("/")[0] + "/"
    top = {n[len(root + "data/"):].split("/")[0] for n in names if n.startswith(root + "data/")} - {""}
    assert DEFINITIONS | {"fixings", "golden"} <= top
    assert "raw" not in top
