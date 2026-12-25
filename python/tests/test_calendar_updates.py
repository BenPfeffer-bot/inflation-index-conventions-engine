"""A failed calendar update leaves the last accepted set of files in place."""

import datetime as dt
import os
import shutil
from pathlib import Path

import pytest

from iice.calendars import __main__ as cal
from iice.calendars.common import write_business
from iice.ingest import common, registry

RAW = Path(__file__).parent / "fixtures/calendars"
AS_OF = dt.date(2026, 12, 1)


def snapshot(data):
    return {p.relative_to(data): p.read_bytes() for p in data.rglob("*") if p.is_file()}


@pytest.fixture
def data(tmp_path, monkeypatch):
    shutil.copytree(Path(__file__).parents[2] / "data/indices", tmp_path / "indices")
    bodies = {url: (RAW / name).read_bytes() for name, (url, _) in cal.RAW_FILES.items() if url}
    bodies["https://www.insee.fr/fr/statistiques/9161375"] = (RAW / "insee_ir_ipc.html").read_bytes()
    monkeypatch.setattr(common, "_fetch", lambda url, timeout: bodies[url])
    monkeypatch.setattr(common, "MIN_INTERVAL_S", 0)
    monkeypatch.setattr(cal.time, "sleep", lambda seconds: None)
    cal.fetch(tmp_path)
    cal.build(tmp_path, AS_OF)
    bodies[cal.RAW_FILES["fed_k8.html"][0]] = (RAW / "fed_k8_2027.html").read_bytes()
    return tmp_path


def test_late_publication_gap_keeps_all_calendars(data):
    shutil.copy2(RAW / "fed_k8_2027.html", data / "raw/calendars/fed_k8.html")
    path = data / "calendars/publication/UKRPI.csv"
    path.write_text(path.read_text().replace("2026-11,final", "2026-09,final"))
    saved = snapshot(data)
    with pytest.raises(ValueError, match="UKRPI.csv.*2026-10"):
        cal.build(data, dt.date(2027, 1, 1))
    assert snapshot(data) == saved


@pytest.mark.parametrize("run,filename", [
    (cal.fetch, "raw/calendars/fed_k8.html"),
    (registry.calendars, "raw/calendars/fed_k8.html"),
    (registry.calendars, "calendars/business/US_FED.csv"),
])
def test_interrupted_replacement_restores_calendars_and_checksums(data, monkeypatch, run, filename):
    saved = snapshot(data)
    replace = os.replace

    def interrupt(src, dst):
        replace(src, dst)
        if dst == data / filename:
            monkeypatch.setattr(os, "replace", replace)
            raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        run(data)
    assert snapshot(data) == saved


def test_first_build_does_not_leave_partial_calendars(data):
    shutil.rmtree(data / "calendars")
    (data / "raw/calendars/eurostat_events.json").write_text("[]")
    with pytest.raises(ValueError, match="HICPXT_EA.csv"):
        cal.build(data, AS_OF)
    assert not list((data / "calendars").rglob("*.csv"))


def test_gap_explains_how_to_recover_a_skipped_edition(tmp_path):
    path = tmp_path / "US_SIFMA.csv"
    write_business(path, (dt.date(2026, 1, 1), dt.date(2027, 1, 1)), [])
    with pytest.raises(ValueError, match=r"coverage gap.*build.*missing.*edition.*first"):
        write_business(path, (dt.date(2028, 1, 1), dt.date(2029, 1, 1)), [])


def test_checksum_write_failure_removes_new_files_and_allows_retry(data, monkeypatch):
    raw = data / "raw/calendars"
    (raw / "fed_k8.html").unlink()
    (raw / "SHA256SUMS").unlink()
    saved = snapshot(data)
    replace = os.replace

    def refuse_manifest(src, dst):
        if dst == raw / "SHA256SUMS":
            raise OSError("manifest unavailable")
        replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", refuse_manifest)
        with pytest.raises(OSError, match="manifest unavailable"):
            registry.calendars(data)
    assert snapshot(data) == saved

    registry.calendars(data)
    for line in (raw / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        assert common.sha256_file(raw / name) == digest
    assert b"2031-12-31" in (data / "calendars/business/US_FED.csv").read_bytes()


@pytest.mark.parametrize("second_interrupt", [False, True], ids=["refused", "interrupted"])
def test_failed_rollback_reports_retained_backups(data, monkeypatch, capsys, second_interrupt):
    fed = data / "raw/calendars/fed_k8.html"
    manifest = fed.with_name("SHA256SUMS")
    csv = data / "calendars/business/US_FED.csv"
    saved = {path: path.read_bytes() for path in (fed, manifest, csv)}
    replace = os.replace
    restoring = False

    def interrupt(src, dst):
        nonlocal restoring
        if restoring:
            if second_interrupt and dst == csv.with_name("UK_EW.csv"):
                raise KeyboardInterrupt
            if not second_interrupt and dst in saved:
                raise PermissionError("restore denied")
        replace(src, dst)
        if not restoring and dst == csv:
            restoring = True
            raise KeyboardInterrupt

    capsys.readouterr()
    monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        registry.calendars(data)
    out, err = capsys.readouterr()
    if second_interrupt:
        assert csv.read_bytes() == saved.pop(csv)
    for path, content in saved.items():
        if not second_interrupt:
            assert str(path) in err
        backups = [p for p in path.parent.rglob(path.name) if p != path and p.read_bytes() == content]
        assert backups
        root = backups[0].relative_to(path.parent).parts[0]
        assert str(path.parent / root) in err
    assert "fetched " not in out and "business " not in out


def test_calendar_update_across_filesystems(data, monkeypatch):
    import errno

    replace = os.replace
    volumes = [data / "raw", data / "calendars/business", data / "calendars/publication"]

    def volume(path):
        return next((root for root in volumes if Path(path).is_relative_to(root)), None)

    def same_volume_only(src, dst):
        if volume(src) != volume(dst):
            raise OSError(errno.EXDEV, "cross-device link")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", same_volume_only)
    registry.calendars(data)
    assert b"2031-12-31" in (data / "calendars/business/US_FED.csv").read_bytes()


def test_build_missing_data_does_not_create_directories(tmp_path):
    missing = tmp_path / "typo"
    with pytest.raises(SystemExit, match="missing .*ecb_t2.html"):
        cal.build(missing, AS_OF)
    assert not missing.exists()


def test_build_does_not_write_to_raw(data, monkeypatch):
    raw = data / "raw/calendars"
    open_lock = common.open_lock

    def readonly(path):
        if path.is_relative_to(raw.resolve()):
            raise PermissionError("read-only raw directory")
        return open_lock(path)

    monkeypatch.setattr(common, "open_lock", readonly)
    cal.build(data, AS_OF)
    assert b"2030-12-31" in (data / "calendars/business/US_FED.csv").read_bytes()


def test_rejected_download_reports_saved_path_without_success(data, monkeypatch, capsys):
    capsys.readouterr()
    monkeypatch.setattr(common, "_fetch", lambda url, timeout: b"bad page" if url == cal.RAW_FILES["fed_k8.html"][0]
                        else (RAW / "ecb_t2.html").read_bytes())
    with pytest.raises(ValueError) as error:
        cal.fetch(data)
    assert str(data / "raw/calendars/fed_k8.html") in str(error.value)
    assert "fetched " not in capsys.readouterr().out


def test_missing_publication_input_does_not_create_outputs(tmp_path):
    raw = tmp_path / "raw/calendars"
    shutil.copytree(RAW, raw)
    (raw / "statjp_cpi_schedule.html").unlink()
    shutil.copytree(Path(__file__).parents[2] / "data/indices", tmp_path / "indices")
    saved = snapshot(tmp_path)
    with pytest.raises(SystemExit, match="missing .*statjp_cpi_schedule.html"):
        cal.build(tmp_path, AS_OF)
    assert snapshot(tmp_path) == saved
    assert not (tmp_path / "calendars").exists()
