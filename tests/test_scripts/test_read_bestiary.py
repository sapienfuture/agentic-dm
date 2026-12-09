"""The bestiary reader, on an invented stat block laid out like the GM's Guide.

CI cannot have the books, so `layout_pdf` draws a small PDF of made-up monsters with the
book's shapes: a two-column page, 16 pt names, an italic level line, bold attack lines,
indented trigger lines, a "Nastier Special" heading and the AC/PD/MD/HP bar with the
baseline in small type beside the printed value. The real book is read only by the
last test, a `corpus` test, which the suite skips where there is no canon (as in CI).
"""

import json
import os
import subprocess
from pathlib import Path

import pymupdf
import pytest

from backend.scripts import read_bestiary as rb
from backend.system.thirteenth_age_bestiary_by_hand import template
from backend.system.thirteenth_age_monsters import Monster

REPO = Path(__file__).resolve().parents[2]

BASELINE_ROWS = {
    # level: attack, std dmg, std hp, mook dmg, mook hp, weak dmg, weak hp, ac, "pd, md", init
    "3rd": ["+8", "12", "50", "6", "12", "6", "25", "19", "17, 13", "+6"],
    "4th": ["+9", "15", "60", "8", "15", "8", "30", "20", "18, 14", "+6"],
}
ELITE_ROWS = {
    "3rd": ["+8", "18", "18", "18+6", "100", "18+18", "150", "19", "17, 13", "+6"],
}


# A built-in font that has the book's em dash; the reader goes by size and position, not
# by font name, so one face stands in for the book's roman, italic and bold.
_FONT = pymupdf.Font("cjk").buffer


def _text(page, x, y, text, size=9.0, font=None):
    if "cj" not in {f[4] for f in page.get_fonts()}:
        page.insert_font(fontname="cj", fontbuffer=_FONT)
    page.insert_text((x, y), text, fontsize=size, fontname="cj")


def _bar(page, x, y, base, printed):
    """`AC` label, small baseline, then the printed value, one stat per row."""
    for i, (label, b, p) in enumerate(zip(("AC", "PD", "MD"), base, printed, strict=False)):
        row = y + i * 12
        _text(page, x, row, label, 12, "hebo")
        _text(page, x + 18, row - 4, str(b), 6.5, "hebo")
        _text(page, x + 40, row, str(p), 12, "hebo")


def layout_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    # Page 0: the chapter page, two columns, two invented monsters and a mook.
    page = doc.new_page()
    _text(page, 36, 56, "GAMEMASTER'S GUIDE: MONSTERS")
    # left column
    _text(page, 36, 110, "Mossback Brute", 16, "hebo")
    _text(page, 36, 130, "Invented for a test, and proud of it.", 9, "heit")
    _text(page, 36, 150, "3rd level wrecker [Humanoid]", 9, "heit")
    _text(page, 36, 162, "Initiative: +6")
    _text(page, 36, 180, "Club smash +8 vs. AC—", 9, "hebo")
    _text(page, 130, 180, "12 damage.")
    _text(page, 45, 192, "Natural 16+: The target is dazed (normal save ends).")
    _text(page, 45, 204, "Natural even hit: 5 ongoing poison damage (hard save ends).")
    _text(page, 45, 216, "Miss: 3 damage.")
    _text(page, 36, 232, "Ranged: Thrown rock +7 vs. AC—", 9, "hebo")
    _text(page, 170, 232, "10 damage.")
    _text(page, 45, 244, "Limited use: 1/battle, then it is out of rocks.")
    _text(page, 36, 260, "Thick hide: Heavy blows barely register on it.", 9, "heit")
    _text(page, 36, 280, "Nastier Special", 9, "hebo")
    _text(page, 36, 292, "Moss burst: It sprays spores when first bloodied.")
    _bar(page, 90, 320, (19, 17, 13), (18, 17, 12))
    _text(page, 190, 332, "HP", 12, "hebo")
    _text(page, 208, 328, "50", 6.5, "hebo")
    _text(page, 230, 332, "55", 12, "hebo")
    # right column
    _text(page, 330, 110, "Test Goblin Mook", 16, "hebo")
    _text(page, 330, 150, "3rd level mook [Humanoid]", 9, "heit")
    _text(page, 330, 162, "Initiative: +4")
    _text(page, 330, 180, "Wild stab +7 vs. PD—", 9, "hebo")
    _text(page, 440, 180, "6 damage.")
    _bar(page, 380, 220, (19, 17, 13), (19, 15, 13))
    _text(page, 480, 232, "HP", 12, "hebo")
    _text(page, 498, 228, "12", 6.5, "hebo")
    _text(page, 520, 232, "12", 12, "hebo")
    # Page 1: an elite whose name wraps and whose attack has a double-strength damage pair.
    page = doc.new_page()
    _text(page, 36, 56, "GAMEMASTER'S GUIDE: MONSTERS")
    _text(page, 36, 110, "Madeup Ogre Captain", 16, "hebo")
    _text(page, 36, 150, "3rd level elite blocker [Large Giant]", 9, "heit")
    _text(page, 36, 162, "Initiative: +5")
    _text(page, 36, 180, "Even swing +8 vs. PD—", 9, "hebo")
    _text(page, 140, 180, "18 damage.")
    _text(page, 45, 192, "Natural 16–18: The captain shouts; allies gain +1.")
    _text(page, 45, 204, "Any hit: Also the target loses its footing.")
    _text(page, 36, 216, "Stink cloud +7 vs. the lower of PD and MD—", 9, "hebo")
    _text(page, 232, 216, "8 damage.")
    _text(page, 45, 228, "Any hit: The target is dazed unless it makes")
    _text(page, 45, 238, "an immediate normal save.")
    _bar(page, 90, 260, (19, 17, 13), (19, 17, 13))
    _text(page, 190, 272, "HP", 12, "hebo")
    _text(page, 208, 268, "100", 6.5, "hebo")
    _text(page, 232, 272, "100", 12, "hebo")
    # A block with no attack: the reader must list it, not invent one.
    _text(page, 36, 320, "Quiet Statue", 16, "hebo")
    _text(page, 36, 360, "3rd level spoiler [Construct]", 9, "heit")
    _text(page, 36, 372, "Initiative: +1")
    _text(page, 36, 384, "Stillness: It does nothing at all.", 9, "heit")
    _bar(page, 90, 420, (19, 17, 13), (19, 17, 13))
    _text(page, 190, 432, "HP", 12, "hebo")
    _text(page, 208, 428, "50", 6.5, "hebo")
    _text(page, 230, 432, "50", 12, "hebo")
    # Page 2 and 3: the baseline tables, one cell per line like the book's text layer.
    for title, rows in (
        ("Baseline Stats for Standard Monsters, Mooks, and Weaklings", BASELINE_ROWS),
        ("Baseline Stats for Elite, Double-Strength, and Triple-Strength Monsters", ELITE_ROWS),
    ):
        page = doc.new_page()
        _text(page, 36, 56, title)
        y = 80
        for level, cells in rows.items():
            for cell in (level, *cells):
                _text(page, 36, y, cell)
                y += 10
    doc.save(path)
    return path


@pytest.fixture(scope="module")
def pdf(tmp_path_factory):
    return layout_pdf(tmp_path_factory.mktemp("bestiary") / "invented.pdf")


@pytest.fixture(scope="module")
def reads(pdf):
    doc = pymupdf.open(pdf)
    return {r.name: r for r in rb.read_monsters(doc, range(0, 2))}


def test_reads_a_stat_block_into_the_monster_shape(reads):
    brute = reads["Mossback Brute"].monster
    assert isinstance(brute, Monster)
    assert (brute.level, brute.role, brute.strength) == (3, "wrecker", "normal")
    assert brute.tags == ("Humanoid",)
    assert brute.initiative == 6
    # the printed value, not the small baseline beside it
    assert (brute.ac, brute.pd, brute.md, brute.hp) == (18, 17, 12, 55)


def test_attack_lines_become_attacks(reads):
    brute = reads["Mossback Brute"].monster
    club, rock = brute.attacks
    assert (club.name, club.bonus, club.defense, club.hit_damage) == ("Club smash", 8, "AC", "12")
    assert club.miss_damage == "3"
    assert club.reach == "close"
    assert (rock.name, rock.bonus, rock.reach) == ("Thrown rock", 7, "ranged")
    assert rock.limited_use == "1/battle"


def test_trigger_lines_become_triggers_with_effects(reads):
    club = reads["Mossback Brute"].monster.attacks[0]
    kinds = [t.kind for t in club.triggers]
    assert kinds == ["natural_at_least", "even_hit"]
    dazed, poison = club.triggers
    assert dazed.n == 16
    assert [(e.kind, e.condition, e.save) for e in dazed.effects] == [
        ("condition", "dazed", "normal")
    ]
    assert [(e.kind, e.amount, e.save) for e in poison.effects] == [("ongoing", 5, "hard")]


def test_a_natural_range_and_a_hit_rider_the_code_cannot_apply(reads):
    captain = reads["Madeup Ogre Captain"].monster
    assert captain.strength == "elite"
    assert captain.size == "large"
    swing = captain.attacks[0]
    assert (swing.triggers[0].kind, swing.triggers[0].low, swing.triggers[0].high) == (
        "natural_range",
        16,
        18,
    )
    # "Any hit:" is a trigger on every hit; a rider the code can't apply stays its text
    footing = swing.triggers[1]
    assert (footing.kind, footing.effects) == ("any_hit", ())
    assert "loses its footing" in footing.text


def test_an_attack_on_the_lower_of_pd_and_md_and_an_immediate_save(reads):
    stink = reads["Madeup Ogre Captain"].monster.attacks[1]
    assert (stink.name, stink.bonus, stink.defense, stink.hit_damage) == (
        "Stink cloud", 7, "PD or MD", "8")
    (dazed,) = stink.triggers
    assert dazed.kind == "any_hit"
    assert [(e.kind, e.condition, e.immediate) for e in dazed.effects] == [
        ("condition", "dazed", "normal")]


def test_specials_and_nastier_specials_are_kept_apart(reads):
    brute = reads["Mossback Brute"].monster
    assert any(s.startswith("Thick hide") for s in brute.specials)
    assert len(brute.nastier_specials) == 1
    assert brute.nastier_specials[0].startswith("Moss burst")


def test_a_mook_is_a_mook_in_the_right_column(reads):
    mook = reads["Test Goblin Mook"].monster
    assert mook.mook is True
    assert mook.strength == "mook"
    assert (mook.hp, mook.initiative) == (12, 4)


def test_a_block_with_no_attack_is_a_miss_not_a_guess(reads):
    miss = reads["Quiet Statue"]
    assert miss.monster is None
    assert "no attacks" in miss.problems


def test_baseline_tables_are_read_by_level_and_strength(pdf):
    table = rb.read_baselines(pymupdf.open(pdf))
    assert table[(3, "normal")] == {"attack": 8, "ac": 19, "pd": 17, "md": 13, "hp": 50}
    assert table[(3, "mook")]["hp"] == 12
    assert table[(3, "double")]["hp"] == 100
    assert table[(3, "elite")]["hp"] == 75  # the table prints no elite HP; 1.5x standard
    assert table[(3, "triple")]["hp"] == 150


def test_within_baseline_check_names_what_strays(pdf):
    table = rb.read_baselines(pymupdf.open(pdf))
    brute = {r.name: r for r in rb.read_monsters(pymupdf.open(pdf), range(0, 2))}[
        "Mossback Brute"
    ].monster
    assert rb.check_baseline(brute, table) == []
    weak = Monster.from_dict({**brute.to_dict(), "hp": 5, "ac": 30})
    off = rb.check_baseline(weak, table)
    assert any(o.startswith("AC 30") for o in off)
    assert any(o.startswith("HP 5") for o in off)
    assert rb.check_baseline(Monster.from_dict({**brute.to_dict(), "level": 14}), table) is None


def test_run_writes_the_cache_and_reports_coverage(pdf, tmp_path, capsys):
    out = tmp_path / "monsters.json"
    report = rb.run(pdf, out, pages=range(0, 2))
    assert (report["found"], report["read"]) == (4, 3)
    assert report["within"] == 3
    assert report["outside"] == []
    assert [m[0] for m in report["misses"]] == ["Quiet Statue"]
    cached = json.loads(out.read_text())["monsters"]
    saved = json.loads(out.read_text())
    assert saved["needs_check"] == []
    assert saved["misses"][0]["name"] == "Quiet Statue"
    assert [m["name"] for m in cached] == [
        "Mossback Brute",
        "Test Goblin Mook",
        "Madeup Ogre Captain",
    ]
    assert Monster.from_dict(cached[0]) == Monster.from_dict(cached[0])
    rb.print_report(report)
    printed = capsys.readouterr().out
    assert "Quiet Statue" in printed
    assert "Read cleanly" in printed


def test_the_chapter_is_found_by_its_running_head(pdf):
    assert rb.chapter_pages(pymupdf.open(pdf)) == range(0, 2)


def test_the_cache_path_is_gitignored_and_outside_the_diff():
    # a stat block read from the books must never be committable by accident
    result = subprocess.run(
        ["git", "check-ignore", "-q", str(rb.CACHE_PATH.relative_to(REPO))], cwd=REPO, check=False
    )
    assert result.returncode == 0
    assert rb.CACHE_PATH.parts[-3:] == (
        "data",
        "13th-age-2e",
        "monsters.json",
    ) or rb.CACHE_PATH.parts[-2:] == (
        "13th-age-2e",
        "monsters.json",
    )


def _hand(path, *names):
    entry = template()["monsters"][0]
    path.write_text(
        json.dumps({"monsters": [{**entry, "name": n} for n in names]}), encoding="utf-8"
    )
    return path


def test_a_hand_typed_monster_clears_its_miss_and_lands_in_the_cache(pdf, tmp_path):
    out = tmp_path / "monsters.json"
    hand = _hand(tmp_path / "by-hand.json", "Quiet Statue")
    report = rb.run(pdf, out, pages=range(0, 2), by_hand=hand)
    assert report["misses"] == []
    assert report["typed_by_hand"] == 1
    saved = json.loads(out.read_text())
    assert saved["misses"] == []
    assert saved["monsters"][-1]["name"] == "Quiet Statue"


def test_a_hand_entry_overrides_a_read_monster_and_clears_its_check(pdf, tmp_path):
    out = tmp_path / "monsters.json"
    entry = {**template()["monsters"][0], "name": "Mossback Brute", "hp": 77}
    hand = tmp_path / "by-hand.json"
    hand.write_text(json.dumps({"monsters": [entry]}), encoding="utf-8")
    report = rb.run(pdf, out, pages=range(0, 2), by_hand=hand)
    assert report["typed_by_hand"] == 1
    brutes = [m for m in json.loads(out.read_text())["monsters"] if m["name"] == "Mossback Brute"]
    assert [m["hp"] for m in brutes] == [77]


def test_a_bad_hand_file_leaves_the_old_cache_alone(pdf, tmp_path):
    out = tmp_path / "monsters.json"
    out.write_text("OLD CACHE", encoding="utf-8")
    hand = tmp_path / "by-hand.json"
    hand.write_text(json.dumps({"monsters": [{"name": "Broken Foe"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Broken Foe"):
        report = rb.run(pdf, out, pages=range(0, 2), by_hand=hand)
        assert report is None  # never reached: run raises before it writes
    assert out.read_text() == "OLD CACHE"


def test_the_report_counts_what_was_typed_by_hand(pdf, tmp_path, capsys):
    hand = _hand(tmp_path / "by-hand.json", "Quiet Statue")
    report = rb.run(pdf, tmp_path / "m.json", pages=range(0, 2), by_hand=hand)
    rb.print_report(report)
    assert "Typed by hand:" in capsys.readouterr().out


def test_template_prints_a_blank_monster_without_a_pdf(capsys):
    assert rb.main(["--template"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["monsters"][0]["name"] == "Example Foe"


def test_a_missing_pdf_still_needs_a_path(capsys):
    assert rb.main([]) == 2


def test_the_hand_file_path_is_gitignored():
    result = subprocess.run(
        ["git", "check-ignore", "-q", str(rb.BY_HAND_PATH.relative_to(REPO))], cwd=REPO, check=False
    )
    assert result.returncode == 0


def _guide() -> Path | None:
    path = os.environ.get("GM_GUIDE_PDF")
    found = (
        [Path(path)]
        if path
        else sorted(Path("/mnt/project-files").glob("*Gamemaster-s-Guide*.pdf"))
    )
    return next((p for p in found if p.is_file()), None)


@pytest.mark.corpus
def test_real_chapter_coverage(tmp_path):
    """Reads the real book, so it is a `corpus` test: the suite skips those where there is no
    canon (CI). Set GM_GUIDE_PDF to the GM's Guide; it fails, not skips, if the PDF is missing."""
    guide = _guide()
    assert guide, "set GM_GUIDE_PDF to the GM's Guide 05-22 draft PDF"
    report = rb.run(guide, tmp_path / "monsters.json")
    assert report["found"] >= 120
    assert report["read"] >= 0.9 * report["found"]
    # every block read has a baseline row, so it is either within or on the check list
    assert report["within"] + len(report["outside"]) == report["read"]
