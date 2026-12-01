"""Tests of the ``iice`` command line and of ``Engine.from_data_dir()`` without argument.

No test touches the network: ingest entry points are replaced by a recorder.
"""

from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path

import pytest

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


def test_data_dir_installed_package_uses_bundled_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Not a checkout: the data next to the package is used."""
    monkeypatch.delenv("IICE_DATA_DIR", raising=False)
    pkg = tmp_path / "site-packages" / "iice"
    pkg.mkdir(parents=True)
    _copy_mini(pkg / "data")
    assert iice._default_data_dir(package_dir=pkg) == str(pkg / "data")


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


def test_explain_unknown_instrument_and_bad_date(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["explain", "XX0000000000", "2026-03-01", "--data", str(MINI)]) != 0
    assert "UnknownInstrument" in capsys.readouterr().err
    assert cli.main(["explain", BOND, "2026-02-30", "--data", str(MINI)]) != 0
    assert capsys.readouterr().err.startswith("error: ")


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
    [("insee", ["fetch", "build"]), ("bls", ["fetch", "attest", "build"]), ("ons", ["fetch", "build"])],
)
def test_fetch_runs_fetch_then_build(ingest_calls, tmp_path: Path, source: str, steps: list[str]) -> None:
    assert cli.main(["fetch", source, "--data", str(tmp_path)]) == 0
    assert {m for m, _ in ingest_calls} == {source}
    commands = [a[0] for _, a in ingest_calls]
    # ons runs the pair once per registered series
    assert commands == steps * (len(commands) // len(steps))
    assert str(tmp_path) in " ".join(ingest_calls[-1][1])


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


def test_fetch_reports_ingest_exceptions(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    def boom(module: str, argv: list[str]) -> int:
        raise OSError("connection refused")

    monkeypatch.setattr(cli, "_run_ingest", boom)
    assert cli.main(["fetch", "eurostat", "--data", str(tmp_path)]) == 1
    assert "connection refused" in capsys.readouterr().err


def test_fetch_source_without_update_function(ingest_calls, capsys) -> None:
    assert cli.main(["fetch", "dmo"]) == 2
    err = capsys.readouterr().err
    assert "no update function for source 'dmo'" in err
    assert "eurostat" in err
    assert ingest_calls == []
