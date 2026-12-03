"""Tests of the ``iice`` command line and of ``Engine.from_data_dir()`` without argument.

No test touches the network: ingest entry points are replaced by a recorder.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import xlrd

import iice
from iice import cli

REPO = Path(__file__).resolve().parents[2]
MINI = REPO / "cpp" / "tests" / "fixtures" / "mini_data"
BOND = "TEST00000001"


def _copy_mini(dst: Path) -> Path:
    shutil.copytree(MINI, dst)
    return dst


# ---- Engine.from_data_dir() ---------------------------------------------------------


def test_data_dir_editable_install_reads_the_working_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("IICE_DATA_DIR", raising=False)
    if not iice._is_checkout(Path(iice.__file__).resolve().parent):
        pytest.skip("iice is installed from a wheel (CI runs `pip install .`): no working copy to read")
    assert iice._default_data_dir() == str(REPO / "data")


def test_data_dir_change_in_checkout_is_seen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fake checkout (pyproject.toml, python/src/iice, data/): editing data/ changes the value read."""
    monkeypatch.delenv("IICE_DATA_DIR", raising=False)
    checkout = tmp_path / "checkout"
    pkg = checkout / "python" / "src" / "iice"
    pkg.mkdir(parents=True)
    (checkout / "pyproject.toml").write_text("[project]\nname = 'iice'\n")
    data = _copy_mini(checkout / "data")

    path = iice._default_data_dir(package_dir=pkg)
    assert path == str(data)
    before = iice.Engine.from_data_dir(path).reference_index(BOND, dt.date(2026, 3, 1)).value

    fixings = data / "fixings" / "TESTIDX.csv"
    fixings.write_text(fixings.read_text().replace('"120.00",final', '"121.00",final'))
    after = iice.Engine.from_data_dir(iice._default_data_dir(package_dir=pkg)).reference_index(
        BOND, dt.date(2026, 3, 1)).value
    assert str(before) == "120.00000"
    assert before != after


def test_data_dir_env_variable_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = _copy_mini(tmp_path / "d")
    monkeypatch.setenv("IICE_DATA_DIR", str(data))
    assert iice._default_data_dir() == str(data)
    assert iice.Engine.from_data_dir().instruments == [BOND]


def _wheel_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A package outside any checkout, data bundled next to it, and an empty home directory."""
    monkeypatch.delenv("IICE_DATA_DIR", raising=False)
    for var in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    pkg = tmp_path / "venv" / "lib" / "site-packages" / "iice"
    pkg.mkdir(parents=True)
    _copy_mini(pkg / "data")
    return pkg


def test_data_dir_installed_package_reads_the_user_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pkg = _wheel_install(tmp_path, monkeypatch)
    user = iice._user_data_dir()
    assert tmp_path / "home" in user.parents and user.name == "iice"
    _copy_mini(user)
    assert iice._default_data_dir(package_dir=pkg) == str(user)


def test_data_dir_xdg_data_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if sys.platform == "darwin" or os.name == "nt":
        pytest.skip("XDG_DATA_HOME is read on Linux and other Unix systems only")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert iice._user_data_dir() == tmp_path / "xdg" / "iice"


def test_data_dir_fresh_install_asks_to_fetch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No fetched data: the data bundled in the package is not a fallback, the error names the fix."""
    pkg = _wheel_install(tmp_path, monkeypatch)
    with pytest.raises(iice.IoError, match="iice fetch all"):
        iice._default_data_dir(package_dir=pkg)


def test_engine_without_path_on_fresh_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("IICE_DATA_DIR", raising=False)
    monkeypatch.setattr(iice, "_data_dir", lambda package_dir=None: tmp_path / "nothing")
    with pytest.raises(iice.IoError, match="iice fetch all"):
        iice.Engine.from_data_dir()


# ---- explain --------------------------------------------------------------------------


def test_explain_prints_value_and_trace(capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(["explain", BOND, "2026-03-01", "--quantity", "ref_index", "--data", str(MINI)])
    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("ref_index = 120.00000\n")
    assert "reference_index(" in out and "fixing" in out


def test_explain_default_quantity_is_index_ratio(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["explain", BOND, "2026-03-02", "--data", str(MINI)]) == 0
    assert capsys.readouterr().out.startswith("index_ratio = 1.09073\n")


def test_explain_missing_fixing_exits_nonzero(capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(["explain", BOND, "2030-01-01", "--data", str(MINI)])
    captured = capsys.readouterr()
    assert code != 0
    assert captured.err.startswith("error: ")
    assert "no TESTIDX fixing" in captured.err or "TESTIDX" in captured.err


def test_explain_unknown_instrument(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["explain", "XX0000000000", "2026-03-01", "--data", str(MINI)]) == 1
    assert "UnknownInstrument" in capsys.readouterr().err


@pytest.mark.parametrize("date", ["2026-02-30", "15/03/2026", "soon"])
def test_explain_bad_date_is_a_usage_error(date: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as e:
        cli.main(["explain", BOND, date, "--data", str(MINI)])
    assert e.value.code == 2
    assert f"invalid date {date!r}" in capsys.readouterr().err


def test_explain_without_data_on_fresh_install(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    monkeypatch.delenv("IICE_DATA_DIR", raising=False)
    monkeypatch.setattr(iice, "_data_dir", lambda package_dir=None: tmp_path / "nothing")
    assert cli.main(["explain", BOND, "2026-03-01"]) == 1
    assert "iice fetch all" in capsys.readouterr().err


def test_explain_rejects_unknown_quantity() -> None:
    with pytest.raises(SystemExit) as e:
        cli.main(["explain", BOND, "2026-03-01", "--quantity", "redemption_ratio"])
    assert e.value.code == 2


# ---- verify-golden --------------------------------------------------------------------


def _golden_data(tmp_path: Path, rows: list[str]) -> Path:
    data = _copy_mini(tmp_path / "d")
    g = data / "golden" / "test"
    g.mkdir(parents=True)
    (g / "rows.csv").write_text("issuer,instrument_id,date,quantity,expected,base,source_key\n" + "\n".join(rows) + "\n")
    return data


def test_verify_golden_all_match(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = _golden_data(tmp_path, [
        f"TEST,{BOND},2026-03-01,ref_index,120.00000,,test-fixings",
        f"TEST,{BOND},2026-03-02,index_ratio,1.09073,,test-fixings",
    ])
    assert cli.main(["verify-golden", "--data", str(data)]) == 0
    out = capsys.readouterr().out
    assert "golden rows.csv: 2/2 rows match" in out
    assert "golden total: 2/2 rows match" in out


def test_verify_golden_any_difference_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = _golden_data(tmp_path, [
        f"TEST,{BOND},2026-03-01,ref_index,120.00000,,test-fixings",
        f"TEST,{BOND},2026-03-02,index_ratio,1.09074,,test-fixings",  # last digit wrong
    ])
    assert cli.main(["verify-golden", "test", "--data", str(data)]) == 1
    captured = capsys.readouterr()
    assert "golden rows.csv: 1/2 rows match" in captured.out
    assert "MISMATCH rows.csv:3" in captured.out
    assert "expected 1.09074  got 1.09073" in captured.out
    assert "1 golden rows differ" in captured.err


def test_verify_golden_unknown_issuer_and_empty(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = _golden_data(tmp_path, [f"TEST,{BOND},2026-03-01,ref_index,120.00000,,test-fixings"])
    assert cli.main(["verify-golden", "nobody", "--data", str(data)]) == 2
    assert "unknown issuer" in capsys.readouterr().err
    assert cli.main(["verify-golden", "--data", str(MINI)]) == 1  # mini data has no golden: not a pass
    assert "no golden CSV" in capsys.readouterr().err


def test_verify_golden_counts_equal_python_golden_suite(capsys: pytest.CaptureFixture[str]) -> None:
    """On the shipped data the CLI replays every golden row and all of them match."""
    assert cli.main(["verify-golden", "--data", str(REPO / "data")]) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    matched, total = last.removeprefix("golden total: ").removesuffix(" rows match").split("/")
    assert matched == total and int(total) > 0


# ---- fetch ----------------------------------------------------------------------------


@pytest.fixture
def ingest_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, list[str]]]:
    calls: list[tuple[str, list[str]]] = []

    def fake(module: str, argv: list[str]) -> int:
        calls.append((module, argv))
        return 0

    monkeypatch.setattr(cli, "_run_ingest", fake)
    return calls


def test_fetch_eurostat_calls_the_ingest_module(ingest_calls, tmp_path: Path) -> None:
    assert cli.main(["fetch", "eurostat", "--data", str(tmp_path)]) == 0
    assert len(ingest_calls) == 1
    module, argv = ingest_calls[0]
    assert module == "eurostat"
    assert argv[argv.index("--out") + 1] == str(tmp_path / "fixings")
    assert argv[argv.index("--raw") + 1] == str(tmp_path / "raw" / "eurostat")


@pytest.mark.parametrize(
    "source,steps",
    [("insee", ["fetch", "build"]), ("bls", ["fetch", "attest", "build"]), ("ons", ["fetch", "build"]),
     ("statjp", ["fetch", "build"])],
)
def test_fetch_runs_fetch_then_build(ingest_calls, tmp_path: Path, source: str, steps: list[str]) -> None:
    assert cli.main(["fetch", source, "--data", str(tmp_path)]) == 0
    assert {m for m, _ in ingest_calls} == {source}
    commands = [a[0] for _, a in ingest_calls]
    # ons runs the pair once per registered series
    assert commands == steps * (len(commands) // len(steps))
    assert str(tmp_path) in " ".join(ingest_calls[-1][1])


def test_fetch_insee_reads_no_aft_file(ingest_calls, tmp_path: Path) -> None:
    assert cli.main(["fetch", "insee", "--data", str(tmp_path)]) == 0
    assert not any("--aft" in argv or "aft-oati" in " ".join(argv) for _, argv in ingest_calls)


def test_fetch_without_data_writes_where_the_engine_reads(ingest_calls, tmp_path: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IICE_DATA_DIR", str(tmp_path / "mine"))
    assert cli.main(["fetch", "eurostat"]) == 0
    argv = ingest_calls[0][1]
    assert argv[argv.index("--out") + 1] == str(tmp_path / "mine" / "fixings")


def test_fetch_installed_package_writes_to_the_user_data_dir(ingest_calls, tmp_path: Path,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    pkg = _wheel_install(tmp_path, monkeypatch)
    real = iice._data_dir
    monkeypatch.setattr(iice, "_data_dir", lambda package_dir=None: real(pkg))
    assert cli.main(["fetch", "eurostat"]) == 0
    argv = ingest_calls[0][1]
    out = Path(argv[argv.index("--out") + 1])
    assert out == iice._user_data_dir() / "fixings"
    assert "site-packages" not in out.parts


@pytest.mark.parametrize("parent", ["site-packages", "dist-packages"])
def test_fetch_refuses_to_write_into_an_installed_package(ingest_calls, tmp_path: Path, capsys, parent: str) -> None:
    target = tmp_path / "venv" / "lib" / parent / "iice" / "data"
    assert cli.main(["fetch", "eurostat", "--data", str(target)]) == 2
    assert "--data" in capsys.readouterr().err
    assert ingest_calls == []


def test_fetch_ons_single_series(ingest_calls, tmp_path: Path) -> None:
    assert cli.main(["fetch", "ons", "--series", "l522", "--data", str(tmp_path)]) == 0
    assert [a[:3] for _, a in ingest_calls] == [["fetch", "--series", "l522"], ["build", "--series", "l522"]]


def test_fetch_stops_at_first_failing_step(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    seen: list[list[str]] = []

    def fake(module: str, argv: list[str]) -> int:
        seen.append(argv)
        return 3

    monkeypatch.setattr(cli, "_run_ingest", fake)
    assert cli.main(["fetch", "bls", "--data", str(tmp_path)]) == 3
    assert len(seen) == 1
    assert "exited with 3" in capsys.readouterr().err


@pytest.mark.parametrize("exc", [
    OSError("connection refused"),
    RuntimeError("HTTP 403 for https://example.invalid"),
    ET.ParseError("not well-formed (invalid token): line 1, column 0"),
    subprocess.CalledProcessError(22, ["curl", "-f", "https://example.invalid"]),
    xlrd.XLRDError("Unsupported format, or corrupt file"),
])
def test_fetch_reports_ingest_exceptions(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys,
                                         exc: Exception) -> None:
    def boom(module: str, argv: list[str]) -> int:
        raise exc

    monkeypatch.setattr(cli, "_run_ingest", boom)
    assert cli.main(["fetch", "eurostat", "--data", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: eurostat: ") and type(exc).__name__ in err


def test_fetch_source_without_update_function(ingest_calls, capsys) -> None:
    assert cli.main(["fetch", "dmo"]) == 2
    err = capsys.readouterr().err
    assert "no update function for source 'dmo'" in err
    assert "eurostat" in err
    assert ingest_calls == []


# ---- status ---------------------------------------------------------------------------

FRESHNESS = Path(__file__).resolve().parent / "fixtures" / "freshness"


def test_status_text_one_line_per_index(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["status", "--data", str(FRESHNESS), "--today", "2026-12-03"]) == 1  # LATE is late
    lines = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert lines == [
        ["index", "last", "next", "due", "state"],
        ["LATE", "2026-09", "2026-10", "2026-11-18", "late"],
        ["NOCAL", "2026-10", "2026-11", "-", "no_calendar"],
        ["ONTIME", "2026-10", "2026-11", "2026-12-11", "ok"],
        ["UNCOVERED", "2026-10", "2026-11", "-", "no_calendar"],
    ]


def test_status_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["status", "--data", str(FRESHNESS), "--today", "2026-12-03", "--json"]) == 1
    rows = json.loads(capsys.readouterr().out)
    assert rows[0] == {"index": "LATE", "last": "2026-09", "next": "2026-10", "due": "2026-11-18", "state": "late"}
    assert rows[1] == {"index": "NOCAL", "last": "2026-10", "next": "2026-11", "due": None, "state": "no_calendar"}


def test_status_exit_zero_when_nothing_is_late(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["status", "--data", str(FRESHNESS), "--today", "2026-11-18"]) == 0
    assert " late" not in capsys.readouterr().out


def test_status_bad_today_and_missing_definitions(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as e:
        cli.main(["status", "--data", str(FRESHNESS), "--today", "2026-13-01"])
    assert e.value.code == 2
    assert cli.main(["status", "--data", str(tmp_path)]) == 1
    assert "no index definitions" in capsys.readouterr().err


def test_status_shipped_data_lists_every_index(capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["status", "--data", str(REPO / "data"), "--today", "2026-12-03"])
    indices = [line.split()[0] for line in capsys.readouterr().out.splitlines()[1:]]
    assert indices == sorted(p.stem for p in (REPO / "data" / "indices").glob("*.toml"))
