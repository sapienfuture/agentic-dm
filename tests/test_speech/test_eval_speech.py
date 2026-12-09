"""The eval script end to end on the fake engine: no model, no real audio."""

from __future__ import annotations

import json
import wave

import pytest

from backend.core.config import settings
from backend.scripts import eval_speech


def _wav(path, seconds):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * 16000 * seconds)


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "speech_engine", "fake")
    table = tmp_path / "table"
    table.mkdir()
    _wav(table / "recording.wav", 4)
    (table / "labels.txt").write_text(
        "# slice\n"
        "Seth | 0 | 1.9 | What does grappled actually do?\n"
        "Dana | 2 | 3.9 | You can't move until you break free.\n"
    )
    clips = tmp_path / "clips"
    clips.mkdir()
    _wav(clips / "one.wav", 1)
    (clips / "one.txt").write_text("what does grappled do")
    return tmp_path


def test_parse_labels_rejects_a_malformed_line():
    with pytest.raises(ValueError):
        eval_speech.parse_labels("Seth | 0 | what")


def test_runs_end_to_end_on_the_fake_engine(data):
    metrics = eval_speech.run(data)
    assert metrics["table_word_error"] == 0.0
    assert metrics["table_speaker_error"] == 0.0
    assert metrics["ptt_word_error"] == 0.0
    assert eval_speech.scoring.failures(metrics) == []


def test_write_baseline_then_compare(data, tmp_path):
    base = tmp_path / "out" / "speech-local.json"
    args = ["--data-dir", str(data), "--baseline", str(base)]
    assert eval_speech.main([*args, "--write-baseline"]) == 0
    assert all(isinstance(v, float) for v in json.loads(base.read_text()).values())
    assert eval_speech.main([*args, "--compare"]) == 0


def test_a_missed_target_exits_nonzero(data, tmp_path, monkeypatch):
    (data / "clips" / "one.txt").write_text("something else entirely")
    assert eval_speech.main(["--data-dir", str(data), "--baseline", str(tmp_path / "b.json")]) == 1


def test_no_data_exits_nonzero(tmp_path, capsys):
    assert eval_speech.main(["--data-dir", str(tmp_path)]) == 1
