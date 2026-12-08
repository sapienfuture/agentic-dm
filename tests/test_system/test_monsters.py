"""Foe attacks: the dice decide which triggered powers fire. Every monster here is invented."""

import random

import pytest

from backend.system import FoeSystem, dnd5e, get_foe_system, thirteenth_age
from backend.system.thirteenth_age_monsters import (
    SAVE_TARGETS,
    Attack,
    Effect,
    Monster,
    Trigger,
    resolve_attack,
)


class Scripted(random.Random):
    """A roller that returns the listed values in order, so a test picks the natural roll."""

    def __init__(self, *values):
        super().__init__(0)
        self.values = list(values)

    def randint(self, a, b):
        return self.values.pop(0)


def _fired(result):
    return [f.trigger.kind for f in result.fired]


LASH = Attack(
    name="Lash", bonus=5, defense="AC", hit_damage="1d8+2", miss_damage="3", reach="close",
    triggers=(Trigger("natural_at_least", n=16, text="The lash wraps tight."),),
)
RIP = Attack(
    name="Rip", bonus=5, defense="AC", hit_damage="1d8+2", miss_damage="3", reach="close",
    triggers=(
        Trigger("even_hit", effects=(Effect("ongoing", amount=5, save="normal"),)),
        Trigger("odd_hit", effects=(Effect("condition", condition="dazed", save="easy"),)),
        Trigger("even_miss", effects=(Effect("damage", dice="1d6"),)),
        Trigger("odd_miss", text="It stumbles back."),
        Trigger("natural_1", text="It drops its guard."),
        Trigger("natural_20", text="It strikes true."),
    ),
)
SPIT = Attack(
    name="Spit", bonus=5, defense="PD", hit_damage="4", reach="ranged",
    triggers=(Trigger("natural_range", low=11, high=14, text="Acid sprays."),),
)
GNASHER = Monster(
    name="Test Gnasher", level=3, role="wrecker", strength="normal", tags=("beast",),
    initiative=4, ac=18, pd=15, md=12, hp=54, attacks=(LASH, RIP, SPIT),
)


def _go(attack, natural, defense=15, *damage):
    return resolve_attack(GNASHER, attack, defense, rng=Scripted(natural, *damage))


class TestNaturalAtLeast:
    def test_fires_on_a_natural_16(self):
        result = _go(LASH, 16, 15, 5)
        assert result.natural == 16 and result.total == 21 and result.hit
        assert _fired(result) == ["natural_at_least"]
        assert result.fired[0].rider == "The lash wraps tight."

    def test_does_not_fire_on_a_natural_15(self):
        result = _go(LASH, 15, 15, 5)
        assert result.hit and result.fired == ()

    def test_fires_on_a_20_and_not_on_a_1(self):
        assert _fired(_go(LASH, 20, 15, 5)) == ["natural_at_least"]
        assert _go(LASH, 1, 15).fired == ()


class TestParity:
    @pytest.mark.parametrize(
        ("natural", "defense", "kinds"),
        [
            (12, 15, ["even_hit"]),
            (13, 15, ["odd_hit"]),
            (8, 15, ["even_miss"]),
            (7, 15, ["odd_miss"]),
        ],
    )
    def test_the_right_parity_trigger_fires(self, natural, defense, kinds):
        damage = [3] if natural >= defense - 5 else [3, 4]
        assert _fired(_go(RIP, natural, defense, *damage, 4)) == kinds

    def test_a_natural_1_fires_its_own_trigger_and_a_miss_one(self):
        result = _go(RIP, 1, 15, 3, 4)
        assert _fired(result) == ["odd_miss", "natural_1"]

    def test_a_natural_20_is_a_crit_with_the_hit_triggers(self):
        result = _go(RIP, 20, 15, 5)
        assert result.critical
        assert _fired(result) == ["even_hit", "natural_20"]

    def test_the_hit_edge_is_a_hit(self):
        assert _go(RIP, 10, 15, 5).hit
        assert not _go(RIP, 9, 15, 3, 4).hit


class TestRange:
    @pytest.mark.parametrize(
        ("natural", "fires"), [(10, False), (11, True), (14, True), (15, False)]
    )
    def test_a_natural_range_has_both_ends(self, natural, fires):
        result = _go(SPIT, natural, 15, 4)
        assert (_fired(result) == ["natural_range"]) is fires


class TestDamageAndEffects:
    def test_a_hit_rolls_hit_damage_and_a_miss_rolls_miss_damage(self):
        assert _go(LASH, 14, 15, 6).damage == 8  # 1d8+2 showing 6
        assert _go(LASH, 3, 15, 3).damage == 3

    def test_no_miss_damage_means_none(self):
        result = _go(SPIT, 2, 15)
        assert not result.hit and result.damage == 0

    def test_a_trigger_reports_structured_effects(self):
        result = _go(RIP, 12, 15, 5)
        (fired,) = result.fired
        (effect,) = fired.effects
        assert (effect.kind, effect.amount, effect.save_target) == ("ongoing", 5, 11)

    def test_a_condition_effect_carries_its_save(self):
        (fired,) = _go(RIP, 13, 15, 5).fired
        assert (fired.effects[0].condition, fired.effects[0].save_target) == ("dazed", 6)

    def test_a_damage_effect_is_rolled_after_the_attack(self):
        (fired,) = _go(RIP, 8, 15, 4).fired
        assert fired.effects[0].damage == 4

    def test_save_targets_are_easy_normal_hard(self):
        assert SAVE_TARGETS == {"easy": 6, "normal": 11, "hard": 16}

    def test_the_same_seed_gives_the_same_result(self):
        a = resolve_attack(GNASHER, RIP, 15, rng=random.Random(7))
        b = resolve_attack(GNASHER, RIP, 15, rng=random.Random(7))
        assert a == b

    def test_describe_lists_the_roll(self):
        text = _go(LASH, 16, 15, 5).describe()
        assert "16" in text and "Lash" in text and "hit" in text


class TestValidation:
    def test_an_unknown_trigger_kind_is_refused(self):
        with pytest.raises(ValueError, match="trigger"):
            Trigger("natural_17")

    def test_an_unknown_save_is_refused(self):
        with pytest.raises(ValueError, match="save"):
            Effect("ongoing", amount=5, save="brutal")

    def test_a_range_needs_both_ends(self):
        with pytest.raises(ValueError, match="range"):
            Trigger("natural_range", low=11)


class TestThroughTheSystem:
    def test_only_13th_age_has_foes_for_now(self):
        assert isinstance(thirteenth_age, FoeSystem)
        assert not isinstance(dnd5e, FoeSystem)
        assert get_foe_system("13th-age-2e") is thirteenth_age
        with pytest.raises(ValueError, match="no foe"):
            get_foe_system("dnd5e")

    def test_a_foe_made_from_plain_data_resolves_by_attack_name(self):
        data = GNASHER.to_dict()
        assert Monster.from_dict(data) == GNASHER
        result = thirteenth_age.resolve_foe_attack(data, "Lash", 15, rng=Scripted(16, 5))
        assert result.hit and [f.kind for f in result.fired] == ["natural_at_least"]

    def test_an_unknown_attack_name_says_what_the_foe_has(self):
        with pytest.raises(ValueError, match="Lash"):
            thirteenth_age.resolve_foe_attack(GNASHER.to_dict(), "Bite", 15, rng=Scripted(5))


class TestTheStatBlockShape:
    def test_every_field_survives_plain_data(self):
        mook = Monster(
            name="Test Scrapper", level=2, role="troop", strength="mook", mook=True, size="small",
            tags=("humanoid",), initiative=3, ac=16, pd=14, md=10, hp=7,
            attacks=(
                Attack(
                    name="Stab", bonus=6, defense="MD", hit_damage="5", reach="ranged",
                    quick_action=True, limited_use="once per battle",
                ),
            ),
            specials=("Swarms.",), nastier_specials=("Dives.",),
        )
        again = Monster.from_dict(mook.to_dict())
        assert again == mook
        assert (again.level, again.role, again.strength) == (2, "troop", "mook")
        assert again.size == "small"
        assert (again.initiative, again.ac, again.pd, again.md, again.hp) == (3, 16, 14, 10, 7)
        assert again.mook and again.tags == ("humanoid",)
        assert again.specials == ("Swarms.",) and again.nastier_specials == ("Dives.",)
        (stab,) = again.attacks
        assert stab.quick_action and stab.limited_use == "once per battle"
        assert (stab.reach, stab.defense) == ("ranged", "MD")

    def test_a_bad_defense_or_reach_is_refused(self):
        with pytest.raises(ValueError, match="defense"):
            Attack(name="x", bonus=1, defense="XD", hit_damage="1")
        with pytest.raises(ValueError, match="reach"):
            Attack(name="x", bonus=1, defense="AC", hit_damage="1", reach="far")
