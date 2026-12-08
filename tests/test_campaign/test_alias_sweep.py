"""Campaign delete removes only the aliases its own entities answered to.

The sweep used to take every campaign-plane alias with no `ALIAS_OF` left, anywhere
in the graph. A canon alias that lost its canon edge in a chapter re-write while
wrongly tagged with the campaign plane would then go with whichever campaign was
deleted next. It now takes only names this campaign's entities used, collected
before they are deleted, the way the book writer sweeps.
"""

from __future__ import annotations

import pytest

from backend.campaign import store
from backend.campaign.model import CAMPAIGN_PLANE, Campaign
from backend.core.database import neo4j_session

pytestmark = pytest.mark.neo4j

SLUG = "pytest-sweep"
OWN = "Pytest Sweep Own"
STRAY = "Pytest Sweep Stray"
SHARED = "Pytest Sweep Shared"


def _clean(session) -> None:
    session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n",
                {"p": f"hb:{SLUG}:"}).consume()
    session.run("MATCH (c:Campaign {slug:$s}) DETACH DELETE c", {"s": SLUG}).consume()
    session.run("MATCH (a:Alias) WHERE a.name IN $n DETACH DELETE a",
                {"n": [OWN, STRAY, SHARED]}).consume()
    session.run("MATCH (e:Entity {id:'pytest-sweep-canon:x'}) DETACH DELETE e").consume()


@pytest.fixture
def table():
    with neo4j_session() as session:
        _clean(session)
        session.execute_write(lambda tx: store.create(tx, Campaign(slug=SLUG, name="S", books=())))
        session.run(
            """
            CREATE (e:Entity:NPC {id:$id, name:$own, plane:$plane, campaign:$slug})
            CREATE (:Alias {name:$own, normalized:toLower($own), plane:$plane})-[:ALIAS_OF]->(e)
            CREATE (:Alias {name:$stray, normalized:toLower($stray), plane:$plane})
            CREATE (c:Entity:NPC {id:'pytest-sweep-canon:x', name:$shared, plane:'canon'})
            CREATE (s:Alias {name:$shared, normalized:toLower($shared), plane:'canon'})
            CREATE (s)-[:ALIAS_OF]->(e)
            """,
            {"id": f"hb:{SLUG}:own", "own": OWN, "stray": STRAY, "shared": SHARED,
             "plane": CAMPAIGN_PLANE, "slug": SLUG},
        ).consume()
        yield session
        _clean(session)


def _exists(session, name: str) -> bool:
    return session.run("MATCH (a:Alias {name:$n}) RETURN count(a) AS c",
                       {"n": name}).single()["c"] == 1


def test_its_own_orphaned_alias_goes(table):
    table.execute_write(lambda tx: store.delete_campaign(tx, SLUG))
    assert not _exists(table, OWN)


def test_an_orphan_it_never_used_stays(table):
    """A campaign-tagged alias with no edges that this campaign never pointed at."""
    table.execute_write(lambda tx: store.delete_campaign(tx, SLUG))
    assert _exists(table, STRAY)


def test_a_canon_alias_it_reused_stays_even_when_orphaned(table):
    table.execute_write(lambda tx: store.delete_campaign(tx, SLUG))
    assert _exists(table, SHARED)
