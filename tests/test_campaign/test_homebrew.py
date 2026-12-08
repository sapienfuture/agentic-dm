"""Storing an approved generation, and the guarantee that canon never sees it.

The contamination test is the important one. Every quality number this project
has -- 85%/90% retrieval, the 96-question suite -- is measured with a
campaign-less retriever, and a design that let homebrew reach those numbers
would corrupt the only instrument the project has for knowing anything.
"""

import json

import pytest

from backend.campaign import cluster, homebrew, store
from backend.campaign.homebrew import split_by_origin
from backend.campaign.model import AUTHORED, CAMPAIGN_PLANE, Campaign
from backend.canon.retrieval import CanonRetriever
from backend.core.database import neo4j_session

SLUG = "pytest-hb"
BOOK = "pytest-hb-book"
SECTIONS = [f"{BOOK}:ch#{i}" for i in range(4)]
ANCHOR = SECTIONS[2]

PAYLOAD = dict(
    slug=SLUG,
    kind="scene",
    title="Pytest Sea Battle",
    body="Pirates board the prison barge two days out.",
    generated_body="Pirates board the prison barge two days out.",
    from_canon=[{"claim": "the voyage takes eight days", "cite": "[1]"}],
    invented=["the pirates", "their captain"],
    from_context=["the party chartered a boat"],
    sources=[{"source": ANCHOR, "citation": "[1]", "type": "canon"}],
)


def _clean(session):
    session.run("MATCH (c:Campaign {slug:$s}) DETACH DELETE c", {"s": SLUG}).consume()
    for prefix in (f"{BOOK}:", f"hb:{SLUG}:"):
        session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n", {"p": prefix}).consume()
    session.run("MATCH (m:Mention {campaign:$s}) DETACH DELETE m", {"s": SLUG}).consume()
    session.run("MATCH (a:Alias {plane:$p}) WHERE NOT (a)-[:ALIAS_OF]->() DETACH DELETE a",
                {"p": CAMPAIGN_PLANE}).consume()
    # `:Player` and `:Vitals` carry no `id`, so the prefix sweep above never
    # touches them -- and a PC's own `DETACH DELETE` (caught by the prefix
    # sweep, since its id is `hb:<slug>:...` too) leaves its `:Vitals` behind
    # as an orphan, the same apparatus shape `graph/operations.py`'s
    # `delete_entity` is filed for.
    session.run("MATCH (n) WHERE n.campaign = $s AND (n:Player OR n:Vitals) "
                "DETACH DELETE n", {"s": SLUG}).consume()


@pytest.fixture
def table(tmp_path):
    with neo4j_session() as session:
        _clean(session)
        for index, section_id in enumerate(SECTIONS):
            session.run(
                """
                CREATE (:Section {id:$id, index:$i, plane:'canon', heading:$h,
                                  text:'The voyage north takes eight days.'})
                """,
                {"id": section_id, "i": index, "h": f"Section {index}"},
            ).consume()
        session.execute_write(
            lambda tx: store.create(tx, Campaign(slug=SLUG, name="HB Test", books=()))
        )
        from backend.campaign.chain import seed_plan

        session.execute_write(
            lambda tx: store.apply_rewire(
                tx, SLUG, seed_plan(SECTIONS), frozenset(SECTIONS),
                log_path=tmp_path / "log.jsonl",
            )
        )
        session.log_path = tmp_path / "log.jsonl"
        yield session
        _clean(session)


def _store(session, **overrides):
    payload = {**PAYLOAD, **overrides}
    return session.execute_write(
        lambda tx: homebrew.write(tx, log_path=session.log_path, **payload)
    )


class TestWhatGetsWritten:
    def test_the_entity_is_authored_on_the_campaign_plane(self, table):
        stored = _store(table, anchor=ANCHOR)
        row = dict(
            table.run(
                "MATCH (e:Entity {id:$id}) RETURN e.plane AS plane, e.status AS status, "
                "labels(e) AS labels",
                {"id": stored.entity_id},
            ).single()
        )
        assert row["plane"] == CAMPAIGN_PLANE
        assert row["status"] == AUTHORED
        assert "EVENT" in row["labels"], "a scene is an EVENT, which canon already has"

    def test_the_name_resolves(self, table):
        """Without an alias, an episode is invisible to every name lookup this
        system has -- and so to retrieval, the subgraph, and later context."""
        stored = _store(table, anchor=ANCHOR)
        found = table.run(
            "MATCH (a:Alias)-[:ALIAS_OF]->(:Entity {id:$id}) RETURN a.name AS name",
            {"id": stored.entity_id},
        ).single()
        assert dict(found)["name"] == "Pytest Sea Battle"

    def test_the_prose_is_a_section_so_it_can_be_retrieved(self, table):
        stored = _store(table, anchor=ANCHOR)
        row = dict(
            table.run(
                "MATCH (s:Section {id:$id}) RETURN s.text AS text, s.plane AS plane",
                {"id": stored.section_id},
            ).single()
        )
        assert "Pirates board" in row["text"] and row["plane"] == CAMPAIGN_PLANE

    def test_the_mention_triangle_is_complete(self, table):
        """The only way anything comes back as a passage."""
        stored = _store(table, anchor=ANCHOR)
        found = table.run(
            """
            MATCH (:Entity {id:$e})<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(:Section {id:$s})
            RETURN count(m) AS c
            """,
            {"e": stored.entity_id, "s": stored.section_id},
        ).single()["c"]
        assert found == 1

    def test_the_citation_becomes_a_queryable_edge(self, table):
        """`from_canon` stops being JSON and becomes structure: "what in my
        campaign leans on this passage" is now answerable."""
        stored = _store(table, anchor=ANCHOR)
        assert stored.citations == 1
        found = table.run(
            "MATCH (:Section {id:$s})-[:DERIVED_FROM]->(c:Section) RETURN c.id AS id",
            {"s": stored.section_id},
        ).single()
        assert dict(found)["id"] == ANCHOR

    def test_all_three_provenance_lists_survive(self, table):
        stored = _store(table, anchor=ANCHOR)
        row = dict(
            table.run(
                "MATCH (s:Section {id:$id}) RETURN s.from_canon AS c, s.invented AS i, "
                "s.from_context AS x",
                {"id": stored.section_id},
            ).single()
        )
        assert json.loads(row["i"]) == ["the pirates", "their captain"]
        assert json.loads(row["x"]) == ["the party chartered a boat"]
        assert json.loads(row["c"])[0]["cite"] == "[1]"

    def test_an_edit_is_recorded_as_one(self, table):
        stored = _store(table, anchor=ANCHOR, body="The DM rewrote this entirely.")
        edited = table.run(
            "MATCH (s:Section {id:$id}) RETURN s.edited AS edited", {"id": stored.section_id}
        ).single()
        assert dict(edited)["edited"] is True

    def test_canon_is_never_mutated(self, table):
        """The property that makes delete a clean inverse."""
        before = dict(
            table.run("MATCH (s:Section {id:$id}) RETURN properties(s) AS p",
                      {"id": ANCHOR}).single()
        )["p"]
        _store(table, anchor=ANCHOR)
        after = dict(
            table.run("MATCH (s:Section {id:$id}) RETURN properties(s) AS p",
                      {"id": ANCHOR}).single()
        )["p"]
        assert before == after


class TestThePosition:
    def test_an_anchored_scene_lands_in_the_running_order(self, table):
        stored = _store(table, anchor=ANCHOR)
        order = store.running_order(table, SLUG)
        assert order.index(stored.section_id) == order.index(ANCHOR) + 1

    def test_an_unanchored_scene_is_stored_but_unplaced(self, table):
        """Legal, and the only option for a campaign with no book."""
        stored = _store(table, anchor=None)
        assert stored.chain_changes == 0
        assert stored.section_id not in store.running_order(table, SLUG)


class TestRefusals:
    def test_a_second_scene_of_the_same_name_is_refused(self, table):
        """Two scenes a DM named the same are two scenes; merging loses one."""
        _store(table, anchor=ANCHOR)
        with pytest.raises(homebrew.AlreadyStored):
            _store(table, anchor=ANCHOR)

    def test_a_citation_pointing_at_nothing_is_caught(self, table):
        _, bad = homebrew.cited_sections(
            [{"claim": "x", "cite": "[9]"}], PAYLOAD["sources"]
        )
        assert bad == ["[9]"]


class TestDelete:
    def test_everything_it_wrote_comes_back_out(self, table):
        stored = _store(table, anchor=ANCHOR)
        table.execute_write(
            lambda tx: homebrew.delete(tx, slug=SLUG, entity_id=stored.entity_id)
        )
        left = table.run(
            "MATCH (n) WHERE n.id IN [$e, $s] RETURN count(n) AS c",
            {"e": stored.entity_id, "s": stored.section_id},
        ).single()["c"]
        assert left == 0

    def test_the_running_order_closes_over_it(self, table):
        stored = _store(table, anchor=ANCHOR)
        table.execute_write(
            lambda tx: homebrew.delete(tx, slug=SLUG, entity_id=stored.entity_id)
        )
        assert store.running_order(table, SLUG) == SECTIONS

    def test_the_canon_it_cited_is_untouched(self, table):
        stored = _store(table, anchor=ANCHOR)
        table.execute_write(
            lambda tx: homebrew.delete(tx, slug=SLUG, entity_id=stored.entity_id)
        )
        assert table.run(
            "MATCH (s:Section {id:$id}) RETURN count(s) AS c", {"id": ANCHOR}
        ).single()["c"] == 1


class TestCanonIsBlindToAllOfIt:
    """CONTAMINATION TEST 1.

    Every measurement this project trusts is taken with a campaign-less
    retriever. If homebrew could reach one, the 96-question suite would stop
    measuring the book and nobody would be able to tell from the number.
    """

    def test_a_stored_scene_is_not_a_canon_entity(self, table):
        _store(table, anchor=ANCHOR)
        found = table.run(
            "MATCH (e:Entity {plane:'canon'}) WHERE e.name = 'Pytest Sea Battle' "
            "RETURN count(e) AS c"
        ).single()["c"]
        assert found == 0

    def test_its_alias_is_not_on_the_canon_plane(self, table):
        """Alias resolution is the front door to retrieval."""
        _store(table, anchor=ANCHOR)
        found = table.run(
            "MATCH (a:Alias {plane:'canon'}) WHERE a.name = 'Pytest Sea Battle' "
            "RETURN count(a) AS c"
        ).single()["c"]
        assert found == 0

    def test_a_canon_retriever_never_returns_it(self, table):
        """The end-to-end version, through the real retriever."""
        _store(table, anchor=ANCHOR)
        result = CanonRetriever(book="cos", limit=8).retrieve("the pytest sea battle with pirates")
        assert not any("hb:" in p.section_id for p in result.passages)
        assert not any("hb:" in a.entity_id for a in result.anchors)

    def test_its_section_hangs_off_no_book(self, table):
        """`SEARCH_SECTIONS` matches through the book spine, so a section under
        a Campaign is unreachable by canon text search BY CONSTRUCTION."""
        _store(table, anchor=ANCHOR)
        found = table.run(
            """
            MATCH (s:Section {plane:'campaign'})
            WHERE (:Book)-[:HAS_CHAPTER]->(:Chapter)-[:HAS_SECTION]->(s)
            RETURN count(s) AS c
            """
        ).single()["c"]
        assert found == 0


class TestAnAliasThatAlreadyExistsDoesNotCrash:
    """`Alias.name` is globally unique, across every plane and book.

    THE DEFECT THIS CLOSES. The write merged on `{name, plane}`, found no
    campaign-plane node for a name canon already used, tried to create a second
    one, and died on the constraint with a raw driver error. Storing anything
    named like an existing canon entity was unsurvivable.

    Merging on `name` alone with `ON CREATE SET` fixes it without mutating
    canon: an existing alias keeps its own plane and normalized form and merely
    gains a second `ALIAS_OF`. `BY_ALIAS` already calls that legitimate -- "one
    name, several entities, and the ambiguity travels" -- and the entity-plane
    filter keeps the campaign entity out of canon reads.
    """

    def test_storing_under_an_existing_alias_succeeds(self, table):
        table.run(
            "CREATE (:Alias {name:'Pytest Sea Battle', normalized:'pytest sea battle', "
            "plane:'canon'})"
        ).consume()
        try:
            stored = _store(table, anchor=ANCHOR)
            assert stored.entity_id.startswith("hb:")
        finally:
            table.run("MATCH (a:Alias {name:'Pytest Sea Battle'}) DETACH DELETE a").consume()

    def test_and_the_existing_alias_is_not_rewritten(self, table):
        """The canon-never-mutated rule reaching one node further than
        entities: an alias the book owns keeps its plane."""
        table.run(
            "CREATE (:Alias {name:'Pytest Sea Battle', normalized:'pytest sea battle', "
            "plane:'canon'})"
        ).consume()
        try:
            _store(table, anchor=ANCHOR)
            row = dict(
                table.run(
                    "MATCH (a:Alias {name:'Pytest Sea Battle'}) RETURN a.plane AS plane"
                ).single()
            )
            assert row["plane"] == "canon"
        finally:
            table.run("MATCH (a:Alias {name:'Pytest Sea Battle'}) DETACH DELETE a").consume()


class TestWritingACluster:
    """One prose section, many typed things, in one transaction."""

    ELEMENTS = [
        {"name": "Captain Saltmarrow", "kind": "npc", "role": "the corsair captain",
         "from_canon": [], "invented": ["his name", "his scar"]},
        {"name": "The Red Barge", "kind": "location", "role": "the prison barge",
         "from_canon": [{"claim": "the voyage is by sea", "cite": "[1]"}],
         "invented": ["her name"]},
        {"name": "The Sealed Strongbox", "kind": "item", "role": "what they want",
         "from_canon": [], "invented": ["its lock"]},
    ]

    def _plan(self, **kw):
        from backend.campaign.cluster import plan_cluster

        return plan_cluster(campaign=SLUG, elements=self.ELEMENTS, **kw)

    def _write(self, session, plan, **overrides):
        payload = {**PAYLOAD, **overrides}
        payload.pop("slug", None)
        return session.execute_write(
            lambda tx: homebrew.write_cluster(
                tx, plan=plan, manifest={"elements": self.ELEMENTS},
                log_path=session.log_path, anchor=ANCHOR, **payload
            )
        )

    def test_every_element_becomes_a_typed_entity(self, table):
        result = self._write(table, self._plan())
        rows = {
            dict(r)["id"]: dict(r)["labels"]
            for r in table.run(
                "MATCH (e:Entity) WHERE e.id IN $ids RETURN e.id AS id, labels(e) AS labels",
                {"ids": result["elements"]},
            )
        }
        assert len(rows) == 3
        assert "NPC" in rows["hb:pytest-hb:captain-saltmarrow"]
        assert "LOCATION" in rows["hb:pytest-hb:the-red-barge"]
        assert "ITEM" in rows["hb:pytest-hb:the-sealed-strongbox"]

    def test_every_element_resolves_by_name(self, table):
        result = self._write(table, self._plan())
        found = table.run(
            "MATCH (a:Alias)-[:ALIAS_OF]->(e:Entity) WHERE e.id IN $ids RETURN count(a) AS c",
            {"ids": result["elements"]},
        ).single()["c"]
        assert found == 3

    def test_every_element_is_retrievable_through_the_shared_section(self, table):
        """One section, three mentions. The triangle is what makes a passage."""
        result = self._write(table, self._plan())
        found = table.run(
            """
            MATCH (e:Entity)<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(s:Section {id:$s})
            WHERE e.id IN $ids RETURN count(m) AS c
            """,
            {"s": result["section_id"], "ids": result["elements"]},
        ).single()["c"]
        assert found == 3

    def test_an_element_carries_its_own_provenance(self, table):
        self._write(table, self._plan())
        row = dict(
            table.run(
                "MATCH (e:Entity {id:$id}) RETURN e.invented AS i, e.role AS r",
                {"id": "hb:pytest-hb:captain-saltmarrow"},
            ).single()
        )
        assert json.loads(row["i"]) == ["his name", "his scar"]
        assert row["r"] == "the corsair captain"

    def test_the_model_s_original_manifest_is_kept_beside_the_approved_one(self, table):
        """`generated_body`'s rule: what the DM overrode stays answerable."""
        result = self._write(table, self._plan(approved=frozenset({"The Red Barge"})))
        row = dict(
            table.run(
                "MATCH (s:Section {id:$id}) RETURN s.manifest AS m, s.generated_manifest AS g",
                {"id": result["section_id"]},
            ).single()
        )
        assert len(json.loads(row["m"])) == 1
        assert len(json.loads(row["g"])["elements"]) == 3

    def test_a_rejected_element_is_not_written_and_is_counted(self, table):
        result = self._write(table, self._plan(approved=frozenset({"The Red Barge"})))
        assert result["elements"] == ["hb:pytest-hb:the-red-barge"]
        assert result["dropped"] == {"rejected by the DM": 2}

    def test_an_edge_that_could_not_be_written_is_reported_by_reason(self, table):
        result = self._write(
            table, self._plan(edges=[{"source": "a", "target": "b", "rel_type": "GUARDS"}])
        )
        assert result["edges"] == 0
        assert result["edges_dropped"] == {"an endpoint is not in this cluster": 1}

    def test_an_unstorable_plan_is_refused_before_anything_is_written(self, table):
        plan = self._plan(
            canon_aliases=frozenset({("captain saltmarrow", "kftgv:someone")})
        )
        with pytest.raises(homebrew.AlreadyStored):
            self._write(table, plan)
        left = table.run(
            "MATCH (e:Entity) WHERE e.id STARTS WITH 'hb:pytest-hb:' RETURN count(e) AS c"
        ).single()["c"]
        assert left == 0

    def test_canon_is_untouched(self, table):
        before = dict(
            table.run("MATCH (s:Section {id:$i}) RETURN properties(s) AS p",
                      {"i": ANCHOR}).single()
        )["p"]
        self._write(table, self._plan())
        after = dict(
            table.run("MATCH (s:Section {id:$i}) RETURN properties(s) AS p",
                      {"i": ANCHOR}).single()
        )["p"]
        assert before == after


class TestDeletingACluster:
    def test_it_refuses_while_elements_would_be_orphaned(self, table):
        cluster = TestWritingACluster()
        result = cluster._write(table, cluster._plan())
        with pytest.raises(homebrew.ClusterHasElements) as raised:
            table.execute_write(
                lambda tx: homebrew.delete_cluster(
                    tx, slug=SLUG, entity_id=result["entity_id"]
                )
            )
        assert len(raised.value.members) == 3

    def test_cascade_removes_them_and_counts(self, table):
        cluster = TestWritingACluster()
        result = cluster._write(table, cluster._plan())
        removed = table.execute_write(
            lambda tx: homebrew.delete_cluster(
                tx, slug=SLUG, entity_id=result["entity_id"], cascade=True
            )
        )
        assert removed["elements"] == 3
        left = table.run(
            "MATCH (e:Entity) WHERE e.id STARTS WITH 'hb:pytest-hb:' RETURN count(e) AS c"
        ).single()["c"]
        assert left == 0


def test_every_generatable_kind_has_a_label():
    """A kind with no mapping is silently filed as LORE. Both closed sets are
    checked here so adding to either cannot leave a barge labelled folklore."""
    from backend.agents.generator import ELEMENT_KINDS, KINDS

    for kind in set(KINDS) | set(ELEMENT_KINDS):
        assert kind in homebrew.LABELS, kind


class TestTheClusterEndpointsReDeriveEverything:
    """The browser's word is worth nothing: the boundary re-plans."""

    def _payload(self, **overrides):
        return {
            "campaign": SLUG, "kind": "scene", "title": "Endpoint Scene",
            "body": "b", "generated_body": "b",
            "from_canon": [], "invented": ["x"], "from_context": [],
            "sources": [], "anchor": None,
            "elements": [{"name": "A Deckhand", "kind": "npc", "role": "",
                          "from_canon": [], "invented": ["his name"]}],
            "edges": [], **overrides,
        }

    def test_a_tampered_approval_cannot_smuggle_an_element_in(self, table):
        """A payload approving a name that is not in `elements` must not
        conjure one -- the plan is derived from the elements, never from the
        approval list."""
        from backend.api.routes.homebrew import ClusterRequest, _plan_for

        plan = _plan_for(ClusterRequest(**self._payload(approved=["Someone Else"])))
        assert plan.elements == ()
        assert plan.dropped == {"rejected by the DM": 1}

    def test_the_plan_route_writes_nothing(self, table):
        from backend.api.routes.homebrew import ClusterRequest, _plan_for

        _plan_for(ClusterRequest(**self._payload()))
        left = table.run(
            "MATCH (e:Entity) WHERE e.id = 'hb:pytest-hb:a-deckhand' RETURN count(e) AS c"
        ).single()["c"]
        assert left == 0

    def test_existing_ids_are_read_from_the_graph_not_the_payload(self, table):
        """A second cluster naming something already stored is refused, and the
        refusal comes from what the graph holds rather than what was posted."""
        from backend.api.routes.homebrew import ClusterRequest, _plan_for

        table.run(
            "CREATE (:Entity {id:'hb:pytest-hb:a-deckhand', plane:'campaign', "
            "campaign:$c, name:'A Deckhand'})",
            {"c": SLUG},
        ).consume()  # commit before `_plan_for` reads through its own session
        plan = _plan_for(ClusterRequest(**self._payload()))
        assert plan.dropped == {}
        assert len(plan.reused) == 1, "read from the graph, and reused not dropped"


class TestPlayerCharactersAreNotHomebrewMaterial:
    """A PC carries `plane:'campaign'` and `campaign` exactly like the DM's
    own NPCs and locations do -- correctly, since a character existing in
    this campaign is a claim about the world too. But that shape is also
    what both `/elements` and `_plan_for` use to find unwritten campaign
    material, so without an explicit exclusion a player's character shows
    up as a stub the DM has not fleshed out yet, and gets handed to
    `plan_cluster` filed as LORE.
    """

    def _seat_and_mint_pc(self, table, *, player="kira", name="Vex"):
        from backend.campaign import characters, roles

        table.execute_write(
            lambda tx: roles.seat(tx, slug=SLUG, reader=player, role=roles.PLAYER)
        )
        return table.execute_write(
            lambda tx: characters.create(
                tx, slug=SLUG, player=player, name=name, hp_max=10,
                by=player, at="2026-09-10T00:00:00+00:00",
            )
        )

    def _mint_npc(self, table, *, title="A Real NPC"):
        return table.execute_write(
            lambda tx: homebrew.write(tx, log_path=table.log_path, **{
                **PAYLOAD, "kind": "npc", "title": title, "anchor": ANCHOR,
            })
        )

    def test_elements_excludes_the_pc_but_keeps_the_npc(self, table):
        from fastapi.testclient import TestClient

        from backend.api.main import app

        npc = self._mint_npc(table)
        pc = self._seat_and_mint_pc(table)

        got = TestClient(app).get("/api/homebrew/elements", params={"campaign": SLUG})
        assert got.status_code == 200, got.text
        ids = {row["entity_id"] for row in got.json()["elements"]}

        assert pc["id"] not in ids, "a PC must not appear as unwritten homebrew material"
        assert npc.entity_id in ids

    def test_plan_for_never_classifies_a_pc_but_keeps_the_npcs_kind(
        self, table, monkeypatch
    ):
        """`_plan_for` hands `plan_cluster` a `reused_kinds` map built from
        `LABELS.get(kind, "LORE")`. A PC has no entry in `LABELS`, so if it
        were not excluded it would classify as LORE -- material for
        `plan_cluster` to treat as prose to generate about a player's own
        character. Captured at the boundary `_plan_for` calls `plan_cluster`
        through, since neither the plan nor its `.as_dict()` exposes a
        reused endpoint's type."""
        from backend.api.routes.homebrew import ClusterRequest, _plan_for
        from backend.campaign import cluster

        npc = self._mint_npc(table)
        pc = self._seat_and_mint_pc(table)

        captured = {}
        real_plan_cluster = cluster.plan_cluster

        def spy(**kwargs):
            captured.update(kwargs)
            return real_plan_cluster(**kwargs)

        monkeypatch.setattr(cluster, "plan_cluster", spy)

        _plan_for(ClusterRequest(campaign=SLUG, kind="scene", title="Untitled",
                                 body="b"))

        kinds = captured["reused_kinds"]
        assert pc["id"] not in kinds, "a PC must not be classified for plan_cluster"
        assert kinds[npc.entity_id] == "NPC"


class TestFleshingOutAStub:
    """A cluster mints names; this is how one becomes something to read from.

    The distinction that matters: `write` mints an entity and refuses a second
    of the same name; `expand` mints NOTHING and gives an existing one the
    prose it never had. Without it, fleshing out Captain Saltmarrow hits
    `AlreadyStored` -- correctly, and uselessly.
    """

    def _element(self, table):
        cluster = TestWritingACluster()
        result = cluster._write(table, cluster._plan())
        return result["elements"][0]

    def _expand(self, table, entity_id, **overrides):
        payload = dict(
            slug=SLUG, entity_id=entity_id,
            body="A weathered corsair with a missing ear.",
            generated_body="A weathered corsair with a missing ear.",
            from_canon=[], invented=["his ear"], from_context=[], sources=[],
            anchor=None, **overrides,
        )
        return table.execute_write(lambda tx: homebrew.expand(tx, **payload))

    def test_it_creates_the_section_the_entity_never_had(self, table):
        entity_id = self._element(table)
        stored = self._expand(table, entity_id)
        row = dict(
            table.run(
                "MATCH (s:Section {id:$id}) RETURN s.text AS text, s.expands AS e",
                {"id": stored.section_id},
            ).single()
        )
        assert "missing ear" in row["text"]
        assert row["e"] == entity_id

    def test_it_creates_no_second_entity(self, table):
        """The whole difference from `write`, and the reason this exists."""
        entity_id = self._element(table)
        before = table.run(
            "MATCH (e:Entity {plane:'campaign', campaign:$c}) RETURN count(e) AS c",
            {"c": SLUG},
        ).single()["c"]
        self._expand(table, entity_id)
        after = table.run(
            "MATCH (e:Entity {plane:'campaign', campaign:$c}) RETURN count(e) AS c",
            {"c": SLUG},
        ).single()["c"]
        assert after == before

    def test_the_prose_is_now_reachable_from_the_entity(self, table):
        entity_id = self._element(table)
        stored = self._expand(table, entity_id)
        found = table.run(
            """
            MATCH (:Entity {id:$e})<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(:Section {id:$s})
            RETURN count(m) AS c
            """,
            {"e": entity_id, "s": stored.section_id},
        ).single()["c"]
        assert found == 1

    def test_it_is_not_put_in_the_running_order_by_default(self, table):
        """A character's write-up is not an episode. Anchoring it would tell
        the table to play it."""
        entity_id = self._element(table)
        stored = self._expand(table, entity_id)
        assert stored.chain_changes == 0
        assert stored.section_id not in store.running_order(table, SLUG)

    def test_a_second_write_up_is_refused_rather_than_stacked(self, table):
        """Two descriptions of one thing leaves a DM unable to tell which is
        current. Delete and rewrite, deliberately."""
        entity_id = self._element(table)
        self._expand(table, entity_id)
        with pytest.raises(homebrew.AlreadyExpanded):
            self._expand(table, entity_id)

    def test_expanding_something_absent_is_refused(self, table):
        with pytest.raises(homebrew.NotStored):
            self._expand(table, f"hb:{SLUG}:never-existed")

    def test_it_cannot_reach_another_campaigns_element(self, table):
        """`campaign` is on the MATCH, not merely on the id, so a payload
        naming another table's node finds nothing."""
        entity_id = self._element(table)
        with pytest.raises(homebrew.NotStored):
            table.execute_write(
                lambda tx: homebrew.expand(
                    tx, slug="some-other-table", entity_id=entity_id,
                    body="x", generated_body="x", from_canon=[], invented=["y"],
                    from_context=[], sources=[], anchor=None,
                )
            )


class TestExpandAcceptsWhatOnlyAClusterCanMint:
    """`expand` is wider than `store`, and the two must not share one rule."""

    def test_an_element_only_kind_expands(self):
        from backend.api.routes.homebrew import ExpandRequest

        request = ExpandRequest(
            campaign="c", entity_id="hb:c:x", kind="location",
            title="t", body="b", invented=["y"],
        )
        assert request.kind == "location"

    def test_the_same_kind_cannot_be_stored_cold(self):
        from backend.api.routes.homebrew import StoreRequest

        with pytest.raises(ValueError):
            StoreRequest(campaign="c", kind="location", title="t", body="b")

    def test_the_override_replaces_rather_than_adds(self):
        """Pydantic collects validators across the MRO, so a differently NAMED
        validator on the subclass runs beside the parent's instead of instead
        of it -- and the narrower rule still rejects a location."""
        from backend.api.routes.homebrew import ExpandRequest, StoreRequest

        assert "location" not in str(StoreRequest.model_fields)
        ExpandRequest(
            campaign="c", entity_id="hb:c:x", kind="lore", title="t", body="b"
        )


class TestWriteClusterRecordsTheLinks:
    """The overlay test builds its mention by hand, so it cannot see this.

    Caught by mutation: removing the link-writing loop from `write_cluster`
    left every retrieval test passing, because the fixture that exercised
    linking created the mention itself. A test that only proves the READ works
    is a test that keeps passing after the WRITE stops.
    """

    #: A NAME NO BOOK USES. `Alias.name` is globally unique, so a fixture
    #: borrowing a real one dies on the constraint against live data.
    CANON_NAME = "Pytestwarden Pytestname"
    ELEMENTS = [
        {"name": "A Bent Turnkey", "kind": "npc", "role": "", "from_canon": [],
         "invented": ["his name"]},
        {"name": CANON_NAME, "kind": "npc", "role": "the warden",
         "from_canon": [], "invented": []},
    ]

    @pytest.fixture
    def with_canon(self, table):
        table.run(
            """
            CREATE (e:Entity {id:'pytest-canon:warden', name:$n, plane:'canon'})
            CREATE (a:Alias {name:$n, normalized:$norm, plane:'canon'})
            CREATE (a)-[:ALIAS_OF]->(e)
            """,
            {"n": self.CANON_NAME, "norm": self.CANON_NAME.lower()},
        ).consume()
        yield table
        table.run("MATCH (e:Entity {id:'pytest-canon:warden'}) DETACH DELETE e").consume()
        table.run("MATCH (a:Alias {normalized:$n}) DETACH DELETE a",
                  {"n": self.CANON_NAME.lower()}).consume()

    def _write(self, session):
        from backend.campaign.cluster import plan_cluster

        plan = plan_cluster(
            campaign=SLUG,
            elements=self.ELEMENTS,
            canon_aliases=frozenset({(self.CANON_NAME.lower(), "pytest-canon:warden")}),
            resolutions={self.CANON_NAME: "link"},
        )
        payload = {**PAYLOAD}
        payload.pop("slug", None)
        return session.execute_write(
            lambda tx: homebrew.write_cluster(
                tx, plan=plan, manifest={}, log_path=session.log_path,
                anchor=ANCHOR, **payload
            )
        )

    def test_it_reports_what_it_linked(self, with_canon):
        assert self._write(with_canon)["linked_to_canon"] == 1

    def test_a_mention_reaches_the_canon_entity(self, with_canon):
        result = self._write(with_canon)
        found = with_canon.run(
            """
            MATCH (:Entity {id:'pytest-canon:warden'})<-[:REFERS_TO]-(m:Mention)
                  -[:IN_SECTION]->(:Section {id:$s})
            RETURN m.plane AS plane
            """,
            {"s": result["section_id"]},
        ).single()
        assert found is not None and dict(found)["plane"] == "campaign"

    def test_the_linked_entity_is_not_minted_twice(self, with_canon):
        assert self._write(with_canon)["elements"] == [f"hb:{SLUG}:a-bent-turnkey"]

    def test_the_canon_entity_is_not_mutated(self, with_canon):
        def props():
            return dict(
                with_canon.run(
                    "MATCH (e:Entity {id:'pytest-canon:warden'}) RETURN properties(e) AS p"
                ).single()
            )["p"]

        before = props()
        self._write(with_canon)
        assert props() == before


class TestAClaimIsNotAboutTheBookJustBecauseTheModelSaidSo:
    """The generator is shown ONE numbered list of passages, and once a
    campaign has prose of its own that list spans both planes. `from_canon`
    came back citing two of the DM's own scenes, and the card printed them in
    green under "From the book" -- the single thing this project exists to get
    right. So which plane a claim is about is derived from the cite, never
    taken from the bucket the model chose."""

    #: The real shape: nine canon passages, then two of the DM's own.
    SOURCES = [
        {"citation": f"[{n}]", "type": "canon" if n <= 9 else "campaign"}
        for n in range(1, 12)
    ]

    def test_a_claim_citing_the_dms_own_scene_is_not_from_the_book(self):
        """Verbatim from the generation that exposed this. The word `corsair`
        appears in neither published book; both claims cite scenes the DM
        wrote the week before."""
        book, yours = split_by_origin(
            [
                {"claim": "The journey to Revel's End by sea is 350 miles.", "cite": "[6]"},
                {"claim": "A corsair closes on the barge.", "cite": "[10]"},
                {"claim": "Corsairs swarm the deck at dawn.", "cite": "[11]"},
            ],
            self.SOURCES,
        )
        assert [c["claim"] for c in book] == [
            "The journey to Revel's End by sea is 350 miles."
        ]
        assert [c["cite"] for c in yours] == ["[10]", "[11]"]

    def test_nothing_is_lost(self):
        """A re-file moves a claim, never drops one. The DM cited something and
        it is still cited; only the heading over it changes."""
        claims = [{"claim": f"c{n}", "cite": f"[{n}]"} for n in (1, 5, 10, 11)]
        book, yours = split_by_origin(claims, self.SOURCES)
        assert len(book) + len(yours) == len(claims)

    def test_a_cite_pointing_nowhere_stays_put(self):
        """`cited_sections` is what reports an unresolvable citation. Moving a
        claim on the strength of a number that resolves to nothing would be
        guessing in the other direction."""
        book, yours = split_by_origin(
            [{"claim": "unsourced", "cite": "[99]"}], self.SOURCES
        )
        assert [c["claim"] for c in book] == ["unsourced"]
        assert yours == []

    def test_a_campaign_with_no_material_of_its_own_is_unaffected(self):
        """The case before any of this existed: every passage is canon, so
        every claim stays where the model filed it."""
        claims = [{"claim": "a", "cite": "[1]"}, {"claim": "b", "cite": "[2]"}]
        book, yours = split_by_origin(claims, self.SOURCES[:9])
        assert book == claims
        assert yours == []

    def test_an_empty_list_is_not_an_error(self):
        assert split_by_origin([], self.SOURCES) == ([], [])
        assert split_by_origin(None, None) == ([], [])


class TestEditingSomethingAlreadyStored:
    """Fixing a line used to mean deleting and regenerating, which threw away
    the citations, the placement in the running order and every element a
    cluster had minted -- to change a name."""

    def test_the_prose_changes(self, table):
        stored = _store(table, anchor=ANCHOR)
        table.execute_write(
            lambda tx: homebrew.edit(
                tx, slug=SLUG, section_id=stored.section_id, body="A quieter night."
            )
        )
        text = table.run(
            "MATCH (s:Section {id:$id}) RETURN s.text AS t", {"id": stored.section_id}
        ).single()["t"]
        assert text == "A quieter night."

    def test_what_the_model_wrote_is_not_touched(self, table):
        """Holding both is the only thing that keeps "what did a person change"
        answerable, and an edit overwriting it erases the answer exactly when
        it starts being interesting."""
        stored = _store(table, anchor=ANCHOR)
        before = table.run(
            "MATCH (s:Section {id:$id}) RETURN s.generated_body AS g",
            {"id": stored.section_id},
        ).single()["g"]
        table.execute_write(
            lambda tx: homebrew.edit(
                tx, slug=SLUG, section_id=stored.section_id, body="Rewritten."
            )
        )
        after = table.run(
            "MATCH (s:Section {id:$id}) RETURN s.generated_body AS g, s.edited AS e",
            {"id": stored.section_id},
        ).single()
        assert dict(after)["g"] == before
        assert dict(after)["e"] is True

    def test_editing_back_to_the_models_words_stops_claiming_an_edit(self, table):
        """`edited` is re-derived rather than set, so it says whether the text
        differs -- which after a revert it does not. A DM undoing a change
        should stop being told their provenance is stale, because it is not."""
        stored = _store(table, anchor=ANCHOR)
        generated = table.run(
            "MATCH (s:Section {id:$id}) RETURN s.generated_body AS g",
            {"id": stored.section_id},
        ).single()["g"]
        for body in ("Something else entirely.", generated):
            result = table.execute_write(
                lambda tx, b=body: homebrew.edit(
                    tx, slug=SLUG, section_id=stored.section_id, body=b
                )
            )
        assert result["edited"] is False

    def test_the_citations_survive_the_edit(self, table):
        """Left alone and STALE, which the card and the reader both say. The
        alternative loses a DM their pointers for fixing a typo."""
        stored = _store(table, anchor=ANCHOR)
        table.execute_write(
            lambda tx: homebrew.edit(
                tx, slug=SLUG, section_id=stored.section_id, body="Changed."
            )
        )
        kept = table.run(
            "MATCH (:Section {id:$id})-[r:DERIVED_FROM]->() RETURN count(r) AS n",
            {"id": stored.section_id},
        ).single()["n"]
        assert kept > 0

    def test_the_book_is_not_editable(self, table):
        """The plane check is in the MATCH, so there is no path that reads a
        canon section and then decides."""
        with pytest.raises(homebrew.NotEditable):
            table.execute_write(
                lambda tx: homebrew.edit(
                    tx, slug=SLUG, section_id=SECTIONS[0], body="Strahd is friendly."
                )
            )
        text = table.run(
            "MATCH (s:Section {id:$id}) RETURN s.text AS t", {"id": SECTIONS[0]}
        ).single()["t"]
        assert text == "The voyage north takes eight days."

    def test_another_campaigns_section_is_refused(self, table):
        stored = _store(table, anchor=ANCHOR)
        with pytest.raises(homebrew.NotEditable):
            table.execute_write(
                lambda tx: homebrew.edit(
                    tx, slug="someone-elses", section_id=stored.section_id, body="Mine."
                )
            )


class TestTheProseIsRead:
    """A cluster wrote one mention per DECLARED element and nothing read the
    words, so a scene was connected to its cast only because the manifest
    happened to list them. Asking about somebody did not surface the scene
    they are in."""

    def _scene(self, session, body):
        return _store(
            session, anchor=ANCHOR, title="Pytest Night Watch", body=body,
            generated_body=body,
        )

    def test_a_name_in_the_prose_becomes_a_mention(self, table):
        _store(table, anchor=None, title="Pytest Marlow Deeps", body="A pilot.",
               generated_body="A pilot.")
        stored = self._scene(table, "Pytest Marlow Deeps takes the wheel at dusk.")
        found = table.run(
            "MATCH (m:Mention {scanned:true})-[:IN_SECTION]->(:Section {id:$s}) "
            "MATCH (m)-[:REFERS_TO]->(e:Entity) RETURN collect(e.name) AS names",
            {"s": stored.section_id},
        ).single()["names"]
        assert "Pytest Marlow Deeps" in found

    def test_deleting_the_name_deletes_the_mention(self, table):
        """RECONCILED, not appended to. A scan that only ever added would leave
        the graph asserting the old text forever."""
        _store(table, anchor=None, title="Pytest Marlow Deeps", body="A pilot.",
               generated_body="A pilot.")
        stored = self._scene(table, "Pytest Marlow Deeps takes the wheel at dusk.")
        table.execute_write(
            lambda tx: homebrew.edit(
                tx, slug=SLUG, section_id=stored.section_id, body="Nobody is at the wheel."
            )
        )
        left = table.run(
            "MATCH (m:Mention {scanned:true})-[:IN_SECTION]->(:Section {id:$s}) "
            "RETURN count(m) AS n",
            {"s": stored.section_id},
        ).single()["n"]
        assert left == 0

    def test_a_declared_mention_survives_a_rescan(self, table):
        """`write_cluster` states "this scene contains him" outright, which is
        true whether or not the prose ever spells his name. Only what the scan
        wrote may be taken back by the scan."""
        stored = self._scene(table, "A quiet watch. Nobody is named.")
        table.run(
            "MATCH (s:Section {id:$s}) "
            "CREATE (m:Mention {id:$m, plane:'campaign', campaign:$c}) "
            "CREATE (m)-[:IN_SECTION]->(s)",
            {"s": stored.section_id, "m": f"declared@{stored.section_id}", "c": SLUG},
        ).consume()
        table.execute_write(
            lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=stored.section_id)
        )
        assert table.run(
            "MATCH (m:Mention {id:$m}) RETURN count(m) AS n",
            {"m": f"declared@{stored.section_id}"},
        ).single()["n"] == 1


class TestChangingWhatAStubSaysItIs:
    """A cluster mints an element with a name and one line of role, and for a
    stub that line is the whole content -- what the panel prints, and what a
    fresh session is told when it asks. It was set once at mint and never
    again, so a role the model got slightly wrong was permanent."""

    def _stub(self, table):
        stored = _store(table, anchor=None, title="Pytest Bosun", body="x",
                        generated_body="x")
        table.run("MATCH (e:Entity {id:$i}) SET e.role = 'a deckhand'",
                  {"i": stored.entity_id}).consume()
        return stored.entity_id

    def test_the_role_changes(self, table):
        entity_id = self._stub(table)
        result = table.execute_write(
            lambda tx: homebrew.rename_role(
                tx, slug=SLUG, entity_id=entity_id, role="the bosun, and a liar"
            )
        )
        assert result["role"] == "the bosun, and a liar"
        assert table.run(
            "MATCH (e:Entity {id:$i}) RETURN e.role AS r", {"i": entity_id}
        ).single()["r"] == "the bosun, and a liar"

    def test_another_campaigns_entity_is_refused(self, table):
        entity_id = self._stub(table)
        with pytest.raises(homebrew.NotStored):
            table.execute_write(
                lambda tx: homebrew.rename_role(
                    tx, slug="someone-elses", entity_id=entity_id, role="mine now"
                )
            )

    def test_a_canon_entity_is_refused(self, table):
        """The plane check is in the MATCH, so there is no path that reads a
        canon entity and then decides."""
        table.run("CREATE (:Entity {id:'pytest-canon:x', plane:'canon', name:'X'})").consume()
        with pytest.raises(homebrew.NotStored):
            table.execute_write(
                lambda tx: homebrew.rename_role(
                    tx, slug=SLUG, entity_id="pytest-canon:x", role="nope"
                )
            )
        table.run("MATCH (e:Entity {id:'pytest-canon:x'}) DETACH DELETE e").consume()


class TestDeletingOneThingDoesNotUnnameAnother:
    """`Alias.name` carries a GLOBAL uniqueness constraint -- one node per
    spelling across every plane and book -- and `write` merges onto an existing
    one deliberately. `delete` was destroying that shared node, so removing a
    scene called X made a DIFFERENT campaign's X unresolvable. It happened: a
    fixture using a real campaign's title took its alias, and "revisit the sea
    battle" stopped finding a scene still sitting in the graph."""

    def test_a_name_two_things_share_survives_deleting_one(self, table):
        mine = _store(table, anchor=None, title="Pytest Shared Name", body="a",
                      generated_body="a")
        table.run(
            """
            MATCH (a:Alias {name:'Pytest Shared Name'})
            CREATE (other:Entity {id:'hb:other-table:pytest-shared-name',
                                  plane:'campaign', campaign:'other-table',
                                  name:'Pytest Shared Name'})
            CREATE (a)-[:ALIAS_OF]->(other)
            """
        ).consume()
        table.execute_write(
            lambda tx: homebrew.delete(tx, slug=SLUG, entity_id=mine.entity_id)
        )
        still = table.run(
            "MATCH (:Alias {name:'Pytest Shared Name'})-[:ALIAS_OF]->(e) "
            "RETURN collect(e.id) AS ids"
        ).single()["ids"]
        assert still == ["hb:other-table:pytest-shared-name"]
        table.run(
            "MATCH (e:Entity {id:'hb:other-table:pytest-shared-name'}) DETACH DELETE e"
        ).consume()
        table.run("MATCH (a:Alias {name:'Pytest Shared Name'}) DETACH DELETE a").consume()

    def test_an_alias_nothing_else_uses_is_still_removed(self, table):
        """The node goes when it is genuinely orphaned -- this is a narrowing,
        not an amnesty for dead aliases."""
        stored = _store(table, anchor=None, title="Pytest Sole Owner", body="a",
                        generated_body="a")
        table.execute_write(
            lambda tx: homebrew.delete(tx, slug=SLUG, entity_id=stored.entity_id)
        )
        assert table.run(
            "MATCH (a:Alias {name:'Pytest Sole Owner'}) RETURN count(a) AS n"
        ).single()["n"] == 0


class TestSomethingTheCampaignAlreadyHoldsStaysInTheCluster:
    """A stored encounter whose central figure was Captain Saltmarrow had no
    edge to Captain Saltmarrow. He was dropped as "already in this campaign",
    which took him out of the cluster, and all three declared relationships
    then failed for an endpoint that was sitting right there."""

    def test_the_scene_records_that_it_involves_him(self, table):
        existing = _store(table, anchor=None, title="Pytest Reused NPC",
                          body="a", generated_body="a")
        plan = cluster.plan_cluster(
            campaign=SLUG,
            elements=[{"name": "Pytest Reused NPC", "kind": "npc", "role": "here again"}],
            existing_ids=frozenset({existing.entity_id}),
            root_name="Pytest Reuse Scene", root_kind="scene",
        )
        result = table.execute_write(
            lambda tx: homebrew.write_cluster(
                tx, plan=plan, kind="scene", title="Pytest Reuse Scene",
                body="Pytest Reused NPC is here.", generated_body="x",
                from_canon=[], invented=[], from_context=[], sources=[],
                manifest=[], anchor=None, log_path=None,
            )
        )
        assert result["reused"] == [existing.entity_id]
        named = table.run(
            "MATCH (m:Mention)-[:IN_SECTION]->(:Section {id:$s}) "
            "MATCH (m)-[:REFERS_TO]->(e:Entity {id:$e}) RETURN count(m) AS n",
            {"s": result["section_id"], "e": existing.entity_id},
        ).single()["n"]
        assert named >= 1, "the involvement is recorded even though nothing was minted"


class TestAMentionDoesNotOutliveItsSection:
    """`DETACH DELETE s` takes the `IN_SECTION` edge and leaves the mention
    node, which its `REFERS_TO` keeps alive. A mention of a CANON entity then
    survives the section that made it, as half a triangle pointing at nothing
    -- five of them outlived one deleted NPC. Mentions of entities the cluster
    minted are caught by the entity delete; these had nothing to catch them."""

    def test_a_mention_of_the_book_goes_with_the_prose_that_made_it(self, table):
        stored = _store(table, anchor=None, title="Pytest Mention Scene",
                        body="Pytest Sea Battle happens here.", generated_body="x")
        table.run("CREATE (:Entity {id:'pytest:canon-one', "
                  "name:'Pytest Canon One', plane:'canon'})").consume()
        table.run(
            "MATCH (s:Section {id:$s}), (e:Entity {id:'pytest:canon-one'}) "
            "CREATE (m:Mention {id:'pytest:canon-one@' + $s, plane:'campaign', campaign:$c}) "
            "CREATE (m)-[:REFERS_TO]->(e) CREATE (m)-[:IN_SECTION]->(s)",
            {"s": stored.section_id, "c": SLUG},
        ).consume()
        result = table.execute_write(
            lambda tx: homebrew.delete(tx, slug=SLUG, entity_id=stored.entity_id)
        )
        assert result["mentions"] >= 1
        left = table.run(
            "MATCH (m:Mention)-[:REFERS_TO]->(:Entity {id:'pytest:canon-one'}) "
            "RETURN count(m) AS n"
        ).single()["n"]
        assert left == 0, "no half a triangle left pointing at the book"
        table.run("MATCH (e:Entity) WHERE e.id STARTS WITH 'pytest:' DETACH DELETE e").consume()

    def test_the_canon_entity_itself_is_untouched(self, table):
        """Canon was never mutated, which is the whole reason a delete is
        possible at all. Taking the mention must not take what it points at."""
        stored = _store(table, anchor=None, title="Pytest Mention Scene",
                        body="a", generated_body="a")
        table.run("CREATE (:Entity {id:'pytest:canon-two', "
                  "name:'Pytest Canon Two', plane:'canon'})").consume()
        table.run(
            "MATCH (s:Section {id:$s}), (e:Entity {id:'pytest:canon-two'}) "
            "CREATE (m:Mention {id:'pytest:canon-two@' + $s, plane:'campaign', campaign:$c}) "
            "CREATE (m)-[:REFERS_TO]->(e) CREATE (m)-[:IN_SECTION]->(s)",
            {"s": stored.section_id, "c": SLUG},
        ).consume()
        table.execute_write(
            lambda tx: homebrew.delete(tx, slug=SLUG, entity_id=stored.entity_id)
        )
        assert table.run(
            "MATCH (e:Entity {id:'pytest:canon-two'}) RETURN count(e) AS n"
        ).single()["n"] == 1
        table.run("MATCH (e:Entity) WHERE e.id STARTS WITH 'pytest:' DETACH DELETE e").consume()


class TestAClaimDoesNotOutliveTheProseThatMadeIt:
    """Deleting the entities a scene minted left behind the edges it wrote
    between two entities it did NOT mint. An edge joining two canon nodes has
    no minted endpoint to be deleted alongside, so discarding a draft about
    Elra left the book holding `Elra Lionheart THREATENS Markos Delphi` from
    material that no longer exists."""

    def test_an_edge_between_two_canon_nodes_goes_with_its_section(self, table):
        stored = _store(table, anchor=None, title="Pytest Claim Scene",
                        body="Pytest Sea Battle names two of the book's own.",
                        generated_body="x")
        # Two entities this scene did not mint, joined by an edge it asserted.
        table.run(
            "CREATE (:Entity {id:'pytest:one', name:'Pytest One', plane:'canon'}) "
            "CREATE (:Entity {id:'pytest:two', name:'Pytest Two', plane:'canon'})"
        ).consume()
        table.run(
            "MATCH (a:Entity {id:'pytest:one'}), (b:Entity {id:'pytest:two'}) "
            "CREATE (a)-[:KNOWS {plane:'campaign', campaign:$c, status:'proposed', "
            "from_section:$s}]->(b)",
            {"c": SLUG, "s": stored.section_id},
        ).consume()
        result = table.execute_write(
            lambda tx: homebrew.delete(tx, slug=SLUG, entity_id=stored.entity_id)
        )
        assert result["asserted_edges"] == 1
        left = table.run(
            "MATCH (:Entity {id:'pytest:one'})-[r:KNOWS]->() RETURN count(r) AS n"
        ).single()["n"]
        assert left == 0, "the claim went with the prose"
        table.run("MATCH (e:Entity) WHERE e.id STARTS WITH 'pytest:' DETACH DELETE e").consume()

    def test_an_edge_from_other_prose_is_left_alone(self, table):
        """Only what THIS section asserted. A claim another scene made about
        the same pair is that scene's to keep."""
        stored = _store(table, anchor=None, title="Pytest Claim Scene",
                        body="a", generated_body="a")
        table.run(
            "CREATE (:Entity {id:'pytest:one', name:'Pytest One', plane:'canon'}) "
            "CREATE (:Entity {id:'pytest:two', name:'Pytest Two', plane:'canon'})"
        ).consume()
        table.run(
            "MATCH (a:Entity {id:'pytest:one'}), (b:Entity {id:'pytest:two'}) "
            "CREATE (a)-[:KNOWS {plane:'campaign', campaign:$c, status:'proposed', "
            "from_section:'hb:somewhere-else#0'}]->(b)",
            {"c": SLUG},
        ).consume()
        result = table.execute_write(
            lambda tx: homebrew.delete(tx, slug=SLUG, entity_id=stored.entity_id)
        )
        assert result["asserted_edges"] == 0
        left = table.run(
            "MATCH (:Entity {id:'pytest:one'})-[r:KNOWS]->() RETURN count(r) AS n"
        ).single()["n"]
        assert left == 1
        table.run("MATCH (e:Entity) WHERE e.id STARTS WITH 'pytest:' DETACH DELETE e").consume()


class TestSayingNoToAGuessAndHavingItStay:
    """Deleting a proposed edge never meant no. `derive_edges` reads the prose
    again and proposes the same thing again, so a guess the DM threw out came
    back on the next run and the review loop never closed."""

    def _pair(self, table):
        _store(table, anchor=None, kind="npc", title="Pytest Skipper", body="a",
               generated_body="a")
        _store(table, anchor=None, kind="faction", title="Pytest Deckhands", body="a",
               generated_body="a")
        section = _store(table, anchor=None, title="Pytest Reject Scene",
                         body="Pytest Skipper leads the Pytest Deckhands.",
                         generated_body="x").section_id
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        return section

    EDGE = [{"source": "Pytest Skipper", "target": "Pytest Deckhands",
             "rel_type": "MEMBER_OF"}]

    def _derive(self, table, section):
        return table.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=SLUG, section_id=section, edges=self.EDGE
            )
        )

    def _reject(self, table):
        return table.execute_write(
            lambda tx: homebrew.reject_edge(
                tx, slug=SLUG,
                source=f"hb:{SLUG}:pytest-skipper", rel_type="MEMBER_OF",
                target=f"hb:{SLUG}:pytest-deckhands",
            )
        )

    def test_a_rejected_guess_is_not_proposed_again(self, table):
        section = self._pair(table)
        assert self._derive(table, section)["written"] == 1
        assert self._reject(table)["rejected"] == 1
        again = self._derive(table, section)
        assert again["written"] == 0 and again["already"] == 0
        assert any("rejected" in reason for reason in again["dropped"]), again

    def test_the_verdict_is_kept_rather_than_the_edge_deleted(self, table):
        """"Nobody has looked at this" and "somebody looked and said no" are
        different states, and an absent edge cannot tell them apart."""
        section = self._pair(table)
        self._derive(table, section)
        self._reject(table)
        status = table.run(
            "MATCH (:Entity {name:'Pytest Skipper'})-[r:MEMBER_OF]->"
            "(:Entity {name:'Pytest Deckhands'}) RETURN r.status AS s"
        ).single()
        assert status is not None, "the edge stays, carrying its verdict"
        assert status["s"] == homebrew.REJECTED

    def test_an_authored_edge_cannot_be_rejected(self, table):
        """`authored` is the DM saying so. Overwriting it with a verdict meant
        for guesses would lose the assertion; removing it is a delete, which is
        a different act."""
        self._pair(table)
        table.run(
            "MATCH (a:Entity {name:'Pytest Skipper'}), (b:Entity {name:'Pytest Deckhands'}) "
            "MERGE (a)-[r:MEMBER_OF]->(b) SET r.status=$s, r.campaign=$c",
            {"s": homebrew.AUTHORED, "c": SLUG},
        ).consume()
        result = self._reject(table)
        assert result["rejected"] == 0
        assert "authored" in result["note"]

    def test_rejecting_something_that_is_not_there_says_so(self, table):
        self._pair(table)
        result = self._reject(table)
        assert result["rejected"] == 0 and "no such edge" in result["note"]


class TestOneMentionNodePerEntityPerSection:
    """`mention_id` is `<entity>@<section>` and has always meant one node per
    pair -- but `write_cluster` created its mentions with no id, so nothing
    could MERGE them onto the scanned mention for the same pair. A section that
    declared Corsair Crew and then named it in its prose held two nodes for one
    fact, and drew as two circles in the graph view."""

    def _scene(self, table, body):
        stored = _store(table, anchor=None, title="Pytest One Node", body=body,
                        generated_body=body)
        return stored.section_id

    def test_declaring_then_naming_makes_one_node(self, table):
        element = _store(table, anchor=None, kind="npc", title="Pytest Bosun",
                         body="a", generated_body="a")
        section = self._scene(table, "Pytest Bosun keeps the watch.")
        table.run(
            "MATCH (s:Section {id:$s}), (e:Entity {id:$e}) "
            "MERGE (m:Mention {id:$e + '@' + $s}) "
            "SET m.plane='campaign', m.campaign=$c, m.declared=true "
            "MERGE (m)-[:REFERS_TO]->(e) MERGE (m)-[:IN_SECTION]->(s)",
            {"s": section, "e": element.entity_id, "c": SLUG},
        ).consume()
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        nodes = table.run(
            "MATCH (m:Mention)-[:IN_SECTION]->(:Section {id:$s}) "
            "MATCH (m)-[:REFERS_TO]->(:Entity {id:$e}) "
            "RETURN count(m) AS n, collect(m.scanned) AS sc, collect(m.declared) AS de",
            {"s": section, "e": element.entity_id},
        ).single()
        assert nodes["n"] == 1, "one pair, one node"
        assert nodes["sc"] == [True] and nodes["de"] == [True], "both claims on it"

    def test_deleting_the_name_withdraws_only_the_scan(self, table):
        """The manifest's claim is not the scan's to take back. Deleting the
        node would take both, and "this scene contains him" is true whether or
        not the prose ever spells it."""
        element = _store(table, anchor=None, kind="npc", title="Pytest Bosun",
                         body="a", generated_body="a")
        section = self._scene(table, "Pytest Bosun keeps the watch.")
        table.run(
            "MATCH (s:Section {id:$s}), (e:Entity {id:$e}) "
            "MERGE (m:Mention {id:$e + '@' + $s}) "
            "SET m.plane='campaign', m.campaign=$c, m.declared=true "
            "MERGE (m)-[:REFERS_TO]->(e) MERGE (m)-[:IN_SECTION]->(s)",
            {"s": section, "e": element.entity_id, "c": SLUG},
        ).consume()
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        table.execute_write(
            lambda tx: homebrew.edit(
                tx, slug=SLUG, section_id=section, body="Nobody is named here."
            )
        )
        row = table.run(
            "MATCH (m:Mention {id:$id}) RETURN m.scanned AS sc, m.declared AS de",
            {"id": f"{element.entity_id}@{section}"},
        ).single()
        assert row is not None, "the declaration survives"
        assert row["sc"] is None and row["de"] is True

    def test_a_scan_only_mention_is_still_reconciled_away(self, table):
        """Nothing above may stop the scan taking back its OWN claim."""
        _store(table, anchor=None, kind="npc", title="Pytest Lookout", body="a",
               generated_body="a")
        section = self._scene(table, "Pytest Lookout is at the rail.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        table.execute_write(
            lambda tx: homebrew.edit(
                tx, slug=SLUG, section_id=section, body="The rail is empty."
            )
        )
        left = table.run(
            "MATCH (m:Mention {scanned:true})-[:IN_SECTION]->(:Section {id:$s}) "
            "RETURN count(m) AS n", {"s": section},
        ).single()["n"]
        assert left == 0


class TestRelationshipsReadBackOutOfTheProse:
    """A DM writes "Captain Saltmarrow commands the Red Barge" and the graph
    held the two of them with nothing between. Cluster edges only ever covered
    what a generation DECLARED about itself, so prose written by hand, revised
    afterwards, or made before edges existed had none at all."""

    def _scene(self, table, body):
        stored = _store(table, anchor=None, title="Pytest Read Back",
                        body=body, generated_body=body)
        return stored.section_id

    def test_an_edge_between_two_things_it_names_is_written(self, table):
        _store(table, anchor=None, kind="npc", title="Pytest Skipper", body="a",
               generated_body="a")
        _store(table, anchor=None, kind="location", title="Pytest Sloop", body="a",
               generated_body="a")
        section = self._scene(table, "Pytest Skipper sails the Pytest Sloop.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        result = table.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=SLUG, section_id=section,
                edges=[{"source": "Pytest Skipper", "target": "Pytest Sloop",
                        "rel_type": "OWNS"}],
            )
        )
        assert result["written"] == 1

    def test_it_is_proposed_and_never_authored(self, table):
        """The DM asserting a relationship and a model guessing one from their
        sentences are different claims. The second is dimmed and labelled
        rather than mixed in with the first."""
        _store(table, anchor=None, kind="npc", title="Pytest Skipper", body="a",
               generated_body="a")
        _store(table, anchor=None, kind="location", title="Pytest Sloop", body="a",
               generated_body="a")
        section = self._scene(table, "Pytest Skipper sails the Pytest Sloop.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        table.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=SLUG, section_id=section,
                edges=[{"source": "Pytest Skipper", "target": "Pytest Sloop",
                        "rel_type": "OWNS"}],
            )
        )
        status = table.run(
            "MATCH (:Entity {name:'Pytest Skipper'})-[r:OWNS]->(:Entity {name:'Pytest Sloop'}) "
            "RETURN r.status AS s, r.plane AS p"
        ).single()
        assert dict(status) == {"s": "proposed", "p": "campaign"}

    def test_reading_the_same_section_twice_reports_nothing_new(self, table):
        """A re-read is the NORMAL case -- an edit, a second pass, a backfill
        re-run -- and MERGE is idempotent. Counting every merge as a write
        reported three new relationships on a graph that gained none."""
        _store(table, anchor=None, kind="npc", title="Pytest Skipper", body="a",
               generated_body="a")
        _store(table, anchor=None, kind="location", title="Pytest Sloop", body="a",
               generated_body="a")
        section = self._scene(table, "Pytest Skipper sails the Pytest Sloop.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        edges = [{"source": "Pytest Skipper", "target": "Pytest Sloop", "rel_type": "OWNS"}]
        def read():
            return table.execute_write(
                lambda tx: homebrew.derive_edges(
                    tx, slug=SLUG, section_id=section, edges=edges
                )
            )

        first, second = read(), read()
        assert (first["written"], first["already"]) == (1, 0)
        assert (second["written"], second["already"]) == (0, 1)

    def test_a_re_read_does_not_demote_an_edge_the_dm_approved(self, table):
        """The DM accepting a card writes `authored`. A model re-reading the
        same prose must not quietly turn that assertion back into a guess."""
        _store(table, anchor=None, kind="npc", title="Pytest Skipper", body="a",
               generated_body="a")
        _store(table, anchor=None, kind="location", title="Pytest Sloop", body="a",
               generated_body="a")
        section = self._scene(table, "Pytest Skipper sails the Pytest Sloop.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        table.run(
            "MATCH (a:Entity {name:'Pytest Skipper'}), (b:Entity {name:'Pytest Sloop'}) "
            "MERGE (a)-[r:OWNS]->(b) SET r.status = $s, r.plane = 'campaign'",
            {"s": homebrew.AUTHORED},
        ).consume()
        table.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=SLUG, section_id=section,
                edges=[{"source": "Pytest Skipper", "target": "Pytest Sloop",
                        "rel_type": "OWNS"}],
            )
        )
        status = table.run(
            "MATCH (:Entity {name:'Pytest Skipper'})-[r:OWNS]->(:Entity {name:'Pytest Sloop'}) "
            "RETURN r.status AS s"
        ).single()["s"]
        assert status == homebrew.AUTHORED

    def test_a_name_only_the_manifest_declares_is_not_relatable(self, table):
        """A declared mention says "this scene contains her" -- a fact about
        the manifest, true whether or not the prose ever spells her name. It
        cannot ground a relationship read back OUT of the prose, because the
        model cannot see her there. The Corsair Ambush offered up two cast
        members its text never names."""
        _store(table, anchor=None, kind="npc", title="Pytest Skipper", body="a",
               generated_body="a")
        _store(table, anchor=None, kind="npc", title="Pytest Stowaway", body="a",
               generated_body="a")
        section = self._scene(table, "Pytest Skipper stands the watch alone.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        # Declared, exactly as `write_cluster` writes it: no `scanned` flag.
        table.run(
            "MATCH (s:Section {id:$s}), (e:Entity {name:'Pytest Stowaway'}) "
            "CREATE (m:Mention {id:$m, plane:'campaign', campaign:$c}) "
            "CREATE (m)-[:REFERS_TO]->(e) CREATE (m)-[:IN_SECTION]->(s)",
            {"s": section, "m": f"declared@{section}", "c": SLUG},
        ).consume()
        result = table.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=SLUG, section_id=section,
                edges=[{"source": "Pytest Skipper", "target": "Pytest Stowaway",
                        "rel_type": "KNOWS"}],
            )
        )
        assert result["written"] == 0
        assert result["dropped"] == {"an endpoint is not named in this section": 1}

    def test_an_endpoint_the_section_does_not_name_is_refused(self, table):
        """The scan has already decided what this prose mentions. An edge
        reaching outside that is about something the section does not
        discuss, whatever the model thought."""
        section = self._scene(table, "Nobody in particular is here.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        result = table.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=SLUG, section_id=section,
                edges=[{"source": "Somebody Else", "target": "Another",
                        "rel_type": "OWNS"}],
            )
        )
        assert result["written"] == 0
        assert result["dropped"] == {"an endpoint is not named in this section": 1}

    def test_leading_a_group_is_membership_with_a_rank(self, table):
        """`LEADS` was proposed and dropped on every run: "Captain Saltmarrow
        commands the Corsair Crew" is the natural reading of the prose and
        there was no leadership type to put it in. MEMBER_OF already carries
        the structural fact, and rank is a property of the membership."""
        _store(table, anchor=None, kind="npc", title="Pytest Skipper", body="a",
               generated_body="a")
        _store(table, anchor=None, kind="faction", title="Pytest Deckhands", body="a",
               generated_body="a")
        section = self._scene(table, "Pytest Skipper leads the Pytest Deckhands.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        result = table.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=SLUG, section_id=section,
                edges=[{"source": "Pytest Skipper", "target": "Pytest Deckhands",
                        "rel_type": "LEADS"}],
            )
        )
        assert result["written"] == 1 and result["dropped"] == {}
        edge = table.run(
            "MATCH (:Entity {name:'Pytest Skipper'})-[r:MEMBER_OF]->"
            "(:Entity {name:'Pytest Deckhands'}) RETURN r.role AS role, r.status AS s"
        ).single()
        assert dict(edge) == {"role": "leads", "s": "proposed"}

    def test_a_synonym_does_not_overwrite_a_rank_the_dm_set(self, table):
        """Same rule as the status: a re-read may fill in what is missing and
        may not restate what the DM already decided."""
        _store(table, anchor=None, kind="npc", title="Pytest Skipper", body="a",
               generated_body="a")
        _store(table, anchor=None, kind="faction", title="Pytest Deckhands", body="a",
               generated_body="a")
        section = self._scene(table, "Pytest Skipper leads the Pytest Deckhands.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        table.run(
            "MATCH (a:Entity {name:'Pytest Skipper'}), (b:Entity {name:'Pytest Deckhands'}) "
            "MERGE (a)-[r:MEMBER_OF]->(b) SET r.status = $s, r.role = 'quartermaster'",
            {"s": homebrew.AUTHORED},
        ).consume()
        table.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=SLUG, section_id=section,
                edges=[{"source": "Pytest Skipper", "target": "Pytest Deckhands",
                        "rel_type": "LEADS"}],
            )
        )
        role = table.run(
            "MATCH (:Entity {name:'Pytest Skipper'})-[r:MEMBER_OF]->"
            "(:Entity {name:'Pytest Deckhands'}) RETURN r.role AS role"
        ).single()["role"]
        assert role == "quartermaster"

    def test_an_edge_the_type_table_forbids_is_refused_by_name(self, table):
        """THE SAME CHECK CANON RUNS, and this was the one edge writer that
        skipped it. `MEMBER_OF` says B is the group, so a captain cannot belong
        to another person -- and mapping `LEADS` onto it wrote exactly that:
        Captain Saltmarrow MEMBER_OF Corsair Skirmisher, a captain belonging to
        one kind of fighter."""
        _store(table, anchor=None, kind="npc", title="Pytest Skipper", body="a",
               generated_body="a")
        _store(table, anchor=None, kind="npc", title="Pytest Bosun", body="a",
               generated_body="a")
        section = self._scene(table, "Pytest Skipper leads Pytest Bosun.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        result = table.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=SLUG, section_id=section,
                edges=[{"source": "Pytest Skipper", "target": "Pytest Bosun",
                        "rel_type": "LEADS"}],
            )
        )
        assert result["written"] == 0
        # Named, not counted as one lump: which rule refused it is the thing
        # worth knowing.
        assert any("MEMBER_OF" in reason for reason in result["dropped"]), result

    def test_a_relationship_the_graph_does_not_write_is_refused(self, table):
        section = self._scene(table, "Pytest Read Back happens.")
        table.execute_write(lambda tx: homebrew.rescan(tx, slug=SLUG, section_id=section))
        result = table.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=SLUG, section_id=section,
                edges=[{"source": "Pytest Read Back", "target": "Pytest Read Back",
                        "rel_type": "VIBES_WITH"}],
            )
        )
        assert result["written"] == 0
