"""Hand-typed monsters: loaded, checked by name, and merged over what the reader found.

Every monster here is invented.
"""

import json
from pathlib import Path

import pytest

from backend.system.thirteenth_age_bestiary_by_hand import load_by_hand, merge, template
from backend.system.thirteenth_age_monsters import Monster


def _monster(name: str, hp: int = 30) -> Monster:
    entry = template()["monsters"][0]
    return Monster.from_dict({**entry, "name": name, "hp": hp})


def _write(path: Path, monsters: list) -> Path:
    path.write_text(json.dumps({"monsters": monsters}), encoding="utf-8")
    return path


def test_the_template_round_trips_through_the_monster_shape():
    entry = template()["monsters"][0]
    assert entry["name"] == "Example Foe"
    assert Monster.from_dict(entry).to_dict() == entry


def test_a_missing_file_is_no_hand_typed_monsters(tmp_path):
    assert load_by_hand(tmp_path / "nope.json") == []


def test_a_good_file_loads_in_order(tmp_path):
    entries = [{**template()["monsters"][0], "name": n} for n in ("Zed Foe", "Ann Foe")]
    loaded = load_by_hand(_write(tmp_path / "by-hand.json", entries))
    assert [m.name for m in loaded] == ["Zed Foe", "Ann Foe"]


def test_every_bad_entry_is_named_in_one_error(tmp_path):
    good = template()["monsters"][0]
    entries = [
        {**good, "name": "Fine Foe"},
        {**good, "name": "Broken Foe", "level": "high"},
        {k: v for k, v in good.items() if k != "name"},
        {**good, "name": "Bad Attack Foe", "attacks": [{"name": "Oops", "bonus": 1}]},
    ]
    with pytest.raises(ValueError) as err:
        load_by_hand(_write(tmp_path / "by-hand.json", entries))
    text = str(err.value)
    assert "Broken Foe" in text
    assert "entry 3" in text
    assert "Bad Attack Foe" in text
    assert "Fine Foe" not in text


def test_a_file_that_is_not_json_is_an_error_naming_the_file(tmp_path):
    path = tmp_path / "by-hand.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="by-hand.json"):
        load_by_hand(path)


def test_a_hand_entry_replaces_a_read_one_of_the_same_name():
    merged = merge([_monster("Alpha", 10), _monster("Beta", 10)], [_monster("Alpha", 99)])
    assert [(m.name, m.hp) for m in merged] == [("Alpha", 99), ("Beta", 10)]


def test_names_the_book_did_not_give_are_added_after_the_read_ones():
    merged = merge([_monster("Alpha")], [_monster("Gamma"), _monster("Delta")])
    assert [m.name for m in merged] == ["Alpha", "Gamma", "Delta"]


def test_merge_is_by_exact_name():
    merged = merge([_monster("Alpha")], [_monster("alpha")])
    assert [m.name for m in merged] == ["Alpha", "alpha"]
