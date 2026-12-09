"""Shared fixtures. Neo4j-backed tests run against their OWN database.

THE SUITE USED TO WRITE TO THE DEVELOPMENT ONE, beside a real table's
campaign. Its fixtures clean up by hand-written id prefix -- `hb:<slug>:`,
`pytest:` -- and two of them got it wrong: one deleted a campaign by prefix
while its mentions are keyed on `campaign`, another created a mention with no
id at all for a prefix delete to find. 573 orphaned nodes accumulated next to
material nobody can regenerate, and the only reason it was noticed is that a
graph view drew them.

Prefix discipline is the wrong layer to solve that at. Every fixture has to get
it right forever, and the cost of one getting it wrong is the DM's campaign.
This points the whole suite somewhere else instead, so a wrong prefix destroys
a throwaway.

A SECOND INSTANCE RATHER THAN A SECOND DATABASE, because this is Neo4j
Community and multi-database is an Enterprise feature. `docker compose up -d
neo4j-test` starts it on 7688.

SET BEFORE ANY BACKEND IMPORT. `settings` is a module-level singleton that
reads the environment once, so the override has to happen above the imports
rather than in a fixture -- which is why this file has a statement before its
imports and a lint suppression to allow it.
"""

#: A FIXTURE'S LAST WRITE MUST BE CONSUMED.
#:
#: `session.run(...)` is auto-commit, and the transaction does not commit until
#: the result is consumed or another query runs on that session. A fixture that
#: holds its session open across the test (`yield session`) and ends on a bare
#: `.run()` therefore leaves the write uncommitted -- and code under test that
#: opens its OWN session reads a snapshot without it. That is the whole of the
#: flake that hit four tests: not a missing bookmark between sessions, which is
#: what it was first diagnosed as, but a transaction that had not committed yet.
#:
#: So: end a fixture's writes with `.consume()`, as `tests/test_graph` already
#: does throughout. Writes inside a closed `with neo4j_session()` block are safe
#: (close commits), `execute_write` is safe, and any bare run followed by
#: another query on the same session is safe -- the exposed shape is precisely
#: the LAST bare run on a still-open session.

import os

#: The test instance, unless the environment already names one. Overridable so
#: CI can point somewhere else without editing this file.
os.environ.setdefault("NEO4J_URI", "bolt://localhost:7688")

import pytest  # noqa: E402

from backend.api import auth  # noqa: E402
from backend.core.config import settings  # noqa: E402
from backend.core.database import neo4j_session  # noqa: E402

TEST_ID_PREFIX = "pytest:"

#: What a database has to NOT contain for this suite to write to it. A campaign
#: that is not a test's is somebody's game.
_DEV_URI = "bolt://localhost:7687"


@pytest.fixture(autouse=True)
def _no_test_reaches_a_model(monkeypatch):
    """Every text call in the suite goes to the stand-in Claude, never a provider."""
    from backend.model import fake

    monkeypatch.setattr(settings, "model_auth", "fake")
    fake.reset()


@pytest.fixture(autouse=True)
def _accounts_do_not_leak_between_tests(monkeypatch):
    """Reset the account cache before EVERY test in the repository.

    AT THE ROOT BECAUSE THE STATE IS PROCESS-WIDE. This lived in
    `tests/test_api/conftest.py`, which is directory-scoped, while the globals
    it resets belong to one imported module and outlive any directory -- so a
    neo4j-marked test under `tests/test_api/` could set them and every test
    collected afterwards, anywhere in the suite, inherited a closed gate. CI
    runs the whole suite in one process against a real Neo4j, which is exactly
    the arrangement that makes that reachable.

    `auth._ACCOUNTS_EXIST` IS A MODULE GLOBAL, SET BY ANY TEST THAT CREATES AN
    ACCOUNT -- and once set, it stays set for the rest of the pytest process,
    not just the test that set it. Without this, `test_access.py`'s account
    tests running before `test_auth.py`'s `open_` fixture would leave the gate
    closed, and `test_no_tokens_means_no_gate` -- the tripwire proving every
    `/api` route refuses an anonymous caller when nothing is configured --
    would fail depending on run order alone. A flaky security tripwire is
    worse than the bug it exists to catch.

    `_PRIMED` IS RESET ALONGSIDE IT, AND FOR THE SAME REASON. `gated()` reprimes
    itself from the graph whenever `_PRIMED` is `False`, which is exactly what
    lets a boot race against Neo4j heal once the graph answers -- but it means
    an unprimed flag left over from a previous test would make THIS test's
    `gated()` call perform a real read against the test database and overwrite
    whatever `_ACCOUNTS_EXIST` this test just set, independent of run order.
    Pinning `_PRIMED` to `True` here says "the cache is already known good" so
    tests that set `_ACCOUNTS_EXIST` by hand are trusted rather than raced by
    a live query. A test of the priming/retry behaviour itself overrides this
    back to `False` on purpose -- see `tests/test_api/test_access.py`.

    `_PRIME_FAILED` TOO, because it is the flag that FAILS CLOSED: left `True`
    by a test that faked an outage, every later test's `gated()` would answer
    `True` regardless of what that test configured, and the whole suite would
    401 for a reason nothing in it mentions.
    """
    monkeypatch.setattr(auth, "_ACCOUNTS_EXIST", False)
    monkeypatch.setattr(auth, "_PRIMED", True)
    monkeypatch.setattr(auth, "_PRIME_FAILED", False)


@pytest.fixture(scope="session", autouse=True)
def _refuse_to_run_against_real_material():
    """Stop the suite before it writes, if it is pointed somewhere with a game in it.

    THE BELT TO THE COMPOSE FILE'S BRACES. Pointing the suite at a test
    instance is configuration and configuration drifts -- a stale `.env`, a
    shell that exports `NEO4J_URI`, a CI runner with its own idea. This checks
    the thing that actually matters at the moment it matters: whether the
    database about to be written to holds a campaign nobody can regenerate.

    Names what it found and how to fix it, because a refusal a reader cannot
    act on is just a broken suite.
    """
    try:
        with neo4j_session() as session:
            # BOOKS TOO, NOT ONLY CAMPAIGNS. A database holding both ingested
            # books and no campaign passed this guard -- the canon-only
            # default -- and the suite would then write `pytest:` nodes into it
            # and run global sweeps like the orphan-alias delete in
            # `test_retrieval_overlay`. Re-ingesting a book is hours of model
            # time; the guard should refuse for that too.
            live = [
                f"campaign {row['slug']}"
                for row in session.run(
                    "MATCH (c:Campaign) RETURN c.slug AS slug ORDER BY c.slug"
                )
                if row["slug"] and not row["slug"].startswith("pytest")
            ] + [
                f"book {row['slug']}"
                for row in session.run(
                    "MATCH (b:Book) RETURN b.slug AS slug ORDER BY b.slug"
                )
                if row["slug"] and not row["slug"].startswith("pytest")
            ]
    except Exception:
        # No database at all is the Neo4j-marked tests' own problem to report;
        # this guard has nothing to say about it.
        return
    if live:
        pytest.exit(
            f"refusing to run: {settings.neo4j_uri} holds real material "
            f"({', '.join(live)}). The suite writes and deletes by id prefix, and "
            "one wrong prefix takes a table's campaign or a re-ingest with it.\n"
            "  Start the test instance:  docker compose up -d neo4j-test\n"
            "  Or point elsewhere:       NEO4J_URI=bolt://host:port uv run pytest",
            returncode=1,
        )


#: Fixtures that hand a test a live database. A test using one cannot run
#: without Neo4j, whatever anybody remembered to write above it.
_LIVE_FIXTURES = frozenset({"graph", "table", "overlaid", "linked", "chat_store"})


def _mark_the_neo4j_tests(items) -> None:
    """Mark every test that touches a live database, by what it asks for.

    `pyproject.toml` advertises `deselect with -m 'not neo4j'` and one file's
    docstring claims the suite deselects by default. NEITHER WAS TRUE: there is
    no `addopts`, and twelve files opening live sessions carried no marker at
    all -- so a contributor without Docker who ran the documented command got a
    wall of `ServiceUnavailable` instead of a smaller suite.

    Derived from the fixtures a test requests rather than hand-written, because
    a hand-written marker is a thing to forget and this contract has already
    rotted once.

    IT COVERS THE SHARED FIXTURES AND NOT EVERY CASE. A module whose own
    fixture builds something that reaches the graph -- `test_combat_manager`
    constructs a `CombatManager` -- is invisible to a name check and marks
    itself with `pytestmark`. The proof either way is running
    `NEO4J_URI=bolt://localhost:9999 uv run pytest -m 'not neo4j'`, which is how
    the eleven this missed were found.
    """
    for item in items:
        if item.get_closest_marker("neo4j"):
            continue
        if _LIVE_FIXTURES & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.neo4j)


def _deselect_speech_local(config, items):
    """Leave the real speech model out unless RUN_SPEECH_LOCAL=1 (Seth's Mac; CI never sets it)."""
    if os.environ.get("RUN_SPEECH_LOCAL") == "1":
        return
    gone = [item for item in items if "speech_local" in item.keywords]
    if gone:
        config.hook.pytest_deselected(items=gone)
        items[:] = [item for item in items if item not in gone]


def _has_no_corpus(item, canon_loaded: bool) -> bool:
    """A `private_books` test loads the owner's PDFs itself, so it needs them, not canon."""
    if item.get_closest_marker("private_books"):
        from pathlib import Path

        from backend.system.thirteenth_age import RULE_DOCUMENTS

        books = Path("data/books/13th-age-2e")
        return not all((books / d.filename).exists() for d in RULE_DOCUMENTS.values())
    return not canon_loaded


def _collection_checks(config, items):
    """Skip the corpus tests when there is no corpus to read.

    THEY WERE PASSING BY ACCIDENT. The suite ran against the development
    database, so tests named `TestTheRealBook` and `TestTheLabelsPointAtReal
    Sections` found a real book and real sections without ever saying they
    needed one. Pointed at an empty instance, twenty-six of them failed on
    `assert count > 0` -- which is not a regression, it is the dependency
    becoming visible.

    A SKIP RATHER THAN A FIXTURE THAT SEEDS ONE. What these assert is that the
    INGESTED book says what it says: Strahd named twice in one section, two
    corrected questions no longer pointing at dream pastries. A fixture could
    only seed a fake book, and then they would be testing the fixture.

    They only ever read, so pointing them at a populated database is safe --
    which is what makes the skip the right shape rather than a loss.
    """
    _mark_the_neo4j_tests(items)
    _deselect_speech_local(config, items)
    if not any(item.get_closest_marker("corpus") for item in items):
        return
    try:
        with neo4j_session() as session:
            loaded = session.run(
                "MATCH (s:Section {plane:'canon'}) RETURN count(s) AS n"
            ).single()["n"]
    except Exception:
        loaded = 0
    skip = pytest.mark.skip(
        reason=f"no canon in {settings.neo4j_uri}, or the private PDFs are not in "
        "data/books/; these read an ingested book"
    )
    for item in items:
        if item.get_closest_marker("corpus") and _has_no_corpus(item, bool(loaded)):
            item.add_marker(skip)


@pytest.hookimpl(wrapper=True)
def pytest_collection_modifyitems(config, items):
    """Run the checks first, so the CI shard report snapshots the collection after them."""
    _collection_checks(config, items)
    return (yield)


@pytest.fixture
def graph():
    """Yield a Neo4j session; delete every node this test created on teardown.

    Nodes are identified by an id starting with TEST_ID_PREFIX. That is still
    the rule, and it is no longer the only thing standing between a mistake and
    somebody's campaign.
    """
    with neo4j_session() as session:
        session.run(
            "MATCH (n:Entity) WHERE n.id STARTS WITH $p DETACH DELETE n",
            {"p": TEST_ID_PREFIX},
        ).consume()
        yield session
        session.run(
            "MATCH (n:Entity) WHERE n.id STARTS WITH $p DETACH DELETE n",
            {"p": TEST_ID_PREFIX},
        ).consume()
