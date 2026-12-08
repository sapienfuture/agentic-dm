"""CI gate: a pull request may not weaken the checks to get green.

Compares the PR head with its base, file by file, and fails on:
  - an added test skip or xfail,
  - an added ruff suppression comment with no written reason,
  - an added `eslint-disable` with no `-- reason`,
  - a deleted test file,
  - fewer asserts (or expects) in a test file than the base had.

Usage: python scripts/check_no_weakening.py <base-ref> [<head-ref>]
"""

from __future__ import annotations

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


def check(base: dict[str, str], head: dict[str, str]) -> list[str]:
    """Return a list of human-readable problems; empty means the PR passes."""
    problems: list[str] = []

    for path in sorted(base):
        if path not in head and is_test_file(path):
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
    base, head = load_changed(argv[1], argv[2] if len(argv) > 2 else "HEAD")
    problems = check(base, head)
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
