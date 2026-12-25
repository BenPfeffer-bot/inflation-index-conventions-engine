"""Resume only the calendar copy started by fetch."""

import os
import shutil

import pytest

from iice import cli
from iice.ingest import registry


@pytest.fixture
def fetch(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "SOURCES", {"fixings": lambda data: {}})
    return lambda: cli.main(["fetch", "fixings", "--data", str(tmp_path)])


@pytest.mark.parametrize("count", range(10))
def test_resume_after_each_calendar(tmp_path, fetch, monkeypatch, count):
    shipped = cli._shipped_data() / "calendars"
    calendars = tmp_path / "calendars"
    marker = tmp_path / ".calendar-copy"

    def interrupt(operation):
        def copy(src, dst):
            if dst.parent.parent == calendars and dst.suffix == ".csv":
                if count == 0:
                    raise KeyboardInterrupt
                operation(src, dst)
                if len(list(calendars.glob("*/*.csv"))) == count:
                    raise KeyboardInterrupt
            else:
                return operation(src, dst)
        return copy

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "copy2", interrupt(shutil.copy2))
        patch.setattr(os, "replace", interrupt(os.replace))
        with pytest.raises(KeyboardInterrupt):
            fetch()
    assert len(list(calendars.glob("*/*.csv"))) == count
    assert marker.is_file()
    personal = calendars / "business/MY.csv"
    personal.parent.mkdir(parents=True, exist_ok=True)
    personal.write_bytes(b"personal")
    assert fetch() == 0
    assert not marker.exists()
    assert personal.read_bytes() == b"personal"
    for path in shipped.glob("*/*.csv"):
        assert (calendars / path.relative_to(shipped)).read_bytes() == path.read_bytes()


def test_resume_preserves_personal_version_of_shipped_calendar(tmp_path, fetch):
    (tmp_path / ".calendar-copy").touch()
    personal = tmp_path / "calendars/business/TARGET2.csv"
    personal.parent.mkdir(parents=True)
    personal.write_bytes(b"personal")
    assert fetch() == 0
    assert personal.read_bytes() == b"personal"
    assert personal.with_name("UK_EW.csv").is_file()
    assert not (tmp_path / ".calendar-copy").exists()


def test_resume_does_not_hide_a_recovery_copy(tmp_path, fetch, capsys):
    marker = tmp_path / ".calendar-copy"
    marker.touch()
    missing = tmp_path / "calendars/business/US_FED.csv"
    backup = missing.parent / ".update-zz/old" / missing.name
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"previous")
    assert fetch() == 2
    assert str(backup) in capsys.readouterr().err
    assert backup.read_bytes() == b"previous"
    assert not missing.exists()
    assert marker.exists()


def test_orphan_temporary_file_does_not_block_a_new_copy(tmp_path, fetch):
    orphan = tmp_path / f"calendars/business/.{'0' * 32}.tmp"
    orphan.parent.mkdir(parents=True)
    orphan.write_bytes(b"partial")
    assert fetch() == 0
    shipped = cli._shipped_data() / "calendars"
    for path in shipped.glob("*/*.csv"):
        assert (tmp_path / "calendars" / path.relative_to(shipped)).read_bytes() == path.read_bytes()
