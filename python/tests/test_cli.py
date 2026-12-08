"""Tests of the ``iice`` command line and of ``Engine.from_data_dir()`` without argument.

No test touches the network: the registry of sources is replaced by simulated sources.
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
from types import SimpleNamespace

import pytest
import xlrd

import iice
from iice import cli
from iice.ingest import registry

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


def test_user_data_dir_on_macos_and_windows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The per-user directory named in docs/GUIDE.md, checked on any host by faking the platform."""
    monkeypatch.setattr(iice.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(iice.sys, "platform", "darwin")
    assert iice._user_data_dir() == tmp_path / "home" / "Library" / "Application Support" / "iice"
    monkeypatch.setattr(iice.sys, "platform", "win32")
    # iice's own view of os only: patching os.name itself would make pathlib build WindowsPath here
    monkeypatch.setattr(iice, "os", SimpleNamespace(name="nt", environ={"LOCALAPPDATA": str(tmp_path / "local")}))
    assert iice._user_data_dir() == tmp_path / "local" / "iice"
    monkeypatch.setattr(iice, "os", SimpleNamespace(name="nt", environ={}))
    assert iice._user_data_dir() == tmp_path / "home" / "AppData" / "Local" / "iice"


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


def test_explain_unverified_names_the_cli_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """The core's hint names the API option `allow_unverified`; a CLI user needs the flag."""
    assert cli.main(["explain", "JGBI-031", "2027-01-10", "--data", str(REPO / "data")]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: UnverifiedConvention: convention JGBI has UNVERIFIED fields used by this "
                          "computation: fixing_policy (pass --allow-unverified to compute anyway)")
    assert "pass allow_unverified" not in err


def test_explain_into_a_closed_pipe_stops_quietly() -> None:
    """`iice explain ... | head -1` (docs/GUIDE.md): head may close the pipe before the trace is written.
    The CLI stops as Unix tools do, without a traceback. Here the reader closes before any write."""
    proc = subprocess.Popen([sys.executable, "-m", "iice.cli", "explain", BOND, "2026-03-01", "--data", str(MINI)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdout.close()
    err = proc.stderr.read().decode()
    proc.wait(timeout=60)
    assert "Traceback" not in err and "BrokenPipeError" not in err, err


def test_a_broken_pipe_inside_a_command_is_not_taken_for_a_closed_stdout(monkeypatch) -> None:
    """Only a failed write to stdout stops quietly: the same error from a socket or a file inside a
    command is raised, not hidden behind exit 1."""
    def explain(args):
        raise BrokenPipeError("peer closed the connection")

    monkeypatch.setattr(cli, "cmd_explain", explain)
    with pytest.raises(BrokenPipeError, match="peer closed"):
        cli.main(["explain", BOND, "2026-03-01", "--data", str(MINI)])


def test_overlapping_main_calls_leave_stdout_as_they_found_it(monkeypatch) -> None:
    """main() run in two threads at once (A starts, B starts, A ends, B ends) does not leave a
    guard of its own in sys.stdout: only the iice command swaps the process's stdout."""
    import threading

    a_started, b_started, a_done = threading.Event(), threading.Event(), threading.Event()

    def explain(args):
        if str(args.date) == "2026-03-01":
            a_started.set()
            b_started.wait(10)
        else:
            b_started.set()
            a_done.wait(10)
        return 0

    monkeypatch.setattr(cli, "cmd_explain", explain)
    before = sys.stdout

    def call(date: str, then=None) -> None:
        cli.main(["explain", BOND, date, "--data", str(MINI)])
        if then:
            then.set()

    ta = threading.Thread(target=call, args=("2026-03-01", a_done), daemon=True)
    tb = threading.Thread(target=call, args=("2026-03-02",), daemon=True)
    ta.start()
    assert a_started.wait(10)
    tb.start()
    ta.join(10)
    tb.join(10)
    assert sys.stdout is before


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
    assert f"index_ratio({BOND}, 2026-03-02)" in captured.out  # the trace follows the mismatch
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


def test_verify_golden_reports_issuers_absent_from_the_data_dir(tmp_path: Path, capsys) -> None:
    """A user data directory holds no AFT or DMO snapshot: named on one line each, not a failure."""
    data = _golden_data(tmp_path, [f"TEST,{BOND},2026-03-01,ref_index,120.00000,,test-fixings"])
    assert cli.main(["verify-golden", "--data", str(data)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "mef: not in this data directory" in out
    for frozen in ("aft", "aft-oati", "dmo"):
        line = next(text for text in out if text.startswith(f"{frozen}: "))
        assert line.startswith(f"{frozen}: not in this data directory (frozen snapshot")
        assert "source repository" in line
    assert "golden total: 1/1 rows match" in out

    assert cli.main(["verify-golden", "DMO", "--data", str(data)]) == 0
    assert capsys.readouterr().out.startswith("dmo: not in this data directory (frozen snapshot")


@pytest.mark.parametrize("issuer", [[], ["treasury"], ["dmo"]])
def test_verify_golden_refuses_a_root_that_is_not_a_data_dir(tmp_path: Path, capsys, issuer: list[str]) -> None:
    """An absent issuer passes only inside a valid data directory: a wrong --data is an error."""
    (tmp_path / "empty").mkdir()
    for root in (tmp_path / "nonexistent", tmp_path / "empty"):
        assert cli.main(["verify-golden", *issuer, "--data", str(root)]) == 1
        captured = capsys.readouterr()
        assert "IoError" in captured.err and "not in this data directory" not in captured.out


# ---- fetch ----------------------------------------------------------------------------


@pytest.fixture
def sources(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A simulated registry: each source writes fixings/<name>.csv, or raises if it is in `failing`."""
    state = SimpleNamespace(calls=[], failing={})

    def entry(name: str):
        def run(d: Path) -> dict:
            state.calls.append(name)
            if name in state.failing:
                raise state.failing[name]
            (d / "fixings").mkdir(exist_ok=True)
            (d / "fixings" / f"{name}.csv").write_text("row\n")
            return {"new": 1, "unchanged": 0, "series": {"nested": "not printed"}, "not_attested": [("2000-01", "b")]}
        return run

    monkeypatch.setattr(registry, "SOURCES", {n: entry(n) for n in ("golden", "fixings", "calendars")})
    monkeypatch.setattr(registry, "NEEDS", {})
    return state


def test_fetch_all_a_failing_source_does_not_stop_the_others(sources, tmp_path: Path, capsys) -> None:
    sources.failing["fixings"] = RuntimeError("HTTP 403 for https://example.invalid")
    data = tmp_path / "d"
    assert cli.main(["fetch", "all", "--data", str(data)]) == 1
    assert sources.calls == ["golden", "fixings", "calendars"]
    assert sorted(p.name for p in (data / "fixings").iterdir()) == ["calendars.csv", "golden.csv"]
    captured = capsys.readouterr()
    assert captured.out == "golden: new=1 unchanged=0 not_attested=1\ncalendars: new=1 unchanged=0 not_attested=1\n"
    assert captured.err == "fixings: error: RuntimeError: HTTP 403 for https://example.invalid\n"


def test_fetch_all_skips_a_source_whose_dependency_failed(sources, tmp_path: Path, capsys, monkeypatch) -> None:
    """eurostat reads the finanzagentur archives: run after a failed finanzagentur, it would store an
    unattested API value as revision 0. A dependent is skipped and failed, transitively; the others run."""
    monkeypatch.setattr(registry, "SOURCES", {**registry.SOURCES, "late": registry.SOURCES["calendars"]})
    monkeypatch.setattr(registry, "NEEDS", {"fixings": ("golden",), "late": ("fixings",)})
    sources.failing["golden"] = RuntimeError("HTTP 503")
    data = tmp_path / "d"
    assert cli.main(["fetch", "all", "--data", str(data)]) == 1
    assert sources.calls == ["golden", "calendars"]
    captured = capsys.readouterr()
    assert captured.out == "calendars: new=1 unchanged=0 not_attested=1\n"
    assert captured.err == ("golden: error: RuntimeError: HTTP 503\n"
                            "fixings: skipped: needs golden, which failed in this run\n"
                            "late: skipped: needs fixings, which failed in this run\n")


def test_fetch_one_source_runs_without_its_dependency(sources, tmp_path: Path, monkeypatch) -> None:
    """Fetched alone, a dependent runs: the dependency's earlier output is its own check (eurostat
    refuses to run without the archives)."""
    monkeypatch.setattr(registry, "NEEDS", {"fixings": ("golden",)})
    assert cli.main(["fetch", "fixings", "--data", str(tmp_path / "d")]) == 0
    assert sources.calls == ["fixings"]


def test_fetch_all_copies_the_shipped_definitions(sources, tmp_path: Path) -> None:
    data = tmp_path / "d"
    (data / "indices").mkdir(parents=True)
    (data / "indices" / "HICPXT_EA.toml").write_text("stale = true\n")
    assert cli.main(["fetch", "all", "--data", str(data)]) == 0
    shipped = cli._shipped_data()
    for name in cli.DEFINITIONS:
        assert sorted(p.relative_to(data / name) for p in (data / name).rglob("*.*")) == \
            sorted(p.relative_to(shipped / name) for p in (shipped / name).rglob("*.*")), name
    assert (data / "indices" / "HICPXT_EA.toml").read_bytes() == (shipped / "indices" / "HICPXT_EA.toml").read_bytes()
    assert (data / "sources.toml").read_bytes() == (shipped / "sources.toml").read_bytes()


def test_fetch_removes_retired_definitions_iice_shipped(sources, tmp_path: Path, capsys) -> None:
    """A directory filled by an older release keeps conventions/GILT_8M.toml, which the engine would
    still load: removed when its content is a version iice shipped, kept with a warning when edited.
    The user's own definitions stay."""
    data = tmp_path / "d"
    (data / "conventions").mkdir(parents=True)
    retired = data / "conventions" / "GILT_8M.toml"
    retired.write_bytes(_shipped_gilt_8m())
    (data / "conventions" / "MY_OWN.toml").write_text("mine = true\n")
    assert cli.main(["fetch", "all", "--data", str(data)]) == 0
    assert not retired.exists()
    assert (data / "conventions" / "MY_OWN.toml").read_text() == "mine = true\n"
    assert capsys.readouterr().err == ""

    retired.write_bytes(_shipped_gilt_8m() + b"# edited\n")
    assert cli.main(["fetch", "all", "--data", str(data)]) == 0
    assert retired.exists()
    err = capsys.readouterr().err
    assert err.startswith("warning: kept conventions/GILT_8M.toml") and "no longer ships" in err


def test_fetch_removes_a_retired_definition_checked_out_with_crlf(sources, tmp_path: Path) -> None:
    """A Windows git checkout (autocrlf) holds the shipped version with CRLF endings."""
    data = tmp_path / "d"
    (data / "conventions").mkdir(parents=True)
    retired = data / "conventions" / "GILT_8M.toml"
    lf = _shipped_gilt_8m().replace(b"\r\n", b"\n")
    retired.write_bytes(lf.replace(b"\n", b"\r\n"))
    assert cli.main(["fetch", "all", "--data", str(data)]) == 0
    assert not retired.exists()


def test_retired_definitions_are_not_shipped() -> None:
    shipped = cli._shipped_data()
    assert cli.RETIRED and not [p for p in cli.RETIRED if (shipped / p).exists()]


def _shipped_gilt_8m() -> bytes:
    """GILT_8M.toml as the first release shipped it (commit 7bc4a2b), kept as a fixture."""
    return (Path(__file__).parent / "fixtures" / "retired" / "GILT_8M.toml").read_bytes().replace(b"\r\n", b"\n")


def test_fetch_one_source_keeps_the_fetched_calendars(sources, tmp_path: Path) -> None:
    """calendars/ is fetched too: the shipped copy only seeds a target without one."""
    data = tmp_path / "d"
    (data / "calendars").mkdir(parents=True)
    (data / "calendars" / "TARGET2.toml").write_text("fetched = true\n")
    (data / "indices").mkdir()
    (data / "indices" / "HICPXT_EA.toml").write_text("stale = true\n")
    assert cli.main(["fetch", "fixings", "--data", str(data)]) == 0
    assert [p.name for p in (data / "calendars").iterdir()] == ["TARGET2.toml"]
    assert (data / "calendars" / "TARGET2.toml").read_text() == "fetched = true\n"
    shipped = cli._shipped_data()
    assert (data / "indices" / "HICPXT_EA.toml").read_bytes() == (shipped / "indices" / "HICPXT_EA.toml").read_bytes()


@pytest.mark.parametrize("link", ["sources.toml", "indices", "conventions"])
def test_fetch_refuses_to_copy_through_a_symbolic_link(sources, tmp_path: Path, capsys, link: str) -> None:
    """A symlinked file or definition directory in the target would let the copy write anywhere."""
    outside = tmp_path / "outside"
    outside.mkdir()
    data = tmp_path / "d"
    data.mkdir()
    (outside / "sources.toml").write_text("mine\n")
    (data / link).symlink_to(outside / "sources.toml" if link == "sources.toml" else outside, link != "sources.toml")
    assert cli.main(["fetch", "all", "--data", str(data)]) == 2
    assert "symbolic link" in capsys.readouterr().err
    assert sources.calls == []
    assert sorted(p.name for p in outside.iterdir()) == ["sources.toml"]
    assert (outside / "sources.toml").read_text() == "mine\n"


def test_fetch_refuses_to_copy_through_a_symbolic_link_below_a_definition_dir(sources, tmp_path: Path, capsys) -> None:
    outside = tmp_path / "outside.toml"
    outside.write_text("mine\n")
    data = tmp_path / "d"
    (data / "indices").mkdir(parents=True)
    (data / "indices" / "HICPXT_EA.toml").symlink_to(outside)
    assert cli.main(["fetch", "all", "--data", str(data)]) == 2
    assert "symbolic link" in capsys.readouterr().err
    assert outside.read_text() == "mine\n"


@pytest.mark.parametrize("link", ["calendars", "calendars/publication", "raw", "raw/calendars", "fixings",
                                  "fixings/UKRPI.csv", "golden", "golden/mof"])
def test_fetch_refuses_a_symbolic_link_where_a_source_writes(sources, tmp_path: Path, capsys, link: str) -> None:
    """The sources write under raw/, fixings/, golden/ and calendars/: a link there, even below a
    non-empty calendars/ that the definitions copy leaves alone, would let a source write anywhere."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "mine.csv").write_text("mine\n")
    data = tmp_path / "d"
    (data / link).parent.mkdir(parents=True, exist_ok=True)
    (data / link).symlink_to(outside / "mine.csv" if link.endswith(".csv") else outside, not link.endswith(".csv"))
    assert cli.main(["fetch", "calendars", "--data", str(data)]) == 2
    assert "symbolic link" in capsys.readouterr().err
    assert sources.calls == []
    assert [p.name for p in outside.iterdir()] == ["mine.csv"]
    assert (outside / "mine.csv").read_text() == "mine\n"


def test_fetch_into_a_symlinked_root_is_allowed(sources, tmp_path: Path) -> None:
    """Only links below the target are refused: the data directory itself may live on another disk."""
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "d").symlink_to(real, True)
    assert cli.main(["fetch", "all", "--data", str(tmp_path / "d")]) == 0
    assert (real / "sources.toml").is_file()


def test_fetch_into_the_checkout_data_skips_the_copy(sources, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    checkout = tmp_path / "checkout"
    pkg = checkout / "python" / "src" / "iice"
    pkg.mkdir(parents=True)
    (checkout / "pyproject.toml").write_text("[project]\nname = 'iice'\n")
    data = _copy_mini(checkout / "data")
    monkeypatch.setattr(iice, "__file__", str(pkg / "__init__.py"))
    copied: list[object] = []
    monkeypatch.setattr(cli.shutil, "copytree", lambda *a, **k: copied.append(a))
    monkeypatch.setattr(cli.shutil, "copy2", lambda *a, **k: copied.append(a))
    assert cli._shipped_data() == data
    assert cli.main(["fetch", "all", "--data", str(data)]) == 0
    assert copied == []
    assert sources.calls == ["golden", "fixings", "calendars"]


def test_fetch_one_source_runs_its_registry_entry_only(sources, tmp_path: Path, capsys) -> None:
    assert cli.main(["fetch", "Fixings", "--data", str(tmp_path)]) == 0
    assert sources.calls == ["fixings"]
    assert capsys.readouterr().out == "fixings: new=1 unchanged=0 not_attested=1\n"


def test_fetch_without_data_writes_where_the_engine_reads(sources, tmp_path: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IICE_DATA_DIR", str(tmp_path / "mine"))
    assert cli.main(["fetch", "golden"]) == 0
    assert (tmp_path / "mine" / "fixings" / "golden.csv").is_file()


def test_fetch_installed_package_writes_to_the_user_data_dir(sources, tmp_path: Path,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    pkg = _wheel_install(tmp_path, monkeypatch)
    real = iice._data_dir
    monkeypatch.setattr(iice, "_data_dir", lambda package_dir=None: real(pkg))
    assert cli.main(["fetch", "golden"]) == 0
    assert (iice._user_data_dir() / "fixings" / "golden.csv").is_file()
    assert "site-packages" not in iice._user_data_dir().parts


@pytest.mark.parametrize("parent", ["site-packages", "dist-packages"])
def test_fetch_refuses_to_write_into_an_installed_package(sources, tmp_path: Path, capsys, parent: str) -> None:
    target = tmp_path / "venv" / "lib" / parent / "iice" / "data"
    assert cli.main(["fetch", "all", "--data", str(target)]) == 2
    assert "--data" in capsys.readouterr().err
    assert sources.calls == []
    assert not target.exists()


@pytest.mark.parametrize("exc", [
    OSError("connection refused"),
    ET.ParseError("not well-formed (invalid token): line 1, column 0"),
    subprocess.CalledProcessError(22, ["curl", "-f", "https://example.invalid"]),
    xlrd.XLRDError("Unsupported format, or corrupt file"),
    SystemExit("missing raw/calendars/ecb_t2.html"),
])
def test_fetch_reports_source_exceptions(sources, tmp_path: Path, capsys, exc: BaseException) -> None:
    sources.failing["golden"] = exc
    assert cli.main(["fetch", "golden", "--data", str(tmp_path)]) == 1
    assert capsys.readouterr().err.startswith(f"golden: error: {type(exc).__name__}: ")


@pytest.mark.parametrize("exc", [
    RuntimeError("HTTP 403 for https://api.bls.gov/x?startyear=2020&registrationkey=SECRET123&catalog=false"),
    subprocess.CalledProcessError(22, ["curl", "-f", "https://api.bls.gov/x?registrationkey=SECRET123"]),
])
def test_fetch_error_hides_the_bls_registration_key(sources, tmp_path: Path, capsys, exc: BaseException) -> None:
    sources.failing["golden"] = exc
    assert cli.main(["fetch", "golden", "--data", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "SECRET123" not in err and "registrationkey=***" in err


def test_fetch_unknown_source(capsys) -> None:
    assert cli.main(["fetch", "dmo"]) == 2
    err = capsys.readouterr().err
    assert "no update function for source 'dmo'" in err
    assert "all, finanzagentur, eurostat" in err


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


def test_a_linked_fetch_lock_is_refused_before_it_is_opened(tmp_path, monkeypatch, capsys):
    """The lock is the first file a fetch opens: a link in its place would create a file outside the
    data directory before the destinations are checked."""
    from iice.ingest import registry

    data, outside = tmp_path / "d", tmp_path / "outside" / "lock"
    data.mkdir()
    outside.parent.mkdir()
    try:
        (data / ".fetch.lock").symlink_to(outside)
    except OSError:
        pytest.skip("symbolic links need a privilege on this system")
    monkeypatch.setattr(registry, "SOURCES", {"fixings": lambda d: pytest.fail("ran through a linked lock")})
    assert cli.main(["fetch", "fixings", "--data", str(data)]) == 2
    assert "is a symbolic link" in capsys.readouterr().err
    assert not outside.exists()


def test_a_second_fetch_into_one_data_dir_is_refused(tmp_path, monkeypatch, capsys):
    """One fetch at a time per data directory: a second one, started while the first holds the
    directory, stops before any source runs, instead of racing it on the same raw and golden files."""
    from iice.ingest import registry

    data = tmp_path / "d"
    monkeypatch.setattr(registry, "SOURCES", {"fixings": lambda d: pytest.fail("ran beside another fetch")})
    with cli.fetch_lock(data):
        assert cli.main(["fetch", "fixings", "--data", str(data)]) == 2
    assert "another iice fetch is writing" in capsys.readouterr().err
    monkeypatch.setattr(registry, "SOURCES", {"fixings": lambda d: {"rows": 0}})
    assert cli.main(["fetch", "fixings", "--data", str(data)]) == 0  # released: the next fetch runs
