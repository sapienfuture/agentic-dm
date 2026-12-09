"""The character claim, and the vitals apparatus hanging off it."""

import pytest

from backend.campaign import characters, inventory, roles
from backend.core.database import neo4j_session

SLUG = "test-pc-shape"

#: Named, not prefixed -- the ruling `tests/test_api/test_rooms.py` records.
MINTED_ENTITY_IDS = [
    f"hb:{SLUG}:vex-of-the-coast",
    f"hb:{SLUG}:mira",
    f"hb:{SLUG}:bran",
    "pc-shape-dagger",
    f"hb:{SLUG}:the-party",
]


@pytest.fixture
def table():
    with neo4j_session() as s:
        s.run("MERGE (c:Campaign {slug:$slug}) SET c.name = 'PC Shape Test'",
              {"slug": SLUG}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira",
                                              role=roles.PLAYER))
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="brannock",
                                              role=roles.PLAYER))
    yield SLUG
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "OPTIONAL MATCH (p:Player {campaign:$slug}) "
            "OPTIONAL MATCH (v:Vitals {campaign:$slug}) "
            "OPTIONAL MATCH (log:SheetChange {campaign:$slug}) "
            "OPTIONAL MATCH (orphan:Entity) WHERE orphan.id IN $ids "
            # A test may mint one the list does not name (the capped-name test).
            "OPTIONAL MATCH (minted:Entity {campaign:$slug}) "
            "DETACH DELETE c, p, v, log, orphan, minted",
            {"slug": SLUG, "ids": MINTED_ENTITY_IDS},
        ).consume()


def _mint(s, name="Vex of the Coast", player="kira", hp_max=27):
    return s.execute_write(lambda tx: characters.create(
        tx, slug=SLUG, player=player, name=name, hp_max=hp_max,
        by=player, at="2026-09-10T00:00:00+00:00"))


@pytest.mark.neo4j
def test_a_minted_pc_has_the_shape_the_inventory_code_expects(table):
    with neo4j_session() as s:
        made = _mint(s)
        assert made["id"] == f"hb:{SLUG}:vex-of-the-coast"
        row = s.run(
            "MATCH (pc:Entity:PC {id:$id}) RETURN pc.campaign AS campaign, "
            "pc.plane AS plane, pc.name AS name", {"id": made["id"]}).single()
        assert row["campaign"] == SLUG
        assert row["plane"] == "campaign"
        assert row["name"] == "Vex of the Coast"


@pytest.mark.neo4j
def test_vitals_is_apparatus_with_no_plane_and_a_campaign(table):
    with neo4j_session() as s:
        made = _mint(s)
        row = s.run(
            "MATCH (:Entity:PC {id:$id})-[:VITALS]->(v:Vitals) "
            "RETURN v.plane AS plane, v.campaign AS campaign, "
            "v.hp_current AS hp, v.hp_max AS hp_max, v.by AS by",
            {"id": made["id"]}).single()
        assert row["plane"] is None
        assert row["campaign"] == SLUG
        assert row["hp"] == 27 and row["hp_max"] == 27
        assert row["by"] == "kira"


@pytest.mark.neo4j
def test_is_pc_and_pc_holds_accept_a_real_minted_pc(table):
    """Both predicates have only ever seen fixtures; this is their first
    real node -- the sentence spec §9 asks for verbatim."""
    with neo4j_session() as s:
        made = _mint(s)
        assert s.execute_write(lambda tx: inventory.of_this_table(
            tx, slug=SLUG, holder=made["id"]))
        s.run("MERGE (:Entity:ITEM {id:'pc-shape-dagger', plane:'canon', "
              "name:'dagger'})").consume()
        s.execute_write(lambda tx: inventory.give(
            tx, slug=SLUG, item="pc-shape-dagger", holder=made["id"]))
        assert s.execute_write(lambda tx: inventory.pc_holds(
            tx, slug=SLUG, item="pc-shape-dagger"))


def _actives(s, reader="kira"):
    return s.run(
        "MATCH (:Player {reader:$reader, campaign:$slug})-[r:PLAYS]->(pc:Entity:PC) "
        "WHERE r.active RETURN collect(pc.id) AS ids",
        {"reader": reader, "slug": SLUG}).single()["ids"]


@pytest.mark.neo4j
def test_the_first_character_is_active_and_the_second_is_not(table):
    with neo4j_session() as s:
        first = _mint(s)
        assert first["active"] is True
        second = _mint(s, name="Mira", hp_max=9)
        assert second["active"] is False
        assert _actives(s) == [first["id"]]


@pytest.mark.neo4j
def test_switching_keeps_exactly_one_active(table):
    with neo4j_session() as s:
        _mint(s)
        second = _mint(s, name="Mira", hp_max=9)
        s.execute_write(lambda tx: characters.set_active(
            tx, slug=SLUG, reader="kira", pc=second["id"]))
        assert _actives(s) == [second["id"]]


@pytest.mark.neo4j
def test_activating_somebody_elses_pc_refuses_and_clears_nothing(table):
    with neo4j_session() as s:
        mine = _mint(s)
        other = _mint(s, name="Bran", player="brannock", hp_max=12)
        with pytest.raises(ValueError):
            s.execute_write(lambda tx: characters.set_active(
                tx, slug=SLUG, reader="kira", pc=other["id"]))
        # THE CHECK AND THE CLEAR ARE ONE QUERY: a refused switch must not
        # have already stripped the caller's own active edge.
        assert _actives(s) == [mine["id"]]


@pytest.mark.neo4j
def test_write_state_stamps_by_and_at_and_rejects_junk(table):
    with neo4j_session() as s:
        made = _mint(s)
        got = s.execute_write(lambda tx: characters.write_state(
            tx, slug=SLUG, pc=made["id"], fields={"hp_current": 15},
            by="the-dm", at="2026-09-10T01:00:00+00:00"))
        assert got["vitals"]["hp_current"] == 15
        row = s.execute_write(lambda tx: characters.one(
            tx, slug=SLUG, pc=made["id"]))
        assert row["by"] == "the-dm"
        with pytest.raises(ValueError):
            s.execute_write(lambda tx: characters.write_state(
                tx, slug=SLUG, pc=made["id"], fields={"charisma": 18},
                by="kira", at=""))
        with pytest.raises(ValueError):
            s.execute_write(lambda tx: characters.write_state(
                tx, slug=SLUG, pc=made["id"], fields={"saves_ok": 4},
                by="kira", at=""))


@pytest.mark.neo4j
def test_write_state_agrees_with_create_about_a_minimum_hp_max(table):
    """`create` refuses to mint a character with `hp_max < 1` -- "a character
    needs at least 1 hit point to exist." `_clean` used to range-check only
    death saves, so a state write could grant an EXISTING character the exact
    state minting itself refuses to create. The two must agree."""
    with neo4j_session() as s:
        made = _mint(s)
        with pytest.raises(ValueError, match="at least 1 hit point"):
            s.execute_write(lambda tx: characters.write_state(
                tx, slug=SLUG, pc=made["id"], fields={"hp_max": 0},
                by="kira", at=""))


@pytest.mark.neo4j
def test_roster_groups_every_character_under_its_seat(table):
    with neo4j_session() as s:
        _mint(s)
        _mint(s, name="Mira", hp_max=9)
        _mint(s, name="Bran", player="brannock", hp_max=12)
        rows = s.execute_write(lambda tx: characters.roster(tx, slug=SLUG))
    assert [(r["player"], r["name"]) for r in rows] == [
        ("brannock", "Bran"), ("kira", "Mira"), ("kira", "Vex of the Coast")]
    assert sum(1 for r in rows if r["active"]) == 2  # one per seat


@pytest.mark.neo4j
def test_an_unseated_player_and_a_duplicate_name_both_refuse(table):
    with neo4j_session() as s:
        with pytest.raises(ValueError):
            _mint(s, player="nobody-here")
        _mint(s)
        with pytest.raises(ValueError):
            _mint(s)  # same name, same table -> same id


@pytest.mark.neo4j
def test_the_duplicate_name_refusal_speaks_in_names_not_ids(table):
    """Item 6: a player typed a NAME and has no use for the internal
    `hb:<slug>:<name-slug>` minting scheme, and there is no character
    deletion anywhere in this product -- so the message must name the
    character, not the id, and must not tell anyone to delete anything."""
    with neo4j_session() as s:
        _mint(s, name="Vex of the Coast")
        with pytest.raises(ValueError) as bad:
            _mint(s, name="Vex of the Coast")
    message = str(bad.value)
    assert "Vex of the Coast" in message
    assert f"hb:{SLUG}:" not in message
    assert "delete" not in message.lower()


@pytest.mark.neo4j
def test_create_caps_the_name_length(table):
    """QA finding 17: a 57-character name was accepted live and minted
    without complaint. `CONDITION_MAX_LEN` already bounds the other free text
    this module accepts; a name becomes a URL path segment and a graph id, so
    it needs a cap too -- generous, but not unbounded."""
    with neo4j_session() as s:
        with pytest.raises(ValueError, match="at most"):
            s.execute_write(lambda tx: characters.create(
                tx, slug=SLUG, player="kira", name="A" * 81, hp_max=10,
                by="kira", at="2026-09-10T00:00:00+00:00"))
        # Right at the cap still mints.
        made = s.execute_write(lambda tx: characters.create(
            tx, slug=SLUG, player="kira", name="B" * 80, hp_max=10,
            by="kira", at="2026-09-10T00:00:00+00:00"))
        assert made["name"] == "B" * 80


@pytest.mark.neo4j
def test_write_state_dedupes_conditions_on_add(table):
    """Item 1: adding a condition already present is a no-op, not a second
    row -- mutation-verified by deleting the dedupe loop's `if key not in
    seen` guard, which turns this assertion into a two-element list."""
    with neo4j_session() as s:
        made = _mint(s)
        got = s.execute_write(lambda tx: characters.write_state(
            tx, slug=SLUG, pc=made["id"],
            fields={"conditions": ["poisoned", "poisoned"]},
            by="kira", at="2026-09-10T00:00:00+00:00"))
        assert got["vitals"]["conditions"] == ["poisoned"]


@pytest.mark.neo4j
def test_write_state_dedupes_conditions_case_insensitively(table):
    """A differently-cased duplicate is still the same condition -- the
    worst combination the QA session found was code that normalizes case on
    one path and then stores a duplicate anyway."""
    with neo4j_session() as s:
        made = _mint(s)
        got = s.execute_write(lambda tx: characters.write_state(
            tx, slug=SLUG, pc=made["id"],
            fields={"conditions": ["poisoned", "POISONED", "Prone"]},
            by="kira", at="2026-09-10T00:00:00+00:00"))
        assert got["vitals"]["conditions"] == ["poisoned", "Prone"]


@pytest.mark.neo4j
def test_write_state_caps_condition_length(table):
    """Item 2: a condition renders as an inline chip; an unbounded string
    breaks that row on a phone."""
    with neo4j_session() as s:
        made = _mint(s)
        with pytest.raises(ValueError, match="at most"):
            s.execute_write(lambda tx: characters.write_state(
                tx, slug=SLUG, pc=made["id"],
                fields={"conditions": ["a" * 60]},
                by="kira", at="2026-09-10T00:00:00+00:00"))


@pytest.mark.neo4j
def test_delete_campaign_sweeps_the_vitals(table):
    from backend.campaign import store

    with neo4j_session() as s:
        _mint(s)
        s.execute_write(lambda tx: store.delete_campaign(tx, SLUG))
        n = s.run("MATCH (v:Vitals {campaign:$slug}) RETURN count(v) AS n",
                  {"slug": SLUG}).single()["n"]
        assert n == 0
