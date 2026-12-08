"""The one dice roller: notation, keep-highest/lowest, and loud errors."""

import random

import pytest

from backend.system.dice import Die, Roll, roll


def seeded(seed: int = 7) -> random.Random:
    return random.Random(seed)


def faces(seed: int, sides: int, count: int) -> list[int]:
    """What the seeded generator hands out, so a test names no magic numbers."""
    rng = seeded(seed)
    return [rng.randint(1, sides) for _ in range(count)]


class TestNotation:
    def test_a_single_die(self):
        result = roll("1d20", rng=seeded())
        assert isinstance(result, Roll)
        assert result.dice == (Die(sides=20, value=faces(7, 20, 1)[0], kept=True),)
        assert result.modifier == 0
        assert result.total == result.dice[0].value

    def test_several_dice_sum(self):
        result = roll("3d6", rng=seeded())
        assert [d.value for d in result.dice] == faces(7, 6, 3)
        assert result.total == sum(faces(7, 6, 3))

    @pytest.mark.parametrize("expression, modifier", [("1d20+5", 5), ("1d20-3", -3)])
    def test_a_modifier(self, expression, modifier):
        result = roll(expression, rng=seeded())
        assert result.modifier == modifier
        assert result.total == faces(7, 20, 1)[0] + modifier

    def test_several_terms(self):
        result = roll("1d20+1d4+3", rng=seeded())
        values = [d.value for d in result.dice]
        assert [d.sides for d in result.dice] == [20, 4]
        assert result.modifier == 3
        assert result.total == sum(values) + 3

    def test_a_subtracted_die_counts_against_the_total(self):
        result = roll("1d20-1d4", rng=seeded())
        assert result.total == result.dice[0].value - result.dice[1].value

    def test_spaces_and_capitals_are_tolerated(self):
        assert roll(" 2D6 + 3 ", rng=seeded()).total == roll("2d6+3", rng=seeded()).total

    def test_a_bare_number_is_a_modifier_with_no_dice(self):
        result = roll("5", rng=seeded())
        assert result.dice == () and result.total == 5

    def test_the_same_seed_gives_the_same_roll(self):
        assert roll("4d6kh3", rng=seeded(3)) == roll("4d6kh3", rng=seeded(3))

    def test_without_an_rng_it_still_rolls_in_range(self):
        assert 1 <= roll("1d20").total <= 20


class TestKeepHighestAndLowest:
    def test_keep_highest_marks_the_dropped_dice(self):
        result = roll("4d6kh3", rng=seeded())
        values = faces(7, 6, 4)
        kept = [d for d in result.dice if d.kept]
        assert len(result.dice) == 4 and len(kept) == 3
        assert result.total == sum(sorted(values)[1:])
        assert [d.value for d in result.dice] == values  # rolled order is kept

    def test_keep_lowest(self):
        result = roll("2d20kl1", rng=seeded())
        values = faces(7, 20, 2)
        assert result.total == min(values)
        assert [d.value for d in result.dice if d.kept] == [min(values)]

    def test_advantage_and_a_modifier(self):
        result = roll("2d20kh1+4", rng=seeded())
        assert result.total == max(faces(7, 20, 2)) + 4

    def test_keeping_more_than_rolled_keeps_all(self):
        result = roll("2d6kh5", rng=seeded())
        assert all(d.kept for d in result.dice)

    def test_ties_keep_exactly_the_count_asked_for(self):
        # d1 always rolls 1, so every die ties.
        result = roll("5d1kh2", rng=seeded())
        assert sum(d.kept for d in result.dice) == 2 and result.total == 2


class TestBadNotationIsLoud:
    @pytest.mark.parametrize("bad", [
        "", "invalid", "d20", "1d", "1d0", "0d6", "1d20+", "+", "1d20 1d4",
        "4d6kh0", "4d6kh", "2d6x3", "1d20++3", "4d6 drop lowest",
    ])
    def test_it_raises_value_error(self, bad):
        with pytest.raises(ValueError):
            roll(bad, rng=seeded())

    def test_a_silly_dice_count_is_refused(self):
        with pytest.raises(ValueError):
            roll("100000d6", rng=seeded())

    def test_the_error_names_the_expression(self):
        with pytest.raises(ValueError, match="nope"):
            roll("nope", rng=seeded())


class TestDescribe:
    def test_it_shows_each_die_the_modifier_and_the_total(self):
        result = roll("2d6+3", rng=seeded())
        a, b = faces(7, 6, 2)
        assert result.describe() == f"2d6+3: [{a}, {b}] + 3 = {a + b + 3}"

    def test_a_dropped_die_is_struck_out(self):
        result = roll("4d6kh3", rng=seeded())
        assert result.describe().count("~") == 2  # one pair of markers, one die

    def test_a_negative_modifier_reads_as_minus(self):
        assert "- 3" in roll("1d20-3", rng=seeded()).describe()


class TestCritical:
    def test_a_natural_20_or_1_on_a_lone_d20_is_critical(self):
        seen = {roll("1d20", rng=seeded(s)).critical for s in range(200)}
        assert seen == {True, False}

    def test_other_dice_are_never_critical(self):
        assert not any(roll("1d6", rng=seeded(s)).critical for s in range(50))
