"""The DM's two new tools: `lookup_rule` reads only the campaign's own system books,
and `roll` is the one dice roller. Fakes stand in for the graph."""

import asyncio
import json
import random

import pytest

from backend.agents import roll_tool, rules_tool
from backend.canon.retrieval import PATH_TEXT, Passage, Retrieval
from backend.model.text import call_handler
from backend.system import get_system


def passage(section_id, text="Some rule text."):
    return Passage(
        section_id=section_id, chapter="c", chapter_index=0, section="Heading",
        section_index=0, text=text, occurrences=0, entity_ids=(),
    )


class Books:
    """One fake retriever per book prefix; records which books were asked."""

    def __init__(self, found: dict[str, list[str]]):
        self.found = found
        self.asked: list[tuple[str, str]] = []

    def __call__(self, book):
        books = self

        class One:
            def retrieve(self, question, **_):
                books.asked.append((book, question))
                return Retrieval(
                    question=question,
                    passages=tuple(passage(s) for s in books.found.get(book, [])),
                    path=PATH_TEXT,
                )

        return One()


def ask(tool, question="How does grappling work?"):
    return json.loads(asyncio.run(call_handler(tool, {"question": question})))


def search(tool, *searches):
    return json.loads(asyncio.run(call_handler(tool, {"searches": list(searches)})))


class ByQuery:
    """A fake book whose answer depends on the search text."""

    def __init__(self, answers: dict[str, list[str]]):
        self.answers = answers
        self.asked: list[tuple[str, str]] = []

    def __call__(self, book):
        outer = self

        class One:
            def retrieve(self, question, **_):
                outer.asked.append((book, question))
                ids = outer.answers.get(question, []) if book == "srd52" else []
                return Retrieval(
                    question=question, passages=tuple(passage(s) for s in ids),
                    path=PATH_TEXT,
                )

        return One()


class TestLookupRule:
    def test_it_searches_only_the_campaigns_system_books(self):
        books = Books({"srd52": ["srd52:rules-glossary/grappled"]})
        ask(rules_tool.lookup_rule("dnd5e", retriever_for=books))
        prefixes = {doc.prefix for doc in get_system("dnd5e").RULE_DOCUMENTS.values()}
        assert {book for book, _ in books.asked} == prefixes

    def test_a_13th_age_campaign_never_reaches_a_5e_book(self):
        books = Books({"srd52": ["srd52:rules-glossary/grappled"]})
        out = ask(rules_tool.lookup_rule("13th-age-2e", retriever_for=books))
        prefixes = {doc.prefix for doc in get_system("13th-age-2e").RULE_DOCUMENTS.values()}
        assert {book for book, _ in books.asked} == prefixes
        assert out["found"] is False

    def test_no_system_means_dnd5e(self):
        books = Books({})
        ask(rules_tool.lookup_rule(None, retriever_for=books))
        assert {book for book, _ in books.asked} == {"srd", "srd52"}

    def test_each_passage_carries_its_id_book_edition_and_verbatim_text(self):
        text = "A grappled creature's Speed is 0."
        books = Books({"srd52": ["srd52:rules-glossary/grappled"]})
        books_text = {"srd52:rules-glossary/grappled": text}

        def retriever_for(book):
            inner = books(book)

            class WithText:
                def retrieve(self, question, **kw):
                    found = inner.retrieve(question, **kw)
                    return Retrieval(
                        question=question,
                        passages=tuple(
                            passage(p.section_id, books_text[p.section_id])
                            for p in found.passages
                        ),
                    )

            return WithText()

        out = ask(rules_tool.lookup_rule("dnd5e", retriever_for=retriever_for))
        assert out["found"] is True
        [hit] = out["passages"]
        assert hit["section_id"] == "srd52:rules-glossary/grappled"
        assert hit["book"] == "System Reference Document 5.2.1"
        assert hit["edition"] == "2024 rules"
        assert hit["text"] == text

    def test_nothing_found_says_so_plainly(self):
        out = ask(rules_tool.lookup_rule("dnd5e", retriever_for=Books({})))
        assert out["found"] is False
        assert out["passages"] == []
        assert "isn't in your books" in out["message"]

    def test_books_are_interleaved_by_rank_and_capped(self):
        books = Books({
            "srd": ["srd:a", "srd:b", "srd:c"],
            "srd52": ["srd52:a", "srd52:b", "srd52:c"],
        })
        out = ask(rules_tool.lookup_rule("dnd5e", retriever_for=books, per_book=2))
        ids = [p["section_id"] for p in out["passages"]]
        assert len(ids) == 4
        assert set(ids[:2]) == {"srd:a", "srd52:a"}

    def test_a_book_that_cannot_be_read_does_not_hide_the_others(self):
        good = Books({"srd52": ["srd52:x"]})

        def retriever_for(book):
            if book == "srd":
                raise RuntimeError("neo4j is down")
            return good(book)

        out = ask(rules_tool.lookup_rule("dnd5e", retriever_for=retriever_for))
        assert [p["section_id"] for p in out["passages"]] == ["srd52:x"]
        assert out["unreadable"] == ["srd"]

    def test_books_that_cannot_be_read_are_not_reported_as_absent(self):
        """An outage is not "not in your books": the DM must not rule on a guess
        that the rule is missing when the books were never read."""
        def down(book):
            raise RuntimeError("neo4j is down")

        out = ask(rules_tool.lookup_rule("dnd5e", retriever_for=down))
        assert out["found"] is False
        assert "isn't in your books" not in out["message"]
        assert "could not be read" in out["message"]

    def test_a_partial_outage_with_nothing_found_is_not_absent_either(self):
        good = Books({})

        def retriever_for(book):
            if book == "srd":
                raise RuntimeError("neo4j is down")
            return good(book)

        out = ask(rules_tool.lookup_rule("dnd5e", retriever_for=retriever_for))
        assert "could not be read" in out["message"]

    def test_a_tool_with_a_name_a_description_and_one_question(self):
        tool = rules_tool.lookup_rule("dnd5e", retriever_for=Books({}))
        assert tool.name == "lookup_rule"
        assert tool.schema["required"] == ["question"]
        assert list(tool.schema["properties"]) == ["question"]
        assert "Use " in tool.description

    def test_three_searches_come_back_merged_without_repeats(self):
        books = ByQuery({
            "opportunity attack": ["srd52:a", "srd52:b"],
            "disengage": ["srd52:b", "srd52:c"],
            "reaction": ["srd52:a", "srd52:d"],
        })
        out = search(rules_tool.lookup_rule("dnd5e", retriever_for=books, per_book=4),
                     "opportunity attack", "disengage", "reaction")
        ids = [p["section_id"] for p in out["passages"]]
        assert ids == ["srd52:a", "srd52:b", "srd52:c", "srd52:d"]
        assert {q for _, q in books.asked} == {"opportunity attack", "disengage", "reaction"}

    def test_the_old_question_argument_still_works(self):
        books = ByQuery({"how does grappling work": ["srd52:g"]})
        out = ask(rules_tool.lookup_rule("dnd5e", retriever_for=books),
                  "how does grappling work")
        assert [p["section_id"] for p in out["passages"]] == ["srd52:g"]

    def test_more_than_three_searches_are_cut_and_blanks_dropped(self):
        books = ByQuery({})
        search(rules_tool.lookup_rule("dnd5e", retriever_for=books),
               "a", "  ", "b", "c", "d")
        assert {q for _, q in books.asked} == {"a", "b", "c"}

    def test_a_bare_string_for_searches_is_one_search(self):
        books = ByQuery({"fall damage": ["srd52:f"]})
        tool = rules_tool.lookup_rule("dnd5e", retriever_for=books)
        out = json.loads(asyncio.run(call_handler(tool, {"searches": "fall damage"})))
        assert [p["section_id"] for p in out["passages"]] == ["srd52:f"]

    def test_searches_that_are_not_a_list_fall_back_to_the_question(self):
        books = ByQuery({"fall damage": ["srd52:f"]})
        tool = rules_tool.lookup_rule("dnd5e", retriever_for=books)
        for bad in (3, {"a": "b"}, []):
            out = json.loads(asyncio.run(call_handler(
                tool, {"searches": bad, "question": "fall damage"})))
            assert [p["section_id"] for p in out["passages"]] == ["srd52:f"]
        out = json.loads(asyncio.run(call_handler(tool, {"searches": 3})))
        assert "error" in out

    def test_each_search_is_cut_to_twelve_words(self):
        books = ByQuery({})
        long = " ".join(f"w{i}" for i in range(20))
        search(rules_tool.lookup_rule("dnd5e", retriever_for=books), long)
        assert {q for _, q in books.asked} == {" ".join(f"w{i}" for i in range(12))}

    def test_searched_needs_a_search(self):
        with pytest.raises(ValueError):
            rules_tool.searched(Books({})("srd52"), [])

    def test_a_lookup_with_no_search_is_an_error(self):
        out = search(rules_tool.lookup_rule("dnd5e", retriever_for=Books({})), " ")
        assert "error" in out

    def test_the_eval_scores_the_same_merge_the_tool_returns(self):
        books = ByQuery({"x": ["srd52:a", "srd52:b"], "y": ["srd52:b", "srd52:c"]})
        out = search(rules_tool.lookup_rule("dnd5e", retriever_for=books), "x", "y")
        merged = rules_tool.searched(books("srd52"), ["x", "y"], limit=3)
        assert list(merged.section_ids) == [p["section_id"] for p in out["passages"]]


class TestRoll:
    def go(self, arguments, seed=1):
        tool = roll_tool.roll_tool(rng=random.Random(seed))
        return json.loads(asyncio.run(call_handler(tool, arguments)))

    def test_it_rolls_through_the_one_roller(self):
        from backend.system.dice import roll

        out = self.go({"expression": "1d20+5"})
        assert out["total"] == roll("1d20+5", rng=random.Random(1)).total
        assert out["expression"] == "1d20+5"

    def test_a_modifier_folds_into_the_expression(self):
        """Room for the escalation die (M3) without building it here."""
        out = self.go({"expression": "1d20+5", "modifier": 2})
        assert out["expression"] == "1d20+5+2"
        assert out["modifier"] == 7

    def test_drop_lowest_still_means_keep_the_best(self):
        out = self.go({"expression": "4d6 drop lowest"})
        assert len(out["kept"]) == 3

    def test_bad_notation_comes_back_as_an_error_not_a_zero(self):
        out = self.go({"expression": "a handful"})
        assert "error" in out and "total" not in out

    def test_the_rolls_made_are_read_back_from_the_tool_calls(self):
        from backend.model.text import ToolCall

        payload = json.dumps({"expression": "1d6", "total": 4, "kept": [4], "modifier": 0})
        calls = (ToolCall("roll", {"expression": "1d6"}, payload),
                 ToolCall("resolve", {"name": "x"}, "{}"))
        assert roll_tool.rolls_made(calls) == [json.loads(payload)]
