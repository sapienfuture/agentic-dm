"""`eval_retrieval --searches`: a recorded file scored through the DM's own merge."""

import json

import pytest
import yaml

from backend.canon.retrieval import PATH_TEXT, Passage, Retrieval
from backend.scripts import eval_retrieval as ev


def passage(section_id):
    return Passage(section_id=section_id, chapter="c", chapter_index=0, section="H",
                   section_index=0, text="t", occurrences=0, entity_ids=())


class Fake:
    def __init__(self, answers):
        self.answers = answers

    def retrieve(self, question, **_):
        return Retrieval(question=question, path=PATH_TEXT,
                         passages=tuple(passage(s) for s in self.answers.get(question, [])))


QUESTIONS = [
    {"id": "q1", "question": "raw one", "sections": ["b:gold1"]},
    {"id": "q2", "question": "raw two", "sections": ["b:gold2"]},
]


def test_a_recorded_question_is_scored_on_its_searches_not_the_raw_wording():
    retriever = Fake({"raw one": ["b:wrong"], "rule term": ["b:gold1"]})
    rows = ev.run_searches(QUESTIONS[:1], {"q1": ["rule term"]}, retriever, limit=3)
    assert rows[0]["first_hit"] is True


def test_the_merge_is_the_tools_and_timing_counts_every_search():
    retriever = Fake({"x": ["b:a", "b:gold1"], "y": ["b:gold1", "b:c"]})
    [row] = ev.run_searches(QUESTIONS[:1], {"q1": ["x", "y"]}, retriever, limit=3)
    assert row["retrieved"] == ["b:a", "b:gold1", "b:c"]
    assert row["seconds"] >= 0


def test_a_question_missing_from_the_file_is_an_error():
    with pytest.raises(SystemExit, match="q2"):
        ev.run_searches(QUESTIONS, {"q1": ["x"]}, Fake({}), limit=3)


def test_load_searches_reads_the_recorded_file(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text(yaml.safe_dump({"searches": {"q1": ["a", "b"]}, "label": "B"}))
    assert ev.load_searches(path) == {"q1": ["a", "b"]}


def test_it_saves_like_any_run(tmp_path):
    retriever = Fake({"x": ["b:gold1"]})
    rows = ev.run_searches(QUESTIONS[:1], {"q1": ["x"]}, retriever, limit=3)
    ev._save(tmp_path / "r.json", "DM path", 3, QUESTIONS[:1], rows, ["b"])
    assert json.loads((tmp_path / "r.json").read_text())["first_hit"] == 1.0


def test_require_searches_names_every_missing_question():
    with pytest.raises(SystemExit, match="q1, q2"):
        ev.require_searches(QUESTIONS, {})
