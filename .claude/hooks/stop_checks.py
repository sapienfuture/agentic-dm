#!/usr/bin/env python3
"""Stop hook: lint what changed, block the stop only if a check fails.

ruff on changed .py files; tsc and eslint when files under web/src changed;
the fast guard tier (tests/test_guards without ci_only or neo4j) whenever any
file changed. The fast tier is budgeted at about 90 s for the whole hook.
Exit 0 when nothing changed or everything passes; exit 2 with the failures on
stderr to make Claude fix them. If stop_hook_active is set (a previous block
already sent Claude back), exit 0 so a stubborn failure cannot loop forever.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path


def _run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def changed_files(root):
    """Modified, staged and untracked files (excluding deletions)."""
    files = set()
    for cmd in (
        ["git", "diff", "--name-only", "--diff-filter=d", "HEAD"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    ):
        code, out = _run(cmd, root)
        if code == 0:
            files.update(line for line in out.splitlines() if line)
    return sorted(f for f in files if (root / f).is_file())


def _ruff_cmd():
    if shutil.which("uv"):
        return ["uv", "run", "ruff"]
    if shutil.which("ruff"):
        return ["ruff"]
    return None


def _guard_cmd(root):
    """Pytest for the fast guard tier, run from the project this hook lives in."""
    if not (root / "tests" / "test_guards").is_dir():
        return None
    marks = ["-m", "not ci_only and not neo4j"]
    if shutil.which("uv"):
        project = Path(__file__).resolve().parents[2]
        return ["uv", "run", "--project", str(project), "pytest", "-q", "tests/test_guards", *marks]
    return None


def main():
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        payload = {}
    if payload.get("stop_hook_active"):
        return 0

    code, top = _run(["git", "rev-parse", "--show-toplevel"], Path.cwd())
    if code != 0:
        return 0
    root = Path(top)
    files = changed_files(root)
    py = [f for f in files if f.endswith(".py")]
    web = [f for f in files if f.startswith("web/src/")]
    failures = []

    ruff = _ruff_cmd()
    if py and ruff:
        rc, out = _run([*ruff, "check", *py], root)
        if rc != 0:
            failures.append(f"ruff check failed:\n{out}")
    if web and (root / "web" / "node_modules").is_dir():
        rc, out = _run(["npx", "tsc", "--noEmit"], root / "web")
        if rc != 0:
            failures.append(f"tsc failed:\n{out}")
        rel = [f.removeprefix("web/") for f in web if f.endswith((".ts", ".tsx", ".js", ".jsx"))]
        if rel:
            rc, out = _run(["npx", "eslint", *rel], root / "web")
            if rc != 0:
                failures.append(f"eslint failed:\n{out}")

    guard = _guard_cmd(root) if files else None
    if guard:
        rc, out = _run(guard, root)
        if rc not in (0, 5):  # 5: every guard test was deselected, nothing to run
            failures.append(f"guard tests failed (fast tier):\n{out}")

    if failures:
        print("Fix these before stopping:\n\n" + "\n\n".join(failures), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
