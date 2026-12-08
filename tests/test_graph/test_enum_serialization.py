"""String enums read as their value everywhere (StrEnum behavior). No Neo4j."""

import json
from enum import Enum

import pytest
from pydantic import BaseModel

from backend.agents.conversation import MessageRole
from backend.graph.schema import EntityType, Layer, LocationSubtype, RelationshipType
from backend.transcript.models import SpeakerRole

ENUMS = [EntityType, LocationSubtype, RelationshipType, Layer, SpeakerRole, MessageRole]
MEMBERS = [(cls, m) for cls in ENUMS for m in cls]


def _id(param):
    return param.__name__ if isinstance(param, type) else param.name


@pytest.mark.parametrize(("cls", "member"), MEMBERS, ids=lambda p: _id(p))
def test_str_and_fstring_give_the_value(cls: type[Enum], member):
    assert str(member) == member.value
    assert f"{member}" == member.value
    assert "%s" % member == member.value  # noqa: UP031 - pins %-formatting output


@pytest.mark.parametrize(("cls", "member"), MEMBERS, ids=lambda p: _id(p))
def test_json_equality_hash_and_pydantic_unchanged(cls: type[Enum], member):
    assert json.dumps(member) == json.dumps(member.value)
    assert member == member.value
    assert hash(member) == hash(member.value)
    assert cls(member.value) is member

    class Holder(BaseModel):
        value: cls  # type: ignore[valid-type]

    held = Holder(value=member.value)
    assert held.value is member
    assert json.loads(held.model_dump_json()) == {"value": member.value}
    assert held.model_dump(mode="json") == {"value": member.value}
