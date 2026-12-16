"""Run every example of README.md and docs/GUIDE.md and compare the output it shows.

``pycon`` blocks run in order in one namespace, as doctests. ``console`` blocks run
one bash process each: the ``$`` lines are the script and the other lines its
expected output (stdout and stderr). ``...`` matches any text in both. A block whose
info string contains ``network-only`` is not run.

The examples read the checkout data frozen at 2026-12-01 (conftest ``frozen_data``):
IICE_DATA_DIR points at it, and the working directory holds ``iice-data``, a link to it, for
the explicit-path examples, and a copy of ``examples/``. ``iice verify-golden`` replays the golden files of the checkout data.
"""

from __future__ import annotations

import doctest
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DOCS = {"README.md": REPO / "README.md", "GUIDE.md": REPO / "docs" / "GUIDE.md"}
BLOB = "https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/"
FENCE = re.compile(r"^```(\w*)(.*?)\n(.*?)^```$", re.M | re.S)
FLAGS = doctest.ELLIPSIS


def _blocks(doc: str, lang: str) -> list[tuple[int, str]]:
    """(line number, body) of each runnable block of ``lang``."""
    text = DOCS[doc].read_text(encoding="utf-8")
    return [(text.count("\n", 0, m.start()) + 1, m.group(3)) for m in FENCE.finditer(text)
            if m.group(1) == lang and "network-only" not in m.group(2)]


@pytest.fixture
def guide_env(tmp_path, monkeypatch, frozen_data):
    try:
        (tmp_path / "iice-data").symlink_to(frozen_data, target_is_directory=True)
    except OSError as e:  # Windows without the symlink privilege
        pytest.skip(f"cannot link iice-data to the checkout data: {e}")
    shutil.copytree(REPO / "examples", tmp_path / "examples")
    monkeypatch.setenv("IICE_DATA_DIR", str(frozen_data))
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize("doc", DOCS)
def test_doc_has_no_unchecked_code_block(doc):
    text = DOCS[doc].read_text(encoding="utf-8")
    unchecked = [m.group(1) for m in FENCE.finditer(text)
                 if m.group(1) in {"python", "py", "sh", "bash", "shell", "zsh"} and "network-only" not in m.group(2)]
    assert not unchecked, f"write examples as pycon or console blocks so they run: {unchecked}"
    assert _blocks(doc, "pycon") and _blocks(doc, "console")


def test_readme_shows_the_example_curve():
    assert [body for _, body in _blocks("README.md", "csv")] == [(REPO / "examples" / "desk_curve.csv").read_text(encoding="utf-8")]


def test_readme_links_point_to_files_of_the_repository():
    """The README is also the PyPI page, where a relative link is broken."""
    targets = re.findall(r"\]\(([^)]+)\)", DOCS["README.md"].read_text(encoding="utf-8"))
    assert targets and all(t.startswith((BLOB, "#")) for t in targets), targets
    assert [t for t in targets if t.startswith(BLOB) and not (REPO / t[len(BLOB):]).exists()] == []


@pytest.mark.parametrize("doc", DOCS)
def test_pycon_blocks(guide_env, doc):
    globs: dict = {}
    parser, report = doctest.DocTestParser(), []
    runner = doctest.DocTestRunner(verbose=False, optionflags=FLAGS)
    for line, body in _blocks(doc, "pycon"):
        test = parser.get_doctest(body, globs, f"{doc}:{line}", str(DOCS[doc]), line)
        runner.run(test, out=report.append, clear_globs=False)
        globs = test.globs  # DocTest copies its globals: carry them to the next block
    assert not report, "".join(report)


@pytest.mark.skipif(sys.platform == "win32", reason="console examples are POSIX shell")
@pytest.mark.parametrize("where,body", [(f"{doc}:{n}", body) for doc in DOCS for n, body in _blocks(doc, "console")])
def test_console_block(guide_env, where, body):
    lines = body.splitlines()
    script = "\n".join(s[2:] for s in lines if s.startswith("$ "))
    want = "".join(s + "\n" for s in lines if not s.startswith("$ "))
    env = {**os.environ, "PYTHONUNBUFFERED": "1",
           "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""),
           **({"IICE_DATA_DIR": str(REPO / "data")} if "verify-golden" in script else {})}  # golden files: fresh data
    got = subprocess.run(["bash", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, env=env, timeout=60).stdout
    assert doctest.OutputChecker().check_output(want, got, FLAGS), f"{where}\n--- want\n{want}--- got\n{got}"
