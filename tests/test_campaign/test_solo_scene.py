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
