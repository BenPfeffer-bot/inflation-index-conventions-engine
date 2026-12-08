"""The registry of automatic sources (no network)."""

import csv
import shutil
from pathlib import Path

import pytest

from iice.golden import retrieval
from iice.ingest import registry
from iice.ingest.common import sha256_file

FIX = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[2]


def test_every_automatic_source_and_only_those():
    assert list(registry.SOURCES) == ["finanzagentur", "eurostat", "insee", "bls", "ons", "statjp",
                                      "mef", "tesoro", "mof", "treasury", "calendars"]
    assert not {"aft", "aft-oati", "dmo"} & set(registry.SOURCES)


def test_dependencies_are_known_sources_that_run_first():
    assert registry.NEEDS == {"eurostat": ("finanzagentur",)}
    order = list(registry.SOURCES)
    for name, needs in registry.NEEDS.items():
        assert all(order.index(n) < order.index(name) for n in needs)


def test_eurostat_refuses_to_run_before_the_finanzagentur_archives(tmp_path):
    with pytest.raises(FileNotFoundError, match="run finanzagentur first"):
        registry.SOURCES["eurostat"](tmp_path)
    assert not (tmp_path / "raw").exists()


def test_treasury_leaves_out_tips_without_an_instrument_definition(tmp_path, monkeypatch):
    """The summary lists 3 TIPS; only one has data/instruments/<ISIN>.toml. The two others are new
    issues: their rows stay out of the golden files and they are reported, the run succeeds."""
    from iice.golden import treasury

    shutil.copytree(FIX / "treasury", tmp_path / "raw" / "treasury")

    def fetched(raw):  # no network: the raw pages are in place, as a fetch leaves them
        for ds in treasury.DATASETS:
            retrieval.record(raw, treasury.manifest_file(ds), treasury.raw_sha256(raw, ds), "2026-12-01")
        return 0

    monkeypatch.setattr(treasury, "cmd_fetch", fetched)
    (tmp_path / "instruments").mkdir()
    shutil.copy(REPO / "data" / "instruments" / "US912810FD55.toml", tmp_path / "instruments")
    stats = registry.SOURCES["treasury"](tmp_path)
    assert stats["unknown_instruments"] == ["91282CNS6", "91282CPU9"]
    rows = [r for p in sorted((tmp_path / "golden" / "treasury").glob("20*.csv"))
            for r in csv.DictReader(p.open(encoding="utf-8"))]
    assert rows and {r["instrument_id"] for r in rows} == {"US912810FD55"}


def test_mef_writes_the_btp_instrument_definitions(tmp_path, monkeypatch):
    """The wheel does not ship the BTP€i definitions (MEF data, reuse UNVERIFIED): `iice fetch mef`
    writes them into the data directory, from the same CSV files as the golden data."""
    from iice.golden import mef

    seen = {}

    def run(out_dir, raw_dir, offline, retrieved_on, instruments_dir):
        seen["instruments_dir"] = instruments_dir
        return 1, 1

    monkeypatch.setattr(mef, "run", run)
    registry.SOURCES["mef"](tmp_path)
    assert seen["instruments_dir"] == tmp_path / "instruments"


def test_mof_reports_issues_without_an_instrument(tmp_path, monkeypatch):
    """The workbooks list issues 20 to 31; the issue table lacks 30 and 31, as for JGBi issued after
    the instrument definitions: their cells stay out of the golden file and they are reported."""
    pytest.importorskip("xlrd")
    from iice.golden import mof

    raw = tmp_path / "raw" / "mof"
    shutil.copytree(FIX / "mof", raw)
    (raw / "isins.csv").write_text("issue,isin,source_key\n" + "".join(
        f"{i},{mof.instrument_id(i)},mof-coef\n" for i in range(22, 30)), encoding="utf-8")
    for p in raw.glob("Ekeisuu*.xls"):  # no network: the workbooks are in place, as a fetch leaves them
        retrieval.record(raw, p.name, sha256_file(p), "2026-12-01")
    monkeypatch.setattr(mof, "fetch", lambda out, manifest=None: [])
    stats = registry.SOURCES["mof"](tmp_path)
    assert stats["unknown_instruments"] == [30, 31]
    rows = list(csv.DictReader((tmp_path / "golden" / "mof" / "ekeisuu_2023_2027.csv").open(encoding="utf-8")))
    assert rows and {r["instrument_id"] for r in rows} == {mof.instrument_id(i) for i in range(22, 30)}


def test_eurostat_refuses_to_run_with_only_some_archives(tmp_path):
    g = tmp_path / "golden" / "finanzagentur"
    g.mkdir(parents=True)
    (g / "archiv_referenzindex_bj2015.csv").write_text(
        "issuer,instrument_id,date,quantity,expected,base,source_key\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="archiv_referenzindex_bj2025.csv"):
        registry.SOURCES["eurostat"](tmp_path)
    assert not (tmp_path / "raw").exists() and not (tmp_path / "fixings").exists()


def test_finanzagentur_entry_refuses_an_archive_without_golden_rows(tmp_path, monkeypatch):
    from iice.golden import finanzagentur as m

    empty = {k: 0 for f, (csv_name, _, _) in m.ARCHIVES.items() for k in (f, csv_name)}
    monkeypatch.setattr(m, "run", lambda *a, **k: empty)
    with pytest.raises(RuntimeError, match="or are empty"):
        registry.finanzagentur(tmp_path)
