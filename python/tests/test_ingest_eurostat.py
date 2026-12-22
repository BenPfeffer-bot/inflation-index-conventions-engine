"""Eurostat SDMX-CSV parser and append-only fixings store (stored sample responses, no network)."""

import json
import shutil
import sys
from pathlib import Path

try:
    import iice.ingest.eurostat  # noqa: F401  (installed package)
except ImportError:  # running from a checkout without the package installed
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from iice.ingest import eurostat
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


FEB = ("2026-02", "2025=100", 0)
FEB_FLASH, FEB_FINAL = "22486538", "22486657"  # the February 2026 events of the feed
FEB_ROW = "2026-02,100.66,,"
MOVED = "2026-03-19T10:00:00Z"
FEED = "eurostat_events.json"


def _published_on(path: Path) -> dict[tuple[str, str, int], str]:
    return {(f.ref_month, f.base, f.revision): f.published_on for f in read_fixings(path) if f.published_on}


def _feed(day: str, lost: tuple[str, ...] = ()) -> str:
    """The saved events feed with the February 2026 final on `day`, without the events `lost`."""
    events = json.loads((FIXTURES.parent / "calendars" / FEED).read_text(encoding="utf-8"))
    final = next(e for e in events if e["recordid"] == FEB_FINAL)
    assert final["start"] == "2026-03-18T11:00Z"
    final["start"] = f"{day}T11:00Z"
    return json.dumps([e for e in events if e["recordid"] not in lost])


def _series() -> dict[str, str]:
    """The saved series, as Eurostat serves them after the February 2026 final."""
    return {eurostat.raw_filename(key): _text(key) for key in eurostat.SERIES}


def _before_february() -> dict[str, str]:
    """The same series before that final: no February, last updated by the January final."""
    return {name: "".join(ln for ln in text.splitlines(keepends=True) if ",2026-02," not in ln)
            .replace("18/11/26", "25/02/26") for name, text in _series().items()}


class _Desk:
    """A data directory with both archives and a calendar that still plans the February final on the 18th."""

    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        self.golden, self.data, self.monkeypatch = _archives(tmp_path), tmp_path / "data", monkeypatch
        self.raw, self.store = self.data / "raw" / "eurostat", self.data / "fixings" / "HICPXT_EA.csv"
        calendar = self.data / "calendars" / "publication" / "HICPXT_EA.csv"
        calendar.parent.mkdir(parents=True)
        text = (FIXTURES.parent / "calendars_snapshot" / "publication" / "HICPXT_EA.csv").read_text(encoding="utf-8")
        assert "2026-02,final,2026-03-18,10:00" in text
        calendar.write_text(
            text + "HICPXT_EA,2024-11,final,2024-12-18,10:00,UTC,published,k,"
            "https://ec.europa.eu/eurostat/web/products-euro-indicators/w/2-18122024-ap\n"
            "HICPXT_EA,2024-10,final,2024-11-19,10:00,UTC,published,k,\n", encoding="utf-8")  # no page attests it

    def online(self, served: dict[str, str]) -> str | None:
        """One fetch from a site that serves `served` and fails on any other file: February's date."""
        def download(url, dest, check, *, shrink_ok=False):
            if dest.name not in served:
                raise ValueError(f"HTTP 503 {dest.name}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(served[dest.name], encoding="utf-8")
            assert check(dest)

        self.monkeypatch.setattr(eurostat, "download", download)
        eurostat.update_fixings(self.data / "fixings", self.raw, golden_dir=self.golden)
        return _published_on(self.store).get(FEB)

    def offline(self, raw: Path | None = None) -> str | None:
        assert eurostat.main(["--offline", "--out", str(self.data / "fixings"), "--raw", str(raw or self.raw),
                              "--golden", str(self.golden)]) == 0
        return _published_on(self.store).get(FEB)

    def raw_files(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in self.raw.iterdir() if p.suffix in (".csv", ".json")}


@pytest.fixture
def desk(tmp_path, monkeypatch) -> _Desk:
    return _Desk(tmp_path, monkeypatch)


def test_dates_first_publications_only_and_never_rewrites_one(desk):
    """ADR-0020: the instant of the month's final, on the base in force, never on a revision or the
    2025=100 back-cast. Before the feed, only a calendar row with its Eurostat page gives a date."""
    assert desk.online({**_series(), FEED: _feed("2026-03-19")}) == MOVED
    dated = _published_on(desk.store)
    assert dated == {
        ("2024-11", "2015=100", 0): "2024-12-18T10:00:00Z",
        ("2025-11", "2015=100", 0): "2025-12-17T10:00:00Z",
        ("2025-12", "2015=100", 0): "2026-01-19T10:00:00Z",
        ("2026-01", "2025=100", 0): "2026-02-25T10:00:00Z",
        FEB: MOVED,
    }
    text = desk.store.read_text(encoding="utf-8")
    desk.offline()
    assert desk.store.read_text(encoding="utf-8") == text
    # a stored row without its date gets it; a date already there stays
    desk.store.write_text(text.replace(MOVED, "").replace("2026-01-19T10", "2026-01-19T09"), encoding="utf-8")
    desk.offline()
    assert _published_on(desk.store) == {**dated, ("2025-12", "2015=100", 0): "2026-01-19T09:00:00Z"}


@pytest.mark.parametrize("lost, first", [
    ((), MOVED), ((FEB_FLASH,), MOVED), ((FEB_FINAL,), None), ((FEB_FLASH, FEB_FINAL), None),
], ids=["whole", "no-flash", "no-final", "no-month"])
def test_a_moved_final_is_never_dated_at_its_old_date(desk, lost, first):
    """The February 2026 final moves from 18 to 19 March and the calendar on disk still says the 18th.
    A date is never rewritten: the fetch, then an offline run on its raw files, write the 19th or
    nothing; the next whole feed gives the 19th."""
    assert desk.online({**_series(), FEED: _feed("2026-03-19", lost)}) == first
    assert desk.offline() == first
    assert desk.online({**_series(), FEED: _feed("2026-03-19")}) == MOVED


@pytest.mark.parametrize("down", [FEED, *(eurostat.raw_filename(k) for k in eurostat.SERIES)])
def test_a_failed_download_keeps_the_previous_raw_files_whole(desk, down):
    """The feed and the series date a month together: a fetch that gets only some of them keeps every
    file of the previous one, whichever fails, so an offline run never mixes two fetches."""
    assert desk.online({**_before_february(), FEED: _feed("2026-03-18")}) is None
    before, store = desk.raw_files(), desk.store.read_bytes()
    assert len(before) == 3
    served = {**_series(), FEED: _feed("2026-03-19")}
    with pytest.raises(ValueError, match="503"):
        desk.online({name: text for name, text in served.items() if name != down})
    assert (desk.raw_files(), desk.store.read_bytes()) == (before, store)
    assert desk.offline() is None
    assert desk.online(served) == MOVED


def test_the_raw_files_of_an_older_fetch_do_not_date_a_newer_row(desk):
    assert desk.online({**_before_february(), FEED: _feed("2026-03-18")}) is None
    old = desk.data / "old"
    shutil.copytree(desk.raw, old)
    assert desk.online({**_series(), FEED: _feed("2026-03-19", (FEB_FINAL,))}) is None
    assert desk.offline(old) is None
    assert desk.online({**_series(), FEED: _feed("2026-03-19")}) == MOVED


@pytest.mark.parametrize("old, new, expected", [
    (FEB_ROW, "2026-02,100.66,e,", None),
    (FEB_ROW, "2026-02,100.66,dp,", None),
    (FEB_ROW, "2026-02,100.66,d,", MOVED),  # definition differs: a final value
    ("OBS_FLAG", "OTHER", None),
    ("18/11/26 11:00:00", "03/03/26 11:00:00", None),  # last updated on the day of the flash
    ("18/11/26 11:00:00", "19/03/26 10:59:59", None),
    ("18/11/26 11:00:00", "19/03/26 11:00:00", MOVED),  # Luxembourg time
], ids=["estimated", "provisional", "definition", "no-flag-column", "flash-day", "before", "at-release"])
def test_only_a_final_value_already_released_gets_a_date(desk, old, new, expected):
    """A date needs a value Eurostat does not flag as an estimate, in a series updated at or after the
    final, so no date is later than the fetch itself."""
    series = {name: text.replace(old, new) for name, text in _series().items()}
    assert series != _series()
    assert desk.online({**series, FEED: _feed("2026-03-19")}) == expected


def test_an_estimate_stored_first_does_not_take_the_date_of_the_final(desk):
    """100.60, flagged as an estimate, is stored first; the final then publishes 100.66."""
    estimate = {name: text.replace(FEB_ROW, "2026-02,100.60,e,") for name, text in _series().items()}
    assert desk.online({**estimate, FEED: _feed("2026-03-19")}) is None
    assert desk.online({**_series(), FEED: _feed("2026-03-19")}) is None


def test_the_same_value_served_as_final_replaces_the_estimate_on_disk():
    """`download` keeps a stored file whose records are equal: the flag and the update time are part
    of the records, so the final's file is stored even when its value is the estimate's."""
    key = "M.I25.TOT_X_TBC.EA"
    for change in ((FEB_ROW, "2026-02,100.66,e,"), ("18/11/26", "19/11/26")):
        assert eurostat.observations(_text(key).replace(*change), key) != eurostat.observations(_text(key), key)


def test_two_finals_for_one_month_leave_it_undated(desk):
    planned = [e for e in json.loads(_feed("2026-03-18")) if e["recordid"] == FEB_FINAL]
    feed = json.dumps(json.loads(_feed("2026-03-19")) + planned)
    assert desk.online({**_series(), FEED: feed}) is None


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
