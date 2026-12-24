"""Refuse unverified removals in a saved calendar and omissions in a new edition."""

import datetime as dt
import json
import shutil
from pathlib import Path

import pytest

from iice.calendars import parse_sifma_us
from iice.calendars.__main__ import RAW_FILES, build, main
from iice.ingest import common

RAW = Path(__file__).parent / "fixtures/calendars"
TODAY = dt.date(2027, 2, 1)


@pytest.fixture
def data(tmp_path):
    shutil.copytree(RAW, tmp_path / "raw/calendars")
    shutil.copytree(Path(__file__).resolve().parents[2] / "data/indices", tmp_path / "indices")
    build(tmp_path, TODAY)
    return tmp_path


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("replacement", [
    '<div role="heading">Martin Luther King Day</div><span>Monday, January 18, 2027</span><p></p>',
    "<strong>Martin Luther King Day</strong><span>Monday, January 18, 2027</span><p></p>",
    "<h3>Martin Luther King Day</h3><span></span><p></p>",
    "<h3>Martin Luther King Day</h3><span></span><p>Monday, January 18, 2027</p>",
    "",
], ids=["aria", "strong", "empty", "date-in-description", "missing"])
def test_sifma_missing_closure_preserves_both_files(data, monkeypatch, existing, replacement):
    raw = data / "raw/calendars/sifma_holidays.html"
    csv = data / "calendars/business/US_SIFMA.csv"
    edition = (RAW / "sifma_2027.html").read_text(encoding="utf-8")
    if existing:
        raw.write_text(edition, encoding="utf-8")
        build(data, TODAY)
    original, saved = raw.read_bytes(), csv.read_bytes()
    assert (b"2027-01-18," in saved) == existing
    card = "<h3>Martin Luther King Day</h3><span>Monday, January 18, 2027</span><p></p>"
    broken = edition.replace(card, replacement).encode()
    url, check = RAW_FILES[raw.name]
    monkeypatch.setattr(common, "_fetch", lambda url, timeout: broken)
    monkeypatch.setattr(common, "MIN_INTERVAL_S", 0)
    with pytest.raises(ValueError, match="Martin Luther King Day"):
        common.download(url, raw, check, shrink_ok=True)
    assert raw.read_bytes() == original
    assert csv.read_bytes() == saved
    raw.write_bytes(broken)
    with pytest.raises(ValueError, match="Martin Luther King Day"):
        build(data, TODAY)
    assert raw.read_bytes() == broken
    assert csv.read_bytes() == saved


@pytest.mark.parametrize("replacement", ["", "<h3>Good Friday</h3><span></span><p></p>"])
def test_good_friday_needs_a_full_close_or_an_explicit_early_close(replacement):
    page = (RAW / "sifma_2027.html").read_text(encoding="utf-8")
    card = next(line for line in page.splitlines() if line.startswith("<h3>Good Friday"))
    with pytest.raises(ValueError, match="Good Friday"):
        parse_sifma_us(page.replace(card, replacement))


@pytest.mark.parametrize("file,holiday,date", [
    ("sifma_2027.html", "Good Friday", "Friday, March 26, 2027"),
    ("sifma_2027.html", "Juneteenth", "Friday, June 18, 2027"),
    ("sifma_2027.html", "Christmas Day", "Friday, December 24, 2027"),
    ("sifma_holidays.html", "Independence Day", "Friday, July 3, 2026"),
])
def test_sifma_requires_the_friday_closure(file, holiday, date):
    page = (RAW / file).read_text(encoding="utf-8")
    with pytest.raises(ValueError, match=holiday):
        parse_sifma_us(page.replace(date, "", 1))


def test_good_friday_early_close_on_another_friday_does_not_count():
    page = (RAW / "sifma_holidays.html").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="Good Friday"):
        parse_sifma_us(page.replace("Friday, April 3, 2026", "Friday, April 10, 2026"))


@pytest.mark.parametrize("year,closures", [
    (2021, 10), (2022, 12), (2023, 11), (2024, 13), (2025, 13), (2026, 12), (2027, 12),
])
def test_sifma_accepts_published_us_schedules(year, closures):
    from test_calendar_rollover import archived_edition

    if year in (2021, 2022, 2023, 2025):
        page = archived_edition(year)
    else:
        file = "sifma_holidays.html" if year == 2026 else f"sifma_{year}.html"
        page = (RAW / file).read_text(encoding="utf-8")
    (start, _), rows = parse_sifma_us(page)
    assert start.year == year
    assert len(rows) == closures


def test_a_moved_day_and_a_future_removal_need_exact_confirmations(data, capsys):
    raw = data / "raw/calendars/govuk_bank_holidays.json"
    csv = data / "calendars/business/UK_EW.csv"
    saved = csv.read_bytes()
    feed = json.loads(raw.read_text(encoding="utf-8"))
    events = feed["england-and-wales"]["events"]
    next(e for e in events if e["date"] == "2022-09-19")["date"] = "2022-09-20"
    events[:] = [e for e in events if e["date"] != "2027-12-27"]
    raw.write_text(json.dumps(feed), encoding="utf-8")
    candidate = raw.read_bytes()
    with pytest.raises(ValueError, match=r"UK_EW.csv.*2022-09-19.*2027-12-27"):
        build(data, TODAY)
    assert csv.read_bytes() == saved
    args = ["build", "--data", str(data), "--as-of", TODAY.isoformat()]
    moved = ["--confirm-removal", "UK_EW:2022-09-19"]
    future = ["--confirm-removal", "UK_EW:2027-12-27"]
    for invalid in [moved, moved + future + moved, moved + future + ["--confirm-removal", "US_FED:2027-12-27"],
                    moved + ["--confirm-removal", "UK_EW:2022-09-20"],
                    moved + future + ["--confirm-removal", "UNKNOWN:2027-12-27"]]:
        with pytest.raises(SystemExit) as exc:
            main(args + invalid)
        assert exc.value.code != 0
        assert csv.read_bytes() == saved
        assert raw.read_bytes() == candidate
    capsys.readouterr()
    assert main(args + moved + future) == 0
    updated = csv.read_bytes()
    assert b"2022-09-19," not in updated and b"2027-12-27," not in updated
    assert b"2022-09-20," in updated
    assert main(args) == 0
    assert csv.read_bytes() == updated
    with pytest.raises(SystemExit) as exc:
        main(args + moved + future)
    assert exc.value.code != 0
    assert "2022-09-19" in capsys.readouterr().err
    assert csv.read_bytes() == updated
    assert raw.read_bytes() == candidate


def test_automatic_refresh_keeps_the_previous_raw_feed_on_removal(data, monkeypatch):
    from iice.calendars import __main__ as cal
    from iice.ingest import registry

    raw = data / "raw/calendars/govuk_bank_holidays.json"
    csv = data / "calendars/business/UK_EW.csv"
    original, saved = raw.read_bytes(), csv.read_bytes()
    feed = json.loads(original)
    feed["england-and-wales"]["events"].pop()
    bodies = {url: (RAW / name).read_bytes() for name, (url, _) in RAW_FILES.items() if url}
    bodies[RAW_FILES[raw.name][0]] = json.dumps(feed).encode()
    bodies["https://www.insee.fr/fr/statistiques/9161375"] = (RAW / "insee_ir_ipc.html").read_bytes()
    monkeypatch.setattr(common, "_fetch", lambda url, timeout: bodies[url])
    monkeypatch.setattr(common, "MIN_INTERVAL_S", 0)
    monkeypatch.setattr(cal.time, "sleep", lambda seconds: None)
    with pytest.raises(ValueError, match="UK_EW.csv"):
        registry.calendars(data)
    assert raw.read_bytes() == original
    assert csv.read_bytes() == saved
    bodies[RAW_FILES[raw.name][0]] = original
    assert registry.calendars(data)["files"] == len(RAW_FILES)
    assert raw.read_bytes() == original
    assert csv.read_bytes() == saved


def test_sifma_names_the_missing_opening_holiday():
    page = (RAW / "sifma_2027.html").read_text(encoding="utf-8")
    card = next(line for line in page.splitlines() if line.startswith("<h3>New Year"))
    with pytest.raises(ValueError, match="New Year"):
        parse_sifma_us(page.replace(card, ""))
