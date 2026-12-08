"""The exceptions table in CONSTRAINTS.md and the AGENTS.md word budget."""

from datetime import date

import guard_docs

HEAD = "| What | Where | Owner | Expires | Reason |\n|---|---|---|---|---|\n"
TODAY = date(2026, 12, 8)


def table(*rows):
    return "# C\n\n## Exceptions\n\n" + HEAD + "".join(rows) + "\n## Next\n"


def test_valid_row_passes():
    assert (
        guard_docs.exception_problems(table("| a | b.py | seth | 2027-01-01 | because |\n"), TODAY)
        == []
    )


def test_expired_row_fails():
    p = guard_docs.exception_problems(table("| a | b.py | seth | 2026-12-07 | because |\n"), TODAY)
    assert any("expired" in x for x in p)


def test_expiry_today_is_still_valid():
    assert (
        guard_docs.exception_problems(table("| a | b.py | seth | 2026-12-08 | r |\n"), TODAY) == []
    )


def test_missing_owner_fails():
    assert guard_docs.exception_problems(table("| a | b.py |  | 2027-01-01 | r |\n"), TODAY)


def test_missing_or_bad_date_fails():
    assert guard_docs.exception_problems(table("| a | b.py | seth |  | r |\n"), TODAY)
    assert guard_docs.exception_problems(table("| a | b.py | seth | soon | r |\n"), TODAY)
    assert guard_docs.exception_problems(table("| a | b.py | seth | 2027-13-45 | r |\n"), TODAY)


def test_missing_section_or_wrong_header_fails():
    assert guard_docs.exception_problems("# C\n", TODAY)
    bad = "## Exceptions\n\n| What | Owner |\n|---|---|\n"
    assert guard_docs.exception_problems(bad, TODAY)


def test_empty_table_with_none_yet_passes():
    assert guard_docs.exception_problems(table("\nNone yet.\n"), TODAY) == []


def test_word_budget():
    assert guard_docs.budget_problems("w " * 685, 685) == []
    assert guard_docs.budget_problems("w " * 686, 685)
