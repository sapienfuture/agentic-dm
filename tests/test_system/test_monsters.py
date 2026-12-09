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


# --- piece 3: foes in battle -------------------------------------------------------------

GRAB = Attack(
    name="Grab", bonus=5, defense="AC", hit_damage="2d6", miss_damage="2",
    triggers=(
        Trigger("any_hit", text="It holds on.",
                effects=(Effect("condition", condition="stuck", save="normal"),)),
        Trigger("natural_at_least", n=18,
                effects=(Effect("ongoing", amount=4, save="hard"),)),
    ),
)
STINK = Attack(name="Stink", bonus=5, defense="PD or MD", hit_damage="6")
SPORE = Attack(
    name="Spore", bonus=5, defense="MD", hit_damage="3",
    triggers=(Trigger("any_hit", effects=(
        Effect("condition", condition="dazed", save="easy", immediate="normal"),)),),
)
GRABBER = Monster(
    name="Test Grabber", level=3, role="blocker", strength="normal", initiative=4,
    ac=18, pd=15, md=12, hp=40, attacks=(GRAB, STINK, SPORE),
)
SCRAPPER = Monster(
    name="Test Scrapper", level=2, role="mook", strength="mook", mook=True, initiative=3,
    ac=16, pd=14, md=10, hp=7, attacks=(Attack(name="Stab", bonus=6, defense="AC",
                                               hit_damage="4"),),
)


class TestAnyHit:
    def test_any_hit_fires_on_every_hit_and_never_on_a_miss(self):
        assert _fired(resolve_attack(GRABBER, GRAB, 15, rng=Scripted(11, 3, 3))) == ["any_hit"]
        assert _fired(resolve_attack(GRABBER, GRAB, 15, rng=Scripted(4))) == []

    def test_any_hit_applies_its_effect_as_code(self):
        (fired,) = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(11, 3, 3)).fired
        assert [(e.kind, e.condition, e.save_target) for e in fired.effects] == [
            ("condition", "stuck", 11)]

    def test_any_hit_and_a_natural_trigger_both_fire(self):
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(18, 3, 3))
        assert _fired(result) == ["any_hit", "natural_at_least"]


class TestLowerOfPdAndMd:
    def test_an_attack_may_aim_at_the_lower_of_two_defenses(self):
        assert STINK.defense == "PD or MD"
        assert thirteenth_age.hero_defense({"ac": 19, "pd": 16, "md": 12}, "PD or MD") == 12
        assert thirteenth_age.hero_defense({"ac": 19, "pd": 11, "md": 14}, "PD or MD") == 11

    def test_each_plain_defense_reads_its_own_sheet_field(self):
        sheet = {"ac": 19, "pd": 16, "md": 12}
        assert [thirteenth_age.hero_defense(sheet, d) for d in ("AC", "PD", "MD")] == [19, 16, 12]

    def test_an_unknown_defense_is_refused(self):
        with pytest.raises(ValueError, match="defense"):
            Attack(name="Odd", bonus=1, defense="Luck", hit_damage="1")


class TestCritsAndFumbles:
    def test_a_crit_doubles_the_attack_damage(self):
        # 2d6 showing 3 and 4: 7, doubled on a natural 20 hit (Heroes' Handbook, crits)
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(20, 3, 4))
        assert result.critical and result.damage == 14

    def test_a_crit_doubles_ongoing_damage_for_the_first_turn_only(self):
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(20, 3, 4))
        ongoing = next(e for f in result.fired for e in f.effects if e.kind == "ongoing")
        assert (ongoing.amount, ongoing.first_amount) == (4, 8)

    def test_a_plain_hit_has_no_doubling(self):
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(18, 3, 4))
        ongoing = next(e for f in result.fired for e in f.effects if e.kind == "ongoing")
        assert result.damage == 7 and ongoing.first_amount == 4

    def test_a_natural_1_deals_no_miss_damage(self):
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(1))
        assert not result.hit and result.damage == 0


class TestImmediateSaves:
    def test_a_passed_immediate_save_stops_the_effect(self):
        (fired,) = resolve_attack(GRABBER, SPORE, 12, rng=Scripted(15, 11)).fired
        (effect,) = fired.effects
        assert (effect.immediate_roll, effect.resisted) == (11, True)

    def test_a_failed_immediate_save_lets_it_land(self):
        (fired,) = resolve_attack(GRABBER, SPORE, 12, rng=Scripted(15, 10)).fired
        (effect,) = fired.effects
        assert (effect.immediate_roll, effect.resisted) == (10, False)

    def test_an_immediate_save_must_be_a_known_difficulty(self):
        with pytest.raises(ValueError, match="save"):
            Effect("condition", condition="dazed", immediate="brutal")


class TestSheetChanges:
    SHEET = {"hp_current": 30, "temp": 0, "conditions": [], "ac": 19, "pd": 16, "md": 12}

    def test_a_hit_takes_its_damage_and_its_condition(self):
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(11, 3, 3))
        assert thirteenth_age.foe_attack_changes(self.SHEET, result) == [
            {"field": "hp_current", "delta": -6},
            {"field": "conditions", "add": ["stuck"]},
        ]

    def test_temporary_hit_points_go_first(self):
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(11, 3, 3))
        changes = thirteenth_age.foe_attack_changes({**self.SHEET, "temp": 4}, result)
        assert changes[:2] == [{"field": "temp", "delta": -4},
                               {"field": "hp_current", "delta": -2}]

    def test_ongoing_damage_is_noted_with_its_save(self):
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(20, 3, 4))
        changes = thirteenth_age.foe_attack_changes(self.SHEET, result)
        (words,) = [c["add"] for c in changes if c["field"] == "conditions"]
        assert "stuck" in words
        assert any("ongoing" in w and "8" in w and "16+" in w for w in words)

    def test_a_resisted_effect_changes_nothing_but_the_damage(self):
        result = resolve_attack(GRABBER, SPORE, 12, rng=Scripted(15, 11))
        assert thirteenth_age.foe_attack_changes(self.SHEET, result) == [
            {"field": "hp_current", "delta": -3}]

    def test_a_condition_the_hero_already_has_is_not_added_twice(self):
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(11, 3, 3))
        changes = thirteenth_age.foe_attack_changes({**self.SHEET, "conditions": ["Stuck"]},
                                                    result)
        assert changes == [{"field": "hp_current", "delta": -6}]

    def test_a_miss_with_no_damage_changes_nothing(self):
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(1))
        assert thirteenth_age.foe_attack_changes(self.SHEET, result) == []


class TestFoeState:
    def test_a_foe_starts_at_its_hit_points(self):
        state = thirteenth_age.new_foe(GRABBER.to_dict())
        assert (state["hp"], state["max_hp"], state["count"]) == (40, 40, 1)
        assert state["extras"] is False

    def test_nastier_specials_are_off_unless_asked(self):
        assert thirteenth_age.new_foe(GRABBER.to_dict(), extras=True)["extras"] is True

    def test_a_mob_shares_one_pool(self):
        state = thirteenth_age.new_foe(SCRAPPER.to_dict(), count=5)
        assert (state["hp"], state["each"], state["count"]) == (35, 7, 5)

    def test_only_weak_foes_come_in_a_mob(self):
        with pytest.raises(ValueError, match="one by one"):
            thirteenth_age.new_foe(GRABBER.to_dict(), count=3)

    def test_damage_spills_from_one_mob_member_to_the_next(self):
        state = thirteenth_age.new_foe(SCRAPPER.to_dict(), count=5)
        after = thirteenth_age.hurt_foe(state, 15)  # 7 + 7 + 1: two fall, a third is hurt
        assert (after["hp"], after["count"], after["fallen"]) == (20, 3, 2)

    def test_a_mob_falls_whole_when_its_pool_is_gone(self):
        after = thirteenth_age.hurt_foe(thirteenth_age.new_foe(SCRAPPER.to_dict(), count=2), 30)
        assert (after["hp"], after["count"], after["fallen"], after["down"]) == (0, 0, 2, True)

    def test_a_single_foe_is_staggered_at_half_and_down_at_zero(self):
        state = thirteenth_age.new_foe(GRABBER.to_dict())
        half = thirteenth_age.hurt_foe(state, 20)
        assert half["bloodied"] and not half["down"]
        assert thirteenth_age.hurt_foe(half, 25)["down"]

    def test_a_mob_is_never_staggered(self):
        state = thirteenth_age.new_foe(SCRAPPER.to_dict(), count=5)
        assert not thirteenth_age.hurt_foe(state, 30)["bloodied"]


class TestLimitedUses:
    @pytest.mark.parametrize(("text", "limit"), [
        ("1/battle", (1, "battle")), ("2/battle", (2, "battle")), ("1/round", (1, "round")),
        ("Only when the escalation die is odd", None), (None, None)])
    def test_a_counted_limit_is_read_and_others_are_left_to_the_gm(self, text, limit):
        assert thirteenth_age.foe_limit(text) == limit


class TestAudit:
    def test_a_true_record_has_no_problems(self):
        result = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(18, 3, 4))
        assert thirteenth_age.audit_foe_attack(GRABBER.to_dict(), result.to_record()) == []

    def test_a_trigger_the_roll_did_not_earn_is_named(self):
        record = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(11, 3, 4)).to_record()
        record["fired"].append({"kind": "natural_at_least", "rider": "", "effects": []})
        problems = thirteenth_age.audit_foe_attack(GRABBER.to_dict(), record)
        assert len(problems) == 1 and "natural 11" in problems[0]

    def test_a_trigger_the_roll_earned_but_left_out_is_named(self):
        record = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(18, 3, 4)).to_record()
        record["fired"] = record["fired"][:1]
        assert thirteenth_age.audit_foe_attack(GRABBER.to_dict(), record)

    def test_a_total_that_is_not_natural_plus_bonus_is_named(self):
        record = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(11, 3, 4)).to_record()
        record["total"] = 30
        assert any("total" in p for p in thirteenth_age.audit_foe_attack(GRABBER.to_dict(),
                                                                         record))

    def test_damage_on_a_natural_1_is_named(self):
        record = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(1)).to_record()
        record["damage"] = 2
        assert thirteenth_age.audit_foe_attack(GRABBER.to_dict(), record)


class TestAuditOfEffects:
    def test_an_immediate_save_whose_outcome_does_not_follow_its_roll_is_named(self):
        record = resolve_attack(GRABBER, SPORE, 12, rng=Scripted(15, 10)).to_record()
        record["fired"][0]["effects"][0]["resisted"] = True
        assert any("immediate" in p for p in thirteenth_age.audit_foe_attack(
            GRABBER.to_dict(), record))

    def test_a_crit_may_deal_double_damage(self):
        record = resolve_attack(GRABBER, GRAB, 15, rng=Scripted(20, 6, 6)).to_record()
        assert record["damage"] == 24
        assert thirteenth_age.audit_foe_attack(GRABBER.to_dict(), record) == []
