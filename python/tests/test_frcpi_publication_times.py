"""ADR-0021: the FRCPI_XT fixings carry the UTC instant of the INSEE release that first published them.

The INSEE BDM serves the versions of a series with `?includeHistory=true`: one SDMX DataSet per
version, stamped `validFromDate` in Paris time (« 2026-11-13T08:45:00 » for the release of October
2026, which INSEE announced « le 13/11/2026 à 8h45 »). A month is dated by the version that appended
it, when that version is an 08:45 release adding only that month. The history of base 2015 starts
with a bulk load on 2017-05-16 and a load of May 2017 on 2017-06-19 at 14:27, so 2017-06 (released
2017-07-13 08:45) is the first month the BDM dates: every first publication from 2017-06 is dated.
The base 1998 series has no version history, and the 2025=100 back-cast came in one bulk version.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
import shutil
from dataclasses import replace
from pathlib import Path

import iice
from iice.calendars.common import month_range
from iice.ingest import insee
from iice.ingest.common import read_fixings, write_fixings

ROOT = Path(__file__).resolve().parents[2]
FIXINGS = ROOT / "data" / "fixings" / "FRCPI_XT.csv"
CALENDAR = ROOT / "data" / "calendars" / "publication" / "FRCPI_XT.csv"
FIXTURES = Path(__file__).parent / "fixtures" / "insee"
FIRST_DATED = "2017-06"
LAST_RELEASED = "2026-10"  # last month of the store when ADR-0021 was written
INSTANT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def fixings() -> list[dict[str, str]]:
    with open(FIXINGS, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def base_in_force(ref_month: str) -> str:
    """The base INSEE published the month in (data/indices/FRCPI_XT.toml valid_from_ref_month)."""
    return "2025=100" if ref_month >= "2026-01" else "2015=100" if ref_month >= "2016-01" else "1998=100"


def is_first_publication(row: dict[str, str]) -> bool:
    return row["vintage"] == "final" and row["revision"] == "0" and row["base"] == base_in_force(row["ref_month"])


# ---- store -----------------------------------------------------------------------------------


def test_published_on_is_a_utc_instant_or_empty():
    bad = [(r["ref_month"], r["base"], r["published_on"]) for r in fixings()
           if r["published_on"] and not INSTANT.match(r["published_on"])]
    assert bad == []


def test_no_empty_published_on_from_2017_06():
    empty = [(r["ref_month"], r["base"]) for r in fixings()
             if r["ref_month"] >= FIRST_DATED and is_first_publication(r) and not r["published_on"]]
    assert empty == []
    dated = {r["ref_month"] for r in fixings() if r["published_on"]}
    assert set(month_range(FIRST_DATED, LAST_RELEASED)) <= dated


def test_rows_before_2017_06_revisions_and_back_casts_have_no_published_on():
    """Nothing dates them: the BDM keeps no version before 2017-05 and loaded the back-casts in bulk."""
    dated = [(r["ref_month"], r["base"], r["vintage"], r["published_on"]) for r in fixings()
             if r["published_on"] and not (r["ref_month"] >= FIRST_DATED and is_first_publication(r))]
    assert dated == []


def test_every_release_is_8_45_paris_time():
    paris = dt.timezone(dt.timedelta(hours=1)), dt.timezone(dt.timedelta(hours=2))
    off = [(r["ref_month"], r["published_on"]) for r in fixings() if r["published_on"]
           and all(dt.datetime.fromisoformat(r["published_on"].replace("Z", "+00:00")).astimezone(tz).time()
                   != dt.time(8, 45) for tz in paris)]
    assert off == []


def test_spot_checks():
    by = {(r["ref_month"], r["base"]): r["published_on"] for r in fixings() if is_first_publication(r)}
    assert by["2017-06", "2015=100"] == "2017-07-13T06:45:00Z"  # summer time
    assert by["2025-12", "2015=100"] == "2026-01-15T07:45:00Z"  # last month in base 2015, linking month
    assert by["2026-01", "2025=100"] == "2026-02-18T07:45:00Z"  # first month in base 2025
    assert by["2026-10", "2025=100"] == "2026-11-13T07:45:00Z"  # insee-agenda-ipc: « Paru le 13/11/2026 »


def test_published_on_agrees_with_the_publication_calendar():
    """The INSEE bulletins of insee-agenda-ipc give the day; 08:45 Paris is the same day in UTC."""
    day = {r["ref_month"]: r["release_date"] for r in csv.DictReader(
        ln for ln in CALENDAR.read_text(encoding="utf-8").splitlines() if not ln.startswith("#")) if r["release"] == "final"}
    pub = {r["ref_month"]: r["published_on"] for r in fixings() if is_first_publication(r) and r["ref_month"] in day}
    assert "2026-10" in pub
    assert {m: p[:10] for m, p in pub.items() if p} == {m: day[m] for m, p in pub.items() if p}


def test_engine_keeps_the_date_of_published_on():
    f = iice.Engine.from_data_dir(str(ROOT / "data")).fixings.get("FRCPI_XT", "2026-10", base="2025=100")
    assert f.published_on == dt.date(2026, 11, 13)


# ---- ingest (stored samples, no network) ------------------------------------------------------


def test_history_dates_each_month_by_the_release_that_appended_it():
    assert insee.load_history(FIXTURES, "001763852") == {"2025-12": ("119.76", "2026-01-15T07:45:00Z")}
    # the bulk version of 2026-02-03 (back-cast to 2025-12) and its 10:48 reload date nothing
    assert insee.load_history(FIXTURES, "011814056") == {
        "2026-01": ("99.57", "2026-02-18T07:45:00Z"),
        "2026-02": ("100.2", "2026-03-13T07:45:00Z"),
    }


def test_a_version_off_8_45_dates_nothing(tmp_path):
    shutil.copytree(FIXTURES, tmp_path / "raw")
    p = tmp_path / "raw" / "011814056_history.xml"
    p.write_text(p.read_text(encoding="utf-8").replace("2026-03-13T08:45:00", "2026-03-19T14:27:00"), encoding="utf-8")
    assert "2026-02" not in insee.load_history(tmp_path / "raw", "011814056")


def test_a_version_appending_two_months_or_a_provisional_one_dates_nothing(tmp_path):
    shutil.copytree(FIXTURES, tmp_path / "raw")
    p = tmp_path / "raw" / "011814056_history.xml"
    good = p.read_text(encoding="utf-8")
    # 2026-01 also missing from the 2026-02-18 and 2026-02-27 versions: 2026-03-13 appends two months
    no_jan = re.sub(r'(validFromDate="2026-02-(18|27)T08:45:00".*?)<Obs TIME_PERIOD="2026-01"[^>]*/>', r"\1", good)
    assert no_jan.count('TIME_PERIOD="2026-01"') == 1
    p.write_text(no_jan, encoding="utf-8")
    assert insee.load_history(tmp_path / "raw", "011814056") == {}
    feb = 'TIME_PERIOD="2026-02" OBS_VALUE="100.2" OBS_STATUS="A" OBS_QUAL="DEF"'
    assert feb in good
    p.write_text(good.replace(feb, feb.replace("DEF", "PROV")), encoding="utf-8")
    assert "2026-02" not in insee.load_history(tmp_path / "raw", "011814056")


def test_build_dates_first_publications_only(tmp_path):
    out = tmp_path / "FRCPI_XT.csv"
    insee.update_fixings(out, FIXTURES, retrieved_on="2026-12-14")
    dated = {(r.ref_month, r.base): r.published_on for r in read_fixings(out) if r.published_on}
    assert dated == {
        ("2025-12", "2015=100"): "2026-01-15T07:45:00Z",
        ("2026-01", "2025=100"): "2026-02-18T07:45:00Z",
        ("2026-02", "2025=100"): "2026-03-13T07:45:00Z",
    }
    # a later revision of 2026-01 keeps published_on empty
    raw = tmp_path / "raw"
    shutil.copytree(FIXTURES, raw)
    p = raw / "011814056.xml"
    p.write_text(p.read_text(encoding="utf-8").replace('OBS_VALUE="99.57"', 'OBS_VALUE="99.58"'), encoding="utf-8")
    insee.update_fixings(out, raw, retrieved_on="2026-12-15")
    jan = [(r.value, r.revision, r.published_on) for r in read_fixings(out) if (r.ref_month, r.base) == ("2026-01", "2025=100")]
    assert jan == [("99.57", 0, "2026-02-18T07:45:00Z"), ("99.58", 1, "")]


def test_build_fills_an_empty_published_on_of_a_stored_row(tmp_path):
    out = tmp_path / "FRCPI_XT.csv"
    insee.update_fixings(out, FIXTURES, retrieved_on="2026-12-01")
    write_fixings(out, [replace(f, published_on="") for f in read_fixings(out)])  # a store written before ADR-0021
    stats = insee.update_fixings(out, FIXTURES, retrieved_on="2026-12-14")
    assert (stats["new"], stats["revised"]) == (0, 0)
    rows = {(r.ref_month, r.base): r for r in read_fixings(out)}
    assert rows["2026-01", "2025=100"].published_on == "2026-02-18T07:45:00Z"
    assert rows["2026-01", "2025=100"].retrieved_on == "2026-12-01"


def test_a_stored_value_the_release_did_not_publish_stays_undated(tmp_path):
    shutil.copytree(FIXTURES, tmp_path / "raw")
    p = tmp_path / "raw" / "011814056_history.xml"
    p.write_text(p.read_text(encoding="utf-8").replace('OBS_VALUE="99.57"', 'OBS_VALUE="99.56"'), encoding="utf-8")
    out = tmp_path / "FRCPI_XT.csv"
    insee.update_fixings(out, tmp_path / "raw", retrieved_on="2026-12-14")
    assert [r.published_on for r in read_fixings(out) if (r.ref_month, r.base) == ("2026-01", "2025=100")] == [""]
