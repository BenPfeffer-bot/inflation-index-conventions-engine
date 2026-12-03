from __future__ import annotations

import os
import re
import tarfile
import zipfile
from pathlib import Path

import pytest

import iice

REPO = Path(__file__).resolve().parents[2]
PYPROJECT = REPO / "pyproject.toml"
EXCLUDE_FILE = REPO / "packaging" / "data-exclude.txt"
DATA = REPO / "data"

_VALID = re.compile(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*/?$")

pytestmark = pytest.mark.skipif(not PYPROJECT.is_file(), reason="source checkout not available")


def _pyproject() -> dict:
    try:
        import tomllib
    except ModuleNotFoundError:
        tomllib = pytest.importorskip("tomli")
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def read_exclude_list(path: Path = EXCLUDE_FILE) -> list[str]:
    out = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        out.append(line.rstrip("/"))
    return out


def _covering_entries(member: str, prefix: str, excluded: list[str]) -> list[str]:
    if not member.startswith(prefix):
        return []
    rel = member[len(prefix):]
    return [e for e in excluded if rel == e or rel.startswith(e + "/")]


def test_version_matches_pyproject():
    assert iice.__version__ == _pyproject()["project"]["version"]


def test_exclude_list_is_readable_and_valid():
    assert EXCLUDE_FILE.is_file()
    entries = read_exclude_list()
    assert len(entries) == len(set(entries)), "duplicate entries"
    for e in entries:
        assert _VALID.match(e), f"invalid path {e!r}"
        assert ".." not in e.split("/") and "." not in e.split("/"), e
        assert not e.startswith("raw"), f"{e!r}: data/raw is always excluded"


def test_excluded_paths_exist_in_data():
    missing = [e for e in read_exclude_list() if not (DATA / e).exists()]
    assert missing == [], f"not found under data/: {missing}"


def test_excluded_paths_are_also_left_out_of_the_sdist():
    sdist_exclude = set(_pyproject()["tool"]["scikit-build"]["sdist"]["exclude"])
    missing = [e for e in read_exclude_list() if f"data/{e}" not in sdist_exclude]
    assert missing == [], f"add to [tool.scikit-build] sdist.exclude: {[f'data/{e}' for e in missing]}"


def test_exclude_list_parser(tmp_path):
    f = tmp_path / "x.txt"
    f.write_text("# comment\n\ngolden/mef/\n  fixings/UKRPI.csv  \n", encoding="utf-8")
    assert read_exclude_list(f) == ["golden/mef", "fixings/UKRPI.csv"]
    assert _covering_entries("iice/data/golden/mef/2020.csv", "iice/data/", ["golden/mef"]) == ["golden/mef"]
    assert _covering_entries("iice/data/golden/mefx/2020.csv", "iice/data/", ["golden/mef"]) == []


@pytest.mark.skipif(not os.environ.get("IICE_WHEEL"), reason="IICE_WHEEL not set")
def test_wheel_content():
    excluded = read_exclude_list()
    with zipfile.ZipFile(os.environ["IICE_WHEEL"]) as z:
        names = z.namelist()
    data = [n for n in names if n.startswith("iice/data/")]
    assert any(n.startswith("iice/data/conventions/") for n in data)
    assert any(n.startswith("iice/data/instruments/") for n in data)
    assert [n for n in data if n.startswith("iice/data/raw/")] == []
    leaked = {n: _covering_entries(n, "iice/data/", excluded) for n in data}
    assert {n: e for n, e in leaked.items() if e} == {}
    assert any(n.endswith(".dist-info/licenses/LICENSE") or n.endswith(".dist-info/LICENSE") for n in names)


@pytest.mark.skipif(not os.environ.get("IICE_SDIST"), reason="IICE_SDIST not set")
def test_sdist_content():
    excluded = read_exclude_list()
    with tarfile.open(os.environ["IICE_SDIST"]) as t:
        names = t.getnames()
    root = names[0].split("/")[0] + "/"
    assert root + "packaging/data-exclude.txt" in names
    assert [n for n in names if n.startswith(root + "data/raw/")] == []
    leaked = {n: _covering_entries(n, root + "data/", excluded) for n in names}
    assert {n: e for n, e in leaked.items() if e} == {}
