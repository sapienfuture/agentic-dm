"""Scoring math on tiny synthetic inputs, and the numbers-only baseline."""

from __future__ import annotations

import json
import subprocess

import pytest

from backend.speech import scoring
from backend.speech.scoring import Span


def test_word_error_counts_substitution_insertion_deletion():
    assert scoring.word_error_rate("a b c d", "a b c d") == 0.0
    assert scoring.word_error_rate("a b c d", "a x c d") == 0.25
    assert scoring.word_error_rate("a b c d", "a b c") == 0.25
    assert scoring.word_error_rate("a b", "a b c d") == 1.0


def test_word_error_ignores_case_and_punctuation():
    assert scoring.word_error_rate("What does Grappled do?", "what does grappled do") == 0.0


def test_word_error_empty_reference():
    assert scoring.word_error_rate("", "") == 0.0
    assert scoring.word_error_rate("", "hello") == 1.0


def test_speaker_error_zero_when_labels_map_one_to_one():
    ref = [Span("Seth", 0, 5), Span("Dana", 5, 10)]
    hyp = [Span("Speaker 2", 0, 5), Span("Speaker 1", 5, 10)]
    assert scoring.speaker_error_rate(ref, hyp) == 0.0


def test_speaker_error_counts_wrong_and_missing_time():
    ref = [Span("Seth", 0, 5), Span("Dana", 5, 10)]
    hyp = [Span("A", 0, 5), Span("A", 5, 7.5)]
    assert scoring.speaker_error_rate(ref, hyp) == pytest.approx(0.5)


def test_speaker_error_picks_the_mapping_with_fewest_errors():
    ref = [Span("Seth", 0, 6), Span("Dana", 6, 10)]
    hyp = [Span("A", 0, 8), Span("B", 8, 10)]
    assert scoring.speaker_error_rate(ref, hyp) == pytest.approx(0.2)


def test_speaker_error_ignores_unlabeled_time():
    ref = [Span("Seth", 2, 4)]
    hyp = [Span("A", 0, 10)]
    assert scoring.speaker_error_rate(ref, hyp) == 0.0


def test_lag_is_arrival_minus_line_end_never_negative():
    assert scoring.mean_lag([(2.0, 3.0), (4.0, 7.0)]) == 2.0
    assert scoring.mean_lag([(5.0, 1.0)]) == 0.0
    assert scoring.mean_lag([]) == 0.0


def test_baseline_roundtrip_holds_numbers_only(tmp_path):
    path = tmp_path / "speech-local.json"
    scoring.write_baseline(path, {"table_word_error": 0.123456, "ptt_seconds_per_clip": 1})
    assert json.loads(path.read_text()) == {"ptt_seconds_per_clip": 1.0, "table_word_error": 0.1235}
    assert scoring.read_baseline(path)["table_word_error"] == 0.1235


def test_baseline_refuses_string_fields(tmp_path):
    path = tmp_path / "b.json"
    with pytest.raises(ValueError):
        scoring.write_baseline(path, {"table_word_error": "the party enters the cave"})
    with pytest.raises(ValueError):
        scoring.write_baseline(path, {"clip_01.wav": 0.1})
    assert not path.exists()


def test_baseline_refuses_other_non_numbers(tmp_path):
    with pytest.raises(ValueError):
        scoring.write_baseline(tmp_path / "b.json", {"table_word_error": True})


def test_read_refuses_a_baseline_carrying_text(tmp_path):
    path = tmp_path / "b.json"
    path.write_text(json.dumps({"table_word_error": 0.1, "note": "hello"}))
    with pytest.raises(ValueError):
        scoring.read_baseline(path)


def test_thresholds_are_the_plan_targets():
    assert scoring.THRESHOLDS == {
        "ptt_word_error": 0.10,
        "ptt_seconds_per_clip": 2.0,
        "table_word_error": 0.20,
        "table_speaker_error": 0.25,
        "table_lag_seconds": 3.0,
    }
    assert scoring.failures({"table_word_error": 0.21, "table_lag_seconds": 3.0}) == [
        "table_word_error"
    ]


def test_worse_than_flags_only_increases():
    before = {"table_word_error": 0.2, "table_lag_seconds": 2.0}
    after = {"table_word_error": 0.25, "table_lag_seconds": 1.5}
    assert scoring.worse_than(before, after) == ["table_word_error"]


def test_data_folders_are_gitignored():
    for path in ("data/speech-eval/table/recording.wav", "data/transcripts/x.txt"):
        result = subprocess.run(["git", "check-ignore", "-q", path], check=False)
        assert result.returncode == 0, path
