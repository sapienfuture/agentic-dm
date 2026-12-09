"""LocalEngine's own logic, run against a stand-in for whisperlivekit's classes.

The real model only runs on Seth's Mac (the `speech_local` test); this checks what
LocalEngine does with the library's replies: speaker labels, order, and no repeats.
"""

from __future__ import annotations

import asyncio
import struct
import sys
import types
from types import SimpleNamespace

import pytest

from backend.core.config import settings
from backend.speech import local
from backend.speech.engine import Clip, Line
from backend.speech.local import LocalEngine, _speaker
from backend.speech.wav import WavError


def _chunk(name: bytes, body: bytes) -> bytes:
    return name + struct.pack("<I", len(body)) + body


def _wav(audio: bytes, *, rate: int = 16000, extra: bytes = b"") -> bytes:
    fmt = _chunk(b"fmt ", struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16))
    body = b"WAVE" + fmt + extra + _chunk(b"data", audio)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def run(coro):
    return asyncio.run(coro)


def seg(text, speaker, start, end):
    return SimpleNamespace(text=text, speaker=speaker, start=start, end=end)


class FakeProcessor:
    """Replies like AudioProcessor: each update carries every settled line so far."""

    received: list[bytes] = []
    cleaned = False

    def __init__(self, **kwargs):
        assert kwargs["pcm_input"] is True
        self.done = asyncio.Event()

    async def create_tasks(self):
        async def results():
            await self.done.wait()
            yield SimpleNamespace(lines=[seg("hello there", 1, 0.0, 1.2), seg("", 1, 1.2, 1.3)])
            yield SimpleNamespace(
                lines=[seg("hello there", 1, 0.0, 1.2), seg(" grappled? ", 2, 1.5, 2.5)]
            )
            yield SimpleNamespace(
                lines=[seg("hello there", 1, 0.0, 1.2), seg(" grappled? ", 2, 1.5, 2.5)]
            )

        return results()

    async def process_audio(self, message):
        if message:
            FakeProcessor.received.append(message)
        else:
            self.done.set()

    async def cleanup(self):
        FakeProcessor.cleaned = True


@pytest.fixture(autouse=True)
def _stand_in(monkeypatch):
    module = types.ModuleType("whisperlivekit")
    module.TranscriptionEngine = lambda **kw: SimpleNamespace(**kw)
    module.AudioProcessor = FakeProcessor
    monkeypatch.setitem(sys.modules, "whisperlivekit", module)
    local._load.cache_clear()
    FakeProcessor.received = []
    FakeProcessor.cleaned = False
    yield
    local._load.cache_clear()


async def _chunks(*parts):
    for part in parts:
        yield part


async def _collect(aiter):
    return [item async for item in aiter]


def test_stream_yields_each_settled_line_once_with_a_speaker_label():
    lines = run(_collect(LocalEngine().stream(_chunks(b"a", b"b"))))
    assert lines == [
        Line(text="hello there", speaker="Speaker 1", start=0.0, end=1.2),
        Line(text="grappled?", speaker="Speaker 2", start=1.5, end=2.5),
    ]
    assert FakeProcessor.received == [b"a", b"b"]
    assert FakeProcessor.cleaned


def test_the_model_name_comes_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "speech_local_model", "tiny")
    assert local._load("tiny", False).model_size == "tiny"
    assert LocalEngine().model == "tiny"


def test_clip_joins_the_lines_and_strips_a_wav_header():
    audio = b"\x01\x02" * 20000
    wav = _wav(audio, extra=_chunk(b"LIST", b"INFOabcd"))  # not a 44-byte header
    clip = run(LocalEngine().transcribe_clip(wav, mime="audio/wav"))
    assert clip == Clip(text="hello there grappled?")
    assert b"".join(FakeProcessor.received) == audio


def test_clips_load_the_model_without_speaker_labels_and_streams_with_them():
    engine = LocalEngine()
    run(engine.transcribe_clip(b"\x01\x02" * 10, mime="audio/pcm"))
    run(_collect(engine.stream(_chunks(b"a"))))
    assert local._load.cache_info().currsize == 2  # one model each way, not one shared
    assert local._load("base", False).diarization is False
    assert local._load("base", True).diarization is True


def test_warm_loads_the_clip_model():
    LocalEngine().warm()
    assert local._load.cache_info().currsize == 1
    assert local._load("base", False).diarization is False


def test_a_wav_in_the_wrong_format_is_refused_not_guessed_at():
    with pytest.raises(WavError):
        run(LocalEngine().transcribe_clip(_wav(b"\x01\x02" * 10, rate=44100), mime="audio/wav"))
    assert FakeProcessor.received == []


def test_raw_pcm_is_sent_unchanged():
    run(LocalEngine().transcribe_clip(b"\x01\x02" * 10, mime="audio/pcm"))
    assert b"".join(FakeProcessor.received) == b"\x01\x02" * 10


@pytest.mark.parametrize(
    ("raw", "label"), [(1, "Speaker 1"), ("3", "Speaker 3"), (-1, "Speaker ?"), (None, "Speaker ?")]
)
def test_speaker_labels(raw, label):
    assert _speaker(raw) == label
