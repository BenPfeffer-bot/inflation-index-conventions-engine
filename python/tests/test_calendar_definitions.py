"""Only live calendar definitions belong in a new data directory."""

import datetime as dt
import shutil
from pathlib import Path

import pytest

from iice import cli
from iice.calendars import __main__ as calendars
from iice.ingest import registry


def test_fetch_copies_calendars_without_recovery_directories(tmp_path, monkeypatch):
    shipped = tmp_path / "shipped"
    for name in cli.DEFINITIONS:
        (shipped / name).mkdir(parents=True)
    (shipped / "sources.toml").touch()
    business = shipped / "calendars/business"
    backup = business / ".update-zz/old"
    backup.mkdir(parents=True)
    (backup / "US_FED.csv").write_bytes(b"old")
    (business / "US_FED.csv").write_bytes(b"current")
    monkeypatch.setattr(cli, "_shipped_data", lambda: shipped)
    monkeypatch.setattr(registry, "SOURCES", {"fixings": lambda data: {}})

    data = tmp_path / "target"
    assert cli.main(["fetch", "fixings", "--data", str(data)]) == 0
    assert (data / "calendars/business/US_FED.csv").read_bytes() == b"current"
    assert not (data / "calendars/business/.update-zz").exists()
    assert (backup / "US_FED.csv").read_bytes() == b"old"


def test_fetch_seeds_calendars_after_failed_first_build(tmp_path, monkeypatch):
    raw = tmp_path / "raw/calendars"
    shutil.copytree(Path(__file__).parent / "fixtures/calendars", raw)
    shutil.copytree(cli._shipped_data() / "indices", tmp_path / "indices")
    (raw / "eurostat_events.json").write_text("[]")
    with pytest.raises(ValueError, match="HICPXT_EA.csv"):
        calendars.build(tmp_path, dt.date(2026, 12, 1))

    monkeypatch.setattr(registry, "SOURCES", {"fixings": lambda data: {}})
    assert cli.main(["fetch", "fixings", "--data", str(tmp_path)]) == 0
    for name in ("business/US_FED.csv", "publication/HICPXT_EA.csv"):
        assert (tmp_path / "calendars" / name).read_bytes() == (cli._shipped_data() / "calendars" / name).read_bytes()
