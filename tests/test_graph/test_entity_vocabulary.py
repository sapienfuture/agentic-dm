"""Character nodes keep a vocabulary entry: a node labelled PC is a known entity type."""

from backend.campaign.homebrew import _ENTITY_TYPES
from backend.graph.schema import EntityType


def test_pc_is_a_known_entity_type():
    assert EntityType.PC.value in _ENTITY_TYPES
