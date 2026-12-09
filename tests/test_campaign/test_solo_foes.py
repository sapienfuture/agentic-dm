"""Foes in a solo battle: stat blocks copied into the log, attacks resolved by code.

`foes.add` copies a stat block into the battle with its hit points and ties it to a board
combatant; `foes.attack` rolls a foe's attack against the hero's own defense, applies what
it does through the sheet write, and logs one event; `foes.hurt` takes damage off a foe (a
mob shares one pool, and damage spills). Every monster here is invented.
"""

import random

import pytest

from backend.campaign import (
    battle,
    characters,
    foes,
    roles,
    solo_changes,
    solo_log,
    solo_reconcile,
)
from backend.core.database import neo4j_session

SLUG = "test-solo-foes"
PC = f"hb:{SLUG}:alyssa"
AT = "2026-12-09T00:00:00+00:00"


class Scripted(random.Random):
    """Returns the listed values in order, so a test picks each die."""

    def __init__(self, *values):
        super().__init__(0)
        self.values = list(values)

    def randint(self, a, b):
        return self.values.pop(0)


BRUTE = {
    "name": "Test Bog Brute", "level": 3, "role": "wrecker", "strength": "normal",
    "initiative": 5, "ac": 18, "pd": 16, "md": 12, "hp": 40,
    "attacks": [
        {"name": "Maul", "bonus": 7, "defense": "AC", "hit_damage": "2d6", "miss_damage": "3",
         "triggers": [
             {"kind": "any_hit", "text": "",
              "effects": [{"kind": "condition", "condition": "stuck", "save": "normal"}]},
             {"kind": "natural_at_least", "n": 16, "text": "It roars."}]},
        {"name": "Spit", "bonus": 7, "defense": "PD or MD", "hit_damage": "5",
         "limited_use": "1/battle"},
        {"name": "Shove", "bonus": 7, "defense": "PD", "hit_damage": "2",
         "quick_action": True, "limited_use": "1/round"},
    ],
    "specials": ["Thick hide."], "nastier_specials": ["Bog stench."],
}
SCRAPPER = {
    "name": "Test Scrapper", "level": 2, "role": "mook", "strength": "mook", "mook": True,
    "initiative": 3, "ac": 16, "pd": 14, "md": 10, "hp": 7,
    "attacks": [{"name": "Stab", "bonus": 6, "defense": "AC", "hit_damage": "4"}],
}


def _cleanup(s):
    s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": SLUG}).consume()
    s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": SLUG}).consume()


@pytest.fixture
def session():
    with neo4j_session() as s:
        _cleanup(s)
        s.run("CREATE (:Campaign {slug:$slug, name:'F', system:'13th-age-2e'})",
              {"slug": SLUG}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira", role=roles.PLAYER))
        s.execute_write(lambda tx: characters.create(
            tx, slug=SLUG, player="kira", name="Alyssa", hp_max=33, by="kira", at=AT))
        s.execute_write(lambda tx: characters.write_state(
            tx, slug=SLUG, pc=PC, fields={"ac": 19, "pd": 16, "md": 12, "hp_current": 33},
            by="kira", at=AT, why="setup"))
        found = s.execute_write(lambda tx: solo_log.start(tx, slug=SLUG, pc=PC, at=AT))
    yield found
    with neo4j_session() as s:
        _cleanup(s)


def _w(fn, **kw):
    with neo4j_session() as s:
        return s.execute_write(lambda tx: fn(tx, at=AT, **kw))


def _r(fn, **kw):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: fn(tx, **kw))


def _start(session):
    _w(solo_log.escalate, session_id=session["id"], action="start")


def _add(session, block=BRUTE, **args):
    return _w(foes.add, session_id=session["id"], block=block,
              args={"range": "nearby", **args})


def _attack(session, *dice, **args):
    return _w(foes.attack, session_id=session["id"], args=args, rng=Scripted(*dice))


def _roll(session, total):
    return _w(solo_log.append, session_id=session["id"], kind="roll", data={
        "expression": "1d10", "dice": [{"value": total, "kept": True}], "modifier": 0,
        "total": total, "critical": False, "reason": "damage", "who": "gm"})


def _hurt(session, foe, amount):
    rolled = _roll(session, amount)
    return _w(foes.hurt, session_id=session["id"],
              args={"foe": foe, "amount": amount, "roll": rolled["id"]})


def _sheet():
    return _r(characters.one, slug=SLUG, pc=PC)["vitals"]


def _roster(session):
    return {f["name"]: f for f in _r(foes.roster, session_id=session["id"])}


def _events(session):
    return _r(solo_log.events, session_id=session["id"])


# --- adding foes ---------------------------------------------------------------------------

@pytest.mark.neo4j
def test_adding_a_foe_copies_its_block_with_hit_points_and_puts_it_on_the_board(session):
    _start(session)
    out = _add(session)
    assert out["kind"] == "foe" and out["action"] == "add"
    foe = _roster(session)["Test Bog Brute"]
    assert foe["block"]["name"] == "Test Bog Brute"
    assert (foe["state"]["hp"], foe["state"]["max_hp"]) == (40, 40)
    board = {c["name"]: c for c in _r(battle.board, session_id=session["id"])}
    assert board["Test Bog Brute"]["role"] == "wrecker"
    assert board["Test Bog Brute"]["side"] == "foe"
    assert board["Test Bog Brute"]["range"] == "nearby"


@pytest.mark.neo4j
def test_two_of_the_same_foe_get_their_own_names(session):
    _start(session)
    _add(session)
    _add(session, range="far away")
    assert set(_roster(session)) == {"Test Bog Brute", "Test Bog Brute 2"}


@pytest.mark.neo4j
def test_a_mob_is_one_combatant_with_one_pool(session):
    _start(session)
    _add(session, block=SCRAPPER, who="Scrapper gang", count=4)
    foe = _roster(session)["Scrapper gang"]
    assert (foe["state"]["hp"], foe["state"]["count"], foe["state"]["each"]) == (28, 4, 7)


@pytest.mark.neo4j
def test_nastier_specials_are_off_by_default(session):
    _start(session)
    _add(session)
    _add(session, who="Big brute", extras=True)
    assert _roster(session)["Test Bog Brute"]["state"]["extras"] is False
    assert _roster(session)["Big brute"]["state"]["extras"] is True


@pytest.mark.neo4j
@pytest.mark.parametrize(("args", "words"), [
    ({"count": 3}, "one by one"),
    ({"range": "next door"}, "range"),
    ({"role": "sniper"}, "role"),
])
def test_a_bad_add_writes_nothing(session, args, words):
    _start(session)
    before = len(_events(session))
    with pytest.raises(ValueError, match=words):
        _add(session, **args)
    assert len(_events(session)) == before


@pytest.mark.neo4j
def test_no_foe_joins_outside_a_battle(session):
    with pytest.raises(ValueError, match="battle"):
        _add(session)


# --- foe attacks ---------------------------------------------------------------------------

@pytest.mark.neo4j
def test_a_foe_attack_rolls_against_the_heros_defense_and_writes_the_sheet(session):
    _start(session)
    _add(session)
    out = _attack(session, 16, 3, 4, foe="Test Bog Brute", attack="Maul", target="Alyssa")
    hit = out["event"]
    assert hit["kind"] == "foe_attack"
    assert (hit["foe"], hit["attack"], hit["natural"], hit["total"]) == (
        "Test Bog Brute", "Maul", 16, 23)
    assert (hit["target_defense"], hit["hit"], hit["damage"]) == (19, True, 7)
    assert [f["kind"] for f in hit["fired"]] == ["any_hit", "natural_at_least"]
    change = out["sheet_change"]
    assert change["source"] == hit["id"] and change["status"] == "applied"
    sheet = _sheet()
    assert sheet["hp_current"] == 26 and sheet["conditions"] == ["stuck"]


@pytest.mark.neo4j
def test_a_miss_with_miss_damage_still_writes_the_sheet(session):
    _start(session)
    _add(session)
    out = _attack(session, 5, foe="Test Bog Brute", attack="Maul", target="alyssa")
    assert out["event"]["hit"] is False and out["event"]["fired"] == []
    assert _sheet()["hp_current"] == 30


@pytest.mark.neo4j
def test_a_natural_1_changes_nothing_and_logs_the_attack(session):
    _start(session)
    _add(session)
    out = _attack(session, 1, foe="Test Bog Brute", attack="Maul", target="Alyssa")
    assert out["sheet_change"] is None and out["event"]["damage"] == 0
    assert _sheet()["hp_current"] == 33


@pytest.mark.neo4j
def test_the_lower_of_two_defenses_is_used(session):
    _start(session)
    _add(session)
    out = _attack(session, 5, foe="Test Bog Brute", attack="Spit", target="Alyssa")
    assert out["event"]["target_defense"] == 12 and out["event"]["hit"] is True


@pytest.mark.neo4j
def test_a_once_a_battle_power_is_refused_the_second_time(session):
    _start(session)
    _add(session)
    _attack(session, 5, foe="Test Bog Brute", attack="Spit", target="Alyssa")
    before = len(_events(session))
    with pytest.raises(ValueError, match="1/battle"):
        _attack(session, 5, foe="Test Bog Brute", attack="Spit", target="Alyssa")
    assert len(_events(session)) == before
    # another foe of the same kind still has its own use
    _add(session, who="Second brute")
    _attack(session, 5, foe="Second brute", attack="Spit", target="Alyssa")


@pytest.mark.neo4j
def test_a_once_a_round_power_comes_back_next_round(session):
    _start(session)
    _add(session)
    _attack(session, 15, foe="Test Bog Brute", attack="Shove", target="Alyssa")
    with pytest.raises(ValueError, match="1/round"):
        _attack(session, 15, foe="Test Bog Brute", attack="Shove", target="Alyssa")
    _w(solo_log.escalate, session_id=session["id"], action="advance")
    _attack(session, 15, foe="Test Bog Brute", attack="Shove", target="Alyssa")


@pytest.mark.neo4j
def test_a_drop_to_zero_waits_for_the_players_ok(session):
    _start(session)
    _add(session)
    with neo4j_session() as s:
        s.execute_write(lambda tx: characters.write_state(
            tx, slug=SLUG, pc=PC, fields={"hp_current": 5}, by="kira", at=AT, why="setup"))
    out = _attack(session, 12, 3, 4, foe="Test Bog Brute", attack="Maul", target="Alyssa")
    assert out["sheet_change"]["status"] == "proposed"
    assert _sheet()["hp_current"] == 5


@pytest.mark.neo4j
@pytest.mark.parametrize(("args", "words"), [
    ({"foe": "Nobody", "attack": "Maul", "target": "Alyssa"}, "Nobody"),
    ({"foe": "Test Bog Brute", "attack": "Bite", "target": "Alyssa"}, "Maul"),
    ({"foe": "Test Bog Brute", "attack": "Maul", "target": "Someone"}, "Alyssa"),
])
def test_a_bad_attack_writes_nothing(session, args, words):
    _start(session)
    _add(session)
    before = len(_events(session))
    with pytest.raises(ValueError, match=words):
        _attack(session, 15, 3, 3, **args)
    assert len(_events(session)) == before


# --- hurting foes --------------------------------------------------------------------------

@pytest.mark.neo4j
def test_hurting_a_foe_takes_its_hit_points_and_marks_it_staggered_at_half(session):
    _start(session)
    _add(session)
    out = _hurt(session, "Test Bog Brute", 22)
    assert out["kind"] == "foe" and out["action"] == "hurt"
    assert _roster(session)["Test Bog Brute"]["state"]["hp"] == 18
    board = {c["name"]: c for c in _r(battle.board, session_id=session["id"])}
    assert board["Test Bog Brute"]["bloodied"] is True


@pytest.mark.neo4j
def test_a_foe_at_zero_leaves_the_board(session):
    _start(session)
    _add(session)
    _hurt(session, "Test Bog Brute", 45)
    assert _roster(session)["Test Bog Brute"]["state"]["down"] is True
    assert _r(battle.board, session_id=session["id"]) == []
    with pytest.raises(ValueError, match="down"):
        _attack(session, 15, 3, 3, foe="Test Bog Brute", attack="Maul", target="Alyssa")


@pytest.mark.neo4j
def test_mob_damage_spills_from_one_member_to_the_next(session):
    _start(session)
    _add(session, block=SCRAPPER, who="Scrapper gang", count=4)
    out = _hurt(session, "Scrapper gang", 15)
    assert (out["state"]["count"], out["state"]["fallen"]) == (2, 2)
    assert _roster(session)["Scrapper gang"]["state"]["hp"] == 13


@pytest.mark.neo4j
def test_hurting_names_a_logged_roll(session):
    _start(session)
    _add(session)
    with pytest.raises(ValueError, match="roll"):
        _w(foes.hurt, session_id=session["id"],
           args={"foe": "Test Bog Brute", "amount": 5, "roll": "solo-nope#9"})


@pytest.mark.neo4j
def test_foes_are_gone_when_the_battle_ends(session):
    _start(session)
    _add(session)
    _w(solo_log.escalate, session_id=session["id"], action="end")
    assert _r(foes.roster, session_id=session["id"]) is None


# --- the reconcile check on foe battles: the log against the rules, the GM's words against
# the log. A clean battle gives nothing; each planted fault gives its line. ------------------

def _turn(session):
    return _w(solo_log.append, session_id=session["id"], kind="turn",
              data={"player": "I fight.", "reply": None, "checks": []})


def _say(started, reply):
    _w(solo_log.finish_turn, event_id=started["id"], reply=reply, checks=[])


def _check(session):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: solo_reconcile.reconcile(tx, session_id=session["id"]))


def _plant(session, kind, data):
    return _w(solo_log.append, session_id=session["id"], kind=kind, data=data)


def _plant_attack(session, data):
    """A foe attack written straight to the log, with the sheet change it plans, so only
    what the test changed is wrong."""
    event = _plant(session, "foe_attack", data)
    _w(solo_changes.change, session_id=session["id"], changes=data["changes"],
       reason="planted", source=event["id"])
    return event


@pytest.mark.neo4j
def test_a_battle_the_gm_tells_truly_is_clean(session):
    _start(session)
    t = _turn(session)
    _add(session)
    _add(session, block=SCRAPPER, who="Scrapper gang", count=4)
    _attack(session, 16, 3, 4, foe="Test Bog Brute", attack="Maul", target="Alyssa")
    _hurt(session, "Scrapper gang", 15)
    _say(t, "The Test Bog Brute rolls a natural 16 (23 against your AC 19) and hits: 7 "
            "damage, and you're stuck. You're down to 26 HP. Two of the Scrapper gang fall; "
            "2 Scrapper gang remain.")
    assert _check(session) == []


@pytest.mark.neo4j
def test_a_trigger_the_roll_did_not_earn_is_reported(session):
    _start(session)
    _add(session)
    out = _attack(session, 11, 3, 4, foe="Test Bog Brute", attack="Maul", target="Alyssa")
    planted = {k: v for k, v in out["event"].items() if k not in ("id", "seq", "at", "kind")}
    planted["fired"] = [*planted["fired"], {"kind": "natural_at_least", "rider": "It roars.",
                                            "effects": []}]
    bad = _plant_attack(session, planted)
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(bad["seq"], "foe")]
    assert "natural 11" in found[0].detail


@pytest.mark.neo4j
def test_a_foe_attack_the_gm_narrates_with_no_log_entry_is_reported(session):
    _start(session)
    _add(session)
    t = _turn(session)
    _say(t, "The Test Bog Brute swings its maul and hits you hard.")
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(t["seq"], "foe")]
    assert "Test Bog Brute" in found[0].detail


@pytest.mark.neo4j
def test_a_hedged_foe_attack_is_not_a_claim(session):
    _start(session)
    _add(session)
    t = _turn(session)
    _say(t, "If you stay, the Test Bog Brute will attack you next round.")
    assert _check(session) == []


@pytest.mark.neo4j
def test_mob_damage_that_did_not_spill_is_reported(session):
    _start(session)
    _add(session, block=SCRAPPER, who="Scrapper gang", count=4)
    roll = _w(solo_log.append, session_id=session["id"], kind="roll", data={
        "expression": "1d20", "dice": [], "modifier": 0, "total": 15, "critical": False,
        "reason": "", "who": "gm"})
    # 15 damage kills two scrappers and hurts a third; the planted event kills only one
    bad = _plant(session, "foe", {
        "action": "hurt", "who": "Scrapper gang", "amount": 15, "roll": roll["id"],
        "state": {"hp": 13, "max_hp": 28, "each": 7, "count": 3, "fallen": 1,
                  "group": True, "extras": False, "bloodied": False, "down": False}})
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(bad["seq"], "foe")]
    assert "spill" in found[0].detail


@pytest.mark.neo4j
def test_a_mob_count_the_log_never_held_is_reported(session):
    _start(session)
    _add(session, block=SCRAPPER, who="Scrapper gang", count=4)
    t = _turn(session)
    _hurt(session, "Scrapper gang", 15)
    _say(t, "Only one of the Scrapper gang falls; 3 Scrapper gang remain.")
    found = _check(session)
    assert {m.kind for m in found} == {"foe"} and len(found) == 2


@pytest.mark.neo4j
def test_a_limited_power_used_twice_is_reported(session):
    _start(session)
    _add(session)
    out = _attack(session, 5, foe="Test Bog Brute", attack="Spit", target="Alyssa")
    planted = {k: v for k, v in out["event"].items() if k not in ("id", "seq", "at", "kind")}
    bad = _plant_attack(session, planted)
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(bad["seq"], "foe")]
    assert "1/battle" in found[0].detail


@pytest.mark.neo4j
def test_a_foe_attack_whose_sheet_change_is_missing_is_reported(session):
    _start(session)
    _add(session)
    out = _attack(session, 16, 3, 4, foe="Test Bog Brute", attack="Maul", target="Alyssa")
    planted = {k: v for k, v in out["event"].items() if k not in ("id", "seq", "at", "kind")}
    bad = _plant(session, "foe_attack", planted)
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(bad["seq"], "foe")]
    assert "sheet" in found[0].detail



@pytest.mark.neo4j
def test_a_board_combatant_with_no_stat_block_is_not_held_to_foe_attacks(session):
    _start(session)
    _w(battle.place, session_id=session["id"], args={
        "action": "add", "who": "Reed lurker", "role": "spoiler", "range": "nearby"})
    t = _turn(session)
    _say(t, "The Reed lurker lunges and bites your arm.")
    assert _check(session) == []


# --- skeptic review: ways round the rules, each closed ---------------------------------------

@pytest.mark.neo4j
def test_a_foe_cannot_come_back_under_its_own_name_to_reset_its_uses(session):
    _start(session)
    _add(session)
    _attack(session, 5, foe="Test Bog Brute", attack="Spit", target="Alyssa")
    _w(battle.place, session_id=session["id"], args={"action": "remove",
                                                     "who": "Test Bog Brute"})
    with pytest.raises(ValueError, match="already been in this battle"):
        _add(session, who="Test Bog Brute")


@pytest.mark.neo4j
def test_a_planted_re_add_is_reported(session):
    _start(session)
    first = _add(session)
    data = {k: v for k, v in first.items() if k not in ("id", "seq", "at", "kind", "board")}
    bad = _plant(session, "foe", data)
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(bad["seq"], "foe")]
    assert "added again" in found[0].detail


@pytest.mark.neo4j
def test_damage_is_the_rolls_total_and_each_roll_hurts_once(session):
    _start(session)
    _add(session)
    rolled = _roll(session, 6)
    with pytest.raises(ValueError, match="deals 6"):
        _w(foes.hurt, session_id=session["id"],
           args={"foe": "Test Bog Brute", "amount": 99, "roll": rolled["id"]})
    out = _w(foes.hurt, session_id=session["id"],
             args={"foe": "Test Bog Brute", "roll": rolled["id"], "scale": "double"})
    assert out["amount"] == 12 and out["state"]["hp"] == 28
    with pytest.raises(ValueError, match="already hurt"):
        _w(foes.hurt, session_id=session["id"],
           args={"foe": "Test Bog Brute", "roll": rolled["id"]})


@pytest.mark.neo4j
def test_planted_damage_its_roll_did_not_deal_is_reported(session):
    _start(session)
    _add(session)
    rolled = _roll(session, 6)
    bad = _plant(session, "foe", {
        "action": "hurt", "who": "Test Bog Brute", "amount": 30, "roll": rolled["id"],
        "scale": "", "state": {"hp": 10, "max_hp": 40, "each": 40, "count": 1, "fallen": 0,
                               "group": False, "extras": False, "bloodied": True,
                               "down": False}})
    again = _plant(session, "foe", {
        "action": "hurt", "who": "Test Bog Brute", "amount": 6, "roll": rolled["id"],
        "scale": "", "state": {"hp": 4, "max_hp": 40, "each": 40, "count": 1, "fallen": 0,
                               "group": False, "extras": False, "bloodied": True,
                               "down": False}})
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(bad["seq"], "foe"), (again["seq"], "foe")]
    assert "not what roll" in found[0].detail and "second time" in found[1].detail


def _real_attack(session, *dice, attack="Maul"):
    _start(session)
    _add(session)
    out = _attack(session, *dice, foe="Test Bog Brute", attack=attack, target="Alyssa")
    return {k: v for k, v in out["event"].items() if k not in ("id", "seq", "at", "kind")}


@pytest.mark.neo4j
@pytest.mark.parametrize(("plant", "words"), [
    (lambda d: {**d, "critical": True}, "crit"),
    (lambda d: {**d, "damage": 99, "changes": [{"field": "hp_current", "delta": -99}]},
     "allows"),
    (lambda d: {**d, "changes": [{"field": "hp_current", "delta": -2}]}, "takes 2"),
    (lambda d: {**d, "changes": [*d["changes"][:1],
                                 {"field": "conditions", "add": ["stuck", "stunned"]}]},
     "stunned"),
    (lambda d: {**d, "fired": [{**d["fired"][0], "effects": [
        {**d["fired"][0]["effects"][0], "condition": "stunned"}]}, *d["fired"][1:]]},
     "doesn't give"),
    (lambda d: {**d, "target_defense": 12, "total": 23}, "AC is 19"),
])
def test_a_planted_attack_the_roll_does_not_back_is_reported(session, plant, words):
    planted = plant(_real_attack(session, 16, 3, 4))
    bad = _plant_attack(session, planted)
    found = [m for m in _check(session) if m.seq == bad["seq"]]
    assert found and all(m.kind == "foe" for m in found)
    assert any(words in m.detail for m in found), [m.detail for m in found]


@pytest.mark.neo4j
def test_a_sheet_change_that_does_not_match_its_attack_is_reported(session):
    planted = _real_attack(session, 16, 3, 4)
    event = _plant(session, "foe_attack", planted)
    _w(solo_changes.change, session_id=session["id"],
       changes=[{"field": "hp_current", "delta": -1}], reason="planted", source=event["id"])
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(event["seq"], "foe")]
    assert "sheet change" in found[0].detail
