"""The post-turn checks: a cited rule was looked up, a quote is the book's words,
and a roll in the reply is one the roller made.

Each check reports; none hides or fixes the reply. Pure functions, no model.
"""

import re

import pytest

from backend.agents import checks

FIREBALL = (
    "A bright streak flashes from you to a point you choose within range and then "
    "blossoms with a low roar into a fiery explosion. Each creature in a 20-foot-radius "
    "Sphere centered on that point makes a Dexterity saving throw."
)
LOOKED_UP = {"srd52:spells/fireball": FIREBALL}


def kinds(findings):
    return [f.check for f in findings]


class TestCitations:
    def test_a_cited_section_the_lookup_returned_passes(self):
        reply = "It is a Dexterity save [srd52:spells/fireball]."
        assert checks.check_citations(reply, LOOKED_UP) == []

    def test_a_verbatim_quote_of_that_section_passes(self):
        reply = (
            'The spell says "Each creature in a 20-foot-radius Sphere centered on that '
            'point makes a Dexterity saving throw." [srd52:spells/fireball]'
        )
        assert checks.check_citations(reply, LOOKED_UP) == []

    def test_a_section_the_lookup_did_not_return_fails(self):
        reply = "Grappling is covered here [srd52:rules-glossary/grappled]."
        found = checks.check_citations(reply, LOOKED_UP)
        assert kinds(found) == ["citation"]
        assert "srd52:rules-glossary/grappled" in found[0].detail

    def test_an_invented_book_prefix_fails_too(self):
        """A citation the model made up from memory is exactly what this catches."""
        found = checks.check_citations("See [phb:chapter-9/grappling].", LOOKED_UP)
        assert kinds(found) == ["citation"]

    def test_a_quote_that_is_not_the_books_words_fails(self):
        reply = (
            '"Every creature within 20 feet must make a Dexterity save." '
            "[srd52:spells/fireball]"
        )
        found = checks.check_citations(reply, LOOKED_UP)
        assert kinds(found) == ["quote"]

    def test_a_quote_cut_with_an_ellipsis_passes_when_each_piece_is_verbatim(self):
        reply = (
            '"A bright streak flashes from you ... makes a Dexterity saving throw." '
            "[srd52:spells/fireball]"
        )
        assert checks.check_citations(reply, LOOKED_UP) == []

    def test_emphasis_markers_in_the_book_text_do_not_fail_a_true_quote(self):
        """The reader strips `_` and `*` when it renders a passage (passage.py)."""
        reply = '"makes a Dexterity saving throw" [srd52:spells/fireball]'
        marked = {"srd52:spells/fireball": FIREBALL.replace("Dexterity", "_Dexterity_")}
        assert checks.check_citations(reply, marked) == []

    def test_npc_speech_with_no_citation_is_narration_not_a_quote(self):
        reply = 'The innkeeper grins. "Welcome, traveller. Mind the stairs."'
        assert checks.check_citations(reply, LOOKED_UP) == []

    def test_an_adventure_passage_number_is_not_a_rules_citation(self):
        assert checks.check_citations("Ismark drinks alone [1].", LOOKED_UP) == []

    def test_a_canon_section_shown_this_turn_may_be_cited(self):
        reply = "He sits by the fire [cos:the-village-of-barovia#5]."
        assert checks.check_citations(
            reply, LOOKED_UP, also_shown={"cos:the-village-of-barovia#5"}
        ) == []

    def test_straight_and_curly_apostrophes_are_the_same_words(self):
        reply = '"you can\'t see" [srd52:conditions/blinded]'
        assert checks.check_citations(
            reply, {"srd52:conditions/blinded": "While Blinded, you can\u2019t see."}
        ) == []

    def test_dashes_are_the_same_words(self):
        reply = '"a 20-foot radius - centered on you" [srd52:x/y]'
        assert checks.check_citations(
            reply, {"srd52:x/y": "a 20\u2011foot radius \u2014 centered on you"}
        ) == []

    def test_a_capitalised_citation_is_still_checked(self):
        assert kinds(checks.check_citations("See [SRD52:x/y].", LOOKED_UP)) == ["citation"]

    def test_two_ids_in_one_bracket_are_each_checked(self):
        reply = "Both apply [srd52:spells/fireball; srd52:rules-glossary/prone]."
        found = checks.check_citations(reply, LOOKED_UP)
        assert kinds(found) == ["citation"]
        assert "prone" in found[0].detail


ROLL_17 = {"expression": "1d20+5", "total": 17, "kept": [12], "modifier": 5}


class TestRolls:
    def test_a_roll_the_tool_made_passes(self):
        reply = "The goblin swings [1d20+5 = 17] and hits."
        assert checks.check_rolls(reply, [ROLL_17]) == []

    def test_spacing_in_the_expression_does_not_matter(self):
        assert checks.check_rolls("1d20 + 5 = 17, a hit.", [ROLL_17]) == []

    def test_a_roll_with_no_tool_call_fails(self):
        found = checks.check_rolls("The goblin swings [1d20+5 = 17].", [])
        assert kinds(found) == ["roll"]

    def test_a_wrong_total_fails(self):
        found = checks.check_rolls("[1d20+5 = 19]", [ROLL_17])
        assert kinds(found) == ["roll"]

    def test_a_rolled_number_in_prose_must_be_a_real_roll(self):
        assert checks.check_rolls("The goblin rolled a 17.", [ROLL_17]) == []
        assert kinds(checks.check_rolls("The goblin rolled a 4.", [ROLL_17])) == ["roll"]

    def test_a_natural_die_face_counts_as_the_roll(self):
        assert checks.check_rolls("You roll a natural 12!", [ROLL_17]) == []

    def test_the_players_own_roll_may_be_repeated(self):
        reply = "You rolled a 15, so the door gives way."
        assert checks.check_rolls(reply, [], player_said="I rolled 15 on Athletics") == []

    def test_a_target_number_is_not_a_roll(self):
        assert checks.check_rolls("You need a roll of 15 or higher.", []) == []

    def test_asking_for_dice_is_not_a_roll(self):
        assert checks.check_rolls("Roll 2d6 for damage.", []) == []

    def test_a_count_of_rolls_is_not_a_roll(self):
        assert checks.check_rolls("Roll 2 saving throws.", []) == []
        assert checks.check_rolls("Make a roll 3 times.", []) == []

    def test_the_players_roll_in_dice_notation_may_be_repeated(self):
        reply = "You rolled 1d20+3 = 19: the lock clicks."
        assert checks.check_rolls(reply, [], player_said="I got 19") == []

    def test_a_missing_count_means_one_die(self):
        assert checks.check_rolls("d20+5 = 17", [ROLL_17]) == []

    def test_a_labelled_roll_result_must_be_real(self):
        assert checks.check_rolls("Attack roll: 17, a hit.", [ROLL_17]) == []
        assert kinds(checks.check_rolls("Attack roll: 18, a hit.", [ROLL_17])) == ["roll"]


class TestRunOverToolCalls:
    def test_it_reads_lookups_and_rolls_from_the_turns_tool_calls(self):
        import json

        from backend.model.text import ToolCall

        calls = (
            ToolCall("lookup_rule", {"question": "fireball"}, json.dumps({
                "found": True,
                "passages": [{"section_id": "srd52:spells/fireball", "text": FIREBALL}],
            })),
            ToolCall("roll", {"expression": "1d20+5"}, json.dumps(ROLL_17)),
        )
        reply = 'Dex save [srd52:spells/fireball]; it rolls [1d20+5 = 17].'
        assert checks.run(reply, calls) == []
        assert kinds(checks.run("[1d20 = 3] [srd52:x/y]", calls)) == ["citation", "roll"]


class TestVerifiedQuotes:
    """What the screen may draw as the book: only a quote checked against a section
    this turn's lookup returned, shown as the section's own words, never the model's."""

    def test_a_verbatim_quote_comes_back_as_the_sections_own_slice(self):
        reply = ('The spell says "Each creature in a 20-foot-radius Sphere centered on that '
                 'point makes a Dexterity saving throw." [srd52:spells/fireball] Duck!')
        got = checks.verified_quotes(reply, LOOKED_UP)
        assert got == [{
            "cite": ["srd52:spells/fireball"],
            "quote": ("Each creature in a 20-foot-radius Sphere centered on that point "
                      "makes a Dexterity saving throw."),
            "slice": ("Each creature in a 20-foot-radius Sphere centered on that point "
                      "makes a Dexterity saving throw."),
        }]
        assert got[0]["slice"] in FIREBALL

    def test_the_slice_is_the_books_typography_not_the_models(self):
        book = {"x:rules/dash": "You gain *extra* movement — equal to your Speed."}
        reply = '"You gain extra movement - equal to your Speed." [x:rules/dash]'
        (got,) = checks.verified_quotes(reply, book)
        assert got["slice"] == "You gain extra movement — equal to your Speed."

    def test_an_ellipsis_joins_two_real_slices(self):
        reply = ('"A bright streak flashes ... makes a Dexterity saving throw." '
                 '[srd52:spells/fireball]')
        (got,) = checks.verified_quotes(reply, LOOKED_UP)
        assert got["slice"] == "A bright streak flashes … makes a Dexterity saving throw."

    def test_words_not_in_the_section_are_not_verified(self):
        reply = '"Each creature takes double damage." [srd52:spells/fireball]'
        assert checks.verified_quotes(reply, LOOKED_UP) == []

    def test_a_section_only_shown_and_never_looked_up_is_not_verified(self):
        # No text was returned to check the words against, so they stay the model's.
        reply = '"Anything at all." [srd52:rules/shown-only]'
        assert checks.verified_quotes(reply, LOOKED_UP) == []

    def test_the_block_names_only_the_section_that_holds_the_words(self):
        two = {"x:a": "While grappled, your Speed is 0.", "x:b": "Something else entirely."}
        (got,) = checks.verified_quotes('"your Speed is 0" [x:a; x:b]', two)
        assert got["cite"] == ["x:a"]

    def test_a_scrap_too_short_to_be_a_rule_is_not_verified(self):
        # "0" or "the" is in nearly every section; a book block needs words.
        for scrap in ('"0"', '"the"', '"."'):
            assert checks.verified_quotes(f"{scrap} [srd52:spells/fireball]", LOOKED_UP) == []

    @pytest.mark.parametrize("section", [
        "While *grappled*, your Speed\n\n  is 0.",
        "While grap­pled, your _Speed_ is 0.",
        "While grappled,   your Speed is 0*",
    ])
    def test_the_slice_is_always_inside_the_section_with_markers_removed(self, section):
        reply = '"While grappled, your Speed is 0." [x:a]'
        (got,) = checks.verified_quotes(reply, {"x:a": section})
        assert got["slice"] in re.sub(r"[_*­]+", "", section)
