"""The eval's report knows a fused answer, so a blended run prints rather than crashes."""

from backend.canon.retrieval import PATH_FUSED, Passage, Retrieval
from backend.scripts.eval_retrieval import render, score, summarize


def _fused_result() -> Retrieval:
    passage = Passage(
        section_id="b:c#1", chapter="c", chapter_index=0, section="S", section_index=1,
        text="t", truncated=False, occurrences=0, entity_ids=(), score=0.03, path=PATH_FUSED,
    )
    return Retrieval(question="q", passages=(passage,), path=PATH_FUSED)


def test_a_fused_hit_is_counted_and_rendered():
    row = score({"id": "x1", "question": "q", "sections": ["b:c#1"]}, _fused_result())
    summary = summarize([row])
    assert row["first_hit"] is True
    assert summary["by_answer"]["fused"] == 1
    assert "meaning and words" in render([row], summary, verbose=False)


def test_a_run_with_no_fused_answers_reports_no_fused_line():
    summary = summarize([])
    assert "fused" not in summary["by_answer"]
