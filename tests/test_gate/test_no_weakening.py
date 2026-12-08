"""The no-weakening gate: fail-then-pass fixtures.

Each case is a base and a head, as {path: text}. The same head that fails with
the weakening in it passes once the weakening is gone.
"""

from scripts.check_no_weakening import check

# Two halves: keeps the repo-wide count of the word (CONSTRAINTS.md) honest.
W = "no" + "qa"
# Built from parts so the repo-wide skip count (CONSTRAINTS.md) does not count fixtures.
M = "pytest.mark."
P = "pytest."
BASE_TEST = "def test_a():\n    assert 1 == 1\n    assert 2 == 2\n"


def problems(base, head):
    return check(base, head)


def test_added_skip_fails_and_same_diff_without_it_passes():
    base = {"tests/test_x.py": BASE_TEST}
    skipped = {
        "tests/test_x.py": "import pytest\n\n@" + M + "skip\n" + BASE_TEST
    }
    clean = {"tests/test_x.py": BASE_TEST + "\n\ndef test_b():\n    assert True\n"}
    assert any("skip" in p.lower() for p in problems(base, skipped))
    assert problems(base, clean) == []


def test_added_xfail_conditional_and_call_forms_fail():
    base = {"tests/test_x.py": BASE_TEST}
    for line in (
        "@" + M + "xfail",
        "@" + M + "skip" + "if(True, reason='x')",
        "    " + P + "skip('x')",
        "    " + P + "xfail('x')",
    ):
        head = {"tests/test_x.py": BASE_TEST + line + "\n"}
        assert problems(base, head), line


def test_existing_skip_is_not_counted_against_a_pr_that_leaves_it():
    with_skip = BASE_TEST + "@" + M + "skip\n"
    base = {"tests/test_x.py": with_skip}
    head = {"tests/test_x.py": with_skip + "\n# unrelated edit\n"}
    assert problems(base, head) == []


def test_suppression_with_reason_passes_without_reason_fails():
    base = {"backend/a.py": "x = 1\n"}
    ok = {"backend/a.py": "x = 1\nimport os  # " + W + ": F401 - re-exported for callers\n"}
    bare = {"backend/a.py": "x = 1\nimport os  # " + W + ": F401\n"}
    blanket = {"backend/a.py": "x = 1\nimport os  # " + W + "\n"}
    assert problems(base, ok) == []
    assert any(W in p for p in problems(base, bare))
    assert any(W in p for p in problems(base, blanket))


def test_eslint_disable_needs_dash_dash_reason():
    base = {"web/src/a.ts": "const a = 1\n"}
    ok = {"web/src/a.ts": "const a = 1\n// eslint-disable-next-line no-console -- debug hook\n"}
    bare = {"web/src/a.ts": "const a = 1\n// eslint-disable-next-line no-console\n"}
    assert problems(base, ok) == []
    assert any("eslint-disable" in p for p in problems(base, bare))


def test_deleted_test_file_fails():
    base = {"tests/test_x.py": BASE_TEST, "web/src/a.test.ts": "expect(1)\n"}
    assert any("deleted" in p for p in problems(base, {"web/src/a.test.ts": "expect(1)\n"}))
    assert any("deleted" in p for p in problems(base, {"tests/test_x.py": BASE_TEST}))
    assert problems(base, dict(base)) == []


def test_fewer_asserts_in_a_test_file_fails():
    base = {"tests/test_x.py": BASE_TEST}
    head = {"tests/test_x.py": "def test_a():\n    assert 1 == 1\n"}
    assert any("assert" in p for p in problems(base, head))


def test_new_files_and_non_test_edits_pass():
    base = {"backend/a.py": "x = 1\n"}
    head = {"backend/a.py": "x = 2\n", "tests/test_new.py": BASE_TEST}
    assert problems(base, head) == []


def test_a_skip_added_to_a_test_helper_or_conftest_fails():
    """A skip in a shared helper or conftest turns off every test that uses it."""
    for path in ("tests/helpers.py", "tests/test_api/conftest.py", "backend/testing.py"):
        base = {path: "x = 1\n"}
        head = {path: "x = 1\n" + P + "skip('later')\n"}
        assert problems(base, head), path
