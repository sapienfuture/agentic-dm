"""The 13th Age 2e rules eval is checked before any reader can score it.

The questions were written from the books before the 13th Age reader exists,
so nothing here can say a gold section answers its question: that was a
reading. What a machine can check is the shape the reader has to meet: every
gold id uses the agreed scheme (`13a2hh:` or `13a2gmg:` prefix, then
`<chapter-slug>/<entry-slug>`), names a chapter the books have, keeps to one
book per question, and that the "not in the books" questions name the book
they are run against. The books never come to CI; this file is all that does.
"""

import re
from pathlib import Path

import pytest
import yaml

QUESTIONS = Path("evals/rules-questions-13th-age.yaml")

# Chapter slugs as printed in each book's table of contents, slugified.
CHAPTERS = {
    "13a2hh": {
        "introduction", "example-of-play", "creating-characters", "kin",
        "classes", "unique-heroes", "icons-icon-connections", "combat-rules",
    },
    "13a2gmg": {
        "the-dragon-empire", "running-the-game", "monsters", "treasure",
    },
}
ID = re.compile(r"^(13a2hh|13a2gmg):([a-z0-9-]+)/([a-z0-9-]+)$")


@pytest.fixture(scope="module")
def questions() -> list[dict]:
    return yaml.safe_load(QUESTIONS.read_text())["questions"]


def test_there_are_about_forty_unique_questions(questions):
    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids)) >= 40


def test_every_gold_id_follows_the_agreed_scheme(questions):
    bad = [
        (q["id"], s) for q in questions for s in q["sections"]
        if not (m := ID.match(s)) or m.group(2) not in CHAPTERS[m.group(1)]
    ]
    assert not bad


def test_each_question_keeps_its_gold_in_one_book(questions):
    """eval_retrieval picks the book from the first gold id's prefix."""
    mixed = [q["id"] for q in questions
             if len({s.split(":", 1)[0] for s in q["sections"]}) > 1]
    assert not mixed


def test_a_question_has_gold_or_expects_nothing_from_a_named_book(questions):
    for q in questions:
        if q["sections"]:
            assert q["needs"] in ("graph", "text"), q["id"]
        else:
            assert q["needs"] == "none" and q["book"] in CHAPTERS, q["id"]


def test_the_mix_includes_questions_the_books_cannot_answer(questions):
    assert sum(1 for q in questions if q["needs"] == "none") >= 3


def test_every_question_says_in_a_note_what_the_answer_is(questions):
    assert not [q["id"] for q in questions if not q.get("note", "").strip()]


def test_notes_stay_short_paraphrases_not_book_text(questions):
    """The fork is public: a note is a few words of our own, never a passage."""
    long = [q["id"] for q in questions if len(q["note"].split()) > 20]
    assert not long
