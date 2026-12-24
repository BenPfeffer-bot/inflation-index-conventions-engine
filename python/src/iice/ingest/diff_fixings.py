"""What a fetch changed in the fixings store, and what the weekly freshness workflow does about it.

Rows are grouped by publication chain as `iice.ingest.common.merge_fixings` numbers them (`_chain`:
index_id, ref_month, base, publisher, vintage, with `revised` in the chain of `final`), and a row is
identified by its chain and revision: a flash and a final of one month are two chains, both at
revision 0. The store is append-only, so a publisher's revision of a stored chain is a new row with
the chain's next revision number.

- new: a row of a chain the old store did not have;
- revised: a row of a chain the old store had, either at a revision the old store did not have
  (shown against the chain's previous revision), or at the same revision with another value
  (compared as decimals: "100.2" is "100.20") or another field;
- removed: a row of the old store missing from the new one.

`decide` turns the diff and the results of fetch, validate, status, the golden replay and the tests
into one action: `pr` when the only changes are new rows or calendar files and every check is green,
`issue` when anything needs a human (a revised or removed row, a failed check, a late index, an index
whose calendar no longer gives its next release, a fetched golden instrument without a definition, or
a data branch carrying a maintainer's commit that the pull request would overwrite), `none` otherwise.

Usage (.github/workflows/freshness.yml):
    python -m iice.ingest.diff_fixings OLD_FIXINGS NEW_FIXINGS --fetch-code N --fetch-log FILE
        --validate-code N --validate-log FILE --status-code N --status-json FILE
        --golden-code N --golden-log FILE --tests-code N --tests-log FILE
        --cpp-code N --cpp-log FILE --branch-log FILE --calendars-log FILE --body OUT [--run-url URL]
prints the action and writes the PR or issue body to OUT. The branch log is
`git log --format='%h %an' BASE..REMOTE_DATA_BRANCH`, empty when the branch does not exist.
The calendars log is `git status --porcelain -- data/calendars`, empty when no calendar changed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Optional

from iice.calendars.__main__ import PUBLICATION_INDICES_BLOCKED
from iice.ingest.common import Fixing, _chain, read_fixings, redact

SHOWN_ROWS = 50
LOG_LINES = 40
BOT = "github-actions[bot]"  # the author of the workflow's commits on the data branch
UNKNOWN_INSTRUMENTS = re.compile(r"^([^:\s]+): .*\bunknown_instruments=(\d+)", re.M)


@dataclass
class FixingsDiff:
    new: list[Fixing] = field(default_factory=list)
    revised: list[tuple[Optional[Fixing], Fixing]] = field(default_factory=list)  # (stored row or None, new row)
    removed: list[Fixing] = field(default_factory=list)


def _rows(fixings_dir: Path) -> dict[tuple, Fixing]:
    return {(*_chain(f), f.revision): f for p in sorted(Path(fixings_dir).glob("*.csv")) for f in read_fixings(p)}


def _same(a: Fixing, b: Fixing) -> bool:
    return Decimal(a.value) == Decimal(b.value) and replace(a, value="") == replace(b, value="")


def diff_fixings(old_dir: Path, new_dir: Path) -> FixingsDiff:
    old, new = _rows(old_dir), _rows(new_dir)
    chains = {k[:-1] for k in old}
    d = FixingsDiff(removed=[f for k, f in old.items() if k not in new])
    for k, f in new.items():
        if k in old:
            if not _same(old[k], f):
                d.revised.append((old[k], f))
        elif k[:-1] in chains:
            d.revised.append((old.get((*k[:-1], f.revision - 1)), f))
        else:
            d.new.append(f)
    return d


# ---- decision -------------------------------------------------------------------


def _label(f: Fixing) -> str:
    return f"{f.index_id} {f.ref_month} base {f.base} {f.publisher} {f.vintage} rev {f.revision}"


def _listing(title: str, lines: list[str]) -> list[str]:
    if not lines:
        return []
    more = [f"- ... and {len(lines) - SHOWN_ROWS} more"] if len(lines) > SHOWN_ROWS else []
    return [f"### {title} ({len(lines)})", "", *lines[:SHOWN_ROWS], *more, ""]


def _log(title: str, text: str) -> list[str]:
    tail = text.rstrip().splitlines()[-LOG_LINES:]
    return [f"### {title}", "", "```", *map(redact, tail), "```", ""] if tail else []


def maintainer_commits(branch_log: str) -> list[str]:
    """The lines of the branch log (`%h %an` per commit) whose author is not the workflow's bot."""
    return [line for line in branch_log.splitlines() if line.strip() and line.split(" ", 1)[-1] != BOT]


def decide(diff: FixingsDiff, fetch_code: int, validate_code: int, status: Optional[list[dict]], status_code: int,
           fetch_log: str = "", validate_log: str = "", run_url: str = "", golden_code: int = 0,
           golden_log: str = "", tests_code: int = 0, tests_log: str = "", branch_log: str = "",
           calendars_log: str = "", cpp_code: Optional[int] = 0, cpp_log: str = "") -> tuple[str, str]:
    """(action, Markdown body). action is "pr", "issue" or "none"."""
    problems = []
    if fetch_code:
        failed = [line.split(":", 1)[0] for line in fetch_log.splitlines() if ": error:" in line]
        problems.append(f"`iice fetch all` exited with {fetch_code}; failed: {', '.join(failed) or 'see the fetch log'}.")
        if "bls" in failed:
            problems.append("bls: without a key the BLS daily quota is shared by every GitHub runner on the same IP. "
                            "Setting the `BLS_API_KEY` repository secret (free BLS registration key) fixes a quota refusal.")
    for source, count in UNKNOWN_INSTRUMENTS.findall(fetch_log):
        if int(count):
            problems.append(f"{source}: {count} fetched golden instrument(s) have no definition (unknown_instruments).")
    if validate_code:
        problems.append(f"`python -m iice.ingest.validate data` exited with {validate_code}, see the validate log.")
    if golden_code:
        problems.append(f"`iice verify-golden --data data` exited with {golden_code}: the fetched data breaks the "
                        "official golden replay, see the golden log.")
    if tests_code:
        problems.append(f"`pytest python/tests` exited with {tests_code}, see the test log.")
    if cpp_code is None:
        problems.append("The C++ check reported no exit code.")
    elif cpp_code:
        problems.append(f"The C++ build or tests exited with {cpp_code}, see the C++ log.")
    if status is None:
        problems.append(f"`iice status --json` gave no readable output (exit code {status_code}).")
    else:
        late = [s["index"] for s in status if s["state"] == "late"]
        if late:
            problems.append(f"Late against the publication calendar: {', '.join(late)}.")
        elif status_code:
            problems.append(f"`iice status` exited with {status_code} with no late index.")
        undated = [s["index"] for s in status
                   if s["state"] == "no_calendar" and s["index"] not in PUBLICATION_INDICES_BLOCKED]
        if undated:
            problems.append(f"No next release in the publication calendar, so lateness is unknown: {', '.join(undated)}.")
    if diff.revised:
        problems.append(f"{len(diff.revised)} stored fixing row(s) revised: check them before they enter the data.")
    if diff.removed:
        problems.append(f"{len(diff.removed)} stored fixing row(s) missing after the fetch.")
    calendars = calendars_log.splitlines()
    action = "issue" if problems else "pr" if diff.new or calendars else "none"
    foreign = maintainer_commits(branch_log)
    if action == "pr" and foreign:  # the push would force-overwrite them
        problems.append(f"data/freshness has maintainer commits ({', '.join(foreign)}); the new data was not pushed.")
        action = "issue"

    body = []
    if run_url:
        body += [f"Run: {run_url}", ""]
    if problems:
        body += ["## Needs a human", "", *(f"- {p}" for p in problems), ""]
    if action == "pr":
        body += ["## New data", "",
                 "No stored fixing row changed; validate, status, the golden replay and the tests are green.", "",
                 "CI does not start on a pull request opened with GITHUB_TOKEN: close and reopen it to run CI.", ""]
    body += ["## Fixings diff", "",
             f"new {len(diff.new)}, revised {len(diff.revised)}, removed {len(diff.removed)}", ""]
    body += _listing("Revised", [f"- {_label(n)}: {o.value if o else '?'} -> {n.value}" for o, n in diff.revised])
    body += _listing("Removed", [f"- {_label(f)}: {f.value}" for f in diff.removed])
    body += _listing("New", [f"- {_label(f)}: {f.value} ({f.vintage}, {f.source_key})" for f in diff.new])
    body += _listing("Calendar files changed", [f"- `{line}`" for line in calendars])
    if status:
        body += ["## Status", "", "| index | last | next | due | state |", "|---|---|---|---|---|",
                 *(f"| {s['index']} | {s['last'] or '-'} | {s['next'] or '-'} | {s['due'] or '-'} | {s['state']} |"
                   for s in status), ""]
    body += _log("Fetch log (tail)", fetch_log)
    if validate_code:
        body += _log("Validate log (tail)", validate_log)
    if golden_code:
        body += _log("Golden replay log (tail)", golden_log)
    if tests_code:
        body += _log("Test log (tail)", tests_log)
    if cpp_code != 0:
        body += _log("C++ log (tail)", cpp_log)
    return action, "\n".join(body)


def _read(path: Optional[str]) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace") if path and Path(path).is_file() else ""


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m iice.ingest.diff_fixings", description=__doc__.splitlines()[0])
    p.add_argument("old", type=Path, help="fixings directory before the fetch")
    p.add_argument("new", type=Path, help="fixings directory after the fetch")
    p.add_argument("--fetch-code", type=int, required=True)
    p.add_argument("--fetch-log")
    p.add_argument("--validate-code", type=int, required=True)
    p.add_argument("--validate-log")
    p.add_argument("--status-code", type=int, required=True)
    p.add_argument("--status-json")
    p.add_argument("--golden-code", type=int, required=True)
    p.add_argument("--golden-log")
    p.add_argument("--tests-code", type=int, required=True)
    p.add_argument("--tests-log")
    p.add_argument("--cpp-code", type=lambda code: int(code) if code else None)
    p.add_argument("--cpp-log")
    p.add_argument("--branch-log", help="git log --format='%%h %%an' BASE..REMOTE_DATA_BRANCH")
    p.add_argument("--calendars-log", help="git status --porcelain -- data/calendars")
    p.add_argument("--run-url", default="")
    p.add_argument("--body", type=Path, required=True, help="file to write the PR or issue body to")
    a = p.parse_args(argv)

    try:
        diff = diff_fixings(a.old, a.new)
        diff_error = ""
    except Exception as e:  # a store that no longer parses is a finding for the issue, not a crash
        diff, diff_error = FixingsDiff(), f"{type(e).__name__}: {e}"
    try:
        status = json.loads(_read(a.status_json))
    except json.JSONDecodeError:
        status = None
    action, body = decide(diff, a.fetch_code, a.validate_code, status, a.status_code,
                          _read(a.fetch_log), _read(a.validate_log), a.run_url, a.golden_code,
                          _read(a.golden_log), a.tests_code, _read(a.tests_log), _read(a.branch_log),
                          _read(a.calendars_log), a.cpp_code, _read(a.cpp_log))
    if diff_error:
        action, body = "issue", f"## Needs a human\n\n- The fixings diff failed: {diff_error}\n\n{body}"
    a.body.write_text(body + "\n", encoding="utf-8")
    print(action)
    return 0


if __name__ == "__main__":
    sys.exit(main())
