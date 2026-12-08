"""The 5e home names its rule documents, their editions and the default edition."""

from backend.system import dnd5e


class TestTheRuleDocuments:
    def test_srd_51_is_the_2014_rules_and_srd_52_the_2024_rules(self):
        assert dnd5e.DOCUMENTS["srd51"].edition == "2014"
        assert dnd5e.DOCUMENTS["srd52"].edition == "2024"

    def test_the_default_edition_is_2024_and_a_document_has_it(self):
        assert dnd5e.DEFAULT_EDITION == "2024"
        assert any(d.edition == dnd5e.DEFAULT_EDITION for d in dnd5e.DOCUMENTS.values())

    def test_answers_say_2024_rules_never_5_5e(self):
        assert dnd5e.edition_label("2024") == "2024 rules"
        assert dnd5e.edition_label("2014") == "2014 rules"
        assert all("5.5" not in dnd5e.edition_label(d.edition)
                   for d in dnd5e.DOCUMENTS.values())

    def test_srd_52_is_cc_by_and_pinned_to_one_file(self):
        doc = dnd5e.DOCUMENTS["srd52"]
        assert doc.licence == "CC-BY-4.0"
        assert doc.url.startswith("https://") and doc.url.endswith(".pdf")
        assert len(doc.sha256) == 64
        assert "System Reference Document 5.2.1" in doc.attribution

    def test_the_two_documents_never_share_an_id_prefix(self):
        """A reload of one clears everything under its prefix, so a shared
        prefix would delete the other."""
        prefixes = [d.prefix for d in dnd5e.DOCUMENTS.values()]
        assert len(set(prefixes)) == len(prefixes)
        assert not any(a != b and a.startswith(b + ":")
                       for a in prefixes for b in prefixes)

    def test_srd_51_keeps_the_id_prefix_it_has_always_had(self):
        assert dnd5e.DOCUMENTS["srd51"].prefix == "srd"


class TestThePhraseTable:
    def test_it_is_small_lowercase_and_one_to_a_term(self):
        table = dnd5e.RULE_PHRASES
        assert 0 < len(table) <= 40
        for term, phrases in table.items():
            assert term == term.lower() and phrases
            assert all(p == p.lower() and len(p.split()) >= 1 for p in phrases)

    def test_no_phrase_is_a_whole_eval_question(self):
        import yaml

        phrases = {p for ps in dnd5e.RULE_PHRASES.values() for p in ps}
        for name in ("rules-questions.yaml", "rules-practice.yaml"):
            questions = yaml.safe_load(open(f"evals/{name}"))["questions"]
            folded = {q["question"].lower().rstrip("?. ") for q in questions}
            assert not phrases & folded
