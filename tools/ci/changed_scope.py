#!/usr/bin/env python3
"""Decide whether a CI run may skip the backend suite and the rules eval.

    python tools/ci/changed_scope.py --event pull_request --base SHA --head SHA

Writes `skip_backend=true|false` to $GITHUB_OUTPUT (or --github-output). Only a pull
request whose every changed file is under web/ skips. Every other case runs everything:
a push (main and the merge desk's desk/** trial branches), an empty list, a git error,
any path outside web/. Renames are listed as a delete plus an add, so a file moved out
of the backend counts on both sides. Exit code is 0 either way: the answer is the output.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence

WEB = "web/"


def skip_backend(event: str, files: Sequence[str]) -> bool:
    """True only for a pull request that changes at least one file, all under web/."""
    if event != "pull_request":
        return False
    paths = [path.strip() for path in files if path.strip()]
    return bool(paths) and all(path.startswith(WEB) for path in paths)


def changed_files(base: str, head: str, cwd: str) -> list[str]:
    """Paths changed between two commits; raises on any git failure."""
    if not base or not head:
        raise ValueError("a base and a head commit are both needed")
    out = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", base, head],
        cwd=cwd, capture_output=True, text=True, check=True,
    ).stdout
    return out.splitlines()


def decide(event: str, base: str, head: str, cwd: str) -> bool:
    if event != "pull_request":
        return False
    try:
        files = changed_files(base, head, cwd)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"could not list the changed files ({exc}); running everything", file=sys.stderr)
        return False
    return skip_backend(event, files)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True, help="github.event_name")
    parser.add_argument("--base", default="", help="the commit the change is measured from")
    parser.add_argument("--head", default="", help="the commit under test")
    parser.add_argument("--cwd", default=".", help="the repository")
    parser.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT", ""))
    args = parser.parse_args(argv)

    skip = decide(args.event, args.base, args.head, args.cwd)
    line = f"skip_backend={'true' if skip else 'false'}\n"
    print(line, end="")
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as handle:
            handle.write(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
