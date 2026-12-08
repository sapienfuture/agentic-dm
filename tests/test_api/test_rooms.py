"""The reads the player's rooms are built on."""

import pytest
from fastapi.testclient import TestClient

from backend.api.main import app
from backend.campaign import roles
from backend.core.database import neo4j_session
from backend.player import reader

SLUG = "test-rooms-table"

#: Every id this file's tests mint, so the teardown below can delete them by
#: name rather than by prefix. `tests/conftest.py` opens by describing what
#: prefix-based cleanup already cost this codebase once -- 573 orphaned nodes
#: from fixtures that swept by a hand-written prefix and got it wrong -- and a
#: bare `e-` prefix is exactly that mistake again: nothing scopes it to this
#: file or this campaign, so it reaches any `:Entity` in a database CI shares
#: with every other test. Tasks 2 and 3 reuse the `table` fixture and will
#: mint ids of their own (seated players, items); add those ids to this list
#: in the file that mints them rather than widening the query.
#:
#: The inventory tests below add "wheel-lock key", "the DM's notebook",
#: "saltmarrow" (an NPC holder), and the party entity itself -- `give()`
#: matches both item and holder by `id` against an existing `:Entity`, so
#: each has to be minted before a test can hand it anywhere, and each is an
#: `:Entity` the campaign-owned sweep below never reaches on its own.
#:
#: `pytest-cos:strahd-von-zarovich` IS SHAPED LIKE A CANON ID AND IS NOT ONE.
#: `test_an_aliased_canon_shaped_id_still_shows_the_alias_as_the_name` below
#: needs an id minted from a name -- that is the whole thing it is about --
#: but `cos:strahd-von-zarovich` is a REAL node in a database holding two
#: published books, and this file's teardown deletes every id in this list by
#: name. A prefix nobody's canon uses keeps the shape (`<book>:<name-slug>`)
#: without putting the real Strahd one misconfigured NEO4J_URI away from a
#: DETACH DELETE.
MINTED_ENTITY_IDS = [
    "e-met", "e-unmet", "e-alias", "e-inv", "e-route", "e-face",
    "e-canon-plane", "e-yours-plane", "e-alias-amulet",
    "wheel-lock key", "the DM's notebook", "saltmarrow", "kira", "brannock",
    "pytest-cos:strahd-von-zarovich",
    f"hb:{SLUG}:the-party",
]

#: Pictures are `:Asset`, not `:Entity`, so the sweep above never reaches them
#: -- and an asset left behind is exactly the orphan `tests/conftest.py` opens
#: by describing.
MINTED_ASSET_IDS = ["asset:pytest-rooms-face", "asset:pytest-rooms-sketch"]


@pytest.fixture
def table():
    """A disposable campaign. CI runs against a fresh database, so a test that
    assumes p13-home exists is a test that never runs."""
    with neo4j_session() as s:
        s.run("MERGE (c:Campaign {slug:$slug}) SET c.name = 'Rooms Test'", {"slug": SLUG}).consume()
    yield SLUG
    with neo4j_session() as s:
        # `t` ONLY CATCHES WHAT WAS REVEALED -- an entity created to prove it is
        # NOT in the cast (an unmet NPC, an unrevealed anything) is by
        # definition never reached by a REVEALED edge, so a teardown that only
        # follows that edge leaves it behind. Found the hard way: the first
        # run of `test_the_cast_is_only_what_was_revealed` left `e-unmet`
        # orphaned, and the second run then failed on a uniqueness
        # constraint -- a fixture that only cleans up on the happy path is not
        # a fixture that cleans up. `MINTED_ENTITY_IDS` closes that gap by
        # naming exactly what to delete, instead of a prefix wide enough to
        # reach nodes this file never created.
        #
        # `sess` IS SCOPED THROUGH `HAS_SESSION`, NOT LISTED BY ID. A session's
        # id embeds a number `sessions.open_session` assigns from what already
        # exists (`NEXT_NUMBER`), so this file cannot know it ahead of time the
        # way it can name a hand-picked entity id. Reaching it by campaign
        # relationship instead means it dies with the campaign even though the
        # id was never enumerable -- and it must die: `DETACH DELETE c` alone
        # removes the `HAS_SESSION` edge but leaves the `:Session` node
        # itself, so the next test's `MERGE (s:Session {id:$id})` in
        # `sessions.OPEN` would rematch that stale node -- carrying whatever
        # `closed_at` the previous test left on it -- instead of creating a
        # fresh one.
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "OPTIONAL MATCH (c)-[:REVEALED]->(t) "
            "OPTIONAL MATCH (p:Player {campaign:$slug}) "
            "OPTIONAL MATCH (c)-[:HAS_SESSION]->(sess:Session) "
            "OPTIONAL MATCH (orphan:Entity) WHERE orphan.id IN $ids "
            "OPTIONAL MATCH (art:Asset) WHERE art.id IN $assets "
            "DETACH DELETE c, t, p, sess, orphan, art",
            {"slug": SLUG, "ids": MINTED_ENTITY_IDS,
             "assets": MINTED_ASSET_IDS},
        ).consume()


@pytest.mark.neo4j
def test_the_cast_is_only_what_was_revealed(table):
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "CREATE (met:Entity {id:'e-met', name:'Captain Saltmarrow', kind:'npc'}) "
            "CREATE (unmet:Entity {id:'e-unmet', name:'The Mysterious Patron', kind:'npc'}) "
            "CREATE (c)-[:REVEALED {at_session:'s3'}]->(met)",
            {"slug": SLUG},
        ).consume()
        found = reader.cast_for(s, slug=SLUG, reader="somebody")
    names = [row["name"] for row in found]
    assert "Captain Saltmarrow" in names
    assert "The Mysterious Patron" not in names, "an unrevealed entity is not cast"


@pytest.mark.neo4j
def test_the_cast_uses_the_name_the_table_learned(table):
    # The alias mechanic made visible: if you met somebody under a false name,
    # that is the name you get.
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "CREATE (e:Entity {id:'e-alias', name:'Strahd von Zarovich', kind:'npc'}) "
            "CREATE (c)-[:REVEALED {as_name:'the coachman', at_session:'s1'}]->(e)",
            {"slug": SLUG},
        ).consume()
        found = reader.cast_for(s, slug=SLUG, reader="somebody")
    row = next(r for r in found if r["id"] == "e-alias")
    assert row["name"] == "the coachman"
    # NARROWED TO WHAT IS ACTUALLY GUARANTEED. This asserted "the true name is
    # not in the payload at all" over `str(row)`, and passed only because the
    # fixture id is `e-alias`. On real data `CAST_PLAYER` returns `e.id`, and
    # canon ids are minted from names (`canon/spine.py` --
    # `cos:strahd-von-zarovich`), so the row DOES carry it. Under the
    # 2026-09-09 ruling that is not a leak this product defends against; see
    # `test_an_aliased_canon_shaped_id_still_shows_the_alias_as_the_name`
    # below for the guarantee actually made on an id shaped like a real one.
    assert "Strahd" not in row["name"], "the name field is the alias, never the true one"


@pytest.mark.neo4j
def test_the_cast_reports_plane_not_as_name(table):
    """Regression for the fix-round finding: the Cast room's provenance mark
    must read `plane` (where the FIGURE came from), never `as_name` (a
    property of the REVEALED edge -- what the DM chose to call the figure at
    reveal time). Keying the mark off `as_name` prints TABLE on a canon NPC
    met under a false name and BOOK on a homebrew one met under their own,
    and can never print YOURS at all.

    Both entities below carry the SAME `as_name`, so a regression back to
    deriving provenance from it would report the same plane for both instead
    of one of each.
    """
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "CREATE (canon:Entity {id:'e-canon-plane', name:'Ismark Kolyanovich', "
            "                      kind:'npc', plane:'canon'}) "
            "CREATE (yours:Entity {id:'e-yours-plane', name:'A contact you made up', "
            "                      kind:'npc', plane:'campaign'}) "
            "CREATE (c)-[:REVEALED {as_name:'the wanderer', at_session:'s1'}]->(canon) "
            "CREATE (c)-[:REVEALED {as_name:'the wanderer', at_session:'s1'}]->(yours)",
            {"slug": SLUG},
        ).consume()
        found = reader.cast_for(s, slug=SLUG, reader="somebody")
    by_id = {row["id"]: row for row in found}
    assert by_id["e-canon-plane"]["plane"] == "canon"
    assert by_id["e-yours-plane"]["plane"] == "campaign"


@pytest.mark.neo4j
def test_an_aliased_canon_shaped_id_still_shows_the_alias_as_the_name(table):
    """THE RULING (2026-09-09): an alias is a display convenience, not a
    secret. Canon ids are minted from names, the players own the book, and a
    player reading `cos:strahd-von-zarovich` out of a URL is not a threat
    this product defends against. What IS guaranteed -- and what this test
    holds -- is that every field the product renders as a NAME carries the
    name the table learned. The strict xfail that stood here asserted the
    stronger claim ("no trace of the true name anywhere in the payload"),
    which is exactly the secrecy the ruling declines: it is gone, and this
    is the regression test for the guarantee we actually make, on an id
    shaped the way real ones are.
    """
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "CREATE (e:Entity {id:'pytest-cos:strahd-von-zarovich', "
            "                  name:'Strahd von Zarovich', kind:'npc'}) "
            "CREATE (c)-[:REVEALED {as_name:'the coachman'}]->(e)",
            {"slug": SLUG},
        ).consume()
        found = reader.cast_for(s, slug=SLUG, reader="somebody")
    row = next(r for r in found
               if r["id"] == "pytest-cos:strahd-von-zarovich")
    assert row["name"] == "the coachman"
    assert row["as_name"] == "the coachman"
    assert "strahd" not in row["name"].lower()


@pytest.mark.neo4j
def test_the_cast_carries_the_primary_portrait(table):
    """Spec 6 puts a portrait on the row, and the N+1 is why.

    Without it a Cast room of nine NPCs fires nine `/portraits` calls behind
    the one read that exists to replace them -- so the asset id has to arrive
    with the row, and it has to be the SAME one `/portraits` would have put
    first, or the two screens draw different faces for one person.
    """
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "CREATE (e:Entity {id:'e-face', name:'Ireena', kind:'npc'}) "
            "CREATE (c)-[:REVEALED]->(e) "
            "CREATE (a:Asset {id:'asset:pytest-rooms-face', origin:'uploaded', "
            "                 media_type:'image/png'}) "
            "CREATE (b:Asset {id:'asset:pytest-rooms-sketch', origin:'generated', "
            "                 media_type:'image/png'}) "
            # The non-primary one is created FIRST and sorts EARLIER by id, so
            # a query that forgot to order by `primary` would return it.
            "CREATE (e)-[:PORTRAYED_BY {campaign:$slug, primary:false}]->(b) "
            "CREATE (e)-[:PORTRAYED_BY {campaign:$slug, primary:true}]->(a) "
            "CREATE (plain:Entity {id:'e-met', name:'Captain Saltmarrow', kind:'npc'}) "
            "CREATE (c)-[:REVEALED]->(plain)",
            {"slug": SLUG},
        ).consume()
        found = reader.cast_for(s, slug=SLUG, reader="somebody")
    rows = {r["id"]: r for r in found}
    assert rows["e-face"]["portrait"] == "asset:pytest-rooms-face"
    assert rows["e-met"]["portrait"] == "", (
        "a face nobody has drawn yet is a row, not a missing one")


@pytest.mark.neo4j
def test_the_cast_never_carries_the_invented_mark(table):
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "CREATE (e:Entity {id:'e-inv', name:'a benefactor', kind:'npc', invented:'name'}) "
            "CREATE (c)-[:REVEALED]->(e)",
            {"slug": SLUG},
        ).consume()
        found = reader.cast_for(s, slug=SLUG, reader="somebody")
    assert all("invented" not in r for r in found), (
        "reader.py:130 refuses this for entities; the cast must not reintroduce it"
    )


@pytest.mark.neo4j
def test_the_route_returns_the_cast(table):
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "CREATE (e:Entity {id:'e-route', name:'Enna', kind:'npc'}) "
            "CREATE (c)-[:REVEALED]->(e)",
            {"slug": SLUG},
        ).consume()
    got = TestClient(app).get(f"/api/table/cast?campaign={SLUG}")
    assert got.status_code == 200
    assert [r["name"] for r in got.json()["cast"]] == ["Enna"]


@pytest.mark.neo4j
def test_a_seated_players_token_reaches_the_cast_under_a_closed_gate(table, monkeypatch):
    """The only route-level `/cast` test above runs on an OPEN deployment.

    `/cast` carries no `guard` and no `dm_only` on purpose -- it is the
    player's own room -- and the whole argument for that is that `ReaderGate`
    has already decided the caller is somebody. On an ungated deployment the
    gate returns before it ever looks at a header, so the test above proves
    the route answers and proves nothing about the door in front of it. This
    closes the gate and sends a seated player's token through it.
    """
    from backend.api import auth

    with neo4j_session() as s:
        s.run("MATCH (c:Campaign {slug:$slug}) SET c.owner = 'the-dm'", {"slug": SLUG}).consume()
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "CREATE (e:Entity {id:'e-route', name:'Enna', kind:'npc'}) "
            "CREATE (c)-[:REVEALED]->(e)",
            {"slug": SLUG},
        ).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira", role=roles.PLAYER))

    # `auth.gated()` reads `readers()`, so patching it is what CLOSES the gate.
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    monkeypatch.setattr(auth, "identify", lambda token: "kira" if token == "k" else "")
    client = TestClient(app)

    refused = client.get(f"/api/table/cast?campaign={SLUG}")
    assert refused.status_code == 401, "a closed gate must refuse an anonymous caller"

    got = client.get(f"/api/table/cast?campaign={SLUG}",
                     headers={"Authorization": "Bearer k"})
    assert got.status_code == 200
    assert [r["name"] for r in got.json()["cast"]] == ["Enna"]


@pytest.mark.neo4j
def test_a_seated_player_may_move_a_party_held_item(table, monkeypatch):
    from backend.api import auth
    from backend.campaign import inventory

    with neo4j_session() as s:
        # An OWNED campaign, and the owner is not "kira" -- `guard` alone
        # would refuse her outright, same as any other non-owner, so what
        # gets her through has to be the party-holds door and nothing else.
        s.run("MATCH (c:Campaign {slug:$slug}) SET c.owner = 'the-dm'", {"slug": SLUG}).consume()
        # `give` matches its item and holder by `id` against an existing
        # `:Entity` -- it does not mint either -- so both have to exist
        # before the item can be handed anywhere: the item to be picked up,
        # and "kira" as the PC the route will hand it to.
        s.run("MERGE (:Entity:ITEM {id:'wheel-lock key', plane:'canon', "
              "name:'wheel-lock key'})").consume()
        s.run("MERGE (:Entity:PC {id:'kira', plane:'campaign', "
              "campaign:$slug, name:'Kira'})", {"slug": SLUG}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira", role=roles.PLAYER))
        s.execute_write(lambda tx: inventory.ensure_party(tx, slug=SLUG))
        s.execute_write(lambda tx: inventory.give(
            tx, slug=SLUG, item="wheel-lock key", holder=inventory.party_id(SLUG)))

    # The actor comes from the seat, never the body -- the /sitting/answer rule.
    monkeypatch.setattr(auth, "identify", lambda token: "kira" if token == "k" else "")
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    got = TestClient(app).post(
        "/api/table/inventory/give",
        headers={"Authorization": "Bearer k"},
        json={"campaign": SLUG, "item": "wheel-lock key", "holder": "kira"},
    )
    assert got.status_code == 200


@pytest.mark.neo4j
def test_a_player_may_not_move_an_item_the_party_does_not_hold(table, monkeypatch):
    from backend.api import auth
    from backend.campaign import inventory

    with neo4j_session() as s:
        s.run("MATCH (c:Campaign {slug:$slug}) SET c.owner = 'the-dm'", {"slug": SLUG}).consume()
        # The item and its holder both have to exist for `give` to plant the
        # holding this test is about a player NOT being allowed to move.
        s.run("MERGE (:Entity:ITEM {id:\"the DM's notebook\", plane:'canon', "
              "name:\"the DM's notebook\"})").consume()
        s.run("MERGE (:Entity:NPC {id:'saltmarrow', plane:'canon', "
              "name:'Captain Saltmarrow'})").consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira", role=roles.PLAYER))
        s.execute_write(lambda tx: inventory.give(
            tx, slug=SLUG, item="the DM's notebook", holder="saltmarrow"))

    monkeypatch.setattr(auth, "identify", lambda token: "kira" if token == "k" else "")
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    got = TestClient(app).post(
        "/api/table/inventory/give",
        headers={"Authorization": "Bearer k"},
        json={"campaign": SLUG, "item": "the DM's notebook", "holder": "kira"},
    )
    assert got.status_code == 403


@pytest.mark.neo4j
def test_an_unseated_reader_may_not_move_anything(table, monkeypatch):
    from backend.api import auth
    from backend.campaign import inventory

    with neo4j_session() as s:
        s.run("MATCH (c:Campaign {slug:$slug}) SET c.owner = 'the-dm'", {"slug": SLUG}).consume()
        s.run("MERGE (:Entity:ITEM {id:'wheel-lock key', plane:'canon', "
              "name:'wheel-lock key'})").consume()
        s.execute_write(lambda tx: inventory.ensure_party(tx, slug=SLUG))
        s.execute_write(lambda tx: inventory.give(
            tx, slug=SLUG, item="wheel-lock key", holder=inventory.party_id(SLUG)))

    monkeypatch.setattr(auth, "identify", lambda token: "stranger" if token == "s" else "")
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    got = TestClient(app).post(
        "/api/table/inventory/give",
        headers={"Authorization": "Bearer s"},
        json={"campaign": SLUG, "item": "wheel-lock key", "holder": "stranger"},
    )
    assert got.status_code == 403


@pytest.mark.neo4j
def test_a_player_may_not_move_an_item_the_party_no_longer_holds(table, monkeypatch):
    """`give` never deletes a closed `HOLDS` edge, only stamps it -- so
    `party_holds` has to ask what the party holds NOW, not EVER, or a player
    could still move something the party gave away sessions ago."""
    from backend.api import auth
    from backend.campaign import inventory

    with neo4j_session() as s:
        s.run("MATCH (c:Campaign {slug:$slug}) SET c.owner = 'the-dm'", {"slug": SLUG}).consume()
        s.run("MERGE (:Entity:ITEM {id:'wheel-lock key', plane:'canon', "
              "name:'wheel-lock key'})").consume()
        s.run("MERGE (:Entity:NPC {id:'saltmarrow', plane:'canon', "
              "name:'Captain Saltmarrow'})").consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira", role=roles.PLAYER))
        s.execute_write(lambda tx: inventory.ensure_party(tx, slug=SLUG))
        s.execute_write(lambda tx: inventory.give(
            tx, slug=SLUG, item="wheel-lock key", holder=inventory.party_id(SLUG)))
        # The party HELD it, once -- this closes that holding by handing it
        # on to an NPC, leaving the old edge in the graph but no longer open.
        s.execute_write(lambda tx: inventory.give(
            tx, slug=SLUG, item="wheel-lock key", holder="saltmarrow"))

    monkeypatch.setattr(auth, "identify", lambda token: "kira" if token == "k" else "")
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    got = TestClient(app).post(
        "/api/table/inventory/give",
        headers={"Authorization": "Bearer k"},
        json={"campaign": SLUG, "item": "wheel-lock key", "holder": "kira"},
    )
    assert got.status_code == 403


def _a_table_with_two_players(s):
    """An owned table, a shared key, and two PCs to pass it between.

    The owner is NOT `kira`, so `guard` alone refuses her outright: whatever
    lets her through has to be the second door, and nothing else.
    """
    s.run("MATCH (c:Campaign {slug:$slug}) SET c.owner = 'the-dm'", {"slug": SLUG}).consume()
    s.run("MERGE (:Entity:ITEM {id:'wheel-lock key', plane:'canon', "
          "name:'wheel-lock key'})").consume()
    s.run("MERGE (:Entity:PC {id:'kira', plane:'campaign', "
          "campaign:$slug, name:'Kira'})", {"slug": SLUG}).consume()
    s.run("MERGE (:Entity:PC {id:'brannock', plane:'campaign', "
          "campaign:$slug, name:'Brannock'})", {"slug": SLUG}).consume()
    s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira", role=roles.PLAYER))


def _kira_gives(monkeypatch, item, holder):
    from backend.api import auth

    monkeypatch.setattr(auth, "identify", lambda token: "kira" if token == "k" else "")
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    return TestClient(app).post(
        "/api/table/inventory/give",
        headers={"Authorization": "Bearer k"},
        json={"campaign": SLUG, "item": item, "holder": holder},
    )


@pytest.mark.neo4j
def test_a_player_may_give_a_held_item_back_to_the_party(table, monkeypatch):
    """Spec 6's missing clause, and the bug it was hiding.

    Taking a party item CLOSES the party's holding and OPENS one from the PC,
    so `party_holds` goes false the instant the first permitted move lands. A
    predicate that is only `party_holds` therefore allows dividing a haul and
    refuses returning to the pile -- the same player, the same item, one move
    later. `pc_holds` is the other half of the clause and the fix for both.
    """
    from backend.campaign import inventory

    with neo4j_session() as s:
        _a_table_with_two_players(s)
        s.execute_write(lambda tx: inventory.ensure_party(tx, slug=SLUG))
        s.execute_write(lambda tx: inventory.give(
            tx, slug=SLUG, item="wheel-lock key", holder="kira"))

    got = _kira_gives(monkeypatch, "wheel-lock key", inventory.party_id(SLUG))
    assert got.status_code == 200


@pytest.mark.neo4j
def test_a_player_may_pass_an_item_to_another_players_pc(table, monkeypatch):
    """The other move `party_holds` alone refused: kira has the key, and
    handing it across the table is the ordinary thing a party does with it."""
    from backend.campaign import inventory

    with neo4j_session() as s:
        _a_table_with_two_players(s)
        s.execute_write(lambda tx: inventory.ensure_party(tx, slug=SLUG))
        s.execute_write(lambda tx: inventory.give(
            tx, slug=SLUG, item="wheel-lock key", holder="kira"))

    got = _kira_gives(monkeypatch, "wheel-lock key", "brannock")
    assert got.status_code == 200


@pytest.mark.neo4j
def test_a_player_may_not_give_a_party_item_to_a_canon_entity(table, monkeypatch):
    """The destination was unbounded, under a rule that is one-way.

    `inventory.OPEN` matches its holder by `id` with no campaign and no plane,
    so a seated player could hand the party's key to any `:Entity` in a graph
    that holds two published books -- and since a holding is stamped closed
    rather than deleted, no route in this API takes it back.
    """
    from backend.campaign import inventory

    with neo4j_session() as s:
        _a_table_with_two_players(s)
        s.run("MERGE (:Entity:NPC {id:'saltmarrow', plane:'canon', "
              "name:'Captain Saltmarrow'})").consume()
        s.execute_write(lambda tx: inventory.ensure_party(tx, slug=SLUG))
        s.execute_write(lambda tx: inventory.give(
            tx, slug=SLUG, item="wheel-lock key", holder=inventory.party_id(SLUG)))

    got = _kira_gives(monkeypatch, "wheel-lock key", "saltmarrow")
    assert got.status_code == 403

    with neo4j_session() as s:
        held = s.execute_read(lambda tx: inventory.held_by(
            tx, slug=SLUG, holder=inventory.party_id(SLUG)))
    assert [row["item_id"] for row in held] == ["wheel-lock key"], (
        "the refusal must leave the party's holding open, not half-moved")


@pytest.mark.neo4j
def test_a_players_give_response_does_not_leak_the_true_name(table, monkeypatch):
    """The sixth channel: `OPEN` handed the item's true name straight into the
    200 body of `/inventory/give`, the same leak `PARTY_LEDGER` closed on the
    read side, surviving on the write side. A seated player moving a party
    item revealed under an alias must never see the true name come back in
    the response that confirms the move -- absence of the true name, not
    merely presence of the alias, since a payload carrying both would pass
    a weaker check.
    """
    from backend.campaign import inventory

    with neo4j_session() as s:
        _a_table_with_two_players(s)
        s.run("MERGE (:Entity:ITEM {id:'e-alias-amulet', plane:'canon', "
              "name:'the Amulet of Ravenkind'})").consume()
        s.execute_write(lambda tx: reader.reveal(
            tx, slug=SLUG, target="e-alias-amulet", as_name="a strange amulet"))
        s.execute_write(lambda tx: inventory.ensure_party(tx, slug=SLUG))
        s.execute_write(lambda tx: inventory.give(
            tx, slug=SLUG, item="e-alias-amulet", holder=inventory.party_id(SLUG)))

    got = _kira_gives(monkeypatch, "e-alias-amulet", "kira")
    assert got.status_code == 200
    body = got.json()
    assert "Ravenkind" not in str(body), "the true name must be absent, not merely outnumbered"
    assert body["item"] == "a strange amulet"


@pytest.mark.neo4j
def test_a_dms_give_response_keeps_the_true_name(table, monkeypatch):
    """An alias is something the DM chose to show the table, never something
    hidden from the DM -- so the DM's own call through this same route must
    keep seeing `OPEN`'s true name, unlike the player's call just above."""
    from backend.api import auth

    with neo4j_session() as s:
        s.run("MATCH (c:Campaign {slug:$slug}) SET c.owner = 'the-dm'", {"slug": SLUG}).consume()
        s.run("MERGE (:Entity:ITEM {id:'e-alias-amulet', plane:'canon', "
              "name:'the Amulet of Ravenkind'})").consume()
        s.run("MERGE (:Entity:NPC {id:'saltmarrow', plane:'canon', "
              "name:'Captain Saltmarrow'})").consume()
        s.execute_write(lambda tx: reader.reveal(
            tx, slug=SLUG, target="e-alias-amulet", as_name="a strange amulet"))

    monkeypatch.setattr(auth, "identify", lambda token: "the-dm" if token == "d" else "")
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    got = TestClient(app).post(
        "/api/table/inventory/give",
        headers={"Authorization": "Bearer d"},
        json={"campaign": SLUG, "item": "e-alias-amulet", "holder": "saltmarrow"},
    )
    assert got.status_code == 200
    assert got.json()["item"] == "the Amulet of Ravenkind"


@pytest.mark.neo4j
def test_a_new_session_is_open_and_closing_it_is_a_fact_the_dm_asserts(table):
    from backend.campaign import sessions as sess

    with neo4j_session() as s:
        made = s.execute_write(lambda tx: sess.open_session(
            tx, slug=SLUG, title="The Sea Battle"))
        sid = made["id"]
        rows = s.execute_read(lambda tx: sess.sessions(tx, slug=SLUG))
        assert [r["open"] for r in rows if r["id"] == sid] == [True]

        closed = s.execute_write(lambda tx: sess.close_session(tx, slug=SLUG, session=sid))
        assert closed == 1
        rows = s.execute_read(lambda tx: sess.sessions(tx, slug=SLUG))
        assert [r["open"] for r in rows if r["id"] == sid] == [False]


@pytest.mark.neo4j
def test_closing_a_session_twice_is_not_an_error(table):
    # A DM tapping the button twice must not see a failure.
    from backend.campaign import sessions as sess

    with neo4j_session() as s:
        made = s.execute_write(lambda tx: sess.open_session(tx, slug=SLUG, title="Twice"))
        s.execute_write(lambda tx: sess.close_session(tx, slug=SLUG, session=made["id"]))
        again = s.execute_write(lambda tx: sess.close_session(tx, slug=SLUG, session=made["id"]))
    assert again == 0
