"""The real repository against its baselines. Shrink-only: GUARDS_WRITE_BASELINE=1 rewrites them.

Seeded proof (a new offender fails, a stale entry fails) lives in test_ratchet_core.py;
these run the same machinery over the real tree, so "baselines match a fresh count".
"""

import pytest

import guard_comments
import guard_common as gc
import guard_complexity
import guard_docs
import guard_floor
import guard_size
import guard_vulture


def _check(kind, name, current):
    rel = f"tools/guards/baselines/{name}.json"
    problems = gc.ratchet(kind, current, gc.ROOT / rel, lambda: gc.main_json(gc.ROOT, rel), name)
    assert problems == [], "\n".join(problems)


@pytest.mark.ci_only
def test_vulture_matches_baseline():
    _check("list", "vulture", guard_vulture.findings(gc.ROOT))


def test_complexity_matches_baseline():
    _check("list", "complexity", guard_complexity.findings(gc.ROOT))


def test_size_of_files_matches_baseline():
    _check("list", "size_files", guard_size.file_findings(gc.ROOT))


def test_size_of_functions_matches_baseline():
    _check("list", "size_functions", guard_size.function_findings(gc.ROOT))


def test_comment_share_matches_baseline():
    _check("shares", "comment_share", guard_comments.shares(gc.ROOT))


def test_floor_matches_baseline():
    _check("counts", "floor", guard_floor.counts(gc.ROOT))


def test_agents_md_stays_within_its_word_budget():
    text = (gc.ROOT / "AGENTS.md").read_text()
    assert guard_docs.budget_problems(text) == []


def test_exceptions_table_has_owners_and_no_expired_rows():
    text = (gc.ROOT / "CONSTRAINTS.md").read_text()
    assert guard_docs.exception_problems(text) == []
