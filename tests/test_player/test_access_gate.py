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


def test_granted_text_reaches_revealed_and_rulebook_prose_only(tables):
    """The text search shares the rulebook clause; an unrevealed section stays out."""
    from backend.player.retrieval import GRANTED_TEXT

    tables.run(
        """
        MATCH (c:Campaign {slug:$owned})
        CREATE (c)-[:REVEALED]->(:Section {id:'pytest-gate:told', heading:'Told',
                                          text:'zzgate zzword', plane:'campaign'})
        CREATE (:Section {id:'pytest-gate:hidden', heading:'Hidden', text:'zzgate zzword',
                          plane:'canon'})
        WITH 1 AS one MATCH (r:Section {id:$rule}) SET r.text = 'zzgate zzword'
        """,
        {"owned": OWNED, "rule": RULE_SECTION},
    ).consume()
    rows = tables.run(GRANTED_TEXT, {"slug": OWNED, "terms": ["zzgate", "zzword"],
                                     "limit": 10})
    assert {r["section_id"] for r in rows} == {"pytest-gate:told", RULE_SECTION}


class TestTheRouteDoors:
    """`_for_player` and `guard`, the two doors that wrap the questions."""

    def _http(self, reader: str):
        from types import SimpleNamespace

        return SimpleNamespace(scope={"reader": reader})

    @pytest.mark.parametrize("reader, preview, expected", [
        ("", False, False),     # local game: the DM view
        ("ana", False, False),  # the owner, unseated
        ("ben", False, True),   # a seated player
        ("ana", True, True),    # the DM previewing the player view
    ])
    def test_which_view_a_request_gets(self, tables, reader, preview, expected):
        from backend.api.routes.table import _for_player

        assert _for_player(self._http(reader), OWNED, preview) is expected

    def test_guard_returns_the_owner_and_claims_an_unowned_table(self, tables):
        from backend.api.routes.homebrew import guard

        assert guard(self._http("ana"), OWNED) == "ana"
        assert guard(self._http(""), UNOWNED) == ""
        assert guard(self._http("cy"), UNOWNED) == "cy"
        assert guard(self._http("cy"), UNOWNED) == "cy"

    def test_guard_refuses_a_non_owner(self, tables):
        from fastapi import HTTPException

        from backend.api.routes.homebrew import guard

        with pytest.raises(HTTPException) as refused:
            guard(self._http("ben"), OWNED)
        assert refused.value.status_code == 403


def test_the_loser_of_a_claim_race_is_refused(tables, monkeypatch):
    """Two readers claim one unowned table at once: the first commit owns it, the other gets 403.

    Ana's claim is held open in its own transaction while Dan's request passes the
    read (the table still looks unowned) and then waits on Ana's lock.
    """
    import threading

    from fastapi import HTTPException

    from backend.api.routes.homebrew import guard
    from backend.core.database import get_neo4j_driver

    outcome: dict = {}
    dan_read_unowned = threading.Event()
    asked = access.may_claim

    def may_claim_then_signal(tx, **kw):  # a spy, not a mock: the real query still runs
        answer = asked(tx, **kw)
        if kw.get("reader") == "dan" and answer:
            dan_read_unowned.set()
        return answer

    monkeypatch.setattr(access, "may_claim", may_claim_then_signal)

    def dan() -> None:
        from types import SimpleNamespace

        try:
            outcome["owner"] = guard(SimpleNamespace(scope={"reader": "dan"}), UNOWNED)
        except HTTPException as refused:
            outcome["status"] = refused.status_code

    with get_neo4j_driver().session() as held:
        tx = held.begin_transaction()
        assert ownership.claim(tx, UNOWNED, "ana") == "ana"
        racer = threading.Thread(target=dan)
        racer.start()
        assert dan_read_unowned.wait(timeout=30)  # Dan saw "unowned" and now waits on the lock
        tx.commit()
        racer.join(timeout=30)
        assert not racer.is_alive()

    assert outcome == {"status": 403}
    assert _ask(tables, access.may_write, slug=UNOWNED, reader="dan") is False
    assert tables.execute_read(lambda tx: ownership.owner_of(tx, UNOWNED)) == "ana"
