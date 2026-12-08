"""The speech front door: engine choice, output shapes, and no audio left on disk."""

from __future__ import annotations

import asyncio
import importlib.util
import os

import pytest

from backend.core.config import settings
from backend.speech.engine import Clip, Line
from backend.speech.fake import FakeEngine
from backend.speech.front import get_engine
from backend.speech.local import LocalEngine


def run(coro):
    return asyncio.run(coro)


async def _collect(aiter):
    return [item async for item in aiter]


async def _chunks(*parts: bytes):
    for part in parts:
        yield part


def test_get_engine_follows_settings(monkeypatch):
    monkeypatch.setattr(settings, "speech_engine", "fake")
    assert isinstance(get_engine(), FakeEngine)
    monkeypatch.setattr(settings, "speech_engine", "local")
    assert isinstance(get_engine(), LocalEngine)


def test_local_engine_names_its_model_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "speech_local_model", "some-model")
    assert LocalEngine().model == "some-model"


def test_fake_clip_is_canned_text():
    engine = FakeEngine(clip_text="what does grappled do")
    clip = run(engine.transcribe_clip(b"\x00\x01", mime="audio/wav"))
    assert clip == Clip(text="what does grappled do")


def test_fake_stream_yields_lines_with_speaker_and_times():
    engine = FakeEngine()
    lines = run(_collect(engine.stream(_chunks(b"a", b"b", b"c"))))
    assert lines and all(isinstance(line, Line) for line in lines)
    for line in lines:
        assert line.text and line.speaker
        assert 0 <= line.start < line.end
    assert [line.start for line in lines] == sorted(line.start for line in lines)


def test_fake_engine_writes_no_audio_when_keep_audio_is_off(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "audio_dir", tmp_path / "audio")
    monkeypatch.setattr(settings, "speech_keep_audio", False)
    engine = FakeEngine()
    run(engine.transcribe_clip(b"audio-bytes", mime="audio/webm"))
    run(_collect(engine.stream(_chunks(b"audio-bytes"))))
    assert not (tmp_path / "audio").exists() or not any((tmp_path / "audio").rglob("*"))


def test_keep_audio_defaults_off():
    assert settings.speech_keep_audio is False


@pytest.mark.speech_local
@pytest.mark.skipif(
    os.environ.get("RUN_SPEECH_LOCAL") != "1" or importlib.util.find_spec("whisperlivekit") is None,
    reason="runs only on Seth's Mac: `uv sync --group speech`, then RUN_SPEECH_LOCAL=1",
)
def test_local_engine_transcribes_a_silent_clip_without_error():
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    clip = run(LocalEngine().transcribe_clip(buf.getvalue(), mime="audio/wav"))
    assert isinstance(clip, Clip)
