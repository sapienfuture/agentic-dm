"""Status a system derives from the sheet, for the screen to show as a word.

13th Age 2e: a hero at half their maximum hit points or less, and still above zero,
is staggered (Heroes' Handbook, combat chapter). D&D 5e has no such state. The
screen never decides this: it shows what the system returns.
"""

import pytest

from backend.system import get_system


@pytest.mark.parametrize("current,maximum", [(17, 34), (1, 34), (10, 21)])
def test_13th_age_is_staggered_at_half_or_less(current, maximum):
    age = get_system("13th-age-2e")
    assert age.status_labels({"hp_current": current, "hp_max": maximum}) == ["staggered"]


@pytest.mark.parametrize("current,maximum", [(18, 34), (34, 34), (0, 34), (-3, 34)])
def test_13th_age_is_not_staggered_above_half_or_at_zero(current, maximum):
    age = get_system("13th-age-2e")
    assert age.status_labels({"hp_current": current, "hp_max": maximum}) == []


def test_a_sheet_missing_its_numbers_has_no_label():
    assert get_system("13th-age-2e").status_labels({}) == []


def test_5e_has_no_status_labels():
    assert get_system("dnd5e").status_labels({"hp_current": 1, "hp_max": 34}) == []
