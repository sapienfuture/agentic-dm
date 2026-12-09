#!/usr/bin/env python3
"""Prove the backend shards ran every collected test exactly once.

As a pytest plugin (`PYTHONPATH=tools/ci pytest -p shard_report --shard-report FILE`) it
writes the shard's group, every test id collected (before pytest-split picks the shard's
share) and every test id that ran: a call, or a setup that skipped or errored.

As a script it checks the shards' files together:

    python tools/ci/shard_report.py check --groups 4 shard-*.json

and fails on a test that ran in no shard or in more than one, on shards that collected
different tests, and on a missing or repeated shard.

    python tools/ci/shard_report.py merge-durations --out test-durations.json shard-*.json

merges each shard's fresh timings (durations-N.json beside shard-report-N.json), taking
every test from the shard that ran it, into one file that can replace .test_durations.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import pytest


@pytest.hookimpl
def pytest_addoption(parser):
    parser.addoption("--shard-report", default="", help="write this shard's test ids here")


class _Recorder:
    def __init__(self, path: str, group: int):
        self.path = path
        self.group = group
        self.collected: list[str] = []
        self.ran: set[str] = set()

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, items):
        self.collected = [item.nodeid for item in items]

    @pytest.hookimpl
    def pytest_runtest_logreport(self, report):
        if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
            self.ran.add(report.nodeid)

    @pytest.hookimpl
    def pytest_sessionfinish(self):
        Path(self.path).write_text(json.dumps({
            "group": self.group,
            "collected": sorted(self.collected),
            "ran": sorted(self.ran),
        }))


@pytest.hookimpl
def pytest_configure(config):
    path = config.getoption("--shard-report")
    if path:
        group = config.getoption("--group", default=None) or 1
        config.pluginmanager.register(_Recorder(path, int(group)), "shard-report-recorder")


def check(reports: Sequence[dict], expected_groups: int) -> list[str]:
    """Every problem with the shards' reports; empty means each test ran exactly once."""
    errors = []
    groups = sorted(r["group"] for r in reports)
    if groups != list(range(1, expected_groups + 1)):
        errors.append(f"expected reports from {expected_groups} shards (1..{expected_groups}), "
                      f"got groups {groups}")
    if not reports:
        return errors
    collected = set(reports[0]["collected"])
    if not collected:
        errors.append("no tests were collected")
    for r in reports[1:]:
        if set(r["collected"]) != collected:
            errors.append(f"shard {r['group']} collected different tests from shard "
                          f"{reports[0]['group']}")
    runs = Counter(test for r in reports for test in r["ran"])
    errors += [f"{test} ran in more than one shard ({n} times)"
               for test, n in sorted(runs.items()) if n > 1]
    errors += [f"{test} ran in no shard" for test in sorted(collected - runs.keys())]
    errors += [f"{test} ran but was never collected" for test in sorted(runs.keys() - collected)]
    return errors


def merge_durations(report_paths: Sequence[str]) -> dict[str, float]:
    merged: dict[str, float] = {}
    for path in report_paths:
        report = json.loads(Path(path).read_text())
        timings_path = Path(path).with_name(f"durations-{report['group']}.json")
        timings = json.loads(timings_path.read_text())
        merged.update({test: timings[test] for test in report["ran"] if test in timings})
    return dict(sorted(merged.items()))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("check", help="check the shards' reports together")
    cmd.add_argument("--groups", type=int, required=True)
    cmd.add_argument("reports", nargs="*")
    merge = sub.add_parser("merge-durations", help="merge the shards' fresh timings")
    merge.add_argument("--out", required=True)
    merge.add_argument("reports", nargs="*")
    args = parser.parse_args(argv)

    if args.command == "merge-durations":
        merged = merge_durations(args.reports)
        Path(args.out).write_text(json.dumps(merged, indent=1) + "\n")
        print(f"{len(merged)} test timings written to {args.out}")
        return 0

    reports = [json.loads(Path(p).read_text()) for p in args.reports]
    errors = check(reports, args.groups)
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    total = sum(len(r["ran"]) for r in reports)
    print(f"{total} tests, each ran exactly once across {args.groups} shards")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
