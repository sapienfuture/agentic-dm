"""What each system declares for play: which sheet changes need the player's OK, and
its escalation die (13th Age has one, 5e does not)."""

from backend.system import Escalation, get_system


def test_13th_age_declares_its_escalation_die():
    die = get_system("13th-age-2e").ESCALATION
    assert die == Escalation(start=0, step=1, cap=6)


def test_5e_has_no_escalation_die():
    assert get_system("dnd5e").ESCALATION is None


def test_13th_age_wants_an_ok_for_zero_hp_and_below():
    age = get_system("13th-age-2e")
    assert age.needs_ok("hp_current", 10, 3) == ""
    assert age.needs_ok("hp_current", 10, 0)
    assert age.needs_ok("hp_current", -2, -6)
    # Healing up from below zero is not a death.
    assert age.needs_ok("hp_current", -2, 5) == ""


def test_13th_age_wants_an_ok_for_the_killing_skull():
    age = get_system("13th-age-2e")
    assert age.needs_ok("skulls", 3, 4) == ""
    assert age.needs_ok("skulls", 4, 5)


def test_both_systems_want_an_ok_to_mark_a_character_dead_or_dying():
    for key in ("13th-age-2e", "dnd5e"):
        system = get_system(key)
        assert system.needs_ok("conditions", [], ["dead"]), key
        assert system.needs_ok("conditions", ["dazed"], ["dazed", "Dying"]), key
        assert system.needs_ok("conditions", [], ["dazed"]) == "", key
        assert system.needs_ok("conditions", ["dead"], []) == "", key


def test_5e_wants_an_ok_for_zero_hp_and_the_third_failed_save():
    five = get_system("dnd5e")
    assert five.needs_ok("hp_current", 7, 1) == ""
    assert five.needs_ok("hp_current", 7, 0)
    assert five.needs_ok("saves_fail", 1, 2) == ""
    assert five.needs_ok("saves_fail", 2, 3)


def test_other_fields_never_need_an_ok():
    for key in ("13th-age-2e", "dnd5e"):
        assert get_system(key).needs_ok("temp", 5, 0) == ""


def test_a_death_word_with_stray_spaces_still_wants_an_ok():
    for key in ("13th-age-2e", "dnd5e"):
        system = get_system(key)
        assert system.needs_ok("conditions", [], ["dead "]), key
        assert system.needs_ok("conditions", [], [" Dying"]), key
        assert system.needs_ok("conditions", ["dead"], [" dead "]) == "", key
