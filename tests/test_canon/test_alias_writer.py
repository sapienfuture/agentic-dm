"""Every `:Alias` goes through one writer, so every alias has one shape.

Eight places used to write `:Alias` nodes and `ALIAS_OF` edges, and they
disagreed: the book writer put the plane on the edge and none on the node, the
SRD loader and homebrew put it on the node and none on the edge, merge and
split dropped the edge's plane when they moved it, and only some set
`display_name`. Campaign delete removes orphan aliases by the NODE's plane, so
which copy happened to write a name decided whether it could be cleaned up.

The shape every writer now produces:

    (:Alias {name, normalized, display_name, plane})-[:ALIAS_OF {plane}]->(:Entity)

`a.plane` is the plane of whoever made the node first and is never rewritten:
an alias the book owns stays canon when a campaign reuses its name.
"""

from __future__ import annotations

import re
from argparse import Namespace
from pathlib import Path

import pytest

from backend.campaign import homebrew, store
from backend.campaign.model import CAMPAIGN_PLANE, Campaign
from backend.canon.aliases import WriteAlias, normalize, write_aliases
from backend.canon.duplicates import Merge
from backend.canon.writer import CANON_PLANE
from backend.core.database import neo4j_session

pytestmark = pytest.mark.neo4j

PREFIX = "pytest-alias:"
SLUG = "pytest-alias-camp"
NAMES = [
    "Pytest Alias Keep", "Pytest Alias Keep Twin", "Pytest Alias Loser Name",
    "Pytest Alias Survivor", "Pytest Alias Split", "Pytest Alias Sync",
    "Pytest Alias Scene", "Pytest Alias Canon", "Pytest Alias Shared",
    "Pytest­Alias Soft", "Pytest Alias Bosun",
]


def _clean(session) -> None:
    session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n", {"p": PREFIX}).consume()
    session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n",
                {"p": f"hb:{SLUG}:"}).consume()
    session.run("MATCH (m:Mention {campaign:$s}) DETACH DELETE m", {"s": SLUG}).consume()
    session.run("MATCH (c:Campaign {slug:$s}) DETACH DELETE c", {"s": SLUG}).consume()
    session.run("MATCH (a:Alias) WHERE a.name IN $names DETACH DELETE a",
                {"names": NAMES}).consume()


@pytest.fixture
def db():
    with neo4j_session() as session:
        _clean(session)
        yield session
        _clean(session)


def _entity(session, entity_id: str, name: str, plane: str = CANON_PLANE) -> None:
    session.run(
        "CREATE (:Entity:NPC {id:$id, name:$name, plane:$plane, status:'accepted'})",
        {"id": entity_id, "name": name, "plane": plane},
    ).consume()


def _shape(session, name: str) -> dict:
    """The node's fields, and the plane of every `ALIAS_OF` edge, by entity."""
    row = session.run(
        """
        MATCH (a:Alias {name:$name})
        OPTIONAL MATCH (a)-[r:ALIAS_OF]->(e:Entity)
        RETURN properties(a) AS node, collect([e.id, r.plane]) AS edges
        """,
        {"name": name},
    ).single()
    assert row is not None, f"no alias {name!r}"
    return {"node": row["node"], "edges": {e: p for e, p in row["edges"] if e}}


def _assert_shape(shape: dict, name: str, plane: str) -> None:
    assert shape["node"] == {
        "name": name,
        "normalized": normalize(name),
        "display_name": name,
        "plane": plane,
    }


class TestTheWriter:
    def test_it_writes_the_one_shape(self, db):
        _entity(db, f"{PREFIX}keep", "Pytest Alias Keep")
        db.execute_write(lambda tx: write_aliases(
            tx, [WriteAlias(f"{PREFIX}keep", "Pytest Alias Keep")], plane=CANON_PLANE))
        shape = _shape(db, "Pytest Alias Keep")
        _assert_shape(shape, "Pytest Alias Keep", CANON_PLANE)
        assert shape["edges"] == {f"{PREFIX}keep": CANON_PLANE}

    def test_a_missing_entity_raises_rather_than_writing_nothing(self, db):
        with pytest.raises(ValueError, match="alias endpoint missing"):
            db.execute_write(lambda tx: write_aliases(
                tx, [WriteAlias(f"{PREFIX}nobody", "Pytest Alias Keep")], plane=CANON_PLANE))

    def test_a_second_plane_adds_an_edge_but_keeps_the_node_s_plane(self, db):
        _entity(db, f"{PREFIX}canon", "Pytest Alias Shared")
        _entity(db, f"{PREFIX}camp", "Pytest Alias Shared", plane=CAMPAIGN_PLANE)
        db.execute_write(lambda tx: write_aliases(
            tx, [WriteAlias(f"{PREFIX}canon", "Pytest Alias Shared")], plane=CANON_PLANE))
        db.execute_write(lambda tx: write_aliases(
            tx, [WriteAlias(f"{PREFIX}camp", "Pytest Alias Shared")], plane=CAMPAIGN_PLANE))
        shape = _shape(db, "Pytest Alias Shared")
        _assert_shape(shape, "Pytest Alias Shared", CANON_PLANE)
        assert shape["edges"] == {
            f"{PREFIX}canon": CANON_PLANE, f"{PREFIX}camp": CAMPAIGN_PLANE,
        }


class TestEveryCallerWritesTheOneShape:
    """One test per place that used to write aliases its own way."""

    def test_the_book_writer(self, db):
        from backend.canon.writer import write_chapter_aliases

        _entity(db, f"{PREFIX}keep", "Pytest Alias Keep")
        db.execute_write(lambda tx: write_chapter_aliases(
            tx, [WriteAlias(f"{PREFIX}keep", "Pytest Alias Keep Twin")]))
        shape = _shape(db, "Pytest Alias Keep Twin")
        _assert_shape(shape, "Pytest Alias Keep Twin", CANON_PLANE)
        assert shape["edges"] == {f"{PREFIX}keep": CANON_PLANE}

    def test_the_book_writer_s_own_name_backfill(self, db):
        """Every canon entity answers to its own name. The backfill used to fold
        the name in Cypher, which keeps a soft hyphen the lookup's `normalize`
        drops, so the stored form could never match."""
        from backend.canon.writer import backfill_own_names

        _entity(db, f"{PREFIX}soft", "Pytest­Alias Soft")
        db.execute_write(backfill_own_names)
        shape = _shape(db, "Pytest­Alias Soft")
        _assert_shape(shape, "Pytest­Alias Soft", CANON_PLANE)
        assert shape["node"]["normalized"] == "pytestalias soft"
        assert shape["edges"] == {f"{PREFIX}soft": CANON_PLANE}

    def test_the_srd_loader(self, db):
        from backend.scripts.load_srd import write_entry_alias

        _entity(db, f"{PREFIX}keep", "Pytest Alias Keep")
        db.execute_write(lambda tx: write_entry_alias(tx, f"{PREFIX}keep", "Pytest Alias Keep"))
        shape = _shape(db, "Pytest Alias Keep")
        _assert_shape(shape, "Pytest Alias Keep", CANON_PLANE)
        assert shape["edges"] == {f"{PREFIX}keep": CANON_PLANE}

    def test_authored_alias_sync(self, db):
        from backend.scripts.sync_authored_aliases import sync

        _entity(db, f"{PREFIX}sync", "Pytest Alias Sync")
        added = sync(db)
        assert ("Pytest Alias Sync", f"{PREFIX}sync") in added
        shape = _shape(db, "Pytest Alias Sync")
        _assert_shape(shape, "Pytest Alias Sync", CANON_PLANE)
        assert shape["edges"] == {f"{PREFIX}sync": CANON_PLANE}

    def test_merge_duplicates_writes_the_loser_s_name(self, db):
        from backend.scripts.merge_duplicates import _apply

        _entity(db, f"{PREFIX}survivor", "Pytest Alias Survivor")
        _entity(db, f"{PREFIX}loser", "Pytest Alias Loser Name")
        merge = Merge(
            survivor=f"{PREFIX}survivor", survivor_name="Pytest Alias Survivor",
            losers=(f"{PREFIX}loser",), aliases=("Pytest Alias Loser Name",),
        )
        db.execute_write(lambda tx: _apply(tx, merge, CANON_PLANE))
        shape = _shape(db, "Pytest Alias Loser Name")
        _assert_shape(shape, "Pytest Alias Loser Name", CANON_PLANE)
        assert shape["edges"] == {f"{PREFIX}survivor": CANON_PLANE}

    def test_merge_duplicates_moves_an_edge_with_its_plane(self, db):
        from backend.scripts.merge_duplicates import _apply

        _entity(db, f"{PREFIX}survivor", "Pytest Alias Survivor")
        _entity(db, f"{PREFIX}loser", "Pytest Alias Loser Name")
        db.execute_write(lambda tx: write_aliases(
            tx, [WriteAlias(f"{PREFIX}loser", "Pytest Alias Keep")], plane=CANON_PLANE))
        merge = Merge(
            survivor=f"{PREFIX}survivor", survivor_name="Pytest Alias Survivor",
            losers=(f"{PREFIX}loser",), aliases=(),
        )
        db.execute_write(lambda tx: _apply(tx, merge, CANON_PLANE))
        assert _shape(db, "Pytest Alias Keep")["edges"] == {f"{PREFIX}survivor": CANON_PLANE}

    def test_split_entity_moves_an_edge_with_its_plane(self, db):
        from backend.scripts.split_entity import _write

        _entity(db, f"{PREFIX}source", "Pytest Alias Keep")
        db.execute_write(lambda tx: write_aliases(
            tx, [WriteAlias(f"{PREFIX}source", "Pytest Alias Split")], plane=CANON_PLANE))
        args = Namespace(
            source=f"{PREFIX}source", new_id=f"{PREFIX}split", name="Pytest Alias Split",
            label="NPC", aliases=["Pytest Alias Split"], relate="",
        )
        db.execute_write(lambda tx: _write(
            tx, args, {"moves": [], "both": [], "stays": [], "neither": []}, []))
        shape = _shape(db, "Pytest Alias Split")
        _assert_shape(shape, "Pytest Alias Split", CANON_PLANE)
        assert shape["edges"] == {f"{PREFIX}split": CANON_PLANE}


@pytest.fixture
def campaign(tmp_path):
    with neo4j_session() as session:
        _clean(session)
        session.execute_write(
            lambda tx: store.create(tx, Campaign(slug=SLUG, name="Alias Test", books=()))
        )
        session.log_path = tmp_path / "log.jsonl"
        yield session
        _clean(session)


SCENE = dict(
    slug=SLUG, kind="scene", body="A bosun rows out.", generated_body="A bosun rows out.",
    from_canon=[], invented=["the bosun"], from_context=[], sources=[], anchor=None,
)


class TestCampaignAliases:
    def test_homebrew_write(self, campaign):
        stored = campaign.execute_write(lambda tx: homebrew.write(
            tx, title="Pytest Alias Scene", log_path=campaign.log_path, **SCENE))
        shape = _shape(campaign, "Pytest Alias Scene")
        _assert_shape(shape, "Pytest Alias Scene", CAMPAIGN_PLANE)
        assert shape["edges"] == {stored.entity_id: CAMPAIGN_PLANE}

    def test_homebrew_cluster(self, campaign):
        from backend.campaign.cluster import plan_cluster

        elements = [{"name": "Pytest Alias Bosun", "kind": "npc", "role": "the bosun",
                     "from_canon": [], "invented": ["him"]}]
        plan = plan_cluster(campaign=SLUG, elements=elements)
        scene = {k: v for k, v in SCENE.items() if k != "slug"}
        result = campaign.execute_write(lambda tx: homebrew.write_cluster(
            tx, plan=plan, manifest={"elements": elements}, title="Pytest Alias Scene",
            log_path=campaign.log_path, **scene))
        shape = _shape(campaign, "Pytest Alias Bosun")
        _assert_shape(shape, "Pytest Alias Bosun", CAMPAIGN_PLANE)
        assert set(shape["edges"].values()) == {CAMPAIGN_PLANE}
        assert set(shape["edges"]) <= set(result["elements"])

    def test_a_campaign_never_claims_a_plane_less_canon_alias(self, campaign):
        """Aliases the old book writer made have no `a.plane` until the backfill
        runs. A campaign reusing one must leave it plane-less, or a later orphan
        sweep of any campaign could take the book's name."""
        _entity(campaign, f"{PREFIX}canon", "Pytest Alias Canon")
        campaign.run(
            "MATCH (e:Entity {id:$id}) CREATE (:Alias {name:'Pytest Alias Canon', "
            "normalized:'pytest alias canon'})-[:ALIAS_OF {plane:'canon'}]->(e)",
            {"id": f"{PREFIX}canon"},
        ).consume()
        campaign.execute_write(lambda tx: homebrew.write(
            tx, title="Pytest Alias Canon", log_path=campaign.log_path, **SCENE))
        assert _shape(campaign, "Pytest Alias Canon")["node"].get("plane") is None

    def test_campaign_delete_removes_only_its_own_orphan_aliases(self, campaign):
        """The orphan sweep goes by the node's plane: a campaign-made alias goes,
        a canon alias the campaign reused stays, with its canon edge."""
        _entity(campaign, f"{PREFIX}canon", "Pytest Alias Canon")
        campaign.execute_write(lambda tx: write_aliases(
            tx, [WriteAlias(f"{PREFIX}canon", "Pytest Alias Canon")], plane=CANON_PLANE))
        campaign.execute_write(lambda tx: homebrew.write(
            tx, title="Pytest Alias Scene", log_path=campaign.log_path, **SCENE))
        campaign.execute_write(lambda tx: homebrew.write(
            tx, title="Pytest Alias Canon", log_path=campaign.log_path, **SCENE))

        campaign.execute_write(lambda tx: store.delete_campaign(tx, SLUG))

        gone = campaign.run("MATCH (a:Alias {name:'Pytest Alias Scene'}) RETURN count(a) AS c")
        assert gone.single()["c"] == 0
        kept = _shape(campaign, "Pytest Alias Canon")
        _assert_shape(kept, "Pytest Alias Canon", CANON_PLANE)
        assert kept["edges"] == {f"{PREFIX}canon": CANON_PLANE}


ROOT = Path(__file__).resolve().parents[2]
#: A node-making MERGE or CREATE on the alias label, named or not, literal or constant.
_ALIAS_NODE = re.compile(
    r"(MERGE|CREATE)\s*\(\s*\w*\s*:\s*`?(Alias\b|\{+ALIAS_LABEL\}+)|SET\s+\w+\s*:\s*`?Alias\b"
)
#: An `ALIAS_OF` edge being made, named or not.
_ALIAS_EDGE = re.compile(r"(MERGE|CREATE)\s*\(\w*\)\s*-\s*\[\s*\w*\s*:\s*(ALIAS_OF|\{+ALIAS_OF\}+)")
#: Move-edge code re-points an existing alias and keeps its `r.plane`; nothing else.
_MOVES_EDGES = {"backend/scripts/merge_duplicates.py", "backend/scripts/split_entity.py"}
_WRITER = "backend/canon/aliases.py"


def _sources():
    for folder in ("backend", "tools", "scripts"):
        for path in sorted((ROOT / folder).rglob("*")):
            if path.suffix in {".py", ".cypher"} and ".venv" not in path.parts:
                yield str(path.relative_to(ROOT)), path.read_text()


def test_only_the_one_writer_creates_alias_nodes():
    offenders = [rel for rel, text in _sources()
                 if rel != _WRITER and _ALIAS_NODE.search(text)]
    assert offenders == []


def test_only_the_writer_and_the_two_movers_make_alias_edges():
    offenders = [rel for rel, text in _sources()
                 if rel != _WRITER and rel not in _MOVES_EDGES and _ALIAS_EDGE.search(text)]
    assert offenders == []


def test_the_guard_patterns_match_the_shapes_they_ban():
    for shape in ("MERGE (a:Alias {name:$n})", "CREATE (:Alias {name:$n})",
                  "MERGE (a:{ALIAS_LABEL} {{name:$n}})", "SET n:Alias"):
        assert _ALIAS_NODE.search(shape), shape
    for shape in ("MERGE (a)-[:ALIAS_OF]->(e)", "CREATE (a)-[r:{ALIAS_OF}]->(e)"):
        assert _ALIAS_EDGE.search(shape), shape


class TestThePlaneBackfill:
    def test_it_reports_then_fills_only_what_is_missing(self, db):
        from backend.scripts.backfill_alias_plane import apply, report

        _entity(db, f"{PREFIX}canon", "Pytest Alias Canon")
        _entity(db, f"{PREFIX}camp", "Pytest Alias Scene", plane=CAMPAIGN_PLANE)
        db.run(
            """
            MATCH (c:Entity {id:$canon}), (h:Entity {id:$camp})
            CREATE (:Alias {name:'Pytest Alias Canon', normalized:'pytest alias canon'})
                   -[:ALIAS_OF]->(c)
            CREATE (:Alias {name:'Pytest Alias Scene', normalized:'pytest alias scene',
                            plane:'campaign'})-[:ALIAS_OF]->(h)
            """,
            {"canon": f"{PREFIX}canon", "camp": f"{PREFIX}camp"},
        ).consume()

        before = report(db)
        assert before["alias_nodes_to_fill"] >= 1 and before["alias_edges_to_fill"] >= 2
        assert _shape(db, "Pytest Alias Canon")["node"].get("plane") is None

        db.execute_write(apply)

        canon = _shape(db, "Pytest Alias Canon")
        assert canon["node"]["plane"] == CANON_PLANE
        assert canon["edges"] == {f"{PREFIX}canon": CANON_PLANE}
        scene = _shape(db, "Pytest Alias Scene")
        assert scene["node"]["plane"] == CAMPAIGN_PLANE
        assert scene["edges"] == {f"{PREFIX}camp": CAMPAIGN_PLANE}
        assert report(db)["alias_nodes_to_fill"] == 0
