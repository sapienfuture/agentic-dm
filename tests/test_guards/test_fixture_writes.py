"""A fixture's last Neo4j write is saved before the test that uses it starts."""

import subprocess
from pathlib import Path

from guard_fixture_writes import scan, suite_files, unsaved_handovers

ROOT = Path(__file__).resolve().parents[2]

UNSAVED = '''
import pytest

@pytest.fixture
def made(session):
    session.run("CREATE (:Thing)")
    yield session
'''


def test_a_fixture_yielding_right_after_a_bare_run_is_found():
    assert unsaved_handovers(UNSAVED) == ["made"]


def test_returning_right_after_a_bare_run_is_found_too():
    source = UNSAVED.replace("yield session", "return session")
    assert unsaved_handovers(source) == ["made"]


def test_a_consumed_write_is_saved_and_passes():
    assert unsaved_handovers(UNSAVED.replace('Thing)")', 'Thing)").consume()')) == []


def test_a_bare_run_followed_by_more_work_on_the_session_passes():
    source = UNSAVED.replace(
        "    yield session", '    session.run("MATCH (n) RETURN n").consume()\n    yield session'
    )
    assert unsaved_handovers(source) == []


def test_a_bare_run_ending_a_loop_before_the_yield_is_found():
    source = UNSAVED.replace(
        '    session.run("CREATE (:Thing)")',
        '    for n in range(3):\n        session.run("CREATE (:Thing {n:$n})", {"n": n})',
    )
    assert unsaved_handovers(source) == ["made"]


def test_a_write_saved_by_closing_its_session_passes():
    source = UNSAVED.replace(
        '    session.run("CREATE (:Thing)")',
        '    with neo4j_session() as s:\n        s.run("CREATE (:Thing)")',
    )
    assert unsaved_handovers(source) == []


def test_a_plain_function_is_not_a_fixture():
    assert unsaved_handovers(UNSAVED.replace("@pytest.fixture\n", "")) == []


def test_a_fixture_with_arguments_is_still_a_fixture():
    source = UNSAVED.replace("@pytest.fixture", "@pytest.fixture(scope='module')")
    assert unsaved_handovers(source) == ["made"]


def test_no_fixture_in_this_repository_hands_over_an_unsaved_write():
    assert scan(suite_files()) == []


def test_the_check_runs_as_a_script_and_exits_zero_on_a_clean_tree():
    assert subprocess.run(
        ["python3", "tools/guards/guard_fixture_writes.py"], cwd=ROOT
    ).returncode == 0
