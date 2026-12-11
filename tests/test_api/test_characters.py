"""The five character routes: minting, reading, choosing, and who may write."""

import pytest
from fastapi.testclient import TestClient

from backend.api.main import app
from backend.campaign import roles
from backend.core.database import neo4j_session

SLUG = "test-pc-routes"

MINTED_ENTITY_IDS = [
    f"hb:{SLUG}:vex", f"hb:{SLUG}:mira", f"hb:{SLUG}:bran",
    f"hb:{SLUG}:the-party",
]

#: kira and brannock hold seats; the-dm owns the table; stranger holds a
#: valid token and no seat -- the fourth authority case. cody carries a
#: legacy `role='dm'` seat row (planted directly -- `roles.seat` refuses to
#: write one under the no-co-DM ruling) and owns nothing: the exact hole
#: that ruling closes.
TOKENS = {"k": "kira", "b": "brannock", "d": "the-dm", "s": "stranger",
          "c": "cody"}


@pytest.fixture
def table(monkeypatch):
    from backend.api import auth

    with neo4j_session() as s:
        s.run("MERGE (c:Campaign {slug:$slug}) "
              "SET c.name = 'PC Routes Test', c.owner = 'the-dm'",
              {"slug": SLUG}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira",
                                              role=roles.PLAYER))
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="brannock",
                                              role=roles.PLAYER))
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    monkeypatch.setattr(auth, "identify", lambda token: TOKENS.get(token, ""))
    yield SLUG
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "OPTIONAL MATCH (p:Player {campaign:$slug}) "
            "OPTIONAL MATCH (v:Vitals {campaign:$slug}) "
            "OPTIONAL MATCH (log:SheetChange {campaign:$slug}) "
            "OPTIONAL MATCH (orphan:Entity) WHERE orphan.id IN $ids "
            "DETACH DELETE c, p, v, log, orphan",
            {"slug": SLUG, "ids": MINTED_ENTITY_IDS},
        ).consume()


def _as(token):
    return {"headers": {"Authorization": f"Bearer {token}"}}


def _mint(client, token="k", name="Vex", hp_max=27, player=""):
    return client.post("/api/table/character", **_as(token),
                       json={"campaign": SLUG, "name": name,
                             "hp_max": hp_max, "player": player})


@pytest.mark.neo4j
def test_a_player_mints_their_own_character_and_it_is_active(table):
    client = TestClient(app)
    got = _mint(client)
    assert got.status_code == 200
    assert got.json() == {"id": f"hb:{SLUG}:vex", "name": "Vex",
                          "active": True}


@pytest.mark.neo4j
def test_a_player_may_not_mint_for_another_seat_but_the_dm_may(table):
    client = TestClient(app)
    refused = _mint(client, token="k", name="Bran", player="brannock")
    assert refused.status_code == 403
    made = _mint(client, token="d", name="Bran", hp_max=12, player="brannock")
    assert made.status_code == 200


@pytest.mark.neo4j
def test_the_roster_shows_every_character_under_its_seat(table):
    client = TestClient(app)
    _mint(client)
    _mint(client, name="Mira", hp_max=9)
    _mint(client, token="b", name="Bran", hp_max=12)
    got = client.get(f"/api/table/characters?campaign={SLUG}", **_as("k"))
    assert got.status_code == 200
    rows = got.json()["characters"]
    assert [(r["player"], r["name"]) for r in rows] == [
        ("brannock", "Bran"), ("kira", "Mira"), ("kira", "Vex")]
    # TWO CHARACTERS UNDER ONE SEAT BOTH APPEAR -- spec §9's sentence.
    assert [r["name"] for r in rows if r["player"] == "kira"] == ["Mira", "Vex"]
    mine = [r for r in rows if r["mine"]]
    assert {r["name"] for r in mine} == {"Mira", "Vex"}
    assert rows[0]["vitals"]["hp_max"] == 12


@pytest.mark.neo4j
def test_a_reader_with_no_seat_gets_nothing(table):
    client = TestClient(app)
    _mint(client)
    assert client.get(f"/api/table/characters?campaign={SLUG}",
                      **_as("s")).status_code == 403
    assert client.get(
        f"/api/table/character?campaign={SLUG}&pc=hb:{SLUG}:vex",
        **_as("s")).status_code == 403


@pytest.mark.neo4j
def test_another_seated_player_may_read_a_characters_vitals(table):
    client = TestClient(app)
    _mint(client)
    got = client.get(
        f"/api/table/character?campaign={SLUG}&pc=hb:{SLUG}:vex", **_as("b"))
    assert got.status_code == 200
    assert got.json()["vitals"]["hp_current"] == 27
    assert got.json()["mine"] is False


@pytest.mark.neo4j
def test_the_payload_names_seats_without_publishing_addresses(table, monkeypatch):
    """`_seat_name` shaping, the /seats ruling carried over.

    `monkeypatch` is function-scoped, so this is the same instance the
    fixture used -- re-patching here layers cleanly and unwinds with it."""
    from backend.api import auth

    with neo4j_session() as s:
        s.execute_write(lambda tx: roles.seat(
            tx, slug=SLUG, reader="kira@example.com", role=roles.PLAYER))
    auth_map = dict(TOKENS, e="kira@example.com")
    monkeypatch.setattr(auth, "identify", lambda token: auth_map.get(token, ""))
    client = TestClient(app)
    made = client.post("/api/table/character", **_as("e"),
                       json={"campaign": SLUG, "name": "Mira", "hp_max": 9})
    assert made.status_code == 200
    got = client.get(f"/api/table/characters?campaign={SLUG}", **_as("b"))
    assert "@" not in str(got.json())
    dm = client.get(f"/api/table/characters?campaign={SLUG}", **_as("d"))
    assert any(r["player"] == "kira@example.com"
               for r in dm.json()["characters"])


@pytest.mark.neo4j
def test_an_unknown_character_is_a_404_and_a_nameless_one_a_400(table):
    client = TestClient(app)
    assert client.get(
        f"/api/table/character?campaign={SLUG}&pc=hb:{SLUG}:nobody",
        **_as("k")).status_code == 404
    assert _mint(client, name="   ").status_code == 400
    assert _mint(client, name="Vex", hp_max=0).status_code == 400


@pytest.mark.neo4j
def test_a_duplicate_name_gets_a_message_a_player_can_act_on(table):
    """Item 6: the 400 a player sees for a taken name must name the
    character, not the `hb:<slug>:<name-slug>` minting scheme, and must not
    tell them to delete anything -- there is no character deletion anywhere
    in this product."""
    client = TestClient(app)
    assert _mint(client, name="Vex").status_code == 200
    dup = _mint(client, name="Vex")
    assert dup.status_code == 400
    detail = dup.json()["detail"]
    assert "Vex" in detail
    assert f"hb:{SLUG}:" not in detail
    assert "delete" not in detail.lower()


# ---------------------------------------------------- choosing and writing


@pytest.mark.neo4j
def test_choosing_active_is_own_seat_only_even_for_the_dm(table):
    client = TestClient(app)
    _mint(client)                                  # kira: Vex (active)
    _mint(client, name="Mira", hp_max=9)           # kira: Mira
    switched = client.post("/api/table/character/active", **_as("k"),
                           json={"campaign": SLUG, "pc": f"hb:{SLUG}:mira"})
    assert switched.status_code == 200
    rows = client.get(f"/api/table/characters?campaign={SLUG}",
                      **_as("k")).json()["characters"]
    assert [r["name"] for r in rows if r["active"]] == ["Mira"]
    # ANOTHER SEAT'S CHARACTER: refused, for brannock AND for the DM --
    # which character a person is playing is not the DM's call (spec §6).
    for token in ("b", "d"):
        assert client.post(
            "/api/table/character/active", **_as(token),
            json={"campaign": SLUG, "pc": f"hb:{SLUG}:mira"},
        ).status_code == 403
    rows = client.get(f"/api/table/characters?campaign={SLUG}",
                      **_as("k")).json()["characters"]
    assert [r["name"] for r in rows if r["active"]] == ["Mira"]


OPEN_SLUG = f"{SLUG}-open"


@pytest.fixture
def open_table():
    """A table on the OPEN deployment -- no `auth.readers`/`identify` patch,
    so `auth.gated()` is False (per the autouse fixture in `conftest.py`
    pinning `_ACCOUNTS_EXIST` false) and nobody is ever identified. `solo`
    is a seat, the same shape any seat is, just named by hand rather than
    granted through a token."""
    with neo4j_session() as s:
        s.run("MERGE (c:Campaign {slug:$slug}) SET c.name = 'PC Routes Open Test'",
              {"slug": OPEN_SLUG}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=OPEN_SLUG, reader="solo",
                                              role=roles.PLAYER))
    yield OPEN_SLUG
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "OPTIONAL MATCH (p:Player {campaign:$slug}) "
            "OPTIONAL MATCH (v:Vitals {campaign:$slug}) "
            "OPTIONAL MATCH (log:SheetChange {campaign:$slug}) "
            "OPTIONAL MATCH (orphan:Entity) WHERE orphan.id STARTS WITH $prefix "
            "DETACH DELETE c, p, v, log, orphan",
            {"slug": OPEN_SLUG, "prefix": f"hb:{OPEN_SLUG}:"},
        ).consume()


@pytest.mark.neo4j
def test_the_open_deployment_sees_its_own_character_as_mine(open_table):
    """Item 1: `reader` is `""` for EVERY request on this deployment shape,
    minting included -- and a seat this old predates `roles.seat`'s "a seat
    needs somebody to sit in it" rule (or is minted for the blank seat
    `_shaped`'s own comment describes), so `player` is also `""`. Reading it
    back unauthenticated must show `mine: True` -- it is, after all, the one
    character on the one machine the empty reader is ever going to see -- or
    the Character room's mint door never closes and Tonight's rail never
    carries anything. Before the fix, `bool(reader) and ...` zeroed `mine`
    to `False` for every row on this deployment shape, no matter what
    `player` said; seeded directly at the graph layer (`characters.create`,
    not the route) because `_may_mint` itself refuses to mint under a blank
    seat -- a separate, narrower restriction than the one this bug is in.
    """
    from backend.campaign import characters

    with neo4j_session() as s:
        s.run("MERGE (p:Player {reader:'', campaign:$slug}) "
              "MERGE (p)-[r:PLAYS_IN]->(:Campaign {slug:$slug}) "
              "SET r.role = 'player'", {"slug": open_table}).consume()
        s.execute_write(lambda tx: characters.create(
            tx, slug=open_table, player="", name="Anon", hp_max=8,
            by="", at="2026-01-01"))
    client = TestClient(app)
    rows = client.get(
        f"/api/table/characters?campaign={open_table}").json()["characters"]
    mine = [r for r in rows if r["name"] == "Anon"][0]
    assert mine["mine"] is True
    one = client.get(
        f"/api/table/character?campaign={open_table}&pc={mine['id']}")
    assert one.json()["mine"] is True


@pytest.mark.neo4j
def test_the_open_deployment_can_switch_characters_and_sees_its_own_write(open_table):
    """Item 2: nobody is identified on this deployment -- no `Authorization`
    header at all -- but the one person at the machine still gets the
    spec's §5 switcher, by naming their own seat in `player`, the same
    field minting already reads to name a seat when nobody is identified.

    Item 6 rides along on the same table: a write with nobody identified
    stamps `by=""`, and it must read back as `by_me` rather than as
    somebody else's edit.
    """
    client = TestClient(app)
    vex = client.post("/api/table/character", json={
        "campaign": open_table, "name": "Vex", "hp_max": 10, "player": "solo"})
    assert vex.status_code == 200
    mira = client.post("/api/table/character", json={
        "campaign": open_table, "name": "Mira", "hp_max": 9, "player": "solo"})
    assert mira.status_code == 200

    switched = client.post("/api/table/character/active", json={
        "campaign": open_table, "pc": mira.json()["id"], "player": "solo"})
    assert switched.status_code == 200
    rows = client.get(
        f"/api/table/characters?campaign={open_table}").json()["characters"]
    assert [r["name"] for r in rows if r["active"]] == ["Mira"]

    # NO SEAT NAMED: still refused, and with 401 -- an anonymous request
    # that names no seat has nothing for `set_active` to check against.
    unnamed = client.post("/api/table/character/active", json={
        "campaign": open_table, "pc": vex.json()["id"]})
    assert unnamed.status_code == 401

    own_write = client.post("/api/table/character/state", json={
        "campaign": open_table, "pc": vex.json()["id"], "hp_current": 4})
    assert own_write.status_code == 200
    seen = client.get(
        f"/api/table/character?campaign={open_table}&pc={vex.json()['id']}")
    assert seen.json()["by_me"] is True


def _write(client, token, patch):
    return client.post("/api/table/character/state", **_as(token),
                       json={"campaign": SLUG, "pc": f"hb:{SLUG}:vex", **patch})


@pytest.mark.neo4j
def test_write_authority_all_four_cases(table):
    """Spec §9 verbatim: own player writes, DM writes, ANOTHER SEATED PLAYER
    IS REFUSED, a reader with no seat is refused."""
    client = TestClient(app)
    _mint(client)
    assert _write(client, "k", {"hp_current": 20}).status_code == 200
    assert _write(client, "d", {"hp_current": 8}).status_code == 200
    assert _write(client, "b", {"hp_current": 1}).status_code == 403
    assert _write(client, "s", {"hp_current": 1}).status_code == 403
    got = client.get(
        f"/api/table/character?campaign={SLUG}&pc=hb:{SLUG}:vex", **_as("k"))
    assert got.json()["vitals"]["hp_current"] == 8


@pytest.mark.neo4j
def test_a_seated_legacy_dm_who_does_not_own_the_table_is_refused(table):
    """THE HOLE THIS RULING CLOSES. Before it, `_may_write_vitals` asked
    `player.audience`, which trusted a seat's OWN stored role -- so a reader
    seated `dm` at a table they did not own could write ANY character's
    vitals, even though `ownership.may_write`'s guard (every other DM write:
    inventory, reveals, settings) already refused them as not-the-owner.
    `roles.seat` can no longer create a `dm` row (`ROLES` admits only
    `PLAYER`), so this plants one directly -- proving `role_of` fails closed
    on a row that predates the ruling, not merely that `seat()` now refuses
    to write one."""
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "MERGE (p:Player {reader:'cody', campaign:$slug}) "
            "MERGE (p)-[r:PLAYS_IN]->(c) SET r.role = 'dm'",
            {"slug": SLUG}).consume()
    client = TestClient(app)
    _mint(client)
    refused = _write(client, "c", {"hp_current": 1})
    assert refused.status_code == 403
    got = client.get(
        f"/api/table/character?campaign={SLUG}&pc=hb:{SLUG}:vex", **_as("k"))
    assert got.json()["vitals"]["hp_current"] == 27  # untouched


@pytest.mark.neo4j
def test_a_dm_write_is_attributed_and_the_player_sees_it(table):
    client = TestClient(app)
    _mint(client)
    _write(client, "d", {"hp_current": 15, "conditions": ["poisoned"]})
    got = client.get(
        f"/api/table/character?campaign={SLUG}&pc=hb:{SLUG}:vex",
        **_as("k")).json()
    assert got["by"] == "the-dm"
    assert got["by_me"] is False
    assert got["at"]  # stamped server-side by now_iso
    own = _write(client, "k", {"hp_current": 16})
    assert own.status_code == 200
    again = client.get(
        f"/api/table/character?campaign={SLUG}&pc=hb:{SLUG}:vex",
        **_as("k")).json()
    assert again["by_me"] is True


@pytest.mark.neo4j
def test_a_range_violation_an_empty_body_and_an_unknown_pc_are_refused(table):
    """Named for what it actually covers: an out-of-range value, a body with
    nothing to write, and an unknown `pc` -- NOT a junk field, which is
    `test_a_junk_field_is_refused_and_not_silently_dropped` below."""
    client = TestClient(app)
    _mint(client)
    assert _write(client, "k", {"saves_ok": 4}).status_code == 400
    empty = client.post("/api/table/character/state", **_as("k"),
                        json={"campaign": SLUG, "pc": f"hb:{SLUG}:vex"})
    assert empty.status_code == 400
    missing = client.post("/api/table/character/state", **_as("k"),
                          json={"campaign": SLUG, "pc": f"hb:{SLUG}:ghost",
                                "hp_current": 1})
    assert missing.status_code == 404


@pytest.mark.neo4j
def test_a_junk_field_is_refused_and_not_silently_dropped(table):
    """`VitalsRequest` forbids unknown keys (`extra="forbid"`) so a typo like
    `hp_curent` cannot be dropped on the floor by pydantic while a real field
    in the same body is applied -- "my heal didn't land" must be a visible
    422, not a 200 that quietly ignored the typo."""
    client = TestClient(app)
    _mint(client)
    junk_only = _write(client, "k", {"hp_curent": 3})
    assert junk_only.status_code == 422
    mixed = _write(client, "k", {"hp_current": 12, "hp_curent": 3})
    assert mixed.status_code == 422
    got = client.get(
        f"/api/table/character?campaign={SLUG}&pc=hb:{SLUG}:vex", **_as("k"))
    assert got.json()["vitals"]["hp_current"] == 27  # untouched by either


@pytest.mark.neo4j
def test_open_table_can_make_its_own_active_character(open_table):
    client = TestClient(app)
    response = client.post("/api/table/character", json={
        "campaign": open_table, "name": "Ari", "hp_max": 12})
    assert response.status_code == 200, response.text
    roster = client.get("/api/table/characters", params={"campaign": open_table}).json()
    hero, = roster["characters"]
    assert hero["mine"] and hero["active"] and hero["id"] == response.json()["id"]
    saved = client.post("/api/table/character/state", json={
        "campaign": open_table, "pc": hero["id"], "hp_current": 7})
    assert saved.status_code == 200, saved.text
    loaded = client.get("/api/table/character", params={"campaign": open_table, "pc": hero["id"]})
    assert loaded.json()["vitals"]["hp_current"] == 7
    seats = client.get("/api/table/seats", params={"campaign": open_table}).json()["seats"]
    assert all(s["reader"] for s in seats)


def test_unidentified_reader_cannot_mint_on_a_gated_table(monkeypatch):
    from fastapi import HTTPException, Request

    from backend.api.routes import table as routes

    monkeypatch.setattr(routes.auth, "gated", lambda: True)
    with pytest.raises(HTTPException) as denied:
        routes._may_mint(Request({"type": "http"}), SLUG, "")
    assert denied.value.status_code == 401
