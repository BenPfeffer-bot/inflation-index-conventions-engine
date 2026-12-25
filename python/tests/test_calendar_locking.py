"""Calendar builds and first-time definition copies share one writer lock."""

import datetime as dt
import multiprocessing
import os
import shutil
import signal
from pathlib import Path
from unittest.mock import patch

from iice import cli
from iice.calendars import __main__ as calendars
from iice.ingest import common, ons

FIXTURES = Path(__file__).parent / "fixtures"


def interrupted_build(data, ready, resume):
    business = data / "calendars/business"
    replace = os.replace

    def interrupt(src, dst):
        if dst == business / "TARGET2.csv":
            ready.set()
            assert resume.wait(30), "fetch did not reach the writer lock"
        if dst == business / "UK_EW.csv":
            if os.name == "nt":
                raise KeyboardInterrupt
            signal.raise_signal(signal.SIGINT)
        replace(src, dst)

    with patch.object(os, "replace", interrupt):
        try:
            calendars.build(data, dt.date(2026, 12, 1))
        except KeyboardInterrupt:
            return
        raise AssertionError("build was not interrupted")


def test_first_fetch_survives_interrupted_build(tmp_path, monkeypatch):
    shipped = cli._shipped_data()
    shutil.copytree(shipped / "indices", tmp_path / "indices")
    shutil.copytree(FIXTURES / "calendars", tmp_path / "raw/calendars")
    bodies = {spec.csv_url: (FIXTURES / "ons" / f"{key}_sample.csv").read_bytes()
              for key, spec in ons.SERIES.items()}
    monkeypatch.setattr(common, "_fetch", lambda url, timeout: bodies[url])
    monkeypatch.setattr(common, "MIN_INTERVAL_S", 0)
    context = multiprocessing.get_context("spawn")
    ready, resume = context.Event(), context.Event()
    build = context.Process(target=interrupted_build, args=(tmp_path, ready, resume))
    lock = common.lock

    def signal_writer(fh, *, wait):
        # The first waiting lock is the data root, or the ONS download after an unprotected copy.
        if wait and not resume.is_set():
            resume.set()
        lock(fh, wait=wait)

    monkeypatch.setattr(common, "lock", signal_writer)
    args = ["fetch", "ons", "--data", str(tmp_path)]
    build.start()
    try:
        assert ready.wait(30), "build did not reach TARGET2"
        assert cli.main(args) == 0
    finally:
        resume.set()
        build.join(30)
        if build.is_alive():
            build.terminate()
            build.join()
    assert build.exitcode == 0

    def files(root):
        return {p.relative_to(root): p.read_bytes() for p in (root / "calendars").glob("*/*.csv")}

    first = files(tmp_path)
    assert cli.main(args) == 0
    second = files(tmp_path)
    expected = files(shipped)
    assert first == second == expected


def test_calendar_downloads_leave_root_writer_lock_free(tmp_path, monkeypatch):
    shutil.copytree(cli._shipped_data() / "indices", tmp_path / "indices")
    raw = FIXTURES / "calendars"
    bodies = {url: (raw / name).read_bytes() for name, (url, _) in calendars.RAW_FILES.items() if url}
    bodies["https://www.insee.fr/fr/statistiques/9161375"] = (raw / "insee_ir_ipc.html").read_bytes()

    def download(url, timeout):
        with common.open_lock(tmp_path / common.WRITER_LOCK) as fh:
            common.lock(fh, wait=False)
            common.unlock(fh)
        return bodies[url]

    monkeypatch.setattr(common, "_fetch", download)
    monkeypatch.setattr(common, "MIN_INTERVAL_S", 0)
    monkeypatch.setattr(calendars.time, "sleep", lambda seconds: None)
    assert cli.main(["fetch", "calendars", "--data", str(tmp_path)]) == 0


def stop_after_target2(data, installed, resume):
    replace = os.replace

    def interrupt(src, dst):
        replace(src, dst)
        if dst == data / "calendars/business/TARGET2.csv":
            installed.set()
            assert resume.wait(30), "fetch did not reach the writer lock"
            raise KeyboardInterrupt

    with patch.object(os, "replace", interrupt):
        try:
            calendars.build(data, dt.date(2026, 12, 1))
        except KeyboardInterrupt:
            return
        raise AssertionError("build was not interrupted")


def test_fetch_checks_for_calendars_only_after_build_rollback(tmp_path, monkeypatch):
    from iice.ingest import registry

    shipped = cli._shipped_data()
    shutil.copytree(shipped / "indices", tmp_path / "indices")
    shutil.copytree(FIXTURES / "calendars", tmp_path / "raw/calendars")
    monkeypatch.setattr(registry, "SOURCES", {"fixings": lambda data: {}})
    context = multiprocessing.get_context("spawn")
    installed, resume = context.Event(), context.Event()
    build = context.Process(target=stop_after_target2, args=(tmp_path, installed, resume))
    lock = common.lock

    def signal_writer(fh, *, wait):
        if wait:
            resume.set()
        lock(fh, wait=wait)

    monkeypatch.setattr(common, "lock", signal_writer)
    build.start()
    try:
        assert installed.wait(30), "build did not install TARGET2"
        assert (tmp_path / "calendars/business/TARGET2.csv").is_file()
        assert cli.main(["fetch", "fixings", "--data", str(tmp_path)]) == 0
    finally:
        resume.set()
        build.join(30)
        if build.is_alive():
            build.terminate()
            build.join()
    assert build.exitcode == 0
    for path in (shipped / "calendars").glob("*/*.csv"):
        assert (tmp_path / path.relative_to(shipped)).read_bytes() == path.read_bytes()
