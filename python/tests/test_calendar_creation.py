"""First import of a calendar without saved dates or permissions."""

from pathlib import Path

import pytest

from iice.calendars import parse_sifma_us
from iice.calendars.common import write_business

EDITION = Path(__file__).parent / "fixtures/calendars/sifma_2027.html"


@pytest.mark.parametrize("date", ["Saturday, June 19, 2027", "Sunday, June 20, 2027"])
def test_sifma_rejects_weekend_closures(date):
    page = EDITION.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="Juneteenth"):
        parse_sifma_us(page.replace("Friday, June 18, 2027", date))


def test_new_calendar_uses_normal_file_permissions(tmp_path):
    reference = tmp_path / "ordinary.csv"
    reference.write_text("", encoding="utf-8")
    path = tmp_path / "US_SIFMA.csv"
    write_business(path, *parse_sifma_us(EDITION.read_text(encoding="utf-8")))
    assert path.stat().st_mode == reference.stat().st_mode
