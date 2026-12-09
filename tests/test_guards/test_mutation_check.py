"""The guard mutation checker (tools/mutation/mutation_check.py), on a made-up module.

No Neo4j: each test builds a tiny git repo with one guarded function and its tests,
and the checker runs pytest in a scratch copy of it, the same way it runs the real
guards in CI.
"""

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "mutation"))

#: tools/mutation is not a package, so the checker is loaded from the path set above.
mc = importlib.import_module("mutation_check")

GATE = '''"""A made-up gate with two guards."""


def open_door(who: str, age: int) -> str:
    if not who:
        raise PermissionError("nobody")
    if age < 0:
        return "no"
    return "yes"
'''

#: Covers the "nobody" guard only; the age guard is untested on purpose.
GATE_TESTS = '''import pytest

from pkg.gate import open_door


def test_nobody_is_refused():
    with pytest.raises(PermissionError):
        open_door("", 3)


def test_someone_gets_in():
    assert open_door("ann", 3) == "yes"
'''

NOBODY = 'if not who:\n        raise PermissionError("nobody")\n'
AGE = 'if age < 0:\n        return "no"\n'


def _project(repo, tests=GATE_TESTS, extra=None):
    files = {"pkg/__init__.py": "", "pkg/gate.py": GATE, "tests/test_gate.py": tests}
    files.update(extra or {})
    repo(files)
    return repo.root


def _guards(*pairs):
    return [mc.Guard(name=name, find=find, replace=replace) for name, find, replace in pairs]


def test_tested_guard_killed_untested_survived_broken_removal_invalid(repo):
    root = _project(repo)
    report = mc.check(
        root,
        source="pkg/gate.py",
        tests=["tests/test_gate.py"],
        guards=_guards(
            ("nobody is refused", NOBODY, ""),
            ("negative age is refused", AGE, ""),
            ("broken removal", '"nobody")', ""),
        ),
    )
    by_name = {r.name: r for r in report}
    assert by_name["nobody is refused"].status == mc.KILLED
    assert "test_nobody_is_refused" in " ".join(by_name["nobody is refused"].failed)
    assert by_name["negative age is refused"].status == mc.SURVIVED
    assert by_name["broken removal"].status == mc.INVALID
    # The repo itself is never written.
    assert (root / "pkg" / "gate.py").read_text() == GATE


def test_replace_swaps_the_guard_for_other_code(repo):
    root = _project(repo)
    [result] = mc.check(
        root,
        source="pkg/gate.py",
        tests=["tests/test_gate.py"],
        guards=_guards(("always yes", 'return "yes"', 'return "maybe"')),
    )
    assert result.status == mc.KILLED


def test_red_baseline_is_refused(repo):
    root = _project(repo, tests=GATE_TESTS + "\n\ndef test_red():\n    assert False\n")
    with pytest.raises(mc.UsageError, match="baseline"):
        mc.check(
            root,
            source="pkg/gate.py",
            tests=["tests/test_gate.py"],
            guards=_guards(("nobody is refused", NOBODY, "")),
        )


def test_tests_that_never_load_the_copy_are_refused_by_the_sanity_step(repo, tmp_path):
    # The test loads the module from the REAL repo by absolute path, so a removal in
    # the scratch copy can never reach it and every guard would look SURVIVED.
    real = tmp_path / "repo" / "pkg" / "gate.py"
    sneaky = (
        "import importlib.util\n\n"
        f"_spec = importlib.util.spec_from_file_location('real_gate', {str(real)!r})\n"
        "_gate = importlib.util.module_from_spec(_spec)\n"
        "_spec.loader.exec_module(_gate)\n\n\n"
        "def test_someone_gets_in():\n"
        "    assert _gate.open_door('ann', 3) == 'yes'\n"
    )
    root = _project(repo, tests=sneaky)
    with pytest.raises(mc.UsageError, match="can't see its own mutations"):
        mc.check(
            root,
            source="pkg/gate.py",
            tests=["tests/test_gate.py"],
            guards=_guards(("always yes", 'return "yes"', 'return "maybe"')),
        )


def test_guard_text_must_appear_exactly_once(repo):
    root = _project(repo)
    with pytest.raises(mc.UsageError, match="not found"):
        mc.check(root, source="pkg/gate.py", tests=["tests/test_gate.py"],
                 guards=_guards(("missing", "if nobody_home:", "")))
    with pytest.raises(mc.UsageError, match="more than once"):
        mc.check(root, source="pkg/gate.py", tests=["tests/test_gate.py"],
                 guards=_guards(("twice", "return ", "")))


def test_cli_prints_each_guard_and_the_summary_line(repo):
    root = _project(repo)
    out = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "mutation" / "mutation_check.py"),
         "--root", str(root), "--source", "pkg/gate.py", "--test-file", "tests/test_gate.py",
         "--guard", NOBODY, "--guard", AGE],
        capture_output=True, text=True,
    )
    assert out.returncode == 1, out.stderr
    assert "KILLED" in out.stdout and "SURVIVED" in out.stdout
    assert "1 killed, 1 survived" in out.stdout


# The guard list (tools/mutation/guards.yaml) and which of it a pull request runs.

LIST = """
targets:
  - name: gate
    source: pkg/gate.py
    tests: [tests/test_gate.py]
    guards:
      - name: nobody is refused
        find: |-
          if not who:
                  raise PermissionError("nobody")
  - name: other
    source: pkg/other.py
    tests: [tests/test_other.py]
    guards:
      - name: other guard
        find: x
retired:
  - name: old guard
    reason: the code it guarded was deleted in PR 1
"""


def test_list_loads_targets_and_guards():
    targets = mc.load_list(LIST)
    assert [t.name for t in targets] == ["gate", "other"]
    assert targets[0].guards[0].find == 'if not who:\n        raise PermissionError("nobody")'
    assert targets[0].guards[0].replace == ""


def test_list_refuses_a_guard_without_a_name_or_find():
    with pytest.raises(mc.UsageError):
        mc.load_list("targets:\n  - name: t\n    source: a.py\n    tests: [b.py]\n"
                      "    guards:\n      - find: x\n")
    with pytest.raises(mc.UsageError):
        mc.load_list("targets:\n  - name: t\n    source: a.py\n    tests: [b.py]\n"
                     "    guards:\n      - name: g\n")


def test_a_pull_request_runs_only_the_targets_whose_files_it_changed():
    targets = mc.load_list(LIST)
    assert mc.select(targets, ["pkg/gate.py"]) == [targets[0]]
    assert mc.select(targets, ["tests/test_other.py"]) == [targets[1]]
    assert mc.select(targets, ["README.md", "web/src/a.tsx"]) == []
    # The checker or the list itself changing re-proves everything.
    assert mc.select(targets, ["tools/mutation/guards.yaml"]) == targets
    assert mc.select(targets, ["tools/mutation/mutation_check.py"]) == targets


def test_list_only_grows_a_guard_on_main_must_stay_listed_or_be_retired():
    main = LIST
    assert mc.shrink_problems(main, LIST) == []
    dropped = LIST.replace("      - name: other guard\n        find: x\n", "")
    assert any("other guard" in p for p in mc.shrink_problems(main, dropped))
    retired = dropped + "  - name: other guard\n    reason: code removed in PR 2\n"
    assert mc.shrink_problems(main, retired) == []
    assert mc.shrink_problems(None, LIST) == []


def test_real_list_loads_and_has_not_shrunk_from_main():
    text = (ROOT / "tools" / "mutation" / "guards.yaml").read_text()
    targets = mc.load_list(text)
    assert targets, "guards.yaml lists no targets"
    for t in targets:
        assert (ROOT / t.source).is_file(), t.source
        for test in t.tests:
            assert (ROOT / test).is_file(), test
        for g in t.guards:
            assert (ROOT / t.source).read_text().count(g.find) == 1, (t.name, g.name)
    main = subprocess.run(["git", "show", "origin/main:tools/mutation/guards.yaml"],
                          cwd=ROOT, capture_output=True, text=True)
    assert mc.shrink_problems(main.stdout if main.returncode == 0 else None, text) == []
