"""Positioning is declared by a game system: its range words, the check that leaves
engagement, its combatant roles and foe intents. 13th Age 2e declares them; 5e does not
yet, so it shows no board."""

import pytest

from backend.system import Positioning, PositionSystem, get_position_system, get_system


def test_13th_age_declares_its_ranges_nearest_first():
    age = get_position_system("13th-age-2e")
    assert isinstance(age.POSITIONING, Positioning)
    assert age.POSITIONING.ranges == ("engaged", "nearby", "far away")
    assert age.POSITIONING.engaged == "engaged"
    assert age.POSITIONING.leave_check == "disengage"
    assert age.POSITIONING.bloodied == "staggered"


def test_13th_age_declares_roles_with_one_line_of_guidance_each():
    age = get_position_system("13th-age-2e")
    assert set(age.ROLES) == {"archer", "blocker", "caster", "leader", "spoiler", "troop",
                              "wrecker", "mook"}
    for role, line in age.ROLES.items():
        assert line and "\n" not in line and len(line) < 160, role


def test_13th_age_declares_foe_intents():
    age = get_position_system("13th-age-2e")
    assert age.INTENTS == ("engage", "hold back", "intercept", "retreat")


def test_5e_has_no_positioning_and_is_refused_as_a_position_system():
    assert not isinstance(get_system("dnd5e"), PositionSystem)
    with pytest.raises(ValueError, match="no positioning"):
        get_position_system("dnd5e")
