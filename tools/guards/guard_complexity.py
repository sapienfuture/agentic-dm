"""Python complexity: ruff's C901 at 15, passed on the command line.

Deliberately NOT in pyproject's `select`: that would turn the 7 offenders into
ruff errors (CI fails on any) or need suppression comments (CONSTRAINTS.md counts them).
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import guard_common as gc

MAX_COMPLEXITY = 15
_NAME = re.compile(r"`([^`]+)` is too complex")


def _ruff():
    exe = shutil.which("ruff")
    return [exe] if exe else [sys.executable, "-m", "ruff"]


def findings(root):
    root = Path(root)
    files = gc.tracked_py(root)
    if not files:
        return []
    p = subprocess.run(
        [
            *_ruff(),
            "check",
            "--select",
            "C901",
            "--config",
            f"lint.mccabe.max-complexity = {MAX_COMPLEXITY}",
            "--output-format",
            "json",
            "--no-cache",
            *files,
        ],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if p.returncode not in (0, 1):
        raise RuntimeError(f"ruff failed: {p.stderr}")
    keys = set()
    for d in json.loads(p.stdout or "[]"):
        rel = Path(d["filename"]).resolve().relative_to(root.resolve()).as_posix()
        keys.add(f"{rel}::{_NAME.search(d['message']).group(1)}")
    return sorted(keys)
