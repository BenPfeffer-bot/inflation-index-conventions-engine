"""The registry of automatic sources (no network)."""

import pytest

from iice.ingest import registry


def test_every_automatic_source_and_only_those():
    assert list(registry.SOURCES) == ["finanzagentur", "eurostat", "insee", "bls", "ons", "statjp",
                                      "mef", "tesoro", "mof", "treasury", "calendars"]
    assert not {"aft", "aft-oati", "dmo"} & set(registry.SOURCES)


def test_eurostat_refuses_to_run_before_the_finanzagentur_archives(tmp_path):
    with pytest.raises(FileNotFoundError, match="run finanzagentur first"):
        registry.SOURCES["eurostat"](tmp_path)
    assert not (tmp_path / "raw").exists()


def test_eurostat_refuses_to_run_with_only_some_archives(tmp_path):
    g = tmp_path / "golden" / "finanzagentur"
    g.mkdir(parents=True)
    (g / "archiv_referenzindex_bj2015.csv").write_text(
        "issuer,instrument_id,date,quantity,expected,base,source_key\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="archiv_referenzindex_bj2025.csv"):
        registry.SOURCES["eurostat"](tmp_path)
    assert not (tmp_path / "raw").exists() and not (tmp_path / "fixings").exists()
