"""Eurostat SDMX-CSV parser and append-only fixings store (stored sample responses, no network)."""

import json
import os
import sys
from pathlib import Path

try:
    import iice.ingest.eurostat  # noqa: F401  (installed package)
except ImportError:  # running from a checkout without the package installed
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from iice.ingest import common, eurostat
from iice.ingest.common import FIXINGS_HEADER, Fixing, merge_fixings, read_fixings

FIXTURES = Path(__file__).parent / "fixtures" / "eurostat"
INDICES = Path(__file__).resolve().parents[2] / "data" / "indices"  # the checkout, also when iice is installed


def _text(key):
    return (FIXTURES / eurostat.raw_filename(key)).read_text(encoding="utf-8")


GOLDEN_HEADER = "issuer,instrument_id,date,quantity,expected,base,source_key\n"
BJ2015, BJ2025 = (csv_name for csv_name, _, _ in eurostat.ARCHIVES.values())
# The rebasing link month 2025-12 (data/indices/HICPXT_EA.toml), on 2026-03-01 in both archives.
LINK_2015 = "FINANZAGENTUR,DE0001030559,2026-03-01,ref_index,128.89000,2015=100,finanzagentur-archiv-bj2015\n"
LINK_2025 = "FINANZAGENTUR,DE0001030559,2026-03-01,ref_index,100.61000,2025=100,finanzagentur-archiv-bj2025\n"
# The 2025 archive through 2026-01, first published at 100.01 (the API now serves 100.02). The API's
# newest month 2026-02 is not attested yet: Finanzagentur updates its archive after Eurostat's release.
FULL_2025 = LINK_2025 + LINK_2025.replace("2026-03-01", "2026-04-01").replace("100.61000", "100.01000")
# The API fixture's months, at their values; 2025-12 is the first publication 128.89, not the API's 128.91.
VALUES_2015 = {"2017-01": "100.19000", "2025-11": "128.68000", "2025-12": "128.89000"}


def _row_2015(day: str, value: str) -> str:
    return f"FINANZAGENTUR,DE0001030559,{day},ref_index,{value},2015=100,finanzagentur-archiv-bj2015\n"


def _full_2015() -> str:
    """The 2015 archive attesting every fixing month 2015-12..2025-12, on the 1st three months later."""
    rows = []
    for i in range(2016 * 12 + 2, 2026 * 12 + 3):  # 2016-03-01 .. 2026-03-01
        day = f"{i // 12:04d}-{i % 12 + 1:02d}-01"
        f = i - 3
        rows.append(_row_2015(day, VALUES_2015.get(f"{f // 12:04d}-{f % 12 + 1:02d}", "100.00000")))
    return "".join(rows)


FULL_2015 = _full_2015()
# Fixing months the 2015 archive attests and the API fixture does not serve: each becomes a stored row.
ATTESTED_ONLY = 121 - len(VALUES_2015)


def _archives(tmp_path: Path, bj2015: str = FULL_2015, bj2025: str = FULL_2025) -> Path:
    """Both Finanzagentur golden files: the 2015 archive whole, the 2025 one through 2026-01."""
    g = tmp_path / "golden"
    g.mkdir(exist_ok=True)
    (g / BJ2015).write_text(GOLDEN_HEADER + bj2015, encoding="utf-8")
    (g / BJ2025).write_text(GOLDEN_HEADER + bj2025, encoding="utf-8")
    return g


def _without(text: str, *days: str) -> str:
    return "".join(line for line in text.splitlines(keepends=True) if line.split(",")[2] not in days)


def test_refuses_to_fetch_or_write_without_every_archive(tmp_path, monkeypatch):
    """2015 archive refreshed, 2025 archive missing: the API value of 2026-01 (base 2025) would be
    stored as its first publication. Nothing is fetched or written."""
    g = _archives(tmp_path)
    (g / "archiv_referenzindex_bj2025.csv").unlink()
    monkeypatch.setattr(eurostat, "download", lambda *a, **k: pytest.fail("fetched without the archives"))
    with pytest.raises(FileNotFoundError, match=r"archiv_referenzindex_bj2025\.csv.*run finanzagentur first"):
        eurostat.update_fixings(tmp_path / "fixings", tmp_path / "raw", golden_dir=g)
    assert not (tmp_path / "fixings").exists() and not (tmp_path / "raw").exists()


@pytest.mark.parametrize("archives, message", [
    ({"bj2015": ""}, r"archiv_referenzindex_bj2015\.csv: no reference index on the 1st of a month in base 2015=100"),
    ({"bj2025": ""}, r"archiv_referenzindex_bj2025\.csv: no reference index on the 1st of a month in base 2025=100"),
    ({"bj2025": LINK_2025.replace("2025=100", "2015=100")},
     r"archiv_referenzindex_bj2025\.csv 2026-03-01: base '2015=100', the archive is '2025=100'"),
    # Every row of 2016-03 is lost: the archive itself then starts a month later, so only a bound
    # fixed outside it (eurostat.ARCHIVE_FIXINGS) sees that 2015-12 is missing.
    ({"bj2015": _without(FULL_2015, "2016-03-01")},
     r"archiv_referenzindex_bj2015\.csv: no reference index on the 1st of the month for 2015-12 \(2015=100"),
    ({"bj2015": _without(FULL_2015, "2026-03-01")},
     r"archiv_referenzindex_bj2015\.csv: no reference index on the 1st of the month for 2025-12 \(2015=100"),
    ({"bj2015": _without(FULL_2015, "2026-02-01")},
     r"archiv_referenzindex_bj2015\.csv: no reference index on the 1st of the month for 2025-11 \(2015=100"),
    # The ref_index rows of 2016-03 are lost, its index ratios remain.
    ({"bj2015": _without(FULL_2015, "2016-03-01") + _row_2015("2016-03-01", "1.00000").replace("ref_index", "index_ratio")},
     r"archiv_referenzindex_bj2015\.csv: no reference index on the 1st of the month for 2015-12 \(2015=100"),
    # The 2025 archive ends on 2026-04-15, interpolated from 2026-01 and 2026-02: the 1sts that attest them are lost.
    ({"bj2025": LINK_2025 + LINK_2025.replace("2026-03-01", "2026-04-15")},
     r"archiv_referenzindex_bj2025\.csv: no reference index on the 1st of the month for 2026-01\.\.2026-02 \(2025=100"),
], ids=["2015-header-only", "2025-header-only", "2025-wrong-base", "2015-loses-its-first-month",
        "2015-loses-the-link-month", "2015-gap", "2015-keeps-only-ratios-of-its-first-month", "2025-loses-its-last-1sts"])
def test_an_archive_that_does_not_cover_its_base_stops_the_ingest(tmp_path, monkeypatch, archives, message):
    """An archive that does not attest its own base (header only, other base, link month or a month of
    its range missing): the current API value of a revised month would be stored as its first
    publication, and merge_fixings would then refuse the true one at revision 0. Nothing is fetched
    and the fixings stay as they were."""
    fixings = tmp_path / "fixings"
    eurostat.update_fixings(fixings, FIXTURES, offline=True, retrieved_on="2026-11-30", golden_dir=_archives(tmp_path))
    before = (fixings / "HICPXT_EA.csv").read_bytes()
    g = _archives(tmp_path, **archives)
    monkeypatch.setattr(eurostat, "download", lambda *a, **k: pytest.fail("fetched without a covering archive"))
    with pytest.raises(ValueError, match=message):
        eurostat.update_fixings(fixings, tmp_path / "raw", golden_dir=g)
    assert (fixings / "HICPXT_EA.csv").read_bytes() == before
    assert not (tmp_path / "raw").exists()


def test_an_archive_that_ends_before_the_api_stops_before_writing(tmp_path):
    """The 2025 archive has no fixed end, so its own rows cannot say where it should end: truncated
    after the link month, it passes its coverage check. The API says what is published: every month of
    the archive's range but the newest must be attested, or 2026-01 would be stored at its current
    value 100.02 as the first publication, instead of 100.01."""
    fixings = tmp_path / "fixings"
    eurostat.update_fixings(fixings, FIXTURES, offline=True, retrieved_on="2026-11-30", golden_dir=_archives(tmp_path))
    before = (fixings / "HICPXT_EA.csv").read_bytes()
    with pytest.raises(ValueError, match=r"2026-01 \(2025=100\).*run finanzagentur again"):
        eurostat.update_fixings(fixings, FIXTURES, offline=True, retrieved_on="2026-12-01",
                                golden_dir=_archives(tmp_path, bj2025=LINK_2025))
    assert (fixings / "HICPXT_EA.csv").read_bytes() == before
    fresh = tmp_path / "fresh"
    with pytest.raises(ValueError, match=r"2026-01 \(2025=100\)"):
        eurostat.update_fixings(fresh, FIXTURES, offline=True, retrieved_on="2026-12-01",
                                golden_dir=_archives(tmp_path, bj2025=LINK_2025))
    assert not fresh.exists()


def test_parse_keeps_published_strings_and_bases():
    i15 = eurostat.parse_sdmx_csv(_text("M.I15.TOT_X_TBC.EA"), "M.I15.TOT_X_TBC.EA", "2026-11-30")
    i25 = eurostat.parse_sdmx_csv(_text("M.I25.TOT_X_TBC.EA"), "M.I25.TOT_X_TBC.EA", "2026-11-30")
    by = {(f.base, f.ref_month): f for f in i15 + i25}
    assert by[("2025=100", "2025-12")].value == "100.61"
    assert by[("2015=100", "2025-12")].value == "128.91"
    f = by[("2015=100", "2017-01")]  # flagged 'b' in the response: value kept, flag dropped
    assert (f.index_id, f.value, f.vintage, f.revision, f.publisher, f.published_on, f.source_key) == (
        "HICPXT_EA", "100.19", "final", 0, "EUROSTAT", "", "eurostat-hicp-api")
    assert [x.ref_month for x in i25] == sorted(x.ref_month for x in i25)


def test_parse_rejects_wrong_series_and_bad_values():
    with pytest.raises(ValueError):
        eurostat.parse_sdmx_csv(_text("M.I15.TOT_X_TBC.EA"), "M.I25.TOT_X_TBC.EA", "2026-11-30")
    bad = _text("M.I25.TOT_X_TBC.EA").replace("100.61", "1O0.61")
    with pytest.raises(ValueError):
        eurostat.parse_sdmx_csv(bad, "M.I25.TOT_X_TBC.EA", "2026-11-30")
    with pytest.raises(ValueError):
        eurostat.parse_sdmx_csv("a,b\n1,2\n", "M.I25.TOT_X_TBC.EA", "2026-11-30")


def test_update_offline_writes_contract_and_is_idempotent(tmp_path):
    s1 = eurostat.update_fixings(tmp_path, FIXTURES, offline=True, retrieved_on="2026-11-30", golden_dir=_archives(tmp_path))
    # 2025-12 (2015=100): first publication 128.89, then 128.91; 2026-01 (2025=100): 100.01, then
    # 100.02; and the attested months the API lacks
    assert s1["new"] == 9 + ATTESTED_ONLY and s1["rows"] == 11 + ATTESTED_ONLY
    text = (tmp_path / "HICPXT_EA.csv").read_text(encoding="utf-8")
    assert text.splitlines()[0] == ",".join(FIXINGS_HEADER)
    s2 = eurostat.update_fixings(tmp_path, FIXTURES, offline=True, retrieved_on="2026-12-01", golden_dir=_archives(tmp_path))
    assert s2["new"] == 0 and s2["revised"] == 0
    assert (tmp_path / "HICPXT_EA.csv").read_text(encoding="utf-8") == text


def test_changed_value_appends_revision_and_never_overwrites(tmp_path):
    eurostat.update_fixings(tmp_path, FIXTURES, offline=True, retrieved_on="2026-11-30", golden_dir=_archives(tmp_path))
    raw = tmp_path / "raw"
    raw.mkdir()
    for key in eurostat.SERIES:
        (raw / eurostat.raw_filename(key)).write_text(_text(key).replace("128.68", "128.69"), encoding="utf-8")
    s = eurostat.update_fixings(tmp_path, raw, offline=True, retrieved_on="2026-12-15", golden_dir=_archives(tmp_path))
    assert s["revised"] == 1
    rows = [f for f in read_fixings(tmp_path / "HICPXT_EA.csv") if f.ref_month == "2025-11" and f.base == "2015=100"]
    assert [(f.value, f.vintage, f.revision, f.retrieved_on) for f in rows] == [
        ("128.68", "final", 0, "2026-11-30"),
        ("128.69", "revised", 1, "2026-12-15"),
    ]


def test_merge_revision_counter_follows_latest_value():
    a = Fixing("X", "2026-01", "b", "1.0", "final", 0, "P", "", "k", "d1")
    b = Fixing("X", "2026-01", "b", "1.1", "final", 0, "P", "", "k", "d2")
    c = Fixing("X", "2026-01", "b", "1.0", "final", 0, "P", "", "k", "d3")
    rows, _ = merge_fixings([a], [b])
    rows, stats = merge_fixings(rows, [c])  # back to the first value: still a new revision
    assert [(r.value, r.revision) for r in rows] == [("1.0", 0), ("1.1", 1), ("1.0", 2)]
    assert stats["revised"] == 1


def test_archive_bounds_meet_at_the_rebasing_link_month():
    """The fixed archive ranges and the index definition name one link month: the 2015 archive ends
    and the 2025 archive starts where HICPXT_EA.toml chains the two bases."""
    text = (INDICES / "HICPXT_EA.toml").read_text(encoding="utf-8")
    links = [line.split('"')[1] for line in text.splitlines() if line.startswith("link_month")]
    link = links[-1]  # 2015=100 -> 2025=100; the 2005=100 link only names the era the engine refuses
    assert links == ["2015-12", link]
    assert eurostat.ARCHIVE_FIXINGS["2015=100"][1] == link == eurostat.ARCHIVE_FIXINGS["2025=100"][0]


# ---- publication dates: written by an online fetch only, from what that fetch received --------

FEB_FLASH, FEB_FINAL = "22486538", "22486657"  # the February 2026 events of the saved feed
MOVED = "2026-03-19T10:00:00Z"
RAW = [eurostat.raw_filename(key) for key in eurostat.SERIES]


def _feed(day="2026-03-19", lost=()) -> str:
    """The saved events feed with the February 2026 final on `day` (planned on 18 March), without `lost`."""
    events = json.loads((FIXTURES.parent / "calendars" / "eurostat_events.json").read_text(encoding="utf-8"))
    final = next(e for e in events if e["recordid"] == FEB_FINAL)
    assert final["start"] == "2026-03-18T11:00Z"
    final["start"] = f"{day}T11:00Z"
    return json.dumps([e for e in events if e["recordid"] not in lost])


def _served(updated="19/03/26 11:00:00", row="2026-02,100.66,,") -> dict[str, str]:
    """Both series as Eurostat serves them at `updated`, the 2025=100 one with `row` for its last month."""
    month = row[:7]
    return {name: _text(key).replace("18/11/26 11:00:00", updated).replace("2026-02,100.66,,", row)
            .replace("2026-02,128.98", f"{month},128.98") for name, key in zip(RAW, eurostat.SERIES)}


def _before_february() -> dict[str, str]:
    return {name: "".join(ln for ln in text.splitlines(keepends=True) if ",2026-02," not in ln)
            for name, text in _served("25/02/26 11:00:00").items()}


class _Desk:
    def __init__(self, tmp_path, monkeypatch):
        self.tmp, self.golden, self.monkeypatch = tmp_path, _archives(tmp_path), monkeypatch
        self.raw, self.out = tmp_path / "raw", tmp_path / "fixings"
        monkeypatch.setattr(common, "_pace", lambda url: None)

    def online(self, series, feed, down="") -> dict[tuple[str, str, int], str]:
        """One fetch through the real `download`, the file `down` failing: every date in the store."""
        def fetch(url, timeout):
            name = next((n for n, key in zip(RAW, eurostat.SERIES) if key in url), "feed")
            if name == down:
                raise OSError(f"HTTP 503 {name}")
            return (feed if name == "feed" else series[name]).encode()

        self.monkeypatch.setattr(common, "_fetch", fetch)
        eurostat.update_fixings(self.out, self.raw, golden_dir=self.golden)
        return self.dates()

    def offline(self) -> dict[tuple[str, str, int], str]:
        self.monkeypatch.setattr(common, "_fetch", lambda *a: pytest.fail("offline run on the network"))
        eurostat.update_fixings(self.out, self.raw, offline=True, golden_dir=self.golden)
        return self.dates()

    def rows(self):
        return read_fixings(self.out / "HICPXT_EA.csv")

    def dates(self):
        return {(f.ref_month, f.base, f.revision): f.published_on for f in self.rows() if f.published_on}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return _Desk(tmp_path, monkeypatch)


FEB = {("2026-02", "2025=100", 0): MOVED}


def test_the_november_2026_final_enters_with_its_release_instant(desk):
    """Only the month just released, in the base in force: not its 2015=100 twin, not an older month."""
    assert desk.online(_served("17/12/26 11:00:00", "2026-11,104.09,,"), _feed()) == {
        ("2026-11", "2025=100", 0): "2026-12-17T10:00:00Z"}


@pytest.mark.parametrize("lost, first", [
    ((), FEB), ((FEB_FLASH,), FEB), ((FEB_FINAL,), {}), ((FEB_FLASH, FEB_FINAL), {}),
], ids=["whole", "no-flash", "no-final", "no-month"])
def test_a_final_moved_from_18_to_19_march_is_never_dated_the_18th(desk, lost, first):
    assert desk.online(_before_february(), _feed("2026-03-18")) == {}
    assert desk.online(_served(), _feed(lost=lost)) == first
    assert desk.online(_served(), _feed()) == FEB  # the undated row gets its date from a whole feed


def test_a_feed_that_still_gives_the_old_day_dates_nothing(desk):
    assert desk.online(_served(), _feed("2026-03-18")) == {}


def test_offline_never_writes_nor_changes_a_date(desk):
    """Between two fetches, the second without the final: the raw files on disk would date February."""
    assert desk.online(_before_february(), _feed("2026-03-18")) == {}
    assert desk.offline() == {}
    assert desk.online(_served(), _feed(lost=(FEB_FINAL,))) == {}
    (desk.raw / "eurostat_events.json").write_text(_feed(), encoding="utf-8")
    assert desk.offline() == {}
    assert desk.online(_served(), _feed()) == FEB
    before = (desk.out / "HICPXT_EA.csv").read_bytes()
    assert desk.offline() == FEB
    assert (desk.out / "HICPXT_EA.csv").read_bytes() == before


@pytest.mark.parametrize("newer", RAW)
def test_raw_files_of_two_fetches_mixed_on_disk_date_nothing(desk, newer):
    desk.online(_before_february(), _feed("2026-03-18"))
    (desk.raw / newer).write_text(_served()[newer], encoding="utf-8")
    assert desk.offline() == {}
    assert desk.online(_served(), _feed()) == FEB


def test_series_of_two_updates_in_one_fetch_date_nothing(desk):
    assert desk.online({**_served(), RAW[0]: _before_february()[RAW[0]]}, _feed()) == {}


@pytest.mark.parametrize("down", [*RAW, "feed"])
def test_a_failed_download_writes_no_fixing(desk, down):
    desk.online(_before_february(), _feed("2026-03-18"))
    before = (desk.out / "HICPXT_EA.csv").read_bytes()
    with pytest.raises(OSError, match="503"):
        desk.online(_served(), _feed(), down)
    assert (desk.out / "HICPXT_EA.csv").read_bytes() == before
    assert desk.offline() == {}  # whatever raw files the failed fetch left
    assert desk.online(_served(), _feed()) == FEB


@pytest.mark.parametrize("name", RAW)
def test_a_raw_file_that_cannot_be_written_writes_no_fixing(desk, name):
    desk.online(_before_february(), _feed("2026-03-18"))
    before, replace = (desk.out / "HICPXT_EA.csv").read_bytes(), os.replace

    def full(src, dst):
        if Path(dst).name == name:
            raise OSError("disk full")
        replace(src, dst)

    with desk.monkeypatch.context() as m:
        m.setattr(common.os, "replace", full)
        with pytest.raises(OSError, match="disk full"):
            desk.online(_served(), _feed())
    assert (desk.out / "HICPXT_EA.csv").read_bytes() == before
    assert desk.offline() == {}
    assert desk.online(_served(), _feed()) == FEB


@pytest.mark.parametrize("flag", ["e", "f", "i", "p", "dep"])
def test_an_estimate_is_not_stored_as_a_final(desk, flag):
    """Same amount, flagged and then not: the final replaces the estimate in the raw file as well."""
    assert desk.online(_served(row=f"2026-02,100.66,{flag},"), _feed()) == {}
    assert ("2026-02", "2025=100") not in {(f.ref_month, f.base) for f in desk.rows()}
    assert desk.online(_served(), _feed()) == FEB
    assert "2026-02,100.66,," in (desk.raw / RAW[1]).read_text(encoding="utf-8")


def test_a_response_without_flags_is_refused():
    with pytest.raises(ValueError, match="header"):
        eurostat.parse_sdmx_csv(_text("M.I25.TOT_X_TBC.EA").replace("OBS_FLAG", "OTHER"), "M.I25.TOT_X_TBC.EA", "d")


def test_estimate_then_value_then_revision_at_the_estimates_amount(desk):
    """100.66 estimated, 100.60 published on 19 March, 100.66 again as a revision in April. Seen only
    after the revision, 100.66 is not what came out on the 19th."""
    april = _served("16/04/26 11:00:00")
    assert desk.online(_served("03/03/26 11:00:00", "2026-02,100.66,e,"), _feed()) == {}
    assert desk.online(april, _feed()) == {}


def test_a_stored_row_with_a_later_revision_is_not_dated(desk):
    """100.66 stored undated, then 100.60: the release may serve 100.66 again, revision 0 stays undated."""
    early = "10/03/26 11:00:00"
    for value in ("100.66", "100.60"):
        assert desk.online(_served(early, f"2026-02,{value},,"), _feed()) == {}
    assert desk.online(_served(), _feed()) == {}
    assert [(f.value, f.revision) for f in desk.rows() if (f.ref_month, f.base) == ("2026-02", "2025=100")] == [
        ("100.66", 0), ("100.60", 1), ("100.66", 2)]


def test_revised_mef_substitutes_do_not_stop_the_final_from_being_dated(desk):
    desk.online(_before_february(), _feed())
    with (desk.out / "HICPXT_EA.csv").open("a", encoding="utf-8") as file:
        for revision, value in enumerate(("100.50123", "100.50456")):
            file.write(f"HICPXT_EA,2026-02,2025=100,{value},substitute,{revision},MEF,,mef-decree-101633,2026-03-10\n")
    assert desk.online(_served(), _feed()) == FEB


def test_the_eurostat_release_does_not_date_another_publishers_final(desk):
    desk.online(_before_february(), _feed())
    with (desk.out / "HICPXT_EA.csv").open("a", encoding="utf-8") as file:
        file.write("HICPXT_EA,2026-02,2025=100,100.05,final,0,MEF,,mef-decree-101633,2026-03-10\n")
    desk.online(_served(), _feed())
    assert {f.publisher: f.published_on for f in desk.rows() if (f.ref_month, f.base) == ("2026-02", "2025=100")} == {
        "EUROSTAT": MOVED, "MEF": ""}


def test_a_final_still_to_come_is_not_dated(desk):
    feed = _feed("2099-03-18").replace("February 2026", "February 2099")
    assert desk.online(_served("18/03/99 11:00:00", "2099-02,100.66,,"), feed) == {}


def test_a_date_already_stored_is_never_rewritten(desk):
    desk.online(_served(), _feed())
    path = desk.out / "HICPXT_EA.csv"
    path.write_text(path.read_text(encoding="utf-8").replace(MOVED, "2026-03-18T10:00:00Z"), encoding="utf-8")
    assert desk.online(_served(), _feed()) == {("2026-02", "2025=100", 0): "2026-03-18T10:00:00Z"}


def test_a_feed_hour_that_is_not_the_release_hour_dates_nothing(desk):
    feed = json.loads(_feed())
    next(e for e in feed if e["recordid"] == FEB_FINAL).update(start="2026-03-19T08:00Z", allDay=False)
    assert desk.online(_served(), json.dumps(feed)) == {}


# ---- a feed that contradicts itself or the series --------

MARCH = {("2026-03", "2025=100", 0): "2026-04-16T09:00:00Z"}


def _march(row="2026-03,100.90,,") -> dict[str, str]:
    """Both series after the March 2026 final of 16 April; `row` is March in base 2025=100."""
    feb = _served("16/04/26 11:00:00")
    lines = [feb[name].splitlines()[-1] for name in RAW]
    return {RAW[0]: feb[RAW[0]] + lines[0].replace("2026-02,128.98", "2026-03,129.30") + "\n",
            RAW[1]: feb[RAW[1]] + lines[1].replace("2026-02,100.66,,", row) + "\n"}


def _attest_february(desk):
    _archives(desk.tmp, bj2025=FULL_2025 + LINK_2025.replace("2026-03-01", "2026-05-01").replace("100.61", "100.66"))


def _is_final(event, period) -> bool:
    return bool(event.get("euroind")) and event["title"] == "Inflation (HICP)" and event["period"] == period


@pytest.mark.parametrize("keep", [False, True], ids=["mislabelled", "added"])
def test_the_march_final_labelled_february_dates_neither(desk, keep):
    """LAST UPDATE is the whole dataset's: it matches the event of 16 April whatever month that names."""
    _attest_february(desk)
    feed = json.loads(_feed("2026-03-18"))
    march = next(e for e in feed if _is_final(e, "March 2026"))
    assert march["start"] == "2026-04-16T11:00Z"
    wrong = [e for e in feed if keep or e is not march] + [{**march, "period": "February 2026"}]
    assert desk.online(_march(), json.dumps(wrong)) == {}
    assert desk.online(_march(), json.dumps(feed)) == MARCH


def test_series_that_end_in_different_months_date_nothing(desk):
    _attest_february(desk)
    short = _served("16/04/26 11:00:00")
    assert desk.online({RAW[0]: short[RAW[0]], RAW[1]: _march()[RAW[1]]}, _feed()) == {}
    assert desk.online(_march(), _feed()) == MARCH


def test_two_finals_for_the_newest_month_date_nothing(desk):
    feed = json.loads(_feed())
    old = next(e for e in json.loads(_feed("2026-03-18")) if e["recordid"] == FEB_FINAL)
    assert desk.online(_served(), json.dumps([*feed, old])) == {}


@pytest.mark.parametrize("march", ["2026-03,,,", "2026-03,100.90,e,"], ids=["missing", "estimated"])
def test_a_feed_one_month_behind_does_not_date_february_in_april(desk, march):
    """Every final named after the month before, and March not served as a final: February is then the
    newest month and has one event, on 16 April. A final comes out in the month after its own."""
    feed = json.loads(_feed("2026-03-18"))
    feed = [e for e in feed if not _is_final(e, "February 2026")]
    next(e for e in feed if _is_final(e, "March 2026"))["period"] = "February 2026"
    series = _march(march)
    series[RAW[0]] = _served("16/04/26 11:00:00")[RAW[0]]
    assert desk.online(series, json.dumps(feed)) == {}
