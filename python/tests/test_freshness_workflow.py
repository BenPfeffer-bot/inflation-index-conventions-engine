"""Runs the deciding and publishing steps of .github/workflows/freshness.yml outside GitHub, with a
local bare repository as `origin` and a recording stub instead of `gh`."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from iice.freshness import status

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "freshness.yml"
pytestmark = [
    pytest.mark.skipif(not WORKFLOW.is_file(), reason="no workflow file outside a checkout"),
    pytest.mark.skipif(sys.platform == "win32", reason="the workflow runs on Linux"),
]

FIXINGS = """index_id,ref_month,base,value,vintage,revision,publisher,published_on,source_key,retrieved_on
UKRPI,2026-10,1987-01=100,402.1,final,0,ONS,,ons-rpi-chaw,2026-11-20
"""
NOV = "UKRPI,2026-11,1987-01=100,403.0,final,0,ONS,,ons-rpi-chaw,2026-12-16\n"
CALENDAR = """# coverage: 2026-11..2026-12
index_id,ref_month,release,release_date,release_time,tz,status,source_key,source_url
UKRPI,2026-11,final,2026-12-16,07:00,UTC,scheduled,ons-calendar-cpi,
UKRPI,2026-12,final,2027-01-20,07:00,UTC,scheduled,ons-calendar-cpi,
"""
PUBLISHED = CALENDAR.replace("scheduled", "published", 1)
FIXINGS_CSV, CALENDAR_CSV = "data/fixings/UKRPI.csv", "data/calendars/publication/UKRPI.csv"


def _steps() -> dict[str, tuple[str, str]]:
    """{step name: (its `if` expression, its `run` script)} of the steps that have both a name and a script."""
    steps = {}
    for block in re.split(r"^      - ", WORKFLOW.read_text(encoding="utf-8"), flags=re.M)[1:]:
        name, run = re.match(r"name: (.+)", block), re.search(r"^        run: \|\n((?:          .*\n|\n)+)", block, re.M)
        if name and run:
            cond = re.search(r"^        if: (.+)", block, re.M)
            steps[name[1]] = (cond[1] if cond else "", textwrap.dedent(run[1]))
    return steps


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


class Job:
    """The end of the job, from the decision on, for a data directory the fetch left in `repo`."""

    def __init__(self, tmp: Path) -> None:
        self.tmp, self.repo, self.origin = tmp, tmp / "repo", tmp / "origin.git"
        for rel, text in ((FIXINGS_CSV, FIXINGS), (CALENDAR_CSV, CALENDAR), ("data/indices/UKRPI.toml", "")):
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text(text, encoding="utf-8")
        _git(tmp, "init", "-q", "--bare", str(self.origin))
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "remote", "add", "origin", str(self.origin))
        _git(self.repo, "add", ".")
        _git(self.repo, "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", "base")
        before = tmp / "fixings-before"
        before.mkdir()
        (before / "UKRPI.csv").write_text(FIXINGS, encoding="utf-8")
        for log in ("fetch.log", "validate.log", "golden.log", "tests.log", "branch.log"):
            (tmp / log).write_text("", encoding="utf-8")
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
        (bin_dir / "gh").write_text(f'#!/bin/sh\necho "$1 $2" >> "{tmp}/gh.log"\n', encoding="utf-8")
        for tool in bin_dir.iterdir():
            tool.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": str(tmp),
                    "GITHUB_OUTPUT": str(tmp / "output"), "GITHUB_STEP_SUMMARY": str(tmp / "summary.md"),
                    "BRANCH": "data/freshness", "BASE": "main", "LEASE": "", "PR_TITLE": "t", "ISSUE_TITLE": "t",
                    "RUN_URL": "https://run", "GH_TOKEN": "", "VALIDATE_CODE": "0", "GOLDEN_CODE": "0", "TESTS_CODE": "0",
                    "CPP_CODE": "0"}

    def write(self, rel: str, text: str) -> None:
        (self.repo / rel).write_text(text, encoding="utf-8")

    def run(self, today: str, fetch_code: int = 0) -> tuple[int, str, str]:
        """(exit code of the job, decision, output of its last step). A failed step ends the job."""
        rows = status(self.repo / "data", dt.date.fromisoformat(today))
        (self.tmp / "status.json").write_text(
            json.dumps([{**vars(r), "due": r.due and r.due.isoformat()} for r in rows]), encoding="utf-8")
        late = any(r.state == "late" for r in rows)
        self.env |= {"FETCH_CODE": str(fetch_code), "STATUS_CODE": str(int(late))}
        action, out = "", ""
        steps = _steps()
        names = list(steps)
        for name in names[names.index("Diff and decide"):]:
            condition, script = steps[name]
            wanted = re.search(r"action == '(\w+)'", condition)
            if wanted and wanted[1] != action:
                continue
            p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=self.repo,
                               env={**self.env, "ACTION": action}, capture_output=True, text=True)
            out = p.stdout + p.stderr
            if p.returncode:
                return p.returncode, action, out
            action = re.findall(r"^action=(.*)$", (self.tmp / "output").read_text(), re.M)[-1]
        return 0, action, out

    def pushed(self) -> list[str]:
        return _git(self.origin, "diff-tree", "-r", "--name-only", "--no-commit-id", "data/freshness").split()

    def gh(self) -> str:
        log = self.tmp / "gh.log"
        return log.read_text() if log.is_file() else ""


@pytest.fixture
def job(tmp_path: Path) -> Job:
    return Job(tmp_path)


def test_up_to_date_is_green_and_says_so(job: Job) -> None:
    code, action, out = job.run("2026-12-10")
    assert (code, action, job.gh()) == (0, "none", "")
    assert "decision: none" in out


def test_late_index_fails_the_job_after_the_issue(job: Job) -> None:
    code, action, out = job.run("2026-12-22")
    assert (code, action) == (1, "issue") and "issue create" in job.gh()
    assert "decision: issue" in out and "Late against the publication calendar: UKRPI" in out


def test_failed_source_fails_the_job_after_the_issue(job: Job) -> None:
    (job.tmp / "fetch.log").write_text("ons: error: URLError: timed out\n", encoding="utf-8")
    code, action, out = job.run("2026-12-10", fetch_code=1)
    assert (code, action) == (1, "issue") and "issue create" in job.gh()
    assert "decision: issue" in out and "failed: ons" in out


def test_missing_calendar_fails_the_job(job: Job) -> None:
    """Without its calendar an index can never be late: that is not a green week."""
    (job.repo / CALENDAR_CSV).unlink()
    code, action, out = job.run("2026-12-10")
    assert (code, action) == (1, "issue") and "UKRPI" in out


def test_changed_calendar_alone_opens_the_pull_request(job: Job) -> None:
    job.write(CALENDAR_CSV, PUBLISHED)
    code, action, out = job.run("2026-12-10")
    assert (code, action) == (0, "pr") and "pr create" in job.gh() and "decision: pr" in out
    assert job.pushed() == [CALENDAR_CSV]
    assert CALENDAR_CSV in (job.tmp / "body.md").read_text()


def test_new_fixing_and_changed_calendar_go_together(job: Job) -> None:
    job.write(FIXINGS_CSV, FIXINGS + NOV)
    job.write(CALENDAR_CSV, PUBLISHED)
    code, action, _ = job.run("2026-12-17")
    assert (code, action) == (0, "pr")
    assert job.pushed() == [CALENDAR_CSV, FIXINGS_CSV]


@pytest.mark.parametrize("failure", ["-S", "--build", "--test-dir"])
def test_cpp_failure_blocks_calendar_pull_request(job: Job, failure: str) -> None:
    job.write(CALENDAR_CSV, PUBLISHED)
    for tool in ("cmake", "ctest"):
        stub = job.tmp / "bin" / tool
        stub.write_text(f'#!/bin/sh\nif [ "$1" = "{failure}" ]; then echo "failed $1" >&2; exit 8; fi\n')
        stub.chmod(0o755)
    subprocess.run(["bash", "-eo", "pipefail", "-c", _steps()["C++ tests"][1]], cwd=job.repo, env=job.env, check=True)
    job.env["CPP_CODE"] = (job.tmp / "output").read_text().strip().removeprefix("code=")
    code, action, out = job.run("2026-12-10")
    assert (code, action, job.gh()) == (1, "issue", "issue list\nissue create\n")
    assert "C++" in out and "exited with 8" in out
    assert f"failed {failure}" in (job.tmp / "body.md").read_text()


def test_empty_cpp_suite_blocks_calendar_pull_request(job: Job) -> None:
    job.write(CALENDAR_CSV, PUBLISHED)
    job.write("CMakeLists.txt", "cmake_minimum_required(VERSION 3.24)\nproject(empty NONE)\nenable_testing()\n")
    subprocess.run(["bash", "-eo", "pipefail", "-c", _steps()["C++ tests"][1]], cwd=job.repo, env=job.env, check=True)
    job.env["CPP_CODE"] = (job.tmp / "output").read_text().strip().removeprefix("code=")
    code, action, out = job.run("2026-12-10")
    assert (code, action) == (1, "issue") and "issue create" in job.gh()
    assert "C++" in out and "No tests were found" in (job.tmp / "body.md").read_text()
