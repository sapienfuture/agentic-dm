"""Push-to-talk routes: which engine, warm it, turn a spoken clip into text.

DM only, like every solo route (`dm_only`). The engine here is the fake one, so no model
loads; what is checked is the door: the format, the size cap, the chair, and that no audio
is written anywhere.
"""

import struct

import pytest
from fastapi.testclient import TestClient

from backend.api.main import app
from backend.campaign import roles
from backend.core.config import settings
from backend.core.database import neo4j_session

SLUG = "test-solo-speech"
TOKENS = {"k": "kira", "d": "the-dm", "s": "stranger"}
MAX_BYTES = 2 * 1024 * 1024


def wav_of(samples: bytes, *, rate=16000, channels=1) -> bytes:
    block = channels * 2
    fmt = struct.pack("<HHIIHH", 1, channels, rate, rate * block, block, 16)
    body = (b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt
            + b"data" + struct.pack("<I", len(samples)) + samples)
    return b"RIFF" + struct.pack("<I", len(body)) + body


GOOD = wav_of(b"\x01\x00" * 16000)


@pytest.fixture
def table(monkeypatch, tmp_path):
    from backend.api import auth

    def clean(s):
        s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": SLUG}).consume()
        s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": SLUG}).consume()

    with neo4j_session() as s:
        clean(s)
        s.run("CREATE (:Campaign {slug:$slug, name:'Solo', owner:'the-dm'})",
              {"slug": SLUG}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira", role=roles.PLAYER))
    monkeypatch.setattr(auth, "readers", lambda: {"x": "owner"})
    monkeypatch.setattr(auth, "identify", lambda token: TOKENS.get(token, ""))
    monkeypatch.setattr(settings, "speech_engine", "fake")
    monkeypatch.setattr(settings, "audio_dir", tmp_path / "audio")
    yield TestClient(app)
    with neo4j_session() as s:
        clean(s)


def _as(token):
    return {"headers": {"Authorization": f"Bearer {token}"}}


def _clip(client, body, token="d"):
    return client.post(f"/api/solo/speech?campaign={SLUG}", content=body,
                       headers={**_as(token)["headers"], "Content-Type": "audio/wav"})


@pytest.mark.neo4j
def test_the_engine_is_named_so_the_button_knows_whether_to_show(table, monkeypatch):
    got = table.get(f"/api/solo/speech?campaign={SLUG}", **_as("d"))
    assert got.status_code == 200 and got.json() == {"engine": "fake"}
    monkeypatch.setattr(settings, "speech_engine", "local")
    got = table.get(f"/api/solo/speech?campaign={SLUG}", **_as("d"))
    assert got.json() == {"engine": "local"}


@pytest.mark.neo4j
def test_a_good_clip_comes_back_as_text(table):
    got = _clip(table, GOOD)
    assert got.status_code == 200, got.text
    assert got.json() == {"text": "what does grappled do"}


@pytest.mark.neo4j
def test_warm_loads_the_model_and_says_so(table):
    got = table.post(f"/api/solo/speech/warm?campaign={SLUG}", **_as("d"))
    assert got.status_code == 200 and got.json() == {"engine": "fake", "ready": True}


@pytest.mark.neo4j
@pytest.mark.parametrize("bad", [
    wav_of(b"\x01\x00" * 100, channels=2),
    wav_of(b"\x01\x00" * 100, rate=44100),
    b"not audio at all",
    b"",
])
def test_the_wrong_format_is_a_400_that_says_why(table, bad):
    got = _clip(table, bad)
    assert got.status_code == 400
    assert got.json()["detail"]


@pytest.mark.neo4j
def test_a_clip_over_two_megabytes_is_a_413(table):
    got = _clip(table, wav_of(b"\x01\x00" * (MAX_BYTES // 2)))
    assert got.status_code == 413


@pytest.mark.neo4j
def test_a_chunked_clip_over_the_cap_is_refused_as_it_streams_in(table):
    big = wav_of(b"\x01\x00" * (MAX_BYTES // 2))
    got = _clip(table, (big[i : i + 65536] for i in range(0, len(big), 65536)))  # no length
    assert got.status_code == 413


@pytest.mark.neo4j
def test_a_declared_length_over_the_cap_is_refused_before_reading(table):
    got = table.post(f"/api/solo/speech?campaign={SLUG}", content=GOOD,
                     headers={**_as("d")["headers"], "Content-Length": str(MAX_BYTES + 1)})
    assert got.status_code == 413


@pytest.mark.neo4j
def test_a_clip_just_under_the_cap_is_taken(table):
    body = wav_of(b"\x01\x00" * ((MAX_BYTES - 44) // 2))
    assert len(body) <= MAX_BYTES
    assert _clip(table, body).status_code == 200


@pytest.mark.neo4j
@pytest.mark.parametrize("token", ["k", "s"])
def test_only_the_dm_chair_may_speak(table, token):
    assert _clip(table, GOOD, token).status_code == 403
    assert table.get(f"/api/solo/speech?campaign={SLUG}", **_as(token)).status_code == 403
    assert table.post(f"/api/solo/speech/warm?campaign={SLUG}",
                      **_as(token)).status_code == 403


@pytest.mark.neo4j
def test_no_audio_is_written_to_disk(table, tmp_path):
    assert _clip(table, GOOD).status_code == 200
    assert _clip(table, b"junk").status_code == 400
    assert not (tmp_path / "audio").exists() or not list((tmp_path / "audio").rglob("*"))
    assert not list(tmp_path.rglob("*.wav"))
