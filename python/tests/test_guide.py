"""Run every example of docs/GUIDE.md and compare the output it shows.

``pycon`` blocks run in order in one namespace, as doctests. ``console`` blocks run
one bash process each: the ``$`` lines are the script and the other lines its
expected output (stdout and stderr). ``...`` matches any text in both. A block whose
info string contains ``network-only`` is not run.

The examples read the checkout data frozen at 2026-12-01 (conftest ``frozen_data``):
IICE_DATA_DIR points at it, and the working directory holds ``iice-data``, a link to it, for
the explicit-path examples. ``iice verify-golden`` replays the golden files of the checkout data.
"""

from __future__ import annotations

import doctest
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GUIDE = REPO / "docs" / "GUIDE.md"
FENCE = re.compile(r"^```(\w*)(.*?)\n(.*?)^```$", re.M | re.S)
FLAGS = doctest.ELLIPSIS


def _blocks(lang: str) -> list[tuple[int, str]]:
    """(line number, body) of each runnable block of ``lang``."""
    text = GUIDE.read_text(encoding="utf-8")
    return [(text.count("\n", 0, m.start()) + 1, m.group(3)) for m in FENCE.finditer(text)
            if m.group(1) == lang and "network-only" not in m.group(2)]


@pytest.fixture
def guide_env(tmp_path, monkeypatch, frozen_data):
    try:
        (tmp_path / "iice-data").symlink_to(frozen_data, target_is_directory=True)
    except OSError as e:  # Windows without the symlink privilege
        pytest.skip(f"cannot link iice-data to the checkout data: {e}")
    monkeypatch.setenv("IICE_DATA_DIR", str(frozen_data))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_guide_has_no_unchecked_code_block():
    text = GUIDE.read_text(encoding="utf-8")
    unchecked = [m.group(1) for m in FENCE.finditer(text)
                 if m.group(1) in {"python", "py", "sh", "bash", "shell", "zsh"} and "network-only" not in m.group(2)]
    assert not unchecked, f"write examples as pycon or console blocks so they run: {unchecked}"
    assert _blocks("pycon") and _blocks("console")


def test_pycon_blocks(guide_env):
    globs: dict = {}
    parser, report = doctest.DocTestParser(), []
    runner = doctest.DocTestRunner(verbose=False, optionflags=FLAGS)
    for line, body in _blocks("pycon"):
        test = parser.get_doctest(body, globs, f"GUIDE.md:{line}", str(GUIDE), line)
        runner.run(test, out=report.append, clear_globs=False)
        globs = test.globs  # DocTest copies its globals: carry them to the next block
    assert not report, "".join(report)


@pytest.mark.skipif(sys.platform == "win32", reason="console examples are POSIX shell")
@pytest.mark.parametrize("line,body", _blocks("console"), ids=[f"GUIDE.md:{n}" for n, _ in _blocks("console")])
def test_console_block(guide_env, line, body):
    lines = body.splitlines()
    script = "\n".join(s[2:] for s in lines if s.startswith("$ "))
    want = "".join(s + "\n" for s in lines if not s.startswith("$ "))
    env = {**os.environ, "PYTHONUNBUFFERED": "1",
           "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""),
           **({"IICE_DATA_DIR": str(REPO / "data")} if "verify-golden" in script else {})}  # golden files: fresh data
    got = subprocess.run(["bash", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, env=env, timeout=60).stdout
    assert doctest.OutputChecker().check_output(want, got, FLAGS), f"GUIDE.md:{line}\n--- want\n{want}--- got\n{got}"
