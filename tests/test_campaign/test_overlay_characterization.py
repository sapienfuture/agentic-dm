"""Characterization: the campaign overlay's whole output, pinned before it moved.

Recorded on main fc75aa7, when the overlay still lived inside `CanonRetriever`
(`campaign=`). Moving it out of canon must not change one field of what a DM
sees, so every question here compares the FULL retrieval, not a property of it.
The golden file holds this fixture's own invented prose, never book text.

Regenerate only on purpose: `PIN_OVERLAY=1 uv run pytest <this file>`.
"""

import dataclasses
import json
import os
from pathlib import Path

import pytest

from backend.campaign import store
from backend.campaign.overlay import CampaignRetriever
from backend.canon.aliases import normalize
from backend.core.database import neo4j_session
from tests.test_campaign.test_retrieval_overlay import (  # noqa: F401 - fixture
    ANCHOR,
    BOOK,
    QUESTION,
    SCENE_SECTION,
    SECTIONS,
    SLUG,
    overlaid,
)

GOLDEN = Path(__file__).parent / "golden" / "overlay_characterization.json"
NAMES_GOLDEN = Path(__file__).parent / "golden" / "overlay_names_in.json"

#: (name, question, campaign, focus). Each one exercises a different overlay branch.
CASES = [
    ("ride-along", QUESTION, SLUG, ""),
    ("named-campaign-entity", "tell me about Corsair Boarding", SLUG, ""),
    ("campaign-name-case-folded", "tell me about corsair boarding", SLUG, ""),
    ("focus-on-scene-names-nothing", "give me a cast of enemies", SLUG, SCENE_SECTION),
    ("focus-prose", "what happens next", SLUG, SCENE_SECTION),
    ("focus-on-canon-section", QUESTION, SLUG, ANCHOR),
    ("canon-entity-named-lower", "where is vrakanth", SLUG, ""),
    ("skipped-section", "what is in section two", SLUG, ""),
    ("no-campaign", QUESTION, None, ""),
    ("no-campaign-named", "tell me about Corsair Boarding", None, ""),
    ("no-campaign-focus", "give me a cast of enemies", None, SCENE_SECTION),
]


def _retrieve(question: str, campaign: str | None, focus: str):
    return CampaignRetriever(campaign, book=BOOK, limit=6).retrieve(question, focus=focus)


def _as_json(retrieval) -> dict:
    """Everything the retrieval carries, made stable for comparison."""
    return json.loads(json.dumps(dataclasses.asdict(retrieval), sort_keys=True, default=str))


#: A canon entity the book names in ANCHOR and the DM's scene names too, so the
#: canon-led branch (book first, campaign prose after) is pinned as well.
CANON_ENTITY = f"{BOOK}:vrakanth"


@pytest.fixture
def with_a_skip(overlaid):  # noqa: F811 - the imported fixture, extended
    """The overlay fixture plus a skipped section and one named canon entity."""
    overlaid.execute_write(lambda tx: store.mark_skipped(tx, SLUG, SECTIONS[2]))
    overlaid.run(
        """
        CREATE (e:Entity:LOCATION {id:$id, plane:'canon', name:'Vrakanth', status:'accepted'})
        CREATE (a:Alias {name:'Vrakanth', normalized:$normalized, plane:'canon'})
        CREATE (a)-[:ALIAS_OF]->(e)
        WITH e
        MATCH (book:Section {id:$anchor}), (scene:Section {id:$scene})
        CREATE (:Mention {id:$id + '@book', occurrences:1, offsets:[30]})
               -[:REFERS_TO]->(e)
        CREATE (:Mention {id:$id + '@scene', occurrences:1, offsets:[0]})
               -[:REFERS_TO]->(e)
        WITH e, book, scene
        MATCH (m1:Mention {id:$id + '@book'}), (m2:Mention {id:$id + '@scene'})
        CREATE (m1)-[:IN_SECTION]->(book), (m2)-[:IN_SECTION]->(scene)
        """,
        {
            "id": CANON_ENTITY,
            "normalized": normalize("Vrakanth"),
            "anchor": ANCHOR,
            "scene": SCENE_SECTION,
        },
    ).consume()
    yield overlaid
    overlaid.run("MATCH (m:Mention) WHERE m.id STARTS WITH $id DETACH DELETE m",
                 {"id": CANON_ENTITY}).consume()
    overlaid.run("MATCH (a:Alias {name:'Vrakanth', plane:'canon'}) DETACH DELETE a").consume()


def _check(golden: Path, seen: dict) -> None:
    """Compare against the pin; with `PIN_OVERLAY` set, rewrite the pin first."""
    if os.environ.get("PIN_OVERLAY"):
        golden.parent.mkdir(exist_ok=True)
        golden.write_text(json.dumps(seen, indent=2, sort_keys=True) + "\n")
    pinned = json.loads(golden.read_text())
    assert set(seen) == set(pinned)
    for name in pinned:
        assert seen[name] == pinned[name], f"{name}: the output changed"


@pytest.mark.usefixtures("with_a_skip")
def test_the_overlay_output_is_unchanged():
    _check(
        GOLDEN,
        {
            name: _as_json(_retrieve(question, campaign, focus))
            for name, question, campaign, focus in CASES
        },
    )


@pytest.mark.usefixtures("with_a_skip")
def test_answer_names_are_unchanged():
    """`DMAgent` reads names out of its own answers with the retriever's matcher."""
    text = "Corsair Boarding happens after the Vrakanth crossing."
    _check(
        NAMES_GOLDEN,
        {
            str(campaign): json.loads(
                json.dumps(CampaignRetriever(campaign, book=BOOK).names_in(text))
            )
            for campaign in (SLUG, None)
        },
    )


@pytest.mark.usefixtures("with_a_skip")
def test_the_fixture_still_holds_a_campaign():
    """Guards the pin itself: a fixture that wrote nothing would pin nothing."""
    with neo4j_session() as session:
        assert session.run(
            "MATCH (e:Entity {campaign:$s}) RETURN count(e) AS n", {"s": SLUG}
        ).single()["n"] > 0
