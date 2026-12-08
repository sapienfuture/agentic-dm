"""Each system declares its sheet: the fields a character has and the conditions it can suffer.

No Neo4j. The store (`backend.campaign.characters`) validates every write against these.
"""

import pytest

from backend.system import (
    FieldKind,
    SheetField,
    dnd5e,
    get_system,
    sheet,
    system_keys,
    thirteenth_age,
)


def _names(system) -> set[str]:
    return {f.name for f in system.SHEET_FIELDS}


class TestEverySystemDeclaresASheet:
    @pytest.mark.parametrize("key", list(system_keys()))
    def test_fields_and_conditions_are_declared(self, key):
        system = get_system(key)
        assert system.SHEET_FIELDS and all(isinstance(f, SheetField) for f in system.SHEET_FIELDS)
        assert system.CONDITIONS and all(isinstance(c, str) and c for c in system.CONDITIONS)

    @pytest.mark.parametrize("key", list(system_keys()))
    def test_field_names_are_unique_and_every_field_has_a_label_and_group(self, key):
        fields = get_system(key).SHEET_FIELDS
        assert len({f.name for f in fields}) == len(fields)
        assert all(f.label and f.group for f in fields)

    @pytest.mark.parametrize("key", list(system_keys()))
    def test_only_record_lists_have_subfields_and_only_choices_have_choices(self, key):
        for field in get_system(key).SHEET_FIELDS:
            assert bool(field.subfields) == (field.kind is FieldKind.RECORDS), field.name
            assert bool(field.choices) == (field.kind is FieldKind.CHOICE), field.name
            for sub in field.subfields:
                assert sub.kind is not FieldKind.RECORDS
                assert bool(sub.choices) == (sub.kind is FieldKind.CHOICE), sub.name

    @pytest.mark.parametrize("key", list(system_keys()))
    def test_exactly_one_word_list_draws_on_the_conditions(self, key):
        fields = get_system(key).SHEET_FIELDS
        marked = [f for f in fields if f.vocabulary == "conditions"]
        assert [f.name for f in marked] == ["conditions"]
        assert marked[0].kind is FieldKind.WORDS
        assert sheet.describe(marked[0])["vocabulary"] == "conditions"
        assert all(sheet.describe(f)["vocabulary"] == "" for f in fields if f not in marked)

    @pytest.mark.parametrize("key", list(system_keys()))
    def test_no_field_shadows_a_name_the_write_route_reserves(self, key):
        assert _names(get_system(key)).isdisjoint({"campaign", "pc", "why"})

    @pytest.mark.parametrize("key", list(system_keys()))
    def test_the_defaults_pass_the_systems_own_check(self, key):
        system = get_system(key)
        defaults = sheet.defaults(system.SHEET_FIELDS)
        assert set(defaults) == _names(system)
        assert sheet.clean(system.SHEET_FIELDS, defaults) == defaults


class TestFiveEKeepsTodaysVitals:
    def test_exactly_todays_fields(self):
        assert _names(dnd5e) == {
            "hp_current", "hp_max", "temp", "hit_dice_left",
            "saves_ok", "saves_fail", "conditions", "notes",
        }

    def test_todays_limits(self):
        def check(**kw):
            return sheet.clean(dnd5e.SHEET_FIELDS, kw)

        with pytest.raises(ValueError, match="death saves: 0 to 3"):
            check(saves_ok=4)
        with pytest.raises(ValueError, match="at least 1 hit point"):
            check(hp_max=0)
        with pytest.raises(ValueError, match="whole number"):
            check(hp_current="ten")
        with pytest.raises(ValueError, match="at most"):
            check(conditions=["x" * 25])
        assert check(temp=-3) == {"temp": -3}  # no floor today
        assert check(hp_current=-5) == {"hp_current": -5}

    def test_conditions_dedupe_case_insensitively_keeping_the_first(self):
        got = sheet.clean(dnd5e.SHEET_FIELDS,
                          {"conditions": ["Poisoned", "prone", "poisoned", " "]})
        assert got == {"conditions": ["Poisoned", "prone"]}

    def test_an_unknown_field_and_an_empty_write_are_refused(self):
        with pytest.raises(ValueError, match="recoveries"):
            sheet.clean(dnd5e.SHEET_FIELDS, {"recoveries": 3})
        with pytest.raises(ValueError, match="nothing to write"):
            sheet.clean(dnd5e.SHEET_FIELDS, {})


class TestThirteenthAgeCoreSheet:
    def test_it_declares_the_play_ready_core(self):
        assert {
            "level", "class", "kin",
            "strength", "constitution", "dexterity", "intelligence", "wisdom", "charisma",
            "hp_current", "hp_max", "temp", "ac", "pd", "md", "initiative_bonus",
            "recoveries", "recoveries_max", "recovery_die", "one_unique_thing",
            "backgrounds", "icon_relationships", "powers", "skulls", "conditions", "notes",
        } <= _names(thirteenth_age)

    def test_its_conditions_are_the_13th_age_ones(self):
        assert {"dazed", "weakened", "stuck", "vulnerable", "confused", "stunned",
                "hindered", "helpless", "fear", "shocked"} <= set(thirteenth_age.CONDITIONS)

    def test_it_refuses_a_5e_only_field_and_accepts_recoveries(self):
        with pytest.raises(ValueError, match="hit_dice_left"):
            sheet.clean(thirteenth_age.SHEET_FIELDS, {"hit_dice_left": 2})
        assert sheet.clean(thirteenth_age.SHEET_FIELDS, {"recoveries": 6}) == {"recoveries": 6}

    def test_recoveries_and_skulls_have_floors_and_ceilings(self):
        with pytest.raises(ValueError, match="recoveries"):
            sheet.clean(thirteenth_age.SHEET_FIELDS, {"recoveries": -1})
        with pytest.raises(ValueError, match="skulls"):
            sheet.clean(thirteenth_age.SHEET_FIELDS, {"skulls": 7})
        with pytest.raises(ValueError, match="level"):
            sheet.clean(thirteenth_age.SHEET_FIELDS, {"level": 11})

    def test_a_power_is_checked_against_its_subfields_and_filled_in(self):
        got = sheet.clean(thirteenth_age.SHEET_FIELDS,
                          {"powers": [{"name": "Smite", "usage": "per battle"}]})
        assert got == {"powers": [
            {"name": "Smite", "usage": "per battle", "used": 0, "notes": ""}]}
        with pytest.raises(ValueError, match="usage"):
            sheet.clean(thirteenth_age.SHEET_FIELDS,
                        {"powers": [{"name": "Smite", "usage": "weekly"}]})
        with pytest.raises(ValueError, match="colour"):
            sheet.clean(thirteenth_age.SHEET_FIELDS,
                        {"powers": [{"name": "Smite", "usage": "daily", "colour": "red"}]})
        with pytest.raises(ValueError, match="powers"):
            sheet.clean(thirteenth_age.SHEET_FIELDS, {"powers": "Smite"})

    def test_icon_relationships_and_backgrounds_hold_their_points(self):
        icons = [{"icon": "The Archmage", "attitude": "conflicted", "points": 2}]
        assert sheet.clean(thirteenth_age.SHEET_FIELDS, {"icon_relationships": icons}) == {
            "icon_relationships": icons}
        with pytest.raises(ValueError, match="attitude"):
            sheet.clean(thirteenth_age.SHEET_FIELDS,
                        {"icon_relationships": [{"icon": "The Lich King", "attitude": "smitten"}]})
        with pytest.raises(ValueError, match="points"):
            sheet.clean(thirteenth_age.SHEET_FIELDS,
                        {"backgrounds": [{"name": "Temple guard", "points": 6}]})

    def test_a_true_or_false_is_not_a_whole_number(self):
        with pytest.raises(ValueError, match="whole number"):
            sheet.clean(thirteenth_age.SHEET_FIELDS, {"recoveries": True})


class TestStorage:
    def test_record_lists_round_trip_through_a_string(self):
        fields = thirteenth_age.SHEET_FIELDS
        value = {"powers": [{"name": "Smite", "usage": "per battle", "used": 1, "notes": ""}],
                 "recoveries": 7}
        stored = sheet.encode(fields, value)
        assert isinstance(stored["powers"], str) and stored["recoveries"] == 7
        back = sheet.decode(fields, stored)
        assert {k: back[k] for k in value} == value

    def test_decode_fills_a_missing_field_from_its_default_and_drops_unknown_ones(self):
        got = sheet.decode(dnd5e.SHEET_FIELDS, {"hp_current": 3, "by": "kira", "log_seq": 2})
        assert got["hp_current"] == 3 and got["conditions"] == [] and "by" not in got
        assert set(got) == _names(dnd5e)
