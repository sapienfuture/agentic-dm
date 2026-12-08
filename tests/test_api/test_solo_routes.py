"""The solo routes: start or resume, a turn, a tray roll, the log, accept, reject and undo.

DM only, like the Lab chat. A restart (the in-process agents dropped) loses nothing:
the next turn and the log carry every turn, roll and sheet change in order.
"""

import pytest
from fastapi.testclient import TestClient

from backend.agents import solo_gm
from backend.api.main import app
from backend.campaign import roles
from backend.core.database import neo4j_session
from backend.model import fake
from backend.model.fake import Reply

SLUG = "test-solo-routes"
PC = f"hb:{SLUG}:alyssa"
TOKENS = {"k": "kira", "d": "the-dm", "s": "stranger"}


@pytest.fixture
def table(monkeypatch):
    from backend.api import auth

    def clean(s):
        s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": SLUG}).consume()
        s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": SLUG}).consume()

    with neo4j_session() as s:
        clean(s)
        s.run("CREATE (:Campaign {slug:$slug, name:'Solo', owner:'the-dm', "
              "system:'13th-age-2e'})", {"slug": SLUG}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira",
                                              role=roles.PLAYER))
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    monkeypatch.setattr(auth, "identify", lambda token: TOKENS.get(token, ""))
    client = TestClient(app)
    made = client.post("/api/table/character", **_as("k"),
                       json={"campaign": SLUG, "name": "Alyssa", "hp_max": 33})
    assert made.status_code == 200, made.text
    solo_gm.forget_agents()
    yield client
    solo_gm.forget_agents()
    with neo4j_session() as s:
        clean(s)


def _as(token):
    return {"headers": {"Authorization": f"Bearer {token}"}}


def _start(client, token="d", **extra):
    return client.post("/api/solo/session", **_as(token),
                       json={"campaign": SLUG, "pc": PC, **extra})


def _turn(client, session, message, *calls, reply="So it goes."):
    fake.script(Reply(reply, calls=tuple(calls)))
    return client.post("/api/solo/turn", **_as("d"),
                       json={"campaign": SLUG, "session": session, "message": message})


def _post(client, path, session, change, token="d"):
    return client.post(f"/api/solo/{path}", **_as(token),
                       json={"campaign": SLUG, "session": session, "change": change})


def _log(client, session, token="d"):
    return client.get(f"/api/solo/log?campaign={SLUG}&session={session}", **_as(token))


def _hp(client):
    got = client.get(f"/api/table/character?campaign={SLUG}&pc={PC}", **_as("d"))
    return got.json()["vitals"]["hp_current"]


def _hit(delta, why="a hit"):
    return ("change_sheet", {"pc": PC, "changes": [{"field": "hp_current", "delta": delta}],
                             "why": why})


@pytest.mark.neo4j
def test_only_the_dm_may_play_solo(table):
    assert _start(table, "k").status_code == 403
    assert _start(table, "s").status_code == 403
    session = _start(table).json()["session"]["id"]
    assert _log(table, session, "k").status_code == 403
    refused = table.post("/api/solo/roll", **_as("k"),
                         json={"campaign": SLUG, "session": session, "expression": "1d20"})
    assert refused.status_code == 403


@pytest.mark.neo4j
def test_start_resumes_and_returns_the_log(table):
    first = _start(table).json()
    assert first["session"]["pc"] == PC and first["events"] == []
    table.post("/api/solo/roll", **_as("d"),
               json={"campaign": SLUG, "session": first["session"]["id"],
                     "expression": "1d20"})
    again = _start(table).json()
    assert again["session"]["id"] == first["session"]["id"]
    assert [e["kind"] for e in again["events"]] == ["roll"]
    assert _start(table, fresh=True).json()["session"]["id"] != first["session"]["id"]


@pytest.mark.neo4j
def test_an_unknown_or_foreign_session_is_404(table):
    assert _log(table, "nope").status_code == 404
    got = table.get("/api/solo/log?campaign=elsewhere&session=nope", **_as("d"))
    assert got.status_code in (403, 404)


@pytest.mark.neo4j
def test_a_turn_returns_the_reply_and_its_new_events(table):
    session = _start(table).json()["session"]["id"]
    got = _turn(table, session, "I swing.", ("roll", {"expression": "1d20+4"}), _hit(-6))
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["reply"] == "So it goes."
    assert [e["kind"] for e in body["events"]] == ["turn", "roll", "sheet_change"]
    assert body["turn"]["player"] == "I swing."
    assert body["checks"] == [] and body["pending"] == [] and body["battle"] is None
    assert _hp(table) == 27


@pytest.mark.neo4j
def test_a_tray_roll_is_logged_and_bad_notation_is_400(table):
    session = _start(table).json()["session"]["id"]
    rolled = table.post("/api/solo/roll", **_as("d"), json={
        "campaign": SLUG, "session": session, "expression": "1d20+3", "reason": "icon"})
    assert rolled.status_code == 200
    event = rolled.json()["event"]
    assert event["who"] == "tray" and event["modifier"] == 3
    bad = table.post("/api/solo/roll", **_as("d"), json={
        "campaign": SLUG, "session": session, "expression": "lots"})
    assert bad.status_code == 400
    assert len(_log(table, session).json()["events"]) == 1


@pytest.mark.neo4j
def test_damage_to_zero_waits_until_accept(table):
    session = _start(table).json()["session"]["id"]
    body = _turn(table, session, "The ogre.", _hit(-33, "ogre")).json()
    change = body["events"][-1]
    assert change["status"] == "proposed" and _hp(table) == 33
    assert [p["id"] for p in _log(table, session).json()["pending"]] == [change["id"]]
    accepted = _post(table, "accept", session, change["id"])
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["vitals"]["hp_current"] == 0
    assert _hp(table) == 0
    assert _log(table, session).json()["pending"] == []


@pytest.mark.neo4j
def test_reject_leaves_the_sheet_for_good(table):
    session = _start(table).json()["session"]["id"]
    change = _turn(table, session, "The ogre.", _hit(-50)).json()["events"][-1]
    assert _post(table, "reject", session, change["id"]).status_code == 200
    assert _hp(table) == 33
    assert _post(table, "accept", session, change["id"]).status_code == 409
    assert _hp(table) == 33


@pytest.mark.neo4j
def test_undo_restores_and_a_second_undo_is_refused(table):
    session = _start(table).json()["session"]["id"]
    change = _turn(table, session, "Hit.", _hit(-4)).json()["events"][-1]
    undone = _post(table, "undo", session, change["id"])
    assert undone.status_code == 200
    assert undone.json()["vitals"]["hp_current"] == 33
    again = _post(table, "undo", session, change["id"])
    assert again.status_code == 409
    assert undone.json()["event"]["id"] in again.json()["detail"]
    assert _post(table, "undo", session, "no-such-change").status_code == 404


@pytest.mark.neo4j
def test_a_restart_loses_nothing(table):
    session = _start(table).json()["session"]["id"]
    _turn(table, session, "We fight.", ("escalation", {"action": "start"}),
          ("roll", {"expression": "1d20"}), reply="Battle!")
    _turn(table, session, "I hit back.", _hit(-3), reply="You bleed.")
    table.post("/api/solo/roll", **_as("d"),
               json={"campaign": SLUG, "session": session, "expression": "1d8"})

    solo_gm.forget_agents()  # the process restarted

    body = _turn(table, session, "What now?", reply="Onward.").json()
    sent = fake.requests[-1].messages
    said = [m["content"] for m in sent]
    assert said[:4] == ["We fight.", "Battle!", "I hit back.", "You bleed."]
    assert said[-1] == "What now?"
    assert body["battle"] == {"round": 1, "escalation": 0}
    kinds = [e["kind"] for e in _log(table, session).json()["events"]]
    assert kinds == ["turn", "battle_start", "round", "roll", "turn", "sheet_change",
                     "roll", "turn"]
    log = _log(table, session).json()["events"]
    assert [e["seq"] for e in log] == list(range(1, 9))
    assert [e["reply"] for e in log if e["kind"] == "turn"] == [
        "Battle!", "You bleed.", "Onward."]


@pytest.mark.neo4j
def test_a_session_from_another_table_is_not_found_through_this_one(table):
    other = "test-solo-routes-other"
    with neo4j_session() as s:
        s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": other}).consume()
        s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": other}).consume()
        s.run("CREATE (:Campaign {slug:$slug, name:'Other', owner:'the-dm', "
              "system:'13th-age-2e'})", {"slug": other}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=other, reader="kira",
                                              role=roles.PLAYER))
    try:
        made = table.post("/api/table/character", **_as("k"),
                          json={"campaign": other, "name": "Brun", "hp_max": 20})
        assert made.status_code == 200, made.text
        theirs = table.post("/api/solo/session", **_as("d"), json={
            "campaign": other, "pc": f"hb:{other}:brun"}).json()["session"]["id"]
        change = _turn_at(table, other, theirs, _hit_pc(f"hb:{other}:brun", -2))
        assert _log(table, theirs).status_code == 404
        assert _turn(table, theirs, "Hello.").status_code == 404
        rolled = table.post("/api/solo/roll", **_as("d"), json={
            "campaign": SLUG, "session": theirs, "expression": "1d20"})
        assert rolled.status_code == 404
        for path in ("accept", "reject", "undo"):
            assert _post(table, path, theirs, change).status_code == 404
        # Nothing reached the other table's log through this one.
        got = table.get(f"/api/solo/log?campaign={other}&session={theirs}", **_as("d"))
        assert [e["kind"] for e in got.json()["events"]] == ["turn", "sheet_change"]
    finally:
        with neo4j_session() as s:
            s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n",
                  {"slug": other}).consume()
            s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": other}).consume()


def _hit_pc(pc, delta):
    return ("change_sheet", {"pc": pc, "changes": [{"field": "hp_current", "delta": delta}],
                             "why": "a hit"})


def _turn_at(client, campaign, session, *calls):
    fake.script(Reply("Ow.", calls=tuple(calls)))
    got = client.post("/api/solo/turn", **_as("d"),
                      json={"campaign": campaign, "session": session, "message": "Hit."})
    assert got.status_code == 200, got.text
    return got.json()["events"][-1]["id"]


@pytest.mark.neo4j
def test_a_ruling_the_gm_made_rides_on_the_saved_turn(table):
    """The screen marks a ruling invented only from this list, never from the prose."""
    session = _start(table).json()["session"]["id"]
    ruled = ("make_ruling", {"ruling": "Jumping the gap is a hard check (DC 20).",
                             "reason": "no rule covers it"})
    body = _turn(table, session, "I leap the gap.", ruled, reply="You gather yourself.").json()
    expected = [{"ruling": "Jumping the gap is a hard check (DC 20).",
                 "reason": "no rule covers it"}]
    assert body["turn"]["rulings"] == expected
    (saved,) = [e for e in _log(table, session).json()["events"] if e["kind"] == "turn"]
    assert saved["rulings"] == expected


@pytest.mark.neo4j
def test_a_turn_with_no_ruling_saves_none(table):
    session = _start(table).json()["session"]["id"]
    body = _turn(table, session, "I look around.").json()
    assert body["turn"]["rulings"] == []


@pytest.mark.neo4j
def test_the_character_carries_the_systems_status_labels(table):
    """Staggered is the system's call, sent with the sheet; the screen only shows it."""
    assert _character(table)["labels"] == []
    session = _start(table).json()["session"]["id"]
    _turn(table, session, "Hit.", _hit(-17))
    assert _character(table)["labels"] == ["staggered"]


def _character(client):
    got = client.get(f"/api/table/character?campaign={SLUG}&pc={PC}", **_as("d"))
    assert got.status_code == 200, got.text
    return got.json()
