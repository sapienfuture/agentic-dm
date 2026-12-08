"""CI gate: a pull request may not weaken the checks to get green.

Compares the PR head with its base, file by file, and fails on:
  - an added test skip or xfail,
  - an added ruff suppression comment with no written reason,
  - an added `eslint-disable` with no `-- reason`,
  - a deleted test file,
  - fewer asserts (or expects) in a test file than the base had.

A deleted test file passes only with Seth's label (see approved_at_head).

Usage: python scripts/check_no_weakening.py <base-ref> [<head-ref>]
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections import Counter

SKIP_RE = re.compile(r"pytest\.mark\.(skip|xfail)|pytest\.(skip|xfail)\(|skipif")
# Spelled in two halves so the repo-wide count of the word (CONSTRAINTS.md) does not
# count this file.
_WORD = "no" + "qa"
_CODES = r"(?::\s*[A-Z]+[0-9]+(?:\s*,\s*[A-Z]+[0-9]+)*)?"
NOQA_RE = re.compile(r"#\s*" + _WORD + r"\b" + _CODES + r"(?P<rest>.*)$")
ESLINT_RE = re.compile(r"eslint-disable(?:-next-line|-line)?\b(?P<rest>.*)$")
ASSERT_PY_RE = re.compile(r"\bassert\b")
ASSERT_TS_RE = re.compile(r"\bexpect\(")

CODE_SUFFIXES = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs")
SKIP_DIRS = ("node_modules/", ".venv/", ".next/", "data/")
SKIP_SCOPE = ("tests/", "backend/")

APPROVAL_LABEL = "approved-by-seth"
APPROVER = "sapienfuture"


def is_test_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    if path.endswith(".py"):
        return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"
    return bool(re.search(r"\.(test|spec)\.[jt]sx?$", name))


def _lines(text: str) -> Counter:
    return Counter(text.splitlines())


def _added_lines(base: str | None, head: str) -> list[str]:
    old = _lines(base or "")
    out = []
    for line in head.splitlines():
        if old[line] > 0:
            old[line] -= 1
        else:
            out.append(line)
    return out


def _has_reason(rest: str) -> bool:
    return bool(rest.strip(" \t-—:#"))


def _assert_count(path: str, text: str) -> int:
    rx = ASSERT_PY_RE if path.endswith(".py") else ASSERT_TS_RE
    return len(rx.findall(text))


def check(
    base: dict[str, str], head: dict[str, str], deletions_approved: bool = False
) -> list[str]:
    """Return a list of human-readable problems; empty means the PR passes."""
    problems: list[str] = []

    for path in sorted(base):
        if path not in head and is_test_file(path) and not deletions_approved:
            problems.append(f"{path}: test file deleted. Tests are never deleted to get green.")

    for path in sorted(head):
        text = head[path]
        old = base.get(path)
        added = _added_lines(old, text)
        test_file = is_test_file(path)

        # Same scope as the CONSTRAINTS.md skip count: a skip in a helper or a
        # conftest turns off every test that leans on it.
        if path.endswith(".py") and (test_file or path.startswith(SKIP_SCOPE)):
            for line in added:
                if SKIP_RE.search(line):
                    problems.append(f"{path}: added test skip/xfail: {line.strip()}")

        for line in added:
            if m := NOQA_RE.search(line):
                if not _has_reason(m.group("rest")):
                    problems.append(
                        f"{path}: {_WORD} without a written reason on the same line: {line.strip()}"
                    )
            if path.endswith(CODE_SUFFIXES[1:]) and (m := ESLINT_RE.search(line)):
                rest = m.group("rest")
                if "--" not in rest or not _has_reason(rest.split("--", 1)[1].replace("*/", "")):
                    problems.append(
                        f"{path}: eslint-disable without a '-- reason': {line.strip()}"
                    )

        if test_file and old is not None:
            before, after = _assert_count(path, old), _assert_count(path, text)
            if after < before:
                problems.append(
                    f"{path}: fewer asserts than the base ({before} -> {after}). "
                    "Tests are never weakened to get green."
                )

    return problems


def approved_at_head(timeline: list[dict], head_sha: str) -> bool:
    """APPROVER (Seth's own account, not Claude's) labelled after the head commit."""
    approved = False
    for event in timeline:
        kind = event.get("event")
        if kind == "committed":
            approved = False
            continue
        if (event.get("label") or {}).get("name") != APPROVAL_LABEL:
            continue
        actor = (event.get("actor") or {}).get("login")
        if kind == "labeled" and actor == APPROVER:
            approved = True
        elif kind == "unlabeled":
            approved = False
    seen_head = any(e.get("event") == "committed" and e.get("sha") == head_sha for e in timeline)
    return approved and seen_head


def _timeline() -> list[dict]:
    repo, number = os.environ.get("GH_REPO"), os.environ.get("PR_NUMBER")
    if not repo or not number:
        return []
    events: list[dict] = []
    for page in range(1, 51):
        out = subprocess.run(
            ["gh", "api", f"repos/{repo}/issues/{number}/timeline?per_page=100&page={page}"],
            check=True, capture_output=True, text=True,
        ).stdout
        batch = json.loads(out)
        events.extend(batch)
        if len(batch) < 100:
            break
    return events


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def _read(ref: str, path: str) -> str | None:
    try:
        return _git("show", f"{ref}:{path}")
    except subprocess.CalledProcessError:
        return None


def load_changed(base_ref: str, head_ref: str) -> tuple[dict[str, str], dict[str, str]]:
    """Base and head text for every code file the PR touches."""
    out = _git("diff", "--name-status", "--no-renames", f"{base_ref}...{head_ref}")
    base: dict[str, str] = {}
    head: dict[str, str] = {}
    merge_base = _git("merge-base", base_ref, head_ref).strip()
    for row in out.splitlines():
        status, path = row.split("\t", 1)
        if path.startswith(SKIP_DIRS) or not path.endswith(CODE_SUFFIXES):
            continue
        if (b := _read(merge_base, path)) is not None:
            base[path] = b
        if status != "D" and (h := _read(head_ref, path)) is not None:
            head[path] = h
    return base, head


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    head_ref = argv[2] if len(argv) > 2 else "HEAD"
    base, head = load_changed(argv[1], head_ref)
    approved = False
    if any(p not in head and is_test_file(p) for p in base):
        head_sha = os.environ.get("PR_HEAD_SHA") or _git("rev-parse", head_ref).strip()
        approved = approved_at_head(_timeline(), head_sha)
    if approved:
        print(f"{APPROVAL_LABEL} added by {APPROVER} at this head: test file deletions allowed.")
    problems = check(base, head, deletions_approved=approved)
    if problems:
        print("The no-weakening gate failed:\n")
        for p in problems:
            print(f"  - {p}")
        print("\nFix the code instead of the check. See CONSTRAINTS.md.")
        return 1
    print("The no-weakening gate passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
