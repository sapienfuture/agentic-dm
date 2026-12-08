#!/usr/bin/env python3
"""Collateral-deletion and scope check for pull requests.

Two failures:
  (a) collateral: a file the two-dot diff (`git diff base head`) deletes but the
      three-dot diff (`git diff base...head`) does not. The PR never asked to
      remove it, and a stale branch would: work that landed on base after the
      branch forked is missing from the branch.
  (b) unlisted: a file the PR itself deletes (three-dot) that the PR body does
      not list under a `## Files deleted` section. "None" there means none.

Usage: check_pr_scope.py BASE HEAD [--body-file FILE | --event-path FILE]
(CI passes origin/<base> and the PR head sha, and $GITHUB_EVENT_PATH.)
Exit 0 clean, 1 problems.
"""

import argparse
import json
import re
import subprocess
import sys

SECTION = "Files deleted"


def _deleted(root, *range_args):
    out = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "--diff-filter=D", *range_args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return set(out.splitlines())


def collateral(root, base, head):
    return sorted(_deleted(root, base, head) - _deleted(root, f"{base}...{head}"))


def deleted(root, base, head):
    return sorted(_deleted(root, f"{base}...{head}"))


def listed_files(body):
    """Return None when there is no section, else the set of paths it lists ("None" -> empty)."""
    m = re.search(rf"^##\s+{SECTION}\s*$(.*?)(?=^##\s|\Z)", body or "", re.S | re.M | re.I)
    if not m:
        return None
    text = re.sub(r"<!--.*?-->", "", m.group(1), flags=re.S)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) == 1 and lines[0].lower().rstrip(".") == "none":
        return set()
    paths = set()
    for ln in lines:
        ticked = re.findall(r"`([^`]+)`", ln)
        if ticked:
            paths.update(ticked)
        else:
            paths.add(re.sub(r"^[-*]\s*", "", ln).split()[0] if ln.strip("-* ") else "")
    return paths


def check(root, base, head, body):
    problems = []
    for f in collateral(root, base, head):
        problems.append(
            f"collateral deletion: {f} exists on {base} but this branch lacks it and never "
            "deleted it "
            "(stale branch? merge the base in)"
        )
    gone = deleted(root, base, head)
    listed = listed_files(body)
    if listed is None:
        problems.append(
            f"the PR body needs a `## {SECTION}` section (write None if nothing is deleted)"
        )
    else:
        for f in gone:
            if f not in listed:
                problems.append(
                    f"{f} is deleted by this PR but not listed under `## {SECTION}` in the PR body"
                )
    return problems


def read_body(body_file, event_path):
    if body_file:
        with open(body_file) as fh:
            return fh.read()
    if event_path:
        with open(event_path) as fh:
            return (json.load(fh).get("pull_request") or {}).get("body") or ""
    return ""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("head")
    ap.add_argument("--body-file")
    ap.add_argument("--event-path")
    ns = ap.parse_args(argv)
    problems = check(".", ns.base, ns.head, read_body(ns.body_file, ns.event_path))
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
