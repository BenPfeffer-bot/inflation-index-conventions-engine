"""A fetch reports a partial set of calendars and says how to complete it."""

import datetime as dt
import multiprocessing
import os
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest

from iice import cli
from iice.calendars import __main__ as calendars
from iice.calendars.common import Release, write_publication
from iice.ingest import registry

FIXTURES = Path(__file__).parent / "fixtures"


def killed_build(data):
    replace = os.replace

    def kill(src, dst):
        replace(src, dst)
        if dst.parent == data / "calendars/business":
            os._exit(9)  # like SIGKILL: no rollback, no cleanup

    with patch.object(os, "replace", kill):
        calendars.build(data, dt.date(2026, 12, 1))


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(registry, "SOURCES", {
        name: lambda data, name=name: seen.append(name) or {} for name in ("fixings", "calendars")})
    return seen


def test_fetch_reports_the_calendars_a_killed_first_build_left_out(tmp_path, calls, capsys):
    shipped = cli._shipped_data()
    shutil.copytree(shipped / "indices", tmp_path / "indices")
    shutil.copytree(FIXTURES / "calendars", tmp_path / "raw/calendars")
    build = multiprocessing.get_context("spawn").Process(target=killed_build, args=(tmp_path,))
    build.start()
    build.join(60)
    assert build.exitcode == 9
    [kept] = (tmp_path / "calendars").glob("*/*.csv")
    content = kept.read_bytes()

    args = ["fetch", "all", "--data", str(tmp_path)]
    assert cli.main(args) == 1
    err = capsys.readouterr().err
    marker = tmp_path / ".calendar-copy"
    assert str(marker) in err
    names = {p.relative_to(shipped / "calendars") for p in (shipped / "calendars").glob("*/*.csv")}
    for name in names - {kept.relative_to(tmp_path / "calendars")}:
        assert name.as_posix() in err
    # A rebuild would fill the gap without the shipped history, and hide it from the next fetch.
    assert calls == ["fixings"]
    assert kept.read_bytes() == content

    marker.touch()
    assert cli.main(args) == 0
    assert {p.relative_to(tmp_path / "calendars") for p in (tmp_path / "calendars").glob("*/*.csv")} == names
    assert kept.read_bytes() == content
    assert calls == ["fixings", "fixings", "calendars"]


def test_publication_gap_explains_how_to_recover(tmp_path):
    def release(month, day):
        return Release("UKRPI", month, "final", day, "07:00", "UTC", "ons-calendar-cpi")

    path = tmp_path / "UKRPI.csv"
    write_publication(path, [release("2026-09", dt.date(2026, 10, 21))], dt.date(2026, 12, 1))
    late = [release("2026-11", dt.date(2026, 12, 16))]
    with pytest.raises(ValueError, match=r"2026-10.*build.*missing.*edition.*first"):
        write_publication(path, late, dt.date(2026, 12, 1))
    write_publication(path, [release("2026-10", dt.date(2026, 11, 18))], dt.date(2026, 12, 1))
    assert write_publication(path, late, dt.date(2026, 12, 1)) == ("2026-09", "2026-11")


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    """A package with a hidden archive and an unrelated directory beside its calendars."""
    root = tmp_path / "shipped"
    shutil.copytree(cli._shipped_data(), root, ignore=shutil.ignore_patterns("raw", "golden", "fixings", ".*"))
    for extra in (".archive/OLD.csv", "business/.OLD.csv", "notes/NOTE.csv"):
        path = root / "calendars" / extra
        path.parent.mkdir(exist_ok=True)
        path.write_text("old\n")
    monkeypatch.setattr(cli, "_shipped_data", lambda: root)
    return root


def test_only_visible_business_and_publication_calendars_are_required(tmp_path, shipped, calls, capsys):
    data = tmp_path / "data"
    args = ["fetch", "calendars", "--data", str(data)]
    assert cli.main(args) == 0
    shutil.rmtree(data / "calendars/notes")
    assert cli.main(args) == 0
    (data / "calendars/business/US_FED.csv").unlink()
    capsys.readouterr()
    assert cli.main(args) == 1
    assert "missing business/US_FED.csv." in capsys.readouterr().err
    (data / ".calendar-copy").touch()
    assert cli.main(args) == 0
    assert (data / "calendars/business/US_FED.csv").is_file()
    assert calls == ["calendars"] * 3
    assert not list((data / "calendars").rglob(".*"))


@pytest.mark.parametrize("hidden", [".archive/OLD.csv", "business/.OLD.csv"])
def test_hidden_csv_in_the_target_is_not_an_installed_calendar(tmp_path, shipped, calls, hidden):
    data = tmp_path / "data"
    path = data / "calendars" / hidden
    path.parent.mkdir(parents=True)
    path.write_text("mine\n")
    (data / "calendars/README.txt").write_text("mine\n")
    assert cli.main(["fetch", "fixings", "--data", str(data)]) == 0
    assert path.read_text() == "mine\n"


def test_successful_single_source_still_reports_a_missing_calendar(tmp_path, calls, capsys):
    args = ["fetch", "fixings", "--data", str(tmp_path)]
    assert cli.main(args) == 0
    (tmp_path / "calendars/publication/UKRPI.csv").unlink()
    capsys.readouterr()
    assert cli.main(args) == 1
    out, err = capsys.readouterr()
    assert "fixings:" in out
    assert "missing publication/UKRPI.csv." in err
    assert calls == ["fixings", "fixings"]
