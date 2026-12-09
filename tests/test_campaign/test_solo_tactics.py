"""The tactics counter: foes' logged intents scored against a bar, read from the log alone.

No Neo4j: the counter takes events as `solo_log.events` gives them.
"""

from backend.campaign import solo_reconcile

HERO = "Tamsin"


def _e(seq, kind, **data):
    return {"id": f"s#{seq}", "seq": seq, "at": "", "kind": kind, **data}


def _scenario(blocker_intent="intercept", archer_intent="hold back", flee_intent="retreat"):
    return [
        _e(1, "battle_start"), _e(2, "round", round=1, escalation=0),
        _e(3, "position", action="add", who="Brute", side="foe", role="blocker",
           range="nearby", flees=False),
        _e(4, "position", action="add", who="Archer", side="foe", role="archer",
           range="far away", flees=False),
        _e(5, "position", action="add", who="Goblin", side="foe", role="troop",
           range="nearby", flees=True),
        _e(6, "position", action="engage", who="Brute", target=HERO, intent=blocker_intent,
           ranges={"Brute": "engaged"}),
        _e(7, "position", action="hold", who="Archer", intent=archer_intent),
        _e(8, "position", action="mark", who="Goblin"),
        _e(9, "position", action="remove", who="Goblin", intent=flee_intent),
    ]


BAR = [
    {"name": "intercepts", "role": "blocker", "intents": ["intercept"], "scenarios_at_least": 2},
    {"name": "archers hold", "role": "archer", "intents": ["engage", "intercept"],
     "moves_at_most": 0},
    {"name": "fleers flee", "intents": ["retreat"], "bloodied_fleers": True},
]


def _moves(*scenarios):
    return [solo_reconcile.foe_moves(events, HERO) for events in scenarios]


def test_foe_moves_carry_role_intent_and_whether_bloodied():
    moves = solo_reconcile.foe_moves(_scenario(), HERO)
    assert [(m["who"], m["action"], m["role"], m["intent"], m["bloodied"]) for m in moves] == [
        ("Brute", "engage", "blocker", "intercept", False),
        ("Archer", "hold", "archer", "hold back", False),
        ("Goblin", "mark", "troop", "", False),
        ("Goblin", "remove", "troop", "retreat", True),
    ]
    assert moves[-1]["flees"] is True


def test_good_play_meets_the_bar():
    tallies = solo_reconcile.score_tactics(_moves(_scenario(), _scenario()), BAR)
    assert [(t.name, t.ok) for t in tallies] == [
        ("intercepts", True), ("archers hold", True), ("fleers flee", True)]
    assert tallies[0].detail.startswith("2 of 2")


def test_bland_play_fails_each_line():
    bland = _scenario("engage", "engage", "engage")
    tallies = solo_reconcile.score_tactics(_moves(bland, bland), BAR)
    assert [t.ok for t in tallies] == [False, False, False]


def test_one_missed_intercept_is_below_a_bar_of_two():
    tallies = solo_reconcile.score_tactics(_moves(_scenario(), _scenario("engage")), BAR)
    assert tallies[0].ok is False and tallies[0].detail.startswith("1 of 2")


def test_a_fleer_never_bloodied_cannot_pass_the_flee_line():
    calm = [e for e in _scenario() if e.get("action") not in ("mark", "remove")]
    tallies = solo_reconcile.score_tactics(_moves(calm), BAR)
    assert tallies[2].ok is False and "none" in tallies[2].detail


def test_an_unknown_bar_line_is_an_error():
    import pytest
    with pytest.raises(ValueError, match="bar"):
        solo_reconcile.score_tactics(_moves(_scenario()), [{"name": "x", "role": "archer"}])
