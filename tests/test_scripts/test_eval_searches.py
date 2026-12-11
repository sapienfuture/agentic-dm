"""`eval_retrieval --searches`: a recorded file scored through the lookup's own merge."""

import json
import sys

import pytest
import yaml

from backend.canon.retrieval import PATH_TEXT, Passage, Retrieval
from backend.scripts import eval_retrieval as ev


def passage(section_id):
    return Passage(section_id=section_id, chapter="c", chapter_index=0, section="H",
                   section_index=0, text="t", occurrences=0, entity_ids=())


ANSWERS: dict[str, list[str]] = {}


class Fake:
    """Stands in for CanonRetriever: answers by the search text."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def retrieve(self, question, **_):
        return Retrieval(question=question, path=PATH_TEXT,
                         passages=tuple(passage(s) for s in ANSWERS.get(question, [])))


@pytest.fixture(autouse=True)
def fake_retriever(monkeypatch):
    ANSWERS.clear()
    monkeypatch.setattr(ev, "CanonRetriever", Fake)


QUESTIONS = [
    {"id": "q1", "question": "raw one", "sections": ["b:gold1"]},
    {"id": "q2", "question": "raw two", "sections": ["b:gold2"]},
]


def run(recorded, questions=QUESTIONS[:1]):
    return ev._run(questions, 3, None, recorded=recorded)


def test_a_recorded_question_is_scored_on_its_searches_not_the_raw_wording():
    ANSWERS.update({"raw one": ["b:wrong"], "rule term": ["b:gold1"]})
    assert run({"q1": ["rule term"]})[0]["first_hit"] is True


def test_the_merge_is_the_lookups_and_timing_counts_every_search():
    ANSWERS.update({"x": ["b:a", "b:gold1"], "y": ["b:gold1", "b:c"]})
    [row] = run({"q1": ["x", "y"]})
    assert row["retrieved"] == ["b:a", "b:gold1", "b:c"]
    assert row["seconds"] >= 0


def test_a_question_missing_from_the_file_is_an_error():
    with pytest.raises(SystemExit, match="q2"):
        ev.require_searches(QUESTIONS, {"q1": ["x"]})


def test_require_searches_names_every_missing_question():
    with pytest.raises(SystemExit, match="q1, q2"):
        ev.require_searches(QUESTIONS, {})


def test_load_searches_reads_the_recorded_file(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text(yaml.safe_dump({"searches": {"q1": ["a", "b"]}, "label": "B"}))
    assert ev.load_searches(path) == {"q1": ["a", "b"]}


def test_load_searches_reads_a_file_as_the_lookup_would(tmp_path):
    """A bare string is one search (not letters), blanks drop, 3 searches of 12 words."""
    long = " ".join(f"w{i}" for i in range(20))
    path = tmp_path / "s.yaml"
    path.write_text(yaml.safe_dump({"searches": {
        "q1": "grapple", "q2": ["a", " ", "b", "c", "d"], "q3": [long]}}))
    got = ev.load_searches(path)
    assert got["q1"] == ["grapple"]
    assert got["q2"] == ["a", "b", "c"]
    assert len(got["q3"][0].split()) == 12


def test_main_scores_the_file_and_saves_like_any_run(tmp_path, monkeypatch, capsys):
    ANSWERS.update({"x": ["b:gold1"]})
    questions = tmp_path / "q.yaml"
    questions.write_text(yaml.safe_dump({"questions": QUESTIONS[:1]}))
    searches = tmp_path / "s.yaml"
    searches.write_text(yaml.safe_dump({"searches": {"q1": ["x"]}}))
    out = tmp_path / "r.json"
    monkeypatch.setattr(sys, "argv", ["eval", "--questions", str(questions),
                                      "--searches", str(searches), "--save", str(out)])
    assert ev.main() == 0
    assert json.loads(out.read_text())["first_hit"] == 1.0
    assert "first hit" in capsys.readouterr().out


def test_main_stops_when_the_file_misses_a_question(tmp_path, monkeypatch):
    questions = tmp_path / "q.yaml"
    questions.write_text(yaml.safe_dump({"questions": QUESTIONS}))
    searches = tmp_path / "s.yaml"
    searches.write_text(yaml.safe_dump({"searches": {"q1": ["x"]}}))
    monkeypatch.setattr(sys, "argv", ["eval", "--questions", str(questions),
                                      "--searches", str(searches)])
    with pytest.raises(SystemExit, match="q2"):
        ev.main()
