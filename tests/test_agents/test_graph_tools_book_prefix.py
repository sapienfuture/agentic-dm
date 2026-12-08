"""The DM agent's graph tools scope to a book the way the retriever does.

`CanonRetriever` scopes with `book + ":"`. The tools passed the bare slug into
the same "starts with" query, so a session in book `pytestbk` resolved names
from book `pytestbkx` too. And `expand` never checked that its starting entity
was in the session's book at all. Against the real test database.
"""

import pytest

from backend.agents.graph_tools import call, expand, resolve
from backend.core.database import neo4j_session

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("two_books")]

BOOK, OTHER = "pytestbk", "pytestbkx"
ALIAS = "Pytestgate"


@pytest.fixture
def two_books():
    def clean(s):
        for prefix in (f"{BOOK}:", f"{OTHER}:"):
            s.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n", {"p": prefix}).consume()
        s.run("MATCH (a:Alias {name:$a}) DETACH DELETE a", {"a": ALIAS}).consume()

    with neo4j_session() as session:
        clean(session)
        session.run(
            "CREATE (mine:Entity:LOCATION {id:$mine, plane:'canon', name:'Pytestgate'}) "
            "CREATE (theirs:Entity:LOCATION {id:$theirs, plane:'canon', name:'Pytestgate'}) "
            "CREATE (inn:Entity:LOCATION {id:$inn, plane:'canon', name:'Pytest Inn'}) "
            "CREATE (a:Alias {name:$a, normalized:toLower($a), display_name:$a}) "
            "CREATE (a)-[:ALIAS_OF {plane:'canon'}]->(mine) "
            "CREATE (a)-[:ALIAS_OF {plane:'canon'}]->(theirs) "
            "CREATE (theirs)-[:NEAR {plane:'canon', status:'accepted'}]->(inn)",
            {"mine": f"{BOOK}:gate", "theirs": f"{OTHER}:gate", "inn": f"{BOOK}:inn", "a": ALIAS},
        ).consume()
        yield
        clean(session)


def test_resolve_does_not_reach_a_book_whose_slug_starts_with_the_sessions():
    ids = [row["entity_id"] for row in resolve(ALIAS, book=BOOK).rows]
    assert ids == [f"{BOOK}:gate"]


def test_resolve_through_call_keeps_the_sessions_book():
    ids = [row["entity_id"] for row in call("resolve", {"name": ALIAS}, book=BOOK).rows]
    assert ids == [f"{BOOK}:gate"]


def test_expand_refuses_a_starting_entity_from_another_book():
    assert expand(f"{OTHER}:gate", book=BOOK).rows == ()
    assert call("expand", {"entity_id": f"{OTHER}:gate"}, book=BOOK).rows == ()


def test_expand_in_its_own_book_still_runs_and_drops_the_far_end():
    assert expand(f"{OTHER}:gate", book=OTHER).rows == ()
    assert [r["other_id"] for r in expand(f"{OTHER}:gate").rows] == [f"{BOOK}:inn"]
