"""The calendar generator marks a release as published only after its release day."""

import pytest

from iice.ingest.validate import Report, check_calendars


@pytest.mark.parametrize("day,status,valid", [
    ("2026-12-23", "published", True),
    ("2026-12-24", "published", False),
    ("2026-12-25", "published", False),
    ("2026-12-24", "scheduled", True),
    ("2026-12-25", "scheduled", True),
])
def test_publication_status_respects_release_day(tmp_path, day, status, valid):
    pub = tmp_path / "calendars" / "publication"
    pub.mkdir(parents=True)
    (pub / "X.csv").write_text(
        "# coverage: 2026-11..2026-11\n"
        "index_id,ref_month,release,release_date,release_time,tz,status,source_key,source_url\n"
        f"X,2026-11,final,{day},07:00,UTC,{status},k,\n"
    )
    report = Report()
    check_calendars(tmp_path, report, {"X": {"id": "X"}}, today="2026-12-24")
    if valid:
        assert not report.errors
    else:
        assert len(report.errors) == 1
        assert "published" in report.errors[0] and day in report.errors[0]
