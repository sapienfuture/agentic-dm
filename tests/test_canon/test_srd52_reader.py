"""The SRD 5.2.1 spec, exercised on synthetic spans typeset the way it was measured.

Measured off the real PDF: headings are `GillSans-SemiBold` at 26 / 18 / 14 / 12,
a stat block names itself in the same face at 14.8, the page number is that face at
11, and the footer is `GillSans` at 11 (body prose is `GillSans` at 9.5).
No book text is used here.
"""

from backend.canon.srd import Span, is_heading, read_spans
from backend.system.dnd5e import RULE_DOCUMENTS

SPEC = RULE_DOCUMENTS["srd52"].spec
HEAD = "GillSans-SemiBold"


def span(text, font="GillSans", size=9.5, page=1):
    return Span(text=text, font=font, size=size, page=page)


def h(text, level, page=1):
    return span(text, HEAD, {1: 26.0, 2: 18.0, 3: 14.0, 4: 12.0}[level], page)


def read(*spans):
    return read_spans(list(spans), SPEC)


class TestHeadings:
    def test_the_four_levels_are_recognised(self):
        assert [is_heading(h("x", n), SPEC) for n in (1, 2, 3, 4)] == [1, 2, 3, 4]

    def test_a_table_head_in_the_heading_face_is_not_a_heading_or_a_page_number(self):
        found = read(h("Spells", 1), h("Spell Descriptions", 2), h("Fireball", 4),
                     span("Score", HEAD, 9.2), span("Meaning."))
        assert found.dropped_page_numbers == 0
        assert "Score" in found.entries[0].text


class TestFurniture:
    def test_the_page_number_is_dropped_and_counted(self):
        found = read(span("101", HEAD, 11.0))
        assert found.dropped_page_numbers == 1

    def test_the_footer_is_dropped_but_body_text_in_the_same_face_is_kept(self):
        found = read(
            h("Spells", 1), h("Spell Descriptions", 2), h("Fireball", 4),
            span("System Reference Document 5.2.1", "GillSans", 11.0),
            span("A bright streak."))
        assert found.dropped_footers == 1
        assert found.entries[0].text == "A bright streak."


class TestEntries:
    def test_a_spell_a_glossary_rule_a_feat_and_a_magic_item_each_find_their_kind(self):
        found = read(
            h("Spells", 1), h("Spell Descriptions", 2), h("Fireball", 4), span("Boom."),
            h("Rules Glossary", 1), h("Rules Definitions", 2),
            h("Blinded [Condition]", 4), span("You can't see."),
            h("Feats", 1), h("Feat Descriptions", 2), h("Origin Feats", 3),
            h("Alert", 4), span("Initiative."),
            h("Magic Items", 1), h("Magic Items A-Z", 2),
            h("Bag of Beans", 4), span("Heavy."),
        )
        assert [(e.name, e.kind) for e in found.entries] == [
            ("Fireball", "SPELL"), ("Blinded [Condition]", "RULE"),
            ("Alert", "RULE"), ("Bag of Beans", "ITEM")]

    def test_glossary_conventions_are_not_rules(self):
        found = read(h("Rules Glossary", 1), h("Glossary Conventions", 2),
                     h("Italics", 4), span("Text."))
        assert found.entries == [] and found.passed_over == 1

    def test_a_magic_item_name_wrapped_onto_two_lines_is_one_entry(self):
        found = read(h("Magic Items", 1), h("Magic Items A-Z", 2),
                     h("Amulet of Proof against Detection", 4), h("and Location", 4),
                     span("It protects."))
        assert [e.name for e in found.entries] == [
            "Amulet of Proof against Detection and Location"]

    def test_a_stat_block_name_at_14_8_is_a_monster_not_a_page_number(self):
        found = read(h("Monsters A-Z", 1), h("Animated Objects", 2),
                     span("Animated Armor", HEAD, 14.8), span("AC 18"),
                     span("Animated Rug", HEAD, 14.8), span("AC 12"))
        assert [(e.name, e.kind) for e in found.entries] == [
            ("Animated Armor", "MONSTER"), ("Animated Rug", "MONSTER")]
        assert found.dropped_page_numbers == 0

    def test_the_animals_chapter_is_monsters_too(self):
        found = read(h("Animals", 1), span("Ape", HEAD, 14.8), span("AC 12"))
        assert [(e.name, e.kind) for e in found.entries] == [("Ape", "MONSTER")]

    def test_a_stat_block_in_a_spell_is_text_of_the_spell(self):
        found = read(h("Spells", 1), h("Spell Descriptions", 2),
                     h("Animate Objects", 4), span("Animated Object", HEAD, 14.8),
                     span("AC 10"))
        assert [e.name for e in found.entries] == ["Animate Objects"]
        assert "AC 10" in found.entries[0].text


class TestHeadingsTypesetInSmallCaps:
    def test_a_small_caps_spell_name_is_one_entry(self):
        """`Acid Splash` is set as `A` 12pt, `cid` 8.4pt, `S` 12pt, `plash` 8.4pt."""
        sc = "GillSans-SemiBold-SC700"
        found = read(
            h("Spells", 1), h("Spell Descriptions", 2),
            span("A", sc, 12.0), span("cid", sc, 8.4),
            span("S", sc, 12.0), span("plash", sc, 8.4),
            span("You hurl a bubble."))
        assert [e.name for e in found.entries] == ["Acid Splash"]
        assert found.entries[0].text == "You hurl a bubble."


class TestStatBlockNamesWrap:
    def test_a_stat_block_name_wrapped_onto_two_lines_is_one_monster(self):
        found = read(h("Monsters A-Z", 1), h("Gray Ooze", 2),
                     span("Gray", HEAD, 14.8), span("Ooze", HEAD, 14.8),
                     span("AC 8"))
        assert [e.name for e in found.entries] == ["Gray Ooze"]

    def test_the_same_name_twice_in_a_row_is_still_one_monster(self):
        found = read(h("Monsters A-Z", 1), span("Ape", HEAD, 14.8),
                     span("Ape", HEAD, 14.8), span("AC 12"))
        assert [e.name for e in found.entries] == ["Ape"]
