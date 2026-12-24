"""Rebuild business calendars from a later edition of each source."""

import csv
import datetime as dt
import json
import shutil
from pathlib import Path

import pytest

from iice.calendars import parse_fed_k8, parse_govuk_bank_holidays, parse_sifma_us
from iice.calendars.common import Holiday, write_business, write_publication
from iice.ingest.validate import validate

FIXTURES = Path(__file__).parent / "fixtures"
RAW = FIXTURES / "calendars"
SNAPSHOT = FIXTURES / "calendars_snapshot" / "business"


@pytest.mark.parametrize("extend", [False, True])
def test_govuk_drops_2021(tmp_path, extend):
    path = tmp_path / "UK_EW.csv"
    original = (SNAPSHOT / path.name).read_text(encoding="utf-8")
    path.write_text(original, encoding="utf-8")
    feed = json.loads((RAW / "govuk_bank_holidays.json").read_text(encoding="utf-8"))
    events = feed["england-and-wales"]["events"]
    events[:] = [e for e in events if e["date"] >= "2022-01-01"]
    expected = original
    if extend:
        events.append({"date": "2030-01-01", "title": "Synthetic holiday"})
        expected = original.replace("2029-12-31", "2030-12-31", 1) + "2030-01-01,Synthetic holiday,govuk-bank-holidays\n"
    for _ in range(2):
        write_business(path, *parse_govuk_bank_holidays(json.dumps(feed)))
        assert path.read_text(encoding="utf-8") == expected


def test_new_window_replaces_overlap_even_when_a_holiday_is_removed(tmp_path):
    path = tmp_path / "X.csv"
    start, boundary, end = dt.date(2025, 1, 1), dt.date(2026, 1, 1), dt.date(2026, 1, 2)
    write_business(path, (start, end), [Holiday(boundary, "Old", "old"), Holiday(end, "Removed", "old")])
    saved = path.read_bytes()
    rows = [Holiday(boundary, "New", "new")]
    with pytest.raises(ValueError, match=r"X.csv.*2026-01-02"):
        write_business(path, (boundary, end), rows)
    assert path.read_bytes() == saved
    write_business(path, (boundary, end), rows, confirmed_removals={end})
    assert path.read_text() == "# coverage: 2025-01-01..2026-01-02\ndate,name,source_key\n2026-01-01,New,new\n"


def test_business_coverage_must_touch_or_overlap(tmp_path):
    path = tmp_path / "X.csv"
    day = dt.date(2026, 12, 31)
    write_business(path, (day, day), [Holiday(day, "Last", "old")])
    saved = path.read_bytes()
    with pytest.raises(ValueError, match="gap"):
        write_business(path, (dt.date(2027, 1, 2), dt.date(2027, 12, 31)), [])
    assert path.read_bytes() == saved
    write_business(path, (dt.date(2027, 1, 1), dt.date(2027, 12, 31)), [])
    assert "2026-12-31,Last,old" in path.read_text()


@pytest.mark.parametrize("bad", [
    "", "# invalid", "# coverage: 2026-01-01..2026-12-31\nwrong",
    "date,name,source_key\nbad,Holiday,key", "date,name,source_key\n2026-01-01,Holiday",
    "date,name,source_key\n2026-01-01,Holiday,key,extra", "date,name,source_key\n2027-01-01,Holiday,key",
])
def test_unreadable_history_is_never_overwritten(tmp_path, bad):
    path = tmp_path / "X.csv"
    if bad.startswith("date,"):
        bad = "# coverage: 2026-01-01..2026-12-31\n" + bad
    path.write_text(bad)
    saved = path.read_bytes()
    with pytest.raises(ValueError):
        write_business(path, (dt.date(2026, 1, 1), dt.date(2027, 12, 31)), [])
    assert path.read_bytes() == saved


@pytest.mark.parametrize("calendar,parser,page,last,key", [
    ("US_SIFMA", parse_sifma_us, "sifma_2027.html", dt.date(2028, 1, 1), "sifma-holidays-2027"),
    ("US_FED", parse_fed_k8, "fed_k8_2027.html", dt.date(2031, 12, 31), "fed-k8-2027-2031"),
])
def test_new_us_edition_keeps_history_and_needs_its_own_citation(tmp_path, calendar, parser, page, last, key):
    coverage, rows = parser((RAW / page).read_text(encoding="utf-8"))
    assert coverage == (dt.date(2027, 1, 1), last)
    assert {h.source_key for h in rows} == {key}
    assert dt.date(2027, 7, 5) in {h.date for h in rows}
    assert (dt.date(2027, 3, 26) in {h.date for h in rows}) == (calendar == "US_SIFMA")
    if calendar == "US_SIFMA":
        assert len(rows) == 12
        assert last not in {h.date for h in rows}
    path = tmp_path / "calendars" / "business" / f"{calendar}.csv"
    path.parent.mkdir(parents=True)
    path.write_bytes((SNAPSHOT / path.name).read_bytes())
    original = path.read_text(encoding="utf-8").splitlines()
    write_business(path, coverage, rows)
    updated = path.read_text(encoding="utf-8").splitlines()
    assert updated[0] == f"# coverage: 2026-01-01..{last}"
    assert [r for r in updated if r.startswith("2026-")] == [r for r in original if r.startswith("2026-")]
    assert [r.split(",")[-1] for r in updated if r.startswith("2027-01-01,")] == [key]
    assert any(key in e and "sources/calendars.toml" in e for e in validate(tmp_path).errors)


@pytest.mark.parametrize("old,new,reason", [
    ("<span></span>", "<span>Saturday, January 1, 2028</span>", "scope"),
    ("<span></span>", "<span>Sunday, January 2, 2028</span>", "scope"),
    ("2026/2027", "2025/2027", "scope"),
    ("2027/2028", "2028/2029", "scope"),
    ("New Year’s Day 2027/2028", "Other", "scope"),
    ("Friday, January 1, 2027", "Thursday, January 1, 2026", "scope"),
    ("Monday, January 18, 2027", "Monday, January 3, 2028", "scope"),
    ("Monday, July 5", "Tuesday, July 5", "weekday"),
])
def test_sifma_refuses_bad_editions(old, new, reason):
    page = (RAW / "sifma_2027.html").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match=reason):
        parse_sifma_us(page.replace(old, new))


@pytest.mark.parametrize("old,new,reason", [
    ("<th></th>", "<th>2026</th>", "K.8"),
    ("2028</td>", "2029</td>", "K.8"),
    ("<td>2031</td>", "", "K.8"),
    ("<td>2031</td>", "<td>2031</td><td>2032</td>", "K.8"),
    ("July 4**", "July 4*", "weekday"),
    ("July 5, 2027", "July 6, 2027", "observed Mondays"),
    ("** Sunday", "Sunday", "footnotes"),
])
def test_fed_refuses_bad_editions(old, new, reason):
    page = (RAW / "fed_k8_2027.html").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match=reason):
        parse_fed_k8(page.replace(old, new))


def test_eurostat_requests_next_year_before_december_final():
    from iice.calendars.__main__ import _eurostat_url

    assert "&end=2028-12-31T00:00:00Z&" in _eurostat_url(2027)


def archived_edition(year):
    archive = (RAW / "sifma_new_year.html").read_text(encoding="utf-8")
    heading = f"<h2>U.S. Holiday Recommendations {year}</h2>"
    return heading + archive.split(heading)[1].split("<h2>")[0] + "<h2>U.K. Holiday Recommendations</h2>"


@pytest.mark.parametrize("year,first,last,closed", [
    (2021, "2021-01-01", "2022-01-01", False),
    (2022, "2022-01-17", "2023-01-02", True),
    (2023, "2023-01-02", "2024-01-01", True),
    (2025, "2025-01-01", "2026-01-01", True),
])
def test_sifma_archived_new_year_cards(year, first, last, closed):
    (lo, hi), rows = parse_sifma_us(archived_edition(year))
    assert (lo, hi) == (dt.date(year, 1, 1), dt.date.fromisoformat(last))
    assert rows[0].date == dt.date.fromisoformat(first)
    assert (hi in {row.date for row in rows}) == closed
    assert {row.source_key for row in rows} == {f"sifma-holidays-{year}"}


@pytest.mark.parametrize("year,old,new", [
    (2022, "Monday, January 2, 2023", "Sunday, January 1, 2023"),
    (2022, "Monday, January 2, 2023", ""),
    (2023, "Monday, January 1, 2024", ""),
    (2025, "Thursday, January 1, 2026", "Friday, January 2, 2026"),
])
def test_sifma_requires_the_correct_observed_day(year, old, new):
    with pytest.raises(ValueError, match="scope"):
        parse_sifma_us(archived_edition(year).replace(old, new))


def test_fed_update_date_is_not_part_of_the_sunday_footnote():
    page = (RAW / "fed_k8_2027.html").read_text(encoding="utf-8")
    with_note = page.replace("Last Update:", "Note: Updated July 8, 2026. Last Update:")
    assert parse_fed_k8(page) == parse_fed_k8(with_note)


def test_govuk_rejects_an_older_feed_without_losing_2029(tmp_path):
    path = tmp_path / "UK_EW.csv"
    saved = (SNAPSHOT / path.name).read_bytes()
    path.write_bytes(saved)
    feed = json.loads((RAW / "govuk_bank_holidays.json").read_text(encoding="utf-8"))
    events = feed["england-and-wales"]["events"]
    events[:] = [e for e in events if e["date"] < "2029-01-01"]
    with pytest.raises(ValueError, match="coverage.*2029-12-31.*2028-12-31"):
        write_business(path, *parse_govuk_bank_holidays(json.dumps(feed)))
    assert path.read_bytes() == saved


@pytest.mark.parametrize("kind", ["business", "publication"])
def test_interrupted_calendar_write_keeps_original(tmp_path, monkeypatch, kind):
    def interrupt_after_coverage(*args, **kwargs):
        raise KeyboardInterrupt

    path = tmp_path / "X.csv"
    source = SNAPSHOT / "UK_EW.csv" if kind == "business" else SNAPSHOT.parent / "publication/UKRPI.csv"
    saved = source.read_bytes()
    path.write_bytes(saved)
    monkeypatch.setattr(csv, "writer", interrupt_after_coverage)
    with pytest.raises(KeyboardInterrupt):
        if kind == "business":
            feed = (RAW / "govuk_bank_holidays.json").read_text(encoding="utf-8")
            write_business(path, *parse_govuk_bank_holidays(feed))
        else:
            write_publication(path, [], dt.date(2026, 12, 24))
    assert path.read_bytes() == saved
    assert list(tmp_path.iterdir()) == [path]


def test_build_keeps_weekend_and_reports_written_coverage(tmp_path, capsys):
    from iice.calendars.__main__ import build

    shutil.copytree(RAW, tmp_path / "raw/calendars")
    shutil.copytree(FIXTURES.parents[2] / "data/indices", tmp_path / "indices")
    path = tmp_path / "calendars/business/UK_EW.csv"
    path.parent.mkdir(parents=True)
    path.write_text("# coverage: 2020-01-01..2020-12-31\n# weekend: 5, 6\ndate,name,source_key\n")
    build(tmp_path, dt.date(2026, 12, 24))
    assert "# weekend: 5, 6\n" in path.read_text(encoding="utf-8")
    assert "coverage 2020-01-01..2029-12-31" in capsys.readouterr().out


def test_replacement_preserves_existing_file_permissions(tmp_path):
    path = tmp_path / "X.csv"
    path.write_bytes((SNAPSHOT / "UK_EW.csv").read_bytes())
    path.chmod(0o640)
    mode = path.stat().st_mode
    feed = (RAW / "govuk_bank_holidays.json").read_text(encoding="utf-8")
    write_business(path, *parse_govuk_bank_holidays(feed))
    assert path.stat().st_mode == mode


def test_invalid_weekend_leaves_history_untouched(tmp_path):
    path = tmp_path / "X.csv"
    path.write_text("# coverage: 2020-01-01..2020-12-31\n# weekend: 8\ndate,name,source_key\n")
    saved = path.read_bytes()
    with pytest.raises(ValueError, match="weekend"):
        write_business(path, (dt.date(2021, 1, 1), dt.date(2021, 12, 31)), [])
    assert path.read_bytes() == saved
