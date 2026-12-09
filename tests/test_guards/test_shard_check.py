"""tools/ci/shard_report.py: every collected test runs exactly once across the CI shards.

The plugin writes, per shard, every test id collected and every test id that ran. The
check fails on a test that ran in no shard, ran in two, or that one shard did not collect.
The last test runs a real pytest split into shards on a throwaway suite.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "ci" / "shard_report.py"

ALL = ["t.py::a", "t.py::b", "t.py::c", "t.py::d"]


def _load():
    spec = importlib.util.spec_from_file_location("shard_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def shards():
    return _load()


def _report(group, ran, collected=ALL):
    return {"group": group, "collected": list(collected), "ran": list(ran)}


def test_each_test_once_passes(shards):
    reports = [_report(1, ["t.py::a", "t.py::b"]), _report(2, ["t.py::c", "t.py::d"])]
    assert shards.check(reports, expected_groups=2) == []


def test_a_test_in_two_shards_fails(shards):
    reports = [_report(1, ["t.py::a", "t.py::b"]), _report(2, ["t.py::b", "t.py::c", "t.py::d"])]
    errors = shards.check(reports, expected_groups=2)
    assert any("t.py::b" in e and "more than one" in e for e in errors)


def test_a_test_in_no_shard_fails(shards):
    reports = [_report(1, ["t.py::a"]), _report(2, ["t.py::c", "t.py::d"])]
    errors = shards.check(reports, expected_groups=2)
    assert any("t.py::b" in e and "no shard" in e for e in errors)


def test_shards_that_collected_different_tests_fail(shards):
    reports = [
        _report(1, ["t.py::a", "t.py::b"]),
        _report(2, ["t.py::c", "t.py::d"], collected=ALL[:3]),
    ]
    errors = shards.check(reports, expected_groups=2)
    assert any("collected" in e for e in errors)


def test_a_missing_shard_report_fails(shards):
    reports = [_report(1, ALL)]
    errors = shards.check(reports, expected_groups=2)
    assert any("2 shard" in e for e in errors)


def test_a_repeated_group_fails(shards):
    reports = [_report(1, ["t.py::a", "t.py::b"]), _report(1, ["t.py::c", "t.py::d"])]
    errors = shards.check(reports, expected_groups=2)
    assert errors


def test_nothing_collected_fails(shards):
    reports = [_report(1, [], collected=[]), _report(2, [], collected=[])]
    assert shards.check(reports, expected_groups=2)


SUITE = '''
import pytest

@pytest.mark.parametrize("n", range(7))
def test_many(n):
    assert n < 7

@pytest.fixture
def broken():
    raise RuntimeError("setup error")

def test_setup_error(broken):
    pass

def test_plain():
    pass
'''


@pytest.mark.ci_only
def test_a_real_split_suite_runs_each_test_once(shards, tmp_path):
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_suite.py").write_text(SUITE)
    out = tmp_path / "reports"
    out.mkdir()
    env = {**os.environ, "PYTHONPATH": str(SCRIPT.parent)}
    for group in (1, 2, 3):
        subprocess.run(
            [
                sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                "-p", "shard_report", "--splits", "3", "--group", str(group),
                "--shard-report", str(out / f"shard-{group}.json"),
                "--rootdir", str(suite), str(suite),
            ],
            cwd=suite, env=env, capture_output=True, text=True,
        )
    reports = [json.loads(p.read_text()) for p in sorted(out.glob("*.json"))]
    assert len(reports) == 3
    assert shards.check(reports, expected_groups=3) == []
    assert sum(len(r["ran"]) for r in reports) == 9
    assert len(reports[0]["collected"]) == 9

    # The CLI reads the same files and agrees.
    assert shards.main(["check", "--groups", "3", *map(str, sorted(out.glob("*.json")))]) == 0
    assert shards.main(["check", "--groups", "4", *map(str, sorted(out.glob("*.json")))]) == 1


def test_merged_durations_take_each_test_from_the_shard_that_ran_it(shards, tmp_path):
    committed = {"t.py::a": 1.0, "t.py::b": 1.0, "t.py::c": 1.0}
    for group, ran, fresh in ((1, ["t.py::a"], 5.0), (2, ["t.py::b", "t.py::c"], 7.0)):
        report = _report(group, ran, collected=list(committed))
        (tmp_path / f"shard-report-{group}.json").write_text(json.dumps(report))
        timings = {**committed, **{t: fresh for t in ran}}
        (tmp_path / f"durations-{group}.json").write_text(json.dumps(timings))
    out = tmp_path / "merged.json"
    code = shards.main([
        "merge-durations", "--out", str(out),
        *map(str, sorted(tmp_path.glob("shard-report-*.json"))),
    ])
    assert code == 0
    assert json.loads(out.read_text()) == {"t.py::a": 5.0, "t.py::b": 7.0, "t.py::c": 7.0}


def test_a_deselected_speech_test_is_not_counted_as_collected(shards, tmp_path):
    """`speech_local` is deselected in every shard; the report must not call it collected."""
    out = tmp_path / "shard-1.json"
    env = {k: v for k, v in os.environ.items() if k != "RUN_SPEECH_LOCAL"}
    env["PYTHONPATH"] = str(SCRIPT.parent)
    subprocess.run(
        [
            sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--collect-only",
            "-p", "shard_report", "--shard-report", str(out), "tests/test_speech",
        ],
        cwd=ROOT, env=env, capture_output=True, text=True, check=True,
    )
    report = json.loads(out.read_text())
    assert report["collected"], "the speech tests should still be collected"
    assert not [t for t in report["collected"] if "silent_clip" in t]
