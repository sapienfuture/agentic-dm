"""Embedding search without a database: the merge rule, the text to embed, the settings.

The model itself is a free local one named only in settings; what is checked here is
everything around it that has to stay exact.
"""

from pathlib import Path

from backend.canon.embeddings import (
    RRF_K,
    reciprocal_rank_fusion,
    section_embedding_text,
)
from backend.core.config import settings


class TestReciprocalRankFusion:
    def test_an_item_both_rankings_like_beats_one_only_one_ranks_first(self):
        words = ["a", "b", "c"]
        near = ["x", "b", "a"]
        order = [section for section, _ in reciprocal_rank_fusion([words, near])]
        # a: 1/61 + 1/63; b: 1/62 + 1/62; x: 1/61 alone. Both-list items beat a lone first.
        assert order == ["a", "b", "x", "c"]

    def test_the_score_is_one_over_k_plus_rank_summed(self):
        fused = dict(reciprocal_rank_fusion([["a", "b"], ["b"]]))
        assert fused["a"] == 1 / (RRF_K + 1)
        assert fused["b"] == 1 / (RRF_K + 2) + 1 / (RRF_K + 1)

    def test_k_is_sixty(self):
        assert RRF_K == 60

    def test_a_single_ranking_keeps_its_order(self):
        assert [s for s, _ in reciprocal_rank_fusion([["a", "b", "c"]])] == ["a", "b", "c"]

    def test_a_tie_goes_to_the_earlier_ranking_then_the_earlier_place(self):
        # a and x both score 1/61 once; the first ranking's item is listed first.
        order = [s for s, _ in reciprocal_rank_fusion([["a"], ["x"]])]
        assert order == ["a", "x"]

    def test_nothing_in_nothing_out(self):
        assert reciprocal_rank_fusion([]) == []
        assert reciprocal_rank_fusion([[], []]) == []

    def test_a_repeat_inside_one_ranking_counts_once(self):
        fused = dict(reciprocal_rank_fusion([["a", "a"]]))
        assert fused["a"] == 1 / (RRF_K + 1)


class TestWhatIsEmbedded:
    def test_a_section_is_its_heading_then_its_text(self):
        assert section_embedding_text("Grappled", "Speed is 0.") == "Grappled\nSpeed is 0."

    def test_a_missing_heading_leaves_just_the_text(self):
        assert section_embedding_text(None, "Speed is 0.") == "Speed is 0."


class TestTheModelLivesInSettings:
    def test_the_switch_defaults_on(self):
        assert settings.embeddings_enabled is True

    def test_the_model_is_named_and_local(self):
        assert settings.local_embedding_model
        assert settings.local_embedding_dimensions > 0

    def test_no_other_file_spells_the_model_name(self):
        root = Path(__file__).resolve().parents[2] / "backend"
        offenders = [
            str(path.relative_to(root))
            for path in root.rglob("*.py")
            if path.name != "config.py" and settings.local_embedding_model in path.read_text()
        ]
        assert offenders == []
