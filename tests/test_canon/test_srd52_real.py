"""The real SRD 5.2.1, read by the 5.2 spec. Headings only: no book text is asserted.

The PDF is fetched into gitignored `data/` (checksum-pinned), never committed.
"""

from collections import Counter
from pathlib import Path

import pytest

from backend.canon.srd import read
from backend.scripts.fetch_srd import fetch
from backend.system.dnd5e import RULE_DOCUMENTS

pytestmark = pytest.mark.srd52

DOC = RULE_DOCUMENTS["srd52"]
DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture(scope="module")
def report():
    return read(fetch(DOC, DATA), DOC.spec)


def kinds(report):
    return Counter(e.kind for e in report.entries)


def test_the_chapters_the_entries_sit_under_are_found(report):
    assert {"Spells", "Rules Glossary", "Feats", "Magic Items", "Monsters A-Z",
            "Animals"} <= set(report.chapters)


def test_every_kind_is_read_in_bulk(report):
    found = kinds(report)
    assert found["SPELL"] >= 300
    assert found["MONSTER"] >= 250
    assert found["ITEM"] >= 150
    assert found["RULE"] >= 150


def test_known_entries_are_found_under_the_right_kind(report):
    found = {(e.name, e.kind) for e in report.entries}
    assert {("Fireball", "SPELL"), ("Blinded [Condition]", "RULE"),
            ("Aboleth", "MONSTER"), ("Bag of Beans", "ITEM"),
            ("Alert", "RULE")} <= found


def test_every_entry_has_prose(report):
    assert [e.name for e in report.entries if len(e.text) < 20] == []


def test_the_page_number_and_footer_are_what_is_dropped(report):
    # 364 pages: one page number each, and a footer on each plus a few same-face spans.
    assert 364 <= report.dropped_footers <= 450
    assert report.dropped_page_numbers == 364
