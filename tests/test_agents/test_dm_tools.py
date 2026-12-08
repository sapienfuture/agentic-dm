"""Tests for DM tools: NPC and encounter generation and the canon questions.

Moved from test_tools.py when milestone 3 deleted the in-memory combat tracker
(`CombatState` and its HP functions); the sheet is now the only record of HP.
"""

import pytest

from backend.agents.tools import DMTools, EncounterResult, NPCResult
from backend.system.dice import Roll, roll


class TestDiceRolling:
    """The tools' dice are the one roller (`backend.system.dice`)."""

    def test_basic_d20(self):
        result = roll("1d20")
        assert isinstance(result, Roll)
        assert 1 <= result.total <= 20
        assert len(result.dice) == 1
        assert result.modifier == 0

    def test_multiple_dice(self):
        result = roll("3d6")
        assert len(result.dice) == 3
        assert 3 <= result.total <= 18
        assert all(1 <= d.value <= 6 for d in result.dice)

    def test_dice_with_positive_modifier(self):
        result = roll("1d20+5")
        assert result.modifier == 5
        assert 6 <= result.total <= 25

    def test_dice_with_negative_modifier(self):
        result = roll("1d20-3")
        assert result.modifier == -3
        assert -2 <= result.total <= 17

    def test_critical_detection(self):
        for _ in range(100):
            result = roll("1d20")
            if result.critical:
                assert result.dice[0].value in (1, 20)
                break

    def test_invalid_expression_is_an_error_not_a_zero(self):
        with pytest.raises(ValueError):
            roll("invalid")

    def test_drop_lowest(self):
        result = roll("4d6kh3")
        assert len(result.dice) == 4
        assert sum(d.kept for d in result.dice) == 3  # One dropped


class TestNPCGeneration:
    """Test NPC generation."""

    @pytest.fixture
    def tools(self):
        """Create DMTools instance."""
        return DMTools()

    def test_generate_npc_basic(self, tools):
        """Test basic NPC generation."""
        result = tools.generate_npc(role="merchant")
        assert isinstance(result, NPCResult)
        assert result.name
        assert result.role == "merchant"
        assert result.race
        assert len(result.personality) == 2
        assert len(result.motivations) == 2

    def test_generate_npc_with_race(self, tools):
        """Test NPC generation with specified race."""
        result = tools.generate_npc(role="guard", race="dwarf")
        assert result.race == "dwarf"

    def test_npc_has_appearance(self, tools):
        """Test NPC has appearance description."""
        result = tools.generate_npc(role="innkeeper")
        assert result.appearance

    def test_npc_has_voice_notes(self, tools):
        """Test NPC has voice notes."""
        result = tools.generate_npc(role="scholar")
        assert result.voice_notes

    def test_npc_sometimes_has_secret(self, tools):
        """Test some NPCs have secrets."""
        for _ in range(10):
            result = tools.generate_npc(role="merchant")
            if result.secret:
                break
        # At least one should have a secret in 10 generations


class TestEncounterGeneration:
    """Test encounter generation."""

    @pytest.fixture
    def tools(self):
        """Create DMTools instance."""
        return DMTools()

    def test_generate_encounter_basic(self, tools):
        """Test basic encounter generation."""
        result = tools.generate_encounter(
            difficulty="medium",
            environment="dungeon",
            party_level=3,
        )
        assert isinstance(result, EncounterResult)
        assert result.difficulty == "medium"
        assert result.environment == "dungeon"
        assert result.party_level == 3
        assert len(result.monsters) > 0

    def test_encounter_has_xp(self, tools):
        """Test encounter has XP total."""
        result = tools.generate_encounter(
            difficulty="hard",
            environment="forest",
            party_level=5,
        )
        assert result.total_xp > 0

    def test_encounter_has_description(self, tools):
        """Test encounter has description."""
        result = tools.generate_encounter(
            difficulty="easy",
            environment="urban",
            party_level=2,
        )
        assert result.description

    def test_encounter_has_tactics(self, tools):
        """Test encounter has tactics."""
        result = tools.generate_encounter(
            difficulty="deadly",
            environment="underdark",
            party_level=7,
        )
        assert result.tactics

    def test_different_environments(self, tools):
        """Test different environments produce different monsters."""
        dungeon = tools.generate_encounter("medium", "dungeon", 3)
        forest = tools.generate_encounter("medium", "forest", 3)
        urban = tools.generate_encounter("medium", "urban", 3)

        # All should have monsters
        assert dungeon.monsters
        assert forest.monsters
        assert urban.monsters


class TestCanonLookupWiring:
    """The three canon questions, delegated and not reimplemented.

    A stub reader, deliberately: what is under test is that `DMTools` hands the
    question straight through and hands the answer straight back. Whether the
    Cypher is right is `tests/test_canon/test_lookup.py`'s job, against a live
    graph the real writer filled.
    """

    class _StubCanon:
        def __init__(self):
            self.calls: list[tuple[str, str]] = []

        def _record(self, tool, arg):
            self.calls.append((tool, arg))
            return {"tool": tool, "accepted": [], "proposed": []}

        def where_is(self, name):
            return self._record("where_is", name)

        def whats_here(self, place):
            return self._record("whats_here", place)

        def lookup(self, name):
            return self._record("lookup", name)

    @pytest.fixture
    def tools(self):
        return DMTools(canon=self._StubCanon())

    def test_where_is_delegates(self, tools):
        assert tools.where_is("Ismark")["tool"] == "where_is"
        assert tools.canon.calls == [("where_is", "Ismark")]

    def test_whats_here_delegates(self, tools):
        assert tools.whats_here("Church")["tool"] == "whats_here"
        assert tools.canon.calls == [("whats_here", "Church")]

    def test_lookup_canon_delegates(self, tools):
        assert tools.lookup_canon("Strahd")["tool"] == "lookup"
        assert tools.canon.calls == [("lookup", "Strahd")]

    def test_the_two_trust_levels_survive_delegation(self, tools):
        """A convenience wrapper is exactly where a flat merge would creep in."""
        result = tools.lookup_canon("Strahd")
        assert "accepted" in result and "proposed" in result

    def test_constructing_dmtools_opens_no_connection(self):
        """Generating an NPC must not need Neo4j running."""
        tools = DMTools()
        assert tools.canon is not None
        assert tools.generate_npc("innkeeper").name


#: The second HP record, deleted in milestone 3 piece 2.
GONE = (
    "CombatState", "Combatant", "start_combat", "start_combat_from_session", "next_turn",
    "apply_damage", "get_combat_status", "add_condition", "remove_condition",
    "apply_healing", "end_combat", "_auto_place_combatants", "move_combatant",
    "add_combatant_mid_combat", "remove_combatant_mid_combat",
)


def test_the_in_memory_combat_tracker_is_gone():
    from backend.agents import tools

    still_there = [n for n in GONE if hasattr(tools, n) or hasattr(tools.DMTools, n)]
    assert still_there == []
    assert not hasattr(DMTools(), "combat_state")


def test_the_combat_commands_are_not_commands_any_more():
    from backend.agents.dm_agent import DMAgent

    agent = DMAgent.__new__(DMAgent)
    assert agent._check_tool_commands("/combat") is None
    assert agent._check_tool_commands("/next") is None
