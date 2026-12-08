#!/usr/bin/env python3
"""Known-vulnerable packages: osv-scanner's JSON against a shrink-only list.

Key: lockfile::ecosystem::package::version. A package version with advisories
that is not on the list fails; a listed one osv-scanner no longer reports is
stale and fails until the list shrinks. Advisory ids are not in the key: a new
advisory on an already-listed version does not fail here.

Usage (CI): guard_osv.py osv.json [--root .] [--baseline tools/guards/baselines/osv.json]
"""

import argparse
import json
import os
import sys
from pathlib import Path

import guard_common as gc

REL = "tools/guards/baselines/osv.json"


def findings(report, root):
    keys = set()
    for result in report.get("results") or []:
        path = os.path.relpath(result["source"]["path"], root)
        for entry in result.get("packages") or []:
            if not entry.get("vulnerabilities"):
                continue
            pkg = entry["package"]
            keys.add(f"{Path(path).as_posix()}::{pkg['ecosystem']}::{pkg['name']}::{pkg['version']}")
    return sorted(keys)


def _main_baseline():
    return gc.main_json(gc.ROOT, REL)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("report")
    ap.add_argument("--root", default=str(gc.ROOT))
    ap.add_argument("--baseline", default=str(gc.ROOT / REL))
    ns = ap.parse_args(argv)
    report = json.loads(Path(ns.report).read_text() or "{}")
    current = findings(report, ns.root)
    problems = gc.ratchet("list", current, ns.baseline, _main_baseline, "osv")
    for p in problems:
        print(p, file=sys.stderr)
    if not problems:
        print(f"osv: {len(current)} vulnerable package versions, all on the held list")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
