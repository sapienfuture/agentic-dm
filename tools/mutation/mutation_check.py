"""Prove a guard is tested: remove it from a scratch copy, run its tests, see them fail.

    uv run python tools/mutation/mutation_check.py \\
        --source backend/api/auth.py --test-file tests/test_api/test_auth.py \\
        --guard 'if _PRIME_FAILED:\\n        return True\\n' [--with 'pass'] [--lines 160-161]

    uv run python tools/mutation/mutation_check.py --list tools/mutation/guards.yaml \\
        [--changed-since origin/main] [--dry-run]

Each guard is reported KILLED (its tests failed without it: good), SURVIVED (they still
passed: add a test) or INVALID (the change left Python that does not parse, or the run
crashed before any test ran, so it says nothing). Exit 0 all killed, 1 any survived,
2 a usage error, a red baseline, a failed sanity step, or any INVALID.

The repo is never written. Git-tracked files are copied to a scratch folder, the guard
is changed there, and pytest runs there with that folder first on `sys.path`.

Two checks come before any guard is reported:
- Baseline: the named tests pass on the unchanged copy.
- Sanity: they fail on a blanked copy of the source, and the source's top package
  loads from the scratch folder. `backend` is installed into the venv, so a run that
  quietly imported the real files would call every guard SURVIVED.

Port of recovery-outreach's scripts/mutation-check.mjs. Tests:
tests/test_guards/test_mutation_check.py. The how-to is the mutation-check repo skill.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import yaml

KILLED, SURVIVED, INVALID = "killed", "survived", "invalid"

#: Changing one of these re-proves every target: the checker or its list moved.
CHECKER_FILES = (
    "tools/mutation/mutation_check.py",
    "tools/mutation/guards.yaml",
    "tests/test_guards/test_mutation_check.py",
)

#: Loaded into every scratch pytest run: records where the source's top package
#: was imported from, so the checker can tell the copy from the installed files.
PROBE = '''import importlib, os

def pytest_configure(config):
    try:
        where = importlib.import_module(os.environ["MUTATION_PROBE_MODULE"]).__file__ or ""
    except Exception as e:
        where = "!" + repr(e)
    with open(os.environ["MUTATION_PROBE_OUT"], "w") as out:
        out.write(where)
'''


class UsageError(Exception):
    """A run that can report nothing: bad input, a red baseline, a blind sanity step."""


@dataclass(frozen=True)
class Guard:
    name: str
    find: str = ""
    replace: str = ""
    lines: tuple[int, int] | None = None


@dataclass(frozen=True)
class Target:
    name: str
    source: str
    tests: tuple[str, ...]
    guards: tuple[Guard, ...]


@dataclass
class Result:
    name: str
    status: str
    failed: list[str] = field(default_factory=list)
    note: str = ""


def mutate(text: str, guard: Guard) -> str:
    """The source with this one guard changed. Removals keep line numbers."""
    if guard.lines:
        first, last = guard.lines
        rows = text.split("\n")
        if not 1 <= first <= last <= len(rows):
            raise UsageError(f"{guard.name}: lines {first}-{last} are outside the file")
        rows[first - 1:last] = [""] * (last - first + 1)
        return "\n".join(rows)
    if not guard.find:
        raise UsageError(f"{guard.name}: nothing to find")
    hits = text.count(guard.find)
    if hits == 0:
        raise UsageError(f"{guard.name}: guard text not found in the source: {guard.find!r}")
    if hits > 1:
        raise UsageError(f"{guard.name}: guard text appears more than once; use a longer one")
    gone = guard.replace if guard.replace else "\n" * guard.find.count("\n")
    return text.replace(guard.find, gone)


def _parses(text: str, path: str) -> bool:
    try:
        compile(text, path, "exec")
    except SyntaxError:
        return False
    return True


def _tracked(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True)
    return [p for p in out.stdout.decode().split("\0") if p and (root / p).is_file()]


def _copy(root: Path, scratch: Path) -> None:
    for rel in _tracked(root):
        dest = scratch / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, dest)


class _Runner:
    """pytest in the scratch copy, with the probe, read back as (exit code, failed tests)."""

    def __init__(self, scratch: Path, tests: list[str], source: str, timeout: float):
        self.scratch, self.tests, self.timeout = scratch, tests, timeout
        self.probe_dir = Path(tempfile.mkdtemp(prefix="mutation-probe-"))
        (self.probe_dir / "_mutation_probe.py").write_text(PROBE)
        parts = Path(source).with_suffix("").parts
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("PYTEST_", "COV_CORE", "COVERAGE_"))}
        env.update(
            PYTHONPATH=os.pathsep.join([str(scratch), str(self.probe_dir)]),
            PYTHONDONTWRITEBYTECODE="1",
            MUTATION_PROBE_MODULE=parts[0],
            MUTATION_PROBE_OUT=str(self.probe_dir / "where.txt"),
        )
        self.env = env

    def run(self) -> tuple[int, list[str], str]:
        junit = self.probe_dir / "junit.xml"
        junit.unlink(missing_ok=True)
        cmd = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
               "-p", "_mutation_probe", f"--junitxml={junit}", *self.tests]
        try:
            done = subprocess.run(cmd, cwd=self.scratch, env=self.env, capture_output=True,
                                  text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return -1, [], f"timed out after {self.timeout:.0f}s"
        return done.returncode, _failures(junit), (done.stdout + done.stderr)[-1500:]

    def loaded_from(self) -> str:
        where = self.probe_dir / "where.txt"
        return where.read_text() if where.exists() else ""

    def close(self) -> None:
        shutil.rmtree(self.probe_dir, ignore_errors=True)


def _failures(junit: Path) -> list[str]:
    if not junit.exists():
        return []
    failed = []
    for case in ET.parse(junit).iter("testcase"):
        if case.find("failure") is not None or case.find("error") is not None:
            failed.append(f"{case.get('classname', '')}::{case.get('name', '')}")
    return failed


def _inside(path: str, folder: Path) -> bool:
    if not path or path.startswith("!"):
        return False
    return Path(path).resolve().is_relative_to(folder.resolve())


def _first_checks(runner: _Runner, target: Path, source: str, scratch: Path) -> None:
    code, _, tail = runner.run()
    if code != 0:
        raise UsageError(f"baseline: the tests fail before any guard is changed (exit {code}). "
                         f"Fix that first.\n{tail}")
    where = runner.loaded_from()
    if not _inside(where, scratch):
        raise UsageError(f"can't see its own mutations: {source}'s package loads from "
                         f"{where or 'nowhere'}, not the scratch copy. No guard is reported.")
    original = target.read_text()
    target.write_text("# mutation-check sanity: deliberately blanked copy\n")
    try:
        code, _, _ = runner.run()
    finally:
        target.write_text(original)
    if code == 0:
        raise UsageError(f"can't see its own mutations: the tests still pass with {source} "
                         "blanked, so they are not loading the scratch copy (a test that "
                         "reads the real file, or never covers it). No guard is reported.")


def _one(runner: _Runner, target: Path, original: str, source: str, guard: Guard) -> Result:
    text = mutate(original, guard)
    if source.endswith(".py") and not _parses(text, source):
        return Result(guard.name, INVALID, note="the change does not parse")
    target.write_text(text)
    try:
        code, failed, tail = runner.run()
    finally:
        target.write_text(original)
    if code == 0:
        return Result(guard.name, SURVIVED)
    if code == 1 and failed:
        return Result(guard.name, KILLED, failed=failed)
    return Result(guard.name, INVALID, note=f"pytest exit {code}, no test failed: {tail[-300:]}")


def check(root, *, source: str, tests: list[str], guards: list[Guard],
          timeout: float = 600, scratch: Path | None = None) -> list[Result]:
    """Run one source's guards. Raises UsageError when nothing can be reported."""
    root = Path(root).resolve()
    for rel in (source, *tests):
        if not (root / rel).is_file():
            raise UsageError(f"{rel} does not exist under {root}")
    original = (root / source).read_text()
    for g in guards:
        mutate(original, g)
    own = scratch is None
    scratch = Path(tempfile.mkdtemp(prefix="mutation-check-")) if own else scratch
    runner = None
    try:
        if own:
            _copy(root, scratch)
        runner = _Runner(scratch, list(tests), source, timeout)
        target = scratch / source
        _first_checks(runner, target, source, scratch)
        return [_one(runner, target, original, source, g) for g in guards]
    finally:
        if runner:
            runner.close()
        if own:
            shutil.rmtree(scratch, ignore_errors=True)


# The guard list: tools/mutation/guards.yaml.

def _need(entry: dict, key: str, where: str):
    if not isinstance(entry, dict) or not entry.get(key):
        raise UsageError(f"{where}: needs a {key!r}")
    return entry[key]


def load_list(text: str) -> list[Target]:
    data = yaml.safe_load(text) or {}
    targets = []
    for i, t in enumerate(data.get("targets") or []):
        name = _need(t, "name", f"target {i}")
        guards = tuple(
            Guard(name=_need(g, "name", f"{name} guard {j}"),
                  find=_need(g, "find", f"{name} guard {j}"),
                  replace=g.get("replace") or "")
            for j, g in enumerate(_need(t, "guards", name))
        )
        targets.append(Target(name=name, source=_need(t, "source", name),
                              tests=tuple(_need(t, "tests", name)), guards=guards))
    return targets


def _names(text: str | None, section: str) -> set[str]:
    data = yaml.safe_load(text or "") or {}
    if section == "retired":
        return {r.get("name") for r in data.get("retired") or [] if r.get("reason")}
    return {g.get("name") for t in data.get("targets") or [] for g in t.get("guards") or []}


def shrink_problems(main_text: str | None, text: str) -> list[str]:
    """Guards on main that this list dropped without retiring them (with a reason)."""
    kept = _names(text, "targets") | _names(text, "retired")
    return [f"guard {n!r} is on main's list but gone from this one; the list only grows, "
            "so retire it under `retired:` with a reason instead"
            for n in sorted(_names(main_text, "targets") - kept)]


def select(targets: list[Target], changed: list[str]) -> list[Target]:
    """The targets a change touches: its source or a test, or all if the checker moved."""
    changed = set(changed)
    if changed & set(CHECKER_FILES):
        return list(targets)
    return [t for t in targets if changed & {t.source, *t.tests}]


def changed_since(root: Path, ref: str) -> list[str]:
    out = subprocess.run(["git", "diff", "--name-only", f"{ref}...HEAD"], cwd=root,
                         capture_output=True, text=True, check=True)
    return [p for p in out.stdout.splitlines() if p]


# Command line.

def _print(target: str, results: list[Result]) -> None:
    for r in results:
        why = f"  (failed: {', '.join(r.failed[:2])})" if r.failed else ""
        note = f"  ({r.note})" if r.note else ""
        print(f"{r.status.upper():<9} {target}: {r.name}{why}{note}", flush=True)


def _summary(results: list[Result]) -> int:
    count = {s: sum(r.status == s for r in results) for s in (KILLED, SURVIVED, INVALID)}
    line = f"{count[KILLED]} killed, {count[SURVIVED]} survived"
    print(f"\n{line}{f', {count[INVALID]} invalid' if count[INVALID] else ''}")
    if count[SURVIVED]:
        print("A survivor means no test depends on that guard: add a test that fails "
              "without it, then run this again.")
    return 2 if count[INVALID] else 1 if count[SURVIVED] else 0


def _run_list(args) -> int:
    root = Path(args.root).resolve()
    targets = load_list((root / args.list).read_text())
    if args.changed_since:
        targets = select(targets, changed_since(root, args.changed_since))
    if args.dry_run:
        for t in targets:
            print(t.name)
        return 0
    if not targets:
        print("no guarded file changed; nothing to check")
        return 0
    scratch = Path(tempfile.mkdtemp(prefix="mutation-check-"))
    results: list[Result] = []
    try:
        _copy(root, scratch)
        for t in targets:
            found = check(root, source=t.source, tests=list(t.tests), guards=list(t.guards),
                          timeout=args.timeout, scratch=scratch)
            _print(t.name, found)
            results += found
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return _summary(results)


def _guards_from(args) -> list[Guard]:
    guards = [Guard(name=g.strip().splitlines()[0][:70] if g.strip() else "(blank)", find=g,
                    replace=args.with_ or "")
              for g in args.guard]
    for span in args.lines:
        first, _, last = span.partition("-")
        if not (first.isdigit() and last.isdigit()):
            raise UsageError(f"--lines wants a-b, got {span}")
        guards.append(Guard(name=f"lines {span}", lines=(int(first), int(last))))
    if not guards:
        raise UsageError("give at least one --guard or --lines")
    return guards


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--root", default=".")
    p.add_argument("--list", help="a guard list, such as tools/mutation/guards.yaml")
    p.add_argument("--changed-since", help="with --list: only targets this diff touches")
    p.add_argument("--dry-run", action="store_true", help="with --list: name targets only")
    p.add_argument("--source")
    p.add_argument("--test-file", action="append", default=[])
    p.add_argument("--guard", action="append", default=[], help="exact text, found once")
    p.add_argument("--with", dest="with_", help="put this in the guard's place")
    p.add_argument("--lines", action="append", default=[], help="a-b, blanked")
    p.add_argument("--timeout", type=float, default=600, help="seconds per test run")
    args = p.parse_args(argv)
    try:
        if args.list:
            return _run_list(args)
        if not args.source or not args.test_file:
            raise UsageError("give --list, or --source with at least one --test-file")
        results = check(args.root, source=args.source, tests=args.test_file,
                        guards=_guards_from(args), timeout=args.timeout)
        _print(args.source, results)
        return _summary(results)
    except UsageError as e:
        print(f"mutation-check: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
