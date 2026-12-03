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
