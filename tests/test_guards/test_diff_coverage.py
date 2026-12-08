"""Coverage on changed lines: diff-cover at 80% fails uncovered new lines and passes covered ones.

CI runs the same command on pull requests (see .github/workflows/ci.yml). Here a
throwaway repo has a branch that adds four lines, and a hand-written coverage
report that says they ran or did not.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_guards.helpers import git

pytestmark = pytest.mark.ci_only

DIFF_COVER = str(Path(sys.executable).parent / "diff-cover")


def report(covered):
    hits = 1 if covered else 0
    lines = "".join(f'<line number="{n}" hits="{hits}"/>' for n in range(3, 7))
    return (
        '<?xml version="1.0" ?><coverage version="7"><packages><package name=".">'
        '<classes><class name="m.py" filename="m.py"><methods/><lines>'
        '<line number="1" hits="1"/><line number="2" hits="1"/>'
        f"{lines}</lines></class></classes></package></packages></coverage>"
    )


def run(repo, covered):
    root = repo.root
    repo({"m.py": "a = 1\nb = 2\n"})
    git(root, "checkout", "-q", "-b", "feature")
    repo({"m.py": "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\nf = 6\n"})
    (root / "coverage.xml").write_text(report(covered))
    return subprocess.run(
        [DIFF_COVER, "coverage.xml", "--compare-branch=main", "--fail-under=80"],
        cwd=root,
        capture_output=True,
        text=True,
    )


def test_uncovered_changed_lines_fail(repo):
    r = run(repo, covered=False)
    assert r.returncode != 0, r.stdout


def test_covered_changed_lines_pass(repo):
    r = run(repo, covered=True)
    assert r.returncode == 0, r.stdout + r.stderr
