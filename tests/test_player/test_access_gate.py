"""The four access questions, asked in one place, pinned to today's answers.

Two ideas of "the DM" stay separate on purpose (Seth, 2026-12-08): the table's
OWNER may change it, and the DM CHAIR (the owner, unseated) gets the DM view. They
disagree for an owner who sat down as a player: still writes, sees the player view.
"""

from __future__ import annotations

import pytest

from backend.campaign import access, ownership, roles, store
from backend.campaign.model import Campaign
from backend.core.database import neo4j_session

pytestmark = pytest.mark.neo4j

OWNED = "pytest-gate-owned"
UNOWNED = "pytest-gate-unowned"
RULEBOOK = "pytest-gate-rules"
SECRET = "pytest-gate:secret"
SHOWN = "pytest-gate:shown"
RULE_SECTION = f"{RULEBOOK}:grapple"


def _clean(session) -> None:
    for slug in (OWNED, UNOWNED):
        session.run("MATCH (c:Campaign {slug:$s}) OPTIONAL MATCH (p:Player {campaign:$s}) "
                    "DETACH DELETE c, p", {"s": slug}).consume()
    session.run("MATCH (n) WHERE n.id STARTS WITH 'pytest-gate' DETACH DELETE n").consume()


@pytest.fixture
def tables():
    with neo4j_session() as session:
        _clean(session)
        for slug in (OWNED, UNOWNED):
            session.execute_write(
                lambda tx, s=slug: store.create(tx, Campaign(slug=s, name=s, books=())))
        session.execute_write(lambda tx: ownership.claim(tx, OWNED, "ana"))
        session.execute_write(lambda tx: roles.seat(tx, slug=OWNED, reader="ben", role="player"))
        session.run(
            """
            CREATE (:Entity {id:$secret, name:'Secret', plane:'canon'})
            CREATE (shown:Entity {id:$shown, name:'Shown', plane:'canon'})
            CREATE (:Book {slug:$rb, id:$rb, plane:'canon', reference:true})
            CREATE (:Section {id:$rule, heading:'Grapple', plane:'canon'})
            WITH shown MATCH (c:Campaign {slug:$owned}) CREATE (c)-[:REVEALED]->(shown)
            """,
            {"secret": SECRET, "shown": SHOWN, "rb": RULEBOOK, "rule": RULE_SECTION,
             "owned": OWNED},
        ).consume()
        yield session
        _clean(session)


def _ask(session, question, **kw):
    return session.execute_read(lambda tx: question(tx, **kw))


@pytest.mark.parametrize("reader, expected", [
    ("", True),       # nobody identified: the local one-person game
    ("ana", True),    # the owner, unseated
    ("ben", False),   # seated as a player
    ("cy", False),    # a stranger
])
def test_the_dm_chair(tables, reader, expected):
    assert _ask(tables, access.is_dm_chair, slug=OWNED, reader=reader) is expected


def test_an_owner_who_sits_as_a_player_leaves_the_chair_but_still_writes(tables):
    tables.execute_write(lambda tx: roles.seat(tx, slug=OWNED, reader="ana", role="player"))
    assert _ask(tables, access.is_dm_chair, slug=OWNED, reader="ana") is False
    assert _ask(tables, access.may_write, slug=OWNED, reader="ana") is True


@pytest.mark.parametrize("slug, reader, expected", [
    (OWNED, "", True),      # nobody identified
    (OWNED, "ana", True),   # the owner
    (OWNED, "ben", False),  # seated, but not the owner
    (OWNED, "cy", False),
    (UNOWNED, "cy", True),  # unowned is open: the first write claims it
])
def test_who_may_write(tables, slug, reader, expected):
    assert _ask(tables, access.may_write, slug=slug, reader=reader) is expected


@pytest.mark.parametrize("slug, reader, expected", [
    (UNOWNED, "cy", True),
    (UNOWNED, "", False),   # nobody to record
    (OWNED, "cy", False),
    (OWNED, "ana", False),  # already hers
])
def test_who_may_claim(tables, slug, reader, expected):
    assert _ask(tables, access.may_claim, slug=slug, reader=reader) is expected


@pytest.mark.parametrize("reader, target, expected", [
    ("ana", SECRET, True),   # the DM chair reads everything
    ("ben", SECRET, False),  # default deny
    ("ben", SHOWN, True),    # revealed to the table
    ("ben", RULE_SECTION, True),     # a rulebook is public
])
def test_who_may_read(tables, reader, target, expected):
    assert _ask(tables, access.may_read, slug=OWNED, reader=reader, target=target) is expected


def test_plumbing_is_defined_once():
    from backend.player import reader

    assert reader.PLUMBING is access.PLUMBING
