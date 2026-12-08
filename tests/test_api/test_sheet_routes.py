"""What the solo screen asks the table: its system's sheet, and a character's change log."""

import pytest
from fastapi.testclient import TestClient

from backend.api.main import app
from backend.campaign import roles
from backend.core.database import neo4j_session

SLUG = "test-sheet-routes"
PC = f"hb:{SLUG}:alyssa"
TOKENS = {"k": "kira", "b": "brannock", "d": "the-dm", "s": "stranger"}


@pytest.fixture
def table(monkeypatch):
    from backend.api import auth

    def clean(s):
        s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": SLUG}).consume()
        s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": SLUG}).consume()

    with neo4j_session() as s:
        clean(s)
        s.run("CREATE (:Campaign {slug:$slug, name:'Sheet Routes', owner:'the-dm', "
              "system:'13th-age-2e'})", {"slug": SLUG}).consume()
        for reader in ("kira", "brannock"):
            s.execute_write(lambda tx, r=reader: roles.seat(
                tx, slug=SLUG, reader=r, role=roles.PLAYER))
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    monkeypatch.setattr(auth, "identify", lambda token: TOKENS.get(token, ""))
    client = TestClient(app)
    made = client.post("/api/table/character", **_as("k"),
                       json={"campaign": SLUG, "name": "Alyssa", "hp_max": 33})
    assert made.status_code == 200, made.text
    yield client
    with neo4j_session() as s:
        clean(s)


def _as(token):
    return {"headers": {"Authorization": f"Bearer {token}"}}


def _write(client, token, patch):
    return client.post("/api/table/character/state", **_as(token),
                       json={"campaign": SLUG, "pc": PC, **patch})


@pytest.mark.neo4j
def test_the_system_route_names_the_sheet_and_conditions(table):
    got = table.get(f"/api/table/system?campaign={SLUG}", **_as("k"))
    assert got.status_code == 200
    body = got.json()
    assert body["key"] == "13th-age-2e" and body["name"] == "13th Age 2nd Edition"
    fields = {f["name"]: f for f in body["fields"]}
    assert fields["recoveries"]["kind"] == "whole" and fields["recoveries"]["min"] == 0
    assert fields["recoveries"]["in_play"] is True
    powers = fields["powers"]
    assert powers["kind"] == "records"
    usage = {s["name"]: s for s in powers["subfields"]}["usage"]
    assert usage["choices"] == ["at-will", "per battle", "per arc", "daily"]
    assert "dazed" in body["conditions"]
    assert fields["conditions"]["vocabulary"] == "conditions"


@pytest.mark.neo4j
def test_the_system_route_is_for_seats_only(table):
    assert table.get(f"/api/table/system?campaign={SLUG}", **_as("s")).status_code == 403


@pytest.mark.neo4j
def test_a_13th_age_sheet_writes_through_the_route_and_is_logged(table):
    assert _write(table, "k", {"recoveries": 7, "powers": [
        {"name": "Smite", "usage": "per battle"}]}).status_code == 200
    assert _write(table, "d", {"hp_current": 12, "why": "roll:r1"}).status_code == 200
    log = table.get(f"/api/table/character/log?campaign={SLUG}&pc={PC}", **_as("b"))
    assert log.status_code == 200
    entries = log.json()["changes"]
    assert [(e["field"], e["why"]) for e in entries][0] == ("hp_current", "roll:r1")
    assert {e["field"] for e in entries} == {"hp_current", "recoveries", "powers"}


@pytest.mark.neo4j
def test_a_5e_only_field_is_refused_as_unknown_and_nothing_changes(table):
    assert _write(table, "k", {"hit_dice_left": 1}).status_code == 422
    assert _write(table, "k", {"recoveries": 7, "hit_dice_left": 1}).status_code == 422
    assert _write(table, "k", {"skulls": 9}).status_code == 400
    got = table.get(f"/api/table/character?campaign={SLUG}&pc={PC}", **_as("k")).json()
    assert got["vitals"]["recoveries"] == 8 and got["vitals"]["skulls"] == 0
    log = table.get(f"/api/table/character/log?campaign={SLUG}&pc={PC}", **_as("k"))
    assert log.json()["changes"] == []


@pytest.mark.neo4j
def test_write_authority_is_unchanged(table):
    assert _write(table, "b", {"recoveries": 1}).status_code == 403
    assert _write(table, "s", {"recoveries": 1}).status_code == 403


@pytest.mark.neo4j
def test_the_log_has_the_same_read_access_as_the_character(table):
    url = f"/api/table/character/log?campaign={SLUG}&pc={PC}"
    assert table.get(url, **_as("s")).status_code == 403
    missing = table.get(f"/api/table/character/log?campaign={SLUG}&pc=hb:{SLUG}:ghost",
                        **_as("k"))
    assert missing.status_code == 404


@pytest.mark.neo4j
def test_a_player_sees_seat_names_in_the_log_and_the_dm_sees_readers(table):
    _write(table, "d", {"hp_current": 12})
    url = f"/api/table/character/log?campaign={SLUG}&pc={PC}"
    as_dm = table.get(url, **_as("d")).json()["changes"][0]
    as_player = table.get(url, **_as("k")).json()["changes"][0]
    assert as_dm["by"] == "the-dm"
    assert as_player["by_me"] is False and as_dm["by_me"] is True


@pytest.mark.neo4j
def test_a_null_field_means_left_alone_as_it_did_before(table):
    assert _write(table, "k", {"recoveries": 6, "notes": None, "powers": None}).status_code == 200
    got = table.get(f"/api/table/character?campaign={SLUG}&pc={PC}", **_as("k")).json()
    assert got["vitals"]["recoveries"] == 6 and got["vitals"]["notes"] == ""


@pytest.mark.neo4j
def test_a_reason_is_bounded(table):
    assert _write(table, "k", {"recoveries": 6, "why": "x" * 201}).status_code == 422
