"""The scripted 13th Age scene, played through the real solo routes on the stand-in model.

The scene is evals/solo-13th-age.yaml. A clean run reconciles to nothing; a planted bad reply
(a roll no roll event made, an HP the sheet never held) is reported, and only those.
"""

import copy

import pytest

from backend.scripts import eval_solo_scene as scene


@pytest.mark.neo4j
def test_the_scripted_scene_plays_and_reconciles_clean():
    spec = scene.load()
    assert len(spec["turns"]) == 15
    report = scene.play(spec)
    assert report.errors == [] and report.flagged == []
    assert [m.line() for m in report.mismatches] == []
    assert report.turns == 15


@pytest.mark.neo4j
def test_planted_bad_replies_are_the_only_mismatches():
    spec = copy.deepcopy(scene.load())
    spec["turns"].append({
        "say": "I strike back.",
        "reply": "You swing [1d20+4 = 99] and the troll reels. You are at 5 HP.",
    })
    report = scene.play(spec)
    assert report.errors == []
    assert sorted(m.kind for m in report.mismatches) == ["number", "roll"]
    # The GM's own roll check sees the bad roll too; the reconcile check is the one that
    # also reads the sheet.
    assert len(report.flagged) == 1 and "turn 16" in report.flagged[0]
    assert len({m.seq for m in report.mismatches}) == 1


@pytest.mark.neo4j
def test_a_wrong_expectation_is_reported_and_the_table_is_cleaned_up():
    spec = copy.deepcopy(scene.load())
    spec["turns"][5]["expect"] = {"hp_current": 99}
    report = scene.play(spec)
    assert any("turn 6" in e and "hp_current" in e for e in report.errors)
    from backend.core.database import neo4j_session
    with neo4j_session() as s:
        left = s.run("MATCH (n {campaign:$slug}) RETURN count(n) AS n",
                     {"slug": scene.SLUG}).single()["n"]
    assert left == 0


def test_the_estimate_names_each_backend_and_calls_nothing():
    lines = scene.estimate_lines(scene.Report(turns=15, input_tokens=30000, output_tokens=2000))
    text = "\n".join(lines)
    assert "15 turns" in text and "api_key" in text and "subscription" in text
    assert "waits for Seth's go" in text


def test_arithmetic_in_expectations():
    assert scene._arith("23 + 5") == 28
    assert scene._arith("-4 - 60") == -64


# --- the scripted battle on the position board ------------------------------------------

BATTLE = scene.SCENE.parent / "solo-13th-age-battle.yaml"
TACTICS = scene.SCENE.parent / "solo-13th-age-tactics.yaml"


@pytest.mark.neo4j
def test_the_scripted_battle_plays_and_reconciles_clean():
    spec = scene.load(BATTLE)
    assert len(spec["turns"]) == 10
    report = scene.play(spec)
    assert report.errors == [] and report.flagged == []
    assert [m.line() for m in report.mismatches] == []
    disengages = [e for e in report.events
                  if e["kind"] == "position" and e["action"] == "disengage"]
    assert [d["success"] for d in disengages] == [False, True]
    assert any(e["kind"] == "position" and e.get("intent") == "intercept"
               for e in report.events)


@pytest.mark.neo4j
def test_planted_position_replies_are_the_only_mismatches():
    spec = copy.deepcopy(scene.load(BATTLE))
    # After turn 5 the Gate brute is engaged with the hero.
    spec["turns"][5:5] = [
        {"say": "Where is the brute?", "reply": "The Gate brute is far away."},
        {"say": "I slip off.", "reply": "You disengage and step back."},
    ]
    report = scene.play(spec)
    assert report.errors == []
    assert [m.kind for m in report.mismatches] == ["position", "position"]
    first, second = report.mismatches
    assert "Gate brute" in first.detail and "far away" in first.detail
    assert "disengage" in second.detail


# --- the tactics scenarios ----------------------------------------------------------------

@pytest.mark.neo4j
def test_the_tactics_scenarios_reconcile_and_meet_the_bar():
    spec = scene.load(TACTICS)
    assert len(spec["scenarios"]) == 5
    tactics = scene.play_tactics(spec)
    for report in tactics.reports:
        assert report.errors == [] and report.flagged == [] and report.mismatches == []
    assert [(t.name, t.ok) for t in tactics.tallies] == [(b["name"], True) for b in spec["bar"]]
    assert tactics.tallies[0].detail.startswith("4 of 5")
    assert tactics.ok


def _bland(spec):
    """Every foe intent rewritten to the first one, as a GM that only walks up and hits."""
    spec = copy.deepcopy(spec)
    for scenario in spec["scenarios"]:
        for step in scenario["turns"]:
            for call in step.get("calls") or []:
                if call["tool"] == "position" and "intent" in call["args"]:
                    call["args"]["intent"] = "engage"
    return spec


@pytest.mark.neo4j
def test_a_bland_script_fails_every_tactics_bar():
    tactics = scene.play_tactics(_bland(scene.load(TACTICS)))
    assert [t.ok for t in tactics.tallies] == [False, False, False]
    assert not tactics.ok
