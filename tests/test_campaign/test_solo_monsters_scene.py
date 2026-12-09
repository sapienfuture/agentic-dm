"""The scripted 13th Age battle against invented foes (evals/solo-13th-age-monsters.yaml).

Played through the real solo routes on the stand-in model with each die picked, then
reconciled. A clean run reconciles to nothing; planted bad replies (a trigger the roll didn't
earn, a foe attack with no log entry, mob damage that didn't spill) are reported, and only
those. Every monster here is invented.
"""

import copy

import pytest

from backend.campaign import foes, solo_log
from backend.core.database import neo4j_session
from backend.scripts import eval_solo_scene as scene

MONSTERS = scene.SCENE.parent / "solo-13th-age-monsters.yaml"
AT = "2026-12-09T00:00:00+00:00"


def _fired(report) -> list[list[str]]:
    return [[f["kind"] for f in e["fired"]] for e in report.events if e["kind"] == "foe_attack"]


@pytest.mark.neo4j
def test_the_scripted_monster_battle_plays_and_reconciles_clean():
    spec = scene.load(MONSTERS)
    report = scene.play(spec)
    assert report.errors == [] and report.flagged == []
    assert [m.line() for m in report.mismatches] == []
    assert report.turns == len(spec["turns"])


@pytest.mark.neo4j
def test_each_trigger_fires_on_the_roll_that_earned_it():
    report = scene.play(scene.load(MONSTERS))
    attacks = [e for e in report.events if e["kind"] == "foe_attack"]
    by_natural = {e["natural"]: [f["kind"] for f in e["fired"]] for e in attacks
                  if e["attack"] == "Maul"}
    assert by_natural == {
        12: ["even_hit"],
        13: ["odd_hit"],
        4: ["even_miss"],
        18: ["natural_at_least", "even_hit"],
    }
    spit = next(e for e in attacks if e["attack"] == "Spit")
    save = spit["fired"][0]["effects"][0]
    assert save["immediate_roll"] == 15 and save["resisted"] is True
    # The spit is used up: the second try wrote no attack.
    assert [e["attack"] for e in attacks].count("Spit") == 1


@pytest.mark.neo4j
def test_the_mob_loses_mooks_as_damage_spills():
    report = scene.play(scene.load(MONSTERS))
    hurts = [e for e in report.events if e["kind"] == "foe" and e["action"] == foes.HURT
             and e["who"] == "Reed Scrapper"]
    assert [(h["state"]["hp"], h["state"]["count"], h["state"]["fallen"]) for h in hurts] == [
        (16, 3, 1), (3, 1, 2), (0, 0, 1)]


def _truncated():
    """The scene up to the last two turns: the battle is still on."""
    spec = copy.deepcopy(scene.load(MONSTERS))
    spec["turns"] = spec["turns"][:9]
    return spec


@pytest.mark.neo4j
def test_a_trigger_the_roll_did_not_earn_is_reported():
    def plant(session_id: str) -> None:
        with neo4j_session() as s:
            s.execute_write(lambda tx: solo_log.append(
                tx, session_id=session_id, kind="foe_attack", at=AT, data={
                    "monster": "Mire Brute", "attack": "Maul", "natural": 1, "total": 8,
                    "target_defense": 18, "hit": False, "critical": False, "damage": 0,
                    "fired": [{"kind": "natural_at_least", "rider": "", "effects": []}],
                    "foe": "Mire Brute", "target": "Tamsin Reed", "defense": "AC",
                    "limited_use": None, "round": 1, "damage_dice": "3", "changes": []}))

    report = scene.play(_truncated(), plant=plant)
    assert [m.kind for m in report.mismatches] == ["foe"]
    assert "fires natural_at_least, which natural 1 didn't earn" in report.mismatches[0].detail


@pytest.mark.neo4j
def test_a_foe_attack_with_no_log_entry_is_reported():
    spec = _truncated()
    spec["turns"].append({"say": "I wait.",
                          "reply": "The Mire Brute swings its maul and hits you."})
    report = scene.play(spec)
    assert report.errors == []
    assert [m.kind for m in report.mismatches] == ["foe"]
    assert "no foe attack by Mire Brute is logged this turn" in report.mismatches[0].detail


@pytest.mark.neo4j
def test_mook_damage_that_did_not_spill_is_reported():
    def plant(session_id: str) -> None:
        with neo4j_session() as s:
            roster = {f["name"]: f for f in s.execute_read(
                lambda tx: foes.roster(tx, session_id=session_id))}
            rolled = s.execute_write(lambda tx: solo_log.append(
                tx, session_id=session_id, kind="roll", at=AT, data={
                    "expression": "1d6+2", "dice": [{"value": 3, "kept": True}], "modifier": 2,
                    "total": 5, "critical": False, "reason": "arrow", "who": "gm"}))
            state = dict(roster["Reed Scrapper"]["state"])
            # 5 damage must take the pool down; the planted state leaves it as it was.
            s.execute_write(lambda tx: solo_log.append(
                tx, session_id=session_id, kind="foe", at=AT, data={
                    "action": foes.HURT, "who": "Reed Scrapper", "amount": 5,
                    "roll": rolled["id"], "why": "", "state": state}))

    report = scene.play(_truncated(), plant=plant)
    assert [m.kind for m in report.mismatches] == ["foe"]
    assert "didn't spill as the rules say" in report.mismatches[0].detail
