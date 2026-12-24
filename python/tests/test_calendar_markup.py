"""Markup changes must not turn a listed holiday into a business day."""

import datetime as dt
import shutil
from pathlib import Path

import pytest

from iice.calendars.__main__ import RAW_FILES, build

RAW = Path(__file__).parent / "fixtures/calendars"
AS_OF = dt.date(2027, 2, 1)


@pytest.fixture
def calendars(tmp_path):
    raw = tmp_path / "raw/calendars"
    shutil.copytree(RAW, raw)
    shutil.copytree(Path(__file__).resolve().parents[2] / "data/indices", tmp_path / "indices")
    shutil.copyfile(raw / "sifma_2027.html", raw / "sifma_holidays.html")
    shutil.copyfile(raw / "fed_k8_2027.html", raw / "fed_k8.html")
    build(tmp_path, AS_OF)
    return tmp_path


@pytest.mark.parametrize("old,new", [
    ("Monday, January 18, 2027", "<strong>Monday, January 18, 2027</strong>"),
    ("Martin Luther King Day", "<em>Martin Luther King Day</em>"),
    ("<h3>Martin Luther King Day</h3>", "<h2>Martin Luther King Day</h2>"),
    ("<h3>Martin Luther King Day</h3>", "<h4>Martin Luther King Day</h4>"),
])
def test_sifma_rejects_an_unreadable_card_before_replacing_history(calendars, old, new):
    page = calendars / "raw/calendars/sifma_holidays.html"
    path = calendars / "calendars/business/US_SIFMA.csv"
    saved = path.read_bytes()
    assert b"2027-01-18,Martin Luther King Day," in saved
    page.write_text(page.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    with pytest.raises(ValueError, match="SIFMA"):
        RAW_FILES[page.name][1](page)
    with pytest.raises(ValueError, match="SIFMA"):
        build(calendars, AS_OF)
    assert path.read_bytes() == saved


@pytest.mark.parametrize("last_cell", ["January 20", "December 25"])
def test_fed_keeps_rows_with_an_implicit_end_tag(calendars, last_cell):
    page = calendars / "raw/calendars/fed_k8.html"
    path = calendars / "calendars/business/US_FED.csv"
    saved = path.read_bytes()
    text = page.read_text(encoding="utf-8")
    page.write_text(text.replace(f"{last_cell}</td></tr>", f"{last_cell}</td>"), encoding="utf-8")
    build(calendars, AS_OF)
    assert path.read_bytes() == saved


def test_fed_rejects_an_incomplete_row_before_replacing_history(calendars):
    page = calendars / "raw/calendars/fed_k8.html"
    path = calendars / "calendars/business/US_FED.csv"
    saved = path.read_bytes()
    assert b"2027-01-18," in saved
    text = page.read_text(encoding="utf-8")
    page.write_text(text.replace("<td>January 20</td></tr>", ""), encoding="utf-8")
    with pytest.raises(ValueError, match="K.8"):
        RAW_FILES[page.name][1](page)
    with pytest.raises(ValueError, match="K.8"):
        build(calendars, AS_OF)
    assert path.read_bytes() == saved
