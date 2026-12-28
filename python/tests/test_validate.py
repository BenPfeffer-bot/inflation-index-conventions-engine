"""Refusals of the data validator (iice.ingest.validate), one negative case per rule.

Each test builds a small data directory from the shipped definitions plus one fixings file and one
golden file, checks that it validates clean, breaks one thing and expects exactly that error.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from iice.ingest import validate
from iice.ingest.common import merge_fixings, read_fixings
from iice.ingest.common import write_fixings as store_fixings
from iice.ingest.diff_fixings import diff_fixings

ROOT = Path(__file__).resolve().parents[2]
HEADER = "index_id,ref_month,base,value,vintage,revision,publisher,published_on,source_key,retrieved_on\n"
FIX = "USCPI_U_NSA,2025-01,1982-84=100,{value},{vintage},{revision},BLS,,bls-cpi-u-api,{retrieved}\n"
GOLDEN_HEADER = "issuer,instrument_id,date,quantity,expected,base,source_key\n"
GOLD = "US_TREASURY,US91282CDC29,2025-04-01,ref_index,{expected},1982-84=100,{source}\n"


def fix(value="317.671", vintage="final", revision=0, retrieved="2026-12-01"):
    return FIX.format(value=value, vintage=vintage, revision=revision, retrieved=retrieved)


def gold(expected="317.67100", source="fiscaldata-tips-detail"):
    return GOLD.format(expected=expected, source=source)


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    for sub in ("indices", "conventions", "sources"):
        shutil.copytree(ROOT / "data" / sub, d / sub)
    if (ROOT / "data" / "sources.toml").exists():
        shutil.copy(ROOT / "data" / "sources.toml", d / "sources.toml")
    (d / "instruments").mkdir()
    shutil.copy(ROOT / "data" / "instruments" / "US91282CDC29.toml", d / "instruments")
    (d / "fixings").mkdir()
    (d / "golden" / "treasury").mkdir(parents=True)
    write_fixings(d, fix())
    write_golden(d, gold())
    assert validate.validate(d).errors == []
    return d


def write_fixings(d: Path, *rows: str, name="USCPI_U_NSA") -> None:
    (d / "fixings" / f"{name}.csv").write_text(HEADER + "".join(rows), encoding="utf-8")


def write_golden(d: Path, *rows: str, name="2025") -> None:
    (d / "golden" / "treasury" / f"{name}.csv").write_text(GOLDEN_HEADER + "".join(rows), encoding="utf-8")


def errors(d: Path) -> list[str]:
    return validate.validate(d).errors


def test_shipped_data_has_no_error():
    assert validate.validate(ROOT / "data").errors == []


def test_revisions_must_be_contiguous_from_zero(data):
    write_fixings(data, fix(), fix("317.700", "revised", 2))
    (e,) = errors(data)
    assert "not contiguous from 0" in e and "[0, 2]" in e


def test_revisions_must_start_at_zero(data):
    write_fixings(data, fix(revision=1))
    (e,) = errors(data)
    assert "not contiguous from 0" in e


def test_final_then_revised_is_accepted(data):
    write_fixings(data, fix(), fix("317.700", "revised", 1))
    assert errors(data) == []


def test_revisions_are_numbered_per_chain(data):
    """merge_fixings numbers the flash, provisional and final chains apart (`revised` in the final
    chain): a flash at 0 does not stand in for the missing final at 0."""
    write_fixings(data, fix("317.500", "flash"), fix("317.700", "revised", 1))
    (e,) = errors(data)
    assert "'final')" in e and "[1], not contiguous from 0" in e
    write_fixings(data, fix("317.500", "flash"), fix("317.600", "flash", 1), fix(), fix("317.700", "revised", 1))
    assert errors(data) == []


def test_revised_vintage_at_revision_zero(data):
    write_fixings(data, fix(vintage="revised"))
    assert errors(data) == ["USCPI_U_NSA.csv:2: vintage revised at revision 0"]


def test_revision_is_read_as_a_number(data):
    write_fixings(data, fix(vintage="revised", revision="00"))
    assert errors(data) == ["USCPI_U_NSA.csv:2: vintage revised at revision 0"]
    write_fixings(data, fix(), fix(revision="00"))
    (e,) = errors(data)
    assert e.startswith("USCPI_U_NSA.csv:3: duplicate")



def test_revision_repeated_in_one_chain(data):
    """`revised` is in the chain of `final`, so final/1 and revised/1 are one revision written twice."""
    write_fixings(data, fix(), fix("317.700", "final", 1), fix("317.700", "revised", 1))
    (e,) = errors(data)
    assert e.startswith("USCPI_U_NSA.csv:4: duplicate") and "'final', 1)" in e


# Stored rows, fetched rows, and the diff merge_fixings' grouping implies: every module must agree.
CHAINS = [
    pytest.param([fix("317.500", "flash"), fix()], [fix("317.600", "flash")],
                 [], [("flash", "317.500", "317.600")], id="flash-revised-beside-a-final"),
    pytest.param([fix("317.500", "flash"), fix()], [fix("317.700")],
                 [], [("revised", "317.671", "317.700")], id="final-revised-beside-a-flash"),
    pytest.param([fix("317.500", "flash")], [fix()],
                 [("final", "317.671")], [], id="final-after-a-flash-is-a-new-chain"),
    pytest.param([fix(), fix("317.700", "revised", 1)], [fix("317.800")],
                 [], [("revised", "317.700", "317.800")], id="second-revision-of-a-final"),
    pytest.param([fix("317.400", "provisional"), fix()], [fix("317.450", "provisional")],
                 [], [("provisional", "317.400", "317.450")], id="provisional-revised-beside-a-final"),
]


@pytest.mark.parametrize("stored,fetched,new,revised", CHAINS)
def test_merge_diff_and_validate_group_revisions_alike(data, tmp_path, stored, fetched, new, revised):
    write_fixings(data, *stored)
    before = shutil.copytree(data / "fixings", tmp_path / "before")
    write_fixings(data, *fetched)
    snapshot = read_fixings(data / "fixings" / "USCPI_U_NSA.csv")
    merged, _ = merge_fixings(read_fixings(before / "USCPI_U_NSA.csv"), snapshot)
    store_fixings(data / "fixings" / "USCPI_U_NSA.csv", merged)
    assert errors(data) == []
    d = diff_fixings(before, data / "fixings")
    assert [(f.vintage, f.value) for f in d.new] == new
    assert [(n.vintage, o.value if o else None, n.value) for o, n in d.revised] == revised
    assert d.removed == []


def test_flash_and_final_of_one_month_are_not_duplicates(data):
    """The identity holds the vintage, as FixingStore::add does."""
    write_fixings(data, fix("317.500", "flash"), fix())
    assert errors(data) == []
    write_fixings(data, fix("317.500", "flash"), fix(), fix("317.600", "flash"))
    (e,) = errors(data)
    assert e.startswith("USCPI_U_NSA.csv:4: duplicate")

def test_index_id_must_match_file_name(data):
    (data / "fixings" / "USCPI_U_NSA.csv").rename(data / "fixings" / "UKRPI.csv")
    assert "UKRPI.csv:2: index_id 'USCPI_U_NSA' != file name" in errors(data)


def test_value_with_more_decimals_than_published(data):
    write_fixings(data, fix("317.6710"))
    assert errors(data) == ["USCPI_U_NSA.csv:2: value 317.6710 has 4 decimals, the index publishes 3"]


def test_value_with_fewer_decimals_than_published_is_accepted(data):
    # BLS published one decimal before 2007; the index declares today's precision.
    write_fixings(data, fix("201.8"))
    assert errors(data) == []


@pytest.mark.parametrize("value", ["0", "0.000", "-1.500"])
def test_value_must_be_positive(data, value):
    write_fixings(data, fix(value))
    assert errors(data) == [f"USCPI_U_NSA.csv:2: value {value} is not positive"]


def test_fixing_retrieved_in_the_future(data):
    write_fixings(data, fix(retrieved="2999-01-01"))
    assert errors(data) == ["USCPI_U_NSA.csv:2: retrieved_on 2999-01-01 is in the future"]


def test_manifest_retrieved_in_the_future(data):
    (data / "golden" / "treasury" / "manifest.csv").write_text(
        "issuer,file,url,retrieved_on,sha256,licence\n"
        f"US_TREASURY,x.csv,https://example.org/x.csv,2999-01-01,{'0' * 64},PD\n", encoding="utf-8")
    (e,) = errors(data)
    assert "x.csv: retrieved_on 2999-01-01 is in the future" in e


def test_source_retrieved_in_the_future(data):
    (data / "sources" / "zz_future.toml").write_text(
        '[zz-future]\ndocument = "d"\nurl = "https://example.org"\nsection = "s"\nretrieved_on = "2999-01-01"\n',
        encoding="utf-8")
    assert errors(data) == ["sources.toml[zz-future]: retrieved_on 2999-01-01 is in the future"]


def test_golden_duplicate_row_from_the_same_source(data):
    write_golden(data, gold(), gold())
    (e,) = errors(data)
    assert "treasury/2025.csv:3:" in e and "duplicates treasury/2025.csv:2" in e


def test_golden_duplicate_across_files(data):
    write_golden(data, gold(), name="2025b")
    (e,) = errors(data)
    assert "duplicates treasury/2025.csv:2" in e


def test_golden_conflict(data):
    write_golden(data, gold(), gold("317.67200", "td-cpi-2601"))
    (e,) = errors(data)
    assert "expected 317.67200 conflicts with 317.67100 at treasury/2025.csv:2" in e


def test_golden_same_value_from_another_source_is_accepted(data):
    write_golden(data, gold(), gold("317.671000", "td-cpi-2601"))
    assert errors(data) == []


def test_golden_repeat_from_a_source_after_another_source(data):
    write_golden(data, gold(), gold(source="td-cpi-2601"), gold(source="td-cpi-2601"))
    (e,) = errors(data)
    assert "treasury/2025.csv:4:" in e and "duplicates treasury/2025.csv:3" in e


def test_convention_without_index_table_is_a_missing_field(data):
    tips = data / "conventions" / "TIPS.toml"
    text = tips.read_text(encoding="utf-8")
    start = text.index("[index]")
    tips.write_text(text[:start] + text[text.index("[lag_months]"):], encoding="utf-8")
    assert errors(data) == ["TIPS.toml: missing field index"]


def test_latest_as_of_is_not_a_fixing_policy(data):
    tips = data / "conventions" / "TIPS.toml"
    tips.write_text(tips.read_text(encoding="utf-8").replace(
        'value = "FirstPublication"', 'value = "LatestAsOf"', 1), encoding="utf-8")
    (e,) = errors(data)
    assert e.startswith("TIPS.toml.fixing_policy: value 'LatestAsOf' not in")


def test_a_value_that_ends_with_a_line_break_does_not_hide_the_other_errors(data):
    write_fixings(data, fix('"0.00\n"'), fix("315.8", "revised", 2))
    found = "\n".join(errors(data))
    assert "value is not a decimal string" in found and "not contiguous from 0" in found
