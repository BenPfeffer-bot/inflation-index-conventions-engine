"""Tests of iice.ingest.diff_fixings: the fixings diff and the freshness workflow's decision table."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from iice.ingest.diff_fixings import FixingsDiff, decide, diff_fixings, main

H = "index_id,ref_month,base,value,vintage,revision,publisher,published_on,source_key,retrieved_on\n"
OCT = "UKRPI,2026-10,1987-01=100,402.1,final,0,ONS,,ons-rpi-chaw,2026-11-20\n"
NOV = "UKRPI,2026-11,1987-01=100,403.0,final,0,ONS,,ons-rpi-chaw,2026-12-10\n"
OK_STATUS = [{"index": "UKRPI", "last": "2026-11", "next": "2026-12", "due": "2027-01-20", "state": "ok"}]


def _store(tmp_path: Path, name: str, rows: str) -> Path:
    d = tmp_path / name
    d.mkdir()
    (d / "UKRPI.csv").write_text(H + rows, encoding="utf-8")
    return d


def _diff(tmp_path: Path, old: str, new: str) -> FixingsDiff:
    return diff_fixings(_store(tmp_path, "old", old), _store(tmp_path, "new", new))


def test_diff_unchanged_compares_values_as_decimals(tmp_path: Path) -> None:
    d = _diff(tmp_path, OCT, OCT.replace("402.1", "402.10"))
    assert (d.new, d.revised, d.removed) == ([], [], [])


def test_diff_new_month(tmp_path: Path) -> None:
    d = _diff(tmp_path, OCT, OCT + NOV)
    assert [(f.ref_month, f.value) for f in d.new] == [("2026-11", "403.0")]
    assert (d.revised, d.removed) == ([], [])


def test_diff_new_month_with_its_own_revision_is_new(tmp_path: Path) -> None:
    nov_r1 = NOV.replace("403.0,final,0", "403.2,revised,1")
    d = _diff(tmp_path, OCT, OCT + NOV + nov_r1)
    assert [f.revision for f in d.new] == [0, 1] and d.revised == []


def test_diff_appended_revision_is_revised(tmp_path: Path) -> None:
    oct_r1 = OCT.replace("402.1,final,0", "402.3,revised,1")
    d = _diff(tmp_path, OCT, OCT + oct_r1)
    assert [(o.value, n.value, n.revision) for o, n in d.revised] == [("402.1", "402.3", 1)]
    assert d.new == []


@pytest.mark.parametrize("new", [OCT.replace("402.1", "402.2"), OCT.replace("ons-rpi-chaw", "other-key")])
def test_diff_rewritten_row_is_revised(tmp_path: Path, new: str) -> None:
    d = _diff(tmp_path, OCT, new)
    assert len(d.revised) == 1 and d.new == [] and d.removed == []


def test_diff_removed_row_and_removed_file(tmp_path: Path) -> None:
    old = _store(tmp_path, "old", OCT + NOV)
    (old / "UKCPIH.csv").write_text(H + "UKCPIH,2026-10,2015=100,140.0,final,0,ONS,,ons-cpih-l522,2026-11-20\n")
    d = diff_fixings(old, _store(tmp_path, "new", OCT))
    assert sorted(f.index_id + " " + f.ref_month for f in d.removed) == ["UKCPIH 2026-10", "UKRPI 2026-11"]



def test_diff_flash_and_final_of_one_month_are_two_rows(tmp_path: Path) -> None:
    """The identity holds the vintage, as FixingStore::add does: flash r0 and final r0 coexist."""
    flash = OCT.replace("402.1,final", "401.9,flash")
    d = _diff(tmp_path, flash + OCT, OCT)
    assert [(f.vintage, f.value) for f in d.removed] == [("flash", "401.9")]
    assert (d.new, d.revised) == ([], [])


def test_diff_revision_after_a_flash_is_compared_with_the_final(tmp_path: Path) -> None:
    flash = OCT.replace("402.1,final", "401.9,flash")
    oct_r1 = OCT.replace("402.1,final,0", "402.3,revised,1")
    d = _diff(tmp_path, flash + OCT, flash + OCT + oct_r1)
    assert [(o.value, n.value) for o, n in d.revised] == [("402.1", "402.3")]


def test_diff_flash_revision_is_compared_with_the_flash(tmp_path: Path) -> None:
    flash = OCT.replace("402.1,final", "401.9,flash")
    flash_r1 = OCT.replace("402.1,final,0", "402.0,flash,1")
    d = _diff(tmp_path, flash + OCT, flash + OCT + flash_r1)
    assert [(o.vintage, o.value, n.value) for o, n in d.revised] == [("flash", "401.9", "402.0")]


def test_diff_final_after_a_flash_is_new(tmp_path: Path) -> None:
    """merge_fixings appends it at revision 0 of its own chain: no stored row changed."""
    flash = OCT.replace("402.1,final", "401.9,flash")
    d = _diff(tmp_path, flash, flash + OCT)
    assert [(f.vintage, f.value) for f in d.new] == [("final", "402.1")] and d.revised == []

# ---- decision table: one case per branch ------------------------------------------


def _row(tmp_path: Path, rows: str) -> FixingsDiff:
    return _diff(tmp_path, OCT, OCT + rows)


def test_decide_nothing_new(tmp_path: Path) -> None:
    assert decide(_row(tmp_path, ""), 0, 0, OK_STATUS, 0)[0] == "none"


def test_decide_only_new_rows_and_green_checks_opens_a_pr(tmp_path: Path) -> None:
    action, body = decide(_row(tmp_path, NOV), 0, 0, OK_STATUS, 0, run_url="https://run")
    assert action == "pr"
    assert "UKRPI 2026-11 base 1987-01=100 ONS final rev 0: 403.0" in body and "Run: https://run" in body
    assert "Needs a human" not in body


@pytest.mark.parametrize("kwargs,needle", [
    (dict(fetch_code=1, fetch_log="ons: new 1\nmof: error: URLError: timed out\n"), "failed: mof"),
    (dict(validate_code=1, validate_log="ERROR fixings/UKRPI.csv: bad\n"), "ERROR fixings/UKRPI.csv: bad"),
    (dict(status=[{**OK_STATUS[0], "state": "late"}], status_code=1), "Late against the publication calendar: UKRPI"),
    (dict(status=None, status_code=2), "no readable output"),
    (dict(status_code=1), "exited with 1 with no late index"),
    (dict(golden_code=1, golden_log="MISMATCH tips.csv:2\nerror: 1 golden rows differ\n"), "error: 1 golden rows differ"),
    (dict(tests_code=1, tests_log="FAILED python/tests/test_golden.py::test_x\n"), "FAILED python/tests/test_golden.py"),
    (dict(fetch_log="ons: new=1\ntreasury: rows=40 unknown_instruments=2\n"), "treasury: 2 fetched golden instrument(s)"),
])
def test_decide_a_failed_check_opens_an_issue_even_with_new_rows(tmp_path: Path, kwargs: dict, needle: str) -> None:
    args = dict(fetch_code=0, validate_code=0, status=OK_STATUS, status_code=0) | kwargs
    action, body = decide(_row(tmp_path, NOV), **args)
    assert action == "issue" and "Needs a human" in body and needle in body


def test_decide_no_unknown_instruments_is_green(tmp_path: Path) -> None:
    log = "treasury: rows=40 unknown_instruments=0\n"
    assert decide(_row(tmp_path, NOV), 0, 0, OK_STATUS, 0, fetch_log=log)[0] == "pr"


def test_decide_log_tails_hide_the_bls_registration_key(tmp_path: Path) -> None:
    _, body = decide(_row(tmp_path, ""), 1, 0, OK_STATUS, 0, fetch_log="bls: error: x?registrationkey=SECRET123\n")
    assert "SECRET123" not in body and "registrationkey=***" in body


@pytest.mark.parametrize("branch_log,action", [
    ("", "pr"),  # no data branch, or the branch is only the base
    ("1a2b3c4 github-actions[bot]\n", "pr"),
    ("1a2b3c4 github-actions[bot]\n9f8e7d6 Jane Maintainer\n", "issue"),
])
def test_decide_never_overwrites_a_maintainer_commit(tmp_path: Path, branch_log: str, action: str) -> None:
    got, body = decide(_row(tmp_path, NOV), 0, 0, OK_STATUS, 0, branch_log=branch_log)
    assert got == action
    assert ("data/freshness has maintainer commits (9f8e7d6 Jane Maintainer)" in body) == (action == "issue")


def test_decide_maintainer_commits_do_not_turn_a_quiet_week_into_an_issue(tmp_path: Path) -> None:
    assert decide(_row(tmp_path, ""), 0, 0, OK_STATUS, 0, branch_log="9f8e7d6 Jane Maintainer\n")[0] == "none"


def test_decide_bls_failure_names_the_secret(tmp_path: Path) -> None:
    _, body = decide(_row(tmp_path, ""), 1, 0, OK_STATUS, 0, fetch_log="bls: error: ValueError: BLS API: quota\n")
    assert "failed: bls" in body and "BLS_API_KEY" in body


def test_decide_revised_row_opens_an_issue(tmp_path: Path) -> None:
    action, body = decide(_row(tmp_path, NOV + OCT.replace("402.1,final,0", "402.3,revised,1")), 0, 0, OK_STATUS, 0)
    assert action == "issue" and "402.1 -> 402.3" in body and "1 stored fixing row(s) revised" in body


def test_decide_removed_row_opens_an_issue(tmp_path: Path) -> None:
    action, body = decide(_diff(tmp_path, OCT + NOV, OCT), 0, 0, OK_STATUS, 0)
    assert action == "issue" and "1 stored fixing row(s) missing" in body


def test_main_writes_the_body_and_prints_the_action(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    old, new = _store(tmp_path, "old", OCT), _store(tmp_path, "new", OCT + NOV)
    (tmp_path / "status.json").write_text(json.dumps(OK_STATUS))
    body = tmp_path / "body.md"
    (tmp_path / "golden.log").write_text("error: 1 golden rows differ\n")
    args = [str(old), str(new), "--fetch-code", "0", "--validate-code", "0", "--status-code", "0",
            "--status-json", str(tmp_path / "status.json"), "--tests-code", "0", "--cpp-code", "0", "--body", str(body)]
    main([*args, "--golden-code", "0"])
    assert capsys.readouterr().out == "pr\n" and "403.0" in body.read_text()
    main([*args, "--golden-code", "1", "--golden-log", str(tmp_path / "golden.log")])
    assert capsys.readouterr().out == "issue\n" and "error: 1 golden rows differ" in body.read_text()
    (tmp_path / "branch.log").write_text("9f8e7d6 Jane Maintainer\n")
    main([*args, "--golden-code", "0", "--branch-log", str(tmp_path / "branch.log")])
    assert capsys.readouterr().out == "issue\n" and "maintainer commits" in body.read_text()


def test_main_unreadable_store_opens_an_issue(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    old = _store(tmp_path, "old", OCT)
    new = tmp_path / "new"
    new.mkdir()
    (new / "UKRPI.csv").write_text("not,a,fixings,header\n")
    body = tmp_path / "body.md"
    main([str(old), str(new), "--fetch-code", "0", "--validate-code", "0", "--status-code", "0",
          "--golden-code", "0", "--tests-code", "0", "--body", str(body)])
    assert capsys.readouterr().out == "issue\n" and "The fixings diff failed" in body.read_text()


@pytest.mark.parametrize("cpp_args", [[], ["--cpp-code", ""], ["--cpp-code", "8"]])
def test_main_requires_successful_cpp_tests_for_new_data(tmp_path: Path, capsys: pytest.CaptureFixture,
                                                        cpp_args: list[str]) -> None:
    old, new = _store(tmp_path, "old", OCT), _store(tmp_path, "new", OCT + NOV)
    (tmp_path / "status.json").write_text(json.dumps(OK_STATUS))
    body = tmp_path / "body.md"
    main([str(old), str(new), "--fetch-code", "0", "--validate-code", "0", "--status-code", "0",
          "--status-json", str(tmp_path / "status.json"), "--golden-code", "0", "--tests-code", "0",
          *cpp_args, "--body", str(body)])
    assert capsys.readouterr().out == "issue\n"
    assert "C++" in body.read_text()
