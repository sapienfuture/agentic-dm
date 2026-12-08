"""Turn an approved generation into graph, and take it back out again.

A write makes an entity and its alias (so the name resolves), a campaign-plane
section with the prose (so it is retrievable), a mention joining them, one
`DERIVED_FROM` per cited section, and an optional chain insert. Citations are
pointers for a human, not verified proof. Canon nodes are never mutated, so
delete is the exact inverse: a scoped `DETACH DELETE` plus a chain splice.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from backend.campaign import store
from backend.campaign.chain import insert_plan, remove_plan, walk
from backend.campaign.model import (
    AUTHORED,
    CAMPAIGN_PLANE,
    DRAWS_ON,
    NEXT,
    REJECTED,
    campaign_prefix,
    mint_id,
)
from backend.canon.aliases import normalize
from backend.graph.schema import (
    ALIAS_OF,
    DESCRIBES,
    IN_SECTION,
    LAYER_MAP,
    REFERS_TO,
    EntityType,
    RelationshipType,
)

#: What a `cite` looks like in a generation: `[1]`, pointing at a source slot.
_CITE = re.compile(r"\[(\d+)\]")

#: Homebrew kinds mapped to canon ontology labels; covers `KINDS` and
#: `ELEMENT_KINDS` both, or cluster members fall back to LORE.
LABELS = {
    "npc": "NPC",
    "monster": "MONSTER",
    "quest": "QUEST",
    "scene": "EVENT",
    # An encounter is an episode at a point in the running order, like a scene.
    "encounter": "EVENT",
    "location": "LOCATION",
    "item": "ITEM",
    "lore": "LORE",
    # A crew is not a person; `MEMBER_OF` needs a FACTION target.
    "faction": "FACTION",
}

#: A homebrew section cites the canon it was built on.
DERIVED_FROM = "DERIVED_FROM"


class AlreadyStored(Exception):
    """Something in this campaign already has that id. Refused, never merged."""

    def __init__(self, entity_id: str) -> None:
        super().__init__(
            f"{entity_id} already exists in this campaign. Rename it, or delete "
            "the existing one first -- nothing was written."
        )
        self.entity_id = entity_id


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


@dataclass(frozen=True)
class Stored:
    """What a write put in the graph, counted."""

    entity_id: str
    section_id: str
    citations: int
    chain_changes: int
    anchored_after: str = ""

    def as_dict(self) -> dict:
        return {
            "entity_id": self.entity_id,
            "section_id": self.section_id,
            "citations": self.citations,
            "chain_changes": self.chain_changes,
            "anchored_after": self.anchored_after,
        }


def split_by_origin(from_canon, sources) -> tuple[list[dict], list[dict]]:
    """Which of these claims the BOOK supports, and which the DM's own material
    does. `(from_canon, from_yours)`.

    Derived from each cited passage's plane, never trusted from the model: a
    claim citing a campaign passage is not about the book. An unresolvable
    cite stays put (`cited_sections` reports it).
    """
    origins = {}
    for index, source in enumerate(sources or (), start=1):
        origin = str(source.get("type") or source.get("origin") or "")
        origins[str(index)] = origin
        found = _CITE.search(str(source.get("citation") or ""))
        if found:
            origins[found.group(1)] = origin

    book: list[dict] = []
    yours: list[dict] = []
    for claim in from_canon or ():
        found = _CITE.search(str(claim.get("cite", "")))
        origin = origins.get(found.group(1)) if found else None
        (yours if origin and origin != "canon" else book).append(dict(claim))
    return book, yours


def cited_sections(from_canon, sources) -> tuple[list[str], list[str]]:
    """Resolve `[n]` citations against the sources shown. `(resolved, bad)`.

    Validated here, never trusted from the client-round-tripped payload.
    """
    by_slot = {}
    for index, source in enumerate(sources or (), start=1):
        by_slot[str(index)] = source.get("source") or source.get("section_id") or ""
        marker = str(source.get("citation") or "")
        found = _CITE.search(marker)
        if found:
            by_slot[found.group(1)] = by_slot[str(index)]

    resolved: list[str] = []
    bad: list[str] = []
    for claim in from_canon or ():
        found = _CITE.search(str(claim.get("cite", "")))
        target = by_slot.get(found.group(1)) if found else None
        (resolved if target else bad).append(target or str(claim.get("cite", "")))
    return sorted(set(resolved)), bad


def write(
    tx,
    *,
    slug: str,
    kind: str,
    title: str,
    body: str,
    generated_body: str,
    from_canon,
    invented,
    from_context,
    sources,
    from_yours=(),
    anchor: str | None,
    model: str = "",
    log_path: Path | None = None,
) -> Stored:
    """One transaction: the entity, its prose, its citations, its position."""
    # Re-derived here, never taken from the client payload.
    book, yours = split_by_origin([*from_canon, *from_yours], sources)
    name = title.strip() or "Untitled"
    entity_id = mint_id(slug, slugify(name))
    section_id = f"{campaign_prefix(slug)}{slugify(name)}#0"

    exists = tx.run(
        "MATCH (n) WHERE n.id IN [$e, $s] RETURN count(n) AS c",
        {"e": entity_id, "s": section_id},
    ).single()["c"]
    if exists:
        raise AlreadyStored(entity_id)

    label = LABELS.get(kind, "LORE")
    tx.run(
        f"""
        CREATE (e:Entity:{label} {{
            id:$id, name:$name, plane:$plane, status:$status, campaign:$slug, kind:$kind
        }})
        """,
        {
            "id": entity_id,
            "name": name,
            "plane": CAMPAIGN_PLANE,
            "status": AUTHORED,
            "slug": slug,
            "kind": kind,
        },
    )
    # `normalized` is required: `BY_ALIAS` matches on it, not `name`.
    # MERGE on `name` alone (globally unique) and SET only ON CREATE, so an
    # existing canon alias keeps its plane and just gains a second `ALIAS_OF`:
    # canon stays unmutated, and deleting the entity leaves the alias standing.
    tx.run(
        f"""
        MATCH (e:Entity {{id:$id}})
        MERGE (a:Alias {{name:$name}})
        ON CREATE SET a.normalized = $normalized, a.plane = $plane
        MERGE (a)-[:{ALIAS_OF}]->(e)
        """,
        {
            "id": entity_id,
            "name": name,
            "plane": CAMPAIGN_PLANE,
            "normalized": normalize(name),
        },
    )

    # `generated_body` is kept beside `body` so "what did the DM change" is answerable.
    tx.run(
        """
        MATCH (c:Campaign {slug:$slug})
        CREATE (s:Section {
            id:$id, heading:$heading, text:$body, generated_body:$generated,
            plane:$plane, campaign:$slug, kind:$kind, model:$model,
            from_canon:$from_canon, from_yours:$from_yours,
            invented:$invented, from_context:$from_context,
            edited:$edited, expands:$entity
        })
        MERGE (c)-[:HAS_SECTION]->(s)
        """,
        {
            "slug": slug,
            "id": section_id,
            "heading": name,
            "body": body,
            "generated": generated_body,
            "plane": CAMPAIGN_PLANE,
            "kind": kind,
            "model": model,
            "from_canon": json.dumps(book),
            "from_yours": json.dumps(yours),
            "invented": json.dumps(list(invented or ())),
            "from_context": json.dumps(list(from_context or ())),
            "edited": body.strip() != generated_body.strip(),
            # Set by both writers: `expands` means "this entity's own prose".
            "entity": entity_id,
        },
    )
    tx.run(
        f"""
        MATCH (e:Entity {{id:$e}}), (s:Section {{id:$s}})
        CREATE (m:Mention {{plane:$plane, campaign:$slug, surface:$name}})
        CREATE (m)-[:{REFERS_TO}]->(e)
        CREATE (m)-[:{IN_SECTION}]->(s)
        MERGE (s)-[:{DESCRIBES}]->(e)
        """,
        {"e": entity_id, "s": section_id, "plane": CAMPAIGN_PLANE, "slug": slug, "name": name},
    )

    # Both lists: `DERIVED_FROM` records what it was built on, whatever the plane.
    resolved, _bad = cited_sections([*from_canon, *from_yours], sources)
    for target in resolved:
        tx.run(
            f"""
            MATCH (s:Section {{id:$s}}), (canon:Section {{id:$t}})
            MERGE (s)-[r:{DERIVED_FROM}]->(canon)
            SET r.plane = $plane, r.campaign = $slug, r.status = $status
            """,
            {
                "s": section_id,
                "t": target,
                "plane": CAMPAIGN_PLANE,
                "slug": slug,
                "status": AUTHORED,
            },
        )

    changes = 0
    if anchor:
        links, start = store.read_chain(tx, slug)
        in_chain = frozenset(walk(links, start, bound=len(links) + 2).order)
        plan = insert_plan(links, start, section_id, anchor)
        result = store.apply_rewire(
            tx, slug, plan, in_chain | {section_id}, log_path=log_path
        )
        changes = result["changed"]

    # Last, so the prose and every element this write minted are scannable.
    rescan(tx, slug=slug, section_id=section_id)
    return Stored(
        entity_id=entity_id,
        section_id=section_id,
        citations=len(resolved),
        chain_changes=changes,
        anchored_after=anchor or "",
    )


def delete(tx, *, slug: str, entity_id: str, log_path: Path | None = None) -> dict:
    """Remove one stored generation and splice the running order shut.

    The exact inverse of `write`. Its claims go with it, including edges it
    asserted between two canon entities, which have no minted endpoint.
    """
    section_id = tx.run(
        f"MATCH (s:Section)-[:{DESCRIBES}]->(:Entity {{id:$id}}) RETURN s.id AS id",
        {"id": entity_id},
    ).single()
    section_id = dict(section_id)["id"] if section_id else ""

    asserted = 0
    if section_id:
        asserted = tx.run(
            """
            MATCH (:Entity)-[r]->(:Entity)
            WHERE r.from_section = $section AND r.campaign = $slug
            DELETE r RETURN count(r) AS n
            """,
            {"section": section_id, "slug": slug},
        ).single()["n"]

    spliced = 0
    if section_id:
        links, start = store.read_chain(tx, slug)
        in_chain = frozenset(walk(links, start, bound=len(links) + 2).order)
        if section_id in in_chain:
            plan = remove_plan(links, start, section_id)
            result = store.apply_rewire(
                tx, slug, plan, in_chain - {section_id}, log_path=log_path
            )
            spliced = result["changed"]

    # `:Alias` nodes are shared (one per spelling, across planes, campaigns and
    # canon): delete the edge, and the node only if nothing else uses it.
    orphaned = [
        r["name"]
        for r in tx.run(
            """
            MATCH (a:Alias)-[r:ALIAS_OF]->(:Entity {id:$id, plane:$plane})
            DELETE r
            WITH a WHERE NOT (a)-[:ALIAS_OF]->()
            RETURN a.name AS name
            """,
            {"id": entity_id, "plane": CAMPAIGN_PLANE},
        )
    ]
    removed = tx.run(
        """
        MATCH (e:Entity {id:$id, plane:$plane})
        OPTIONAL MATCH (m:Mention)-[:REFERS_TO]->(e)
        DETACH DELETE m, e
        RETURN count(e) AS c
        """,
        {"id": entity_id, "plane": CAMPAIGN_PLANE},
    ).single()["c"]
    if orphaned:
        tx.run("MATCH (a:Alias) WHERE a.name IN $names DETACH DELETE a",
               {"names": orphaned})

    orphaned_mentions = 0
    if section_id:
        # Delete the section's mentions explicitly: `DETACH DELETE s` would
        # leave mentions of canon entities behind as half-triangles.
        orphaned_mentions = tx.run(
            f"""
            MATCH (m:Mention)-[:{IN_SECTION}]->(:Section {{id:$id}})
            DETACH DELETE m RETURN count(m) AS n
            """,
            {"id": section_id},
        ).single()["n"]
        tx.run(
            "MATCH (s:Section {id:$id, plane:$plane}) DETACH DELETE s",
            {"id": section_id, "plane": CAMPAIGN_PLANE},
        )
    return {
        "entity": removed,
        "section": 1 if section_id else 0,
        "chain_changes": spliced,
        # Counted, never hidden.
        "asserted_edges": asserted,
        "mentions": orphaned_mentions,
    }


def write_cluster(
    tx,
    *,
    plan,
    kind: str,
    title: str,
    body: str,
    generated_body: str,
    from_canon,
    invented,
    from_context,
    sources,
    from_yours=(),
    manifest,
    anchor: str | None,
    model: str = "",
    log_path: Path | None = None,
) -> dict:
    """A cluster: one Section of prose, and every element it declares.

    Each element gets a node, an alias and a Mention into the shared section.
    One transaction or nothing. `plan` (a `cluster.ClusterPlan`) has already
    decided what to write: ids minted, collisions resolved, drops counted.
    """
    if not plan.storable:
        raise AlreadyStored(
            f"{len(plan.collisions)} unresolved name collision(s); nothing was written"
        )

    root = write(
        tx,
        slug=plan.campaign,
        kind=kind,
        title=title,
        body=body,
        generated_body=generated_body,
        from_canon=from_canon,
        from_yours=from_yours,
        invented=invented,
        from_context=from_context,
        sources=sources,
        anchor=anchor,
        model=model,
        log_path=log_path,
    )
    tx.run(
        """
        MATCH (s:Section {id:$id})
        SET s.manifest = $manifest, s.generated_manifest = $generated
        """,
        {
            "id": root.section_id,
            # Kept beside the model's original, like `generated_body`.
            "manifest": json.dumps(
                [
                    {"name": e.name, "kind": e.kind, "entity_id": e.entity_id}
                    for e in plan.elements
                ]
            ),
            "generated": json.dumps(manifest),
        },
    )

    written = []
    for element in plan.elements:
        label = LABELS.get(element.kind, "LORE")
        # Element citations get the same plane check as a section's.
        element_book, element_yours = split_by_origin(element.from_canon, sources)
        tx.run(
            f"""
            CREATE (e:Entity:{label} {{
                id:$id, name:$name, plane:$plane, status:$status,
                campaign:$slug, kind:$kind, role:$role,
                from_canon:$from_canon, from_yours:$from_yours,
                invented:$invented, cluster:$section
            }})
            """,
            {
                "id": element.entity_id,
                "name": element.name,
                "plane": CAMPAIGN_PLANE,
                "status": AUTHORED,
                "slug": plan.campaign,
                "kind": element.kind,
                "role": element.role,
                "from_canon": json.dumps(element_book),
                "from_yours": json.dumps(element_yours),
                "invented": json.dumps(list(element.invented)),
                # Which cluster minted it, so delete can find its siblings.
                "section": root.section_id,
            },
        )
        tx.run(
            f"""
            MATCH (e:Entity {{id:$id}})
            MERGE (a:Alias {{name:$name}})
            ON CREATE SET a.normalized = $normalized, a.plane = $plane
            MERGE (a)-[:{ALIAS_OF}]->(e)
            """,
            {
                "id": element.entity_id,
                "name": element.name,
                "normalized": normalize(element.name),
                "plane": CAMPAIGN_PLANE,
            },
        )
        tx.run(
            f"""
            MATCH (e:Entity {{id:$e}}), (s:Section {{id:$s}})
            MERGE (m:Mention {{id:$id}})
            SET m.plane = $plane, m.campaign = $slug,
                m.display_name = coalesce(m.display_name, $name),
                m.{DECLARED} = true
            MERGE (m)-[:{REFERS_TO}]->(e)
            MERGE (m)-[:{IN_SECTION}]->(s)
            """,
            {
                # One node per (entity, section), shared with the scanned mention.
                "id": f"{element.entity_id}@{root.section_id}",
                "e": element.entity_id,
                "s": root.section_id,
                "plane": CAMPAIGN_PLANE,
                "slug": plan.campaign,
                "name": element.name,
            },
        )
        # Each element's own citations also become `DERIVED_FROM` edges.
        for target in cited_sections(element.from_canon, sources)[0]:
            tx.run(
                f"""
                MATCH (s:Section {{id:$s}}), (canon:Section {{id:$t}})
                MERGE (s)-[r:{DERIVED_FROM}]->(canon)
                SET r.plane = $plane, r.campaign = $slug, r.status = $status
                """,
                {
                    "s": root.section_id, "t": target, "plane": CAMPAIGN_PLANE,
                    "slug": plan.campaign, "status": AUTHORED,
                },
            )
        written.append(element.entity_id)

    # Reused and canon links are campaign-plane mentions pointing AT existing
    # nodes; the nodes are unchanged. They stay out of canon reads because
    # `MENTIONS` requires a `:Chapter` parent (a test pins that).
    for name, entity_id in plan.reused:
        tx.run(
            f"""
            MATCH (e:Entity {{id:$e}}), (s:Section {{id:$s}})
            MERGE (m:Mention {{id:$e + '@' + $s}})
            SET m.plane = $plane, m.campaign = $slug, m.display_name = $name,
                m.{DECLARED} = true
            MERGE (m)-[:{REFERS_TO}]->(e)
            MERGE (m)-[:{IN_SECTION}]->(s)
            """,
            {"e": entity_id, "s": root.section_id, "plane": CAMPAIGN_PLANE,
             "slug": plan.campaign, "name": name},
        )

    linked = 0
    for name, canon_id in plan.links:
        tx.run(
            f"""
            MATCH (e:Entity {{id:$e, plane:'canon'}}), (s:Section {{id:$s}})
            MERGE (m:Mention {{id:$id}})
            SET m.plane = $plane, m.campaign = $slug,
                m.display_name = coalesce(m.display_name, $name),
                m.{DECLARED} = true
            MERGE (m)-[:{REFERS_TO}]->(e)
            MERGE (m)-[:{IN_SECTION}]->(s)
            """,
            {"id": f"{canon_id}@{root.section_id}",
             "e": canon_id, "s": root.section_id, "plane": CAMPAIGN_PLANE,
             "slug": plan.campaign, "name": name},
        )
        linked += 1

    # Relationships: `plan_cluster` already dropped type-invalid edges.
    # `layer` comes from the schema, never from the model.
    by_name = {e.name.casefold(): e.entity_id for e in plan.elements}
    by_name[title.strip().casefold()] = root.entity_id
    # Reused things resolve by name too.
    by_name.update({name.casefold(): entity_id for name, entity_id in plan.reused})
    edges_written = 0
    for source, target, rel_type in plan.edges:
        relationship = RelationshipType(rel_type)  # raises on anything unknown
        layer = LAYER_MAP.get(relationship)
        tx.run(
            f"""
            MATCH (a:Entity {{id:$a}}), (b:Entity {{id:$b}})
            MERGE (a)-[r:{relationship.value}]->(b)
            SET r.plane = $plane, r.campaign = $slug, r.status = $status,
                r.layer = $layer,
                // WHICH PROSE SAID SO, for the reason `derive_edges` records
                // it: an edge joining two entities this cluster did not mint
                // has no minted endpoint to be deleted alongside, and would
                // outlive the scene that asserted it.
                r.from_section = $section
            """,
            {
                "a": by_name[source.casefold()],
                "b": by_name[target.casefold()],
                "plane": CAMPAIGN_PLANE,
                "slug": plan.campaign,
                "status": AUTHORED,
                "section": root.section_id,
                "layer": layer.value if layer else "",
            },
        )
        edges_written += 1

    # Again: `write` scanned before the elements existed.
    scan = rescan(tx, slug=plan.campaign, section_id=root.section_id)
    return {
        **root.as_dict(),
        "elements": written,
        "reused": [entity_id for _name, entity_id in plan.reused],
        "scanned": scan["scanned"],
        "linked_to_canon": linked,
        "dropped": dict(plan.dropped),
        "edges": edges_written,
        "edges_dropped": dict(plan.edges_dropped),
    }


#: Flags a mention derived from the text; a rescan may only overwrite these.
SCANNED = "scanned"

#: Flags a mention the manifest asserts. One node per (entity, section) can
#: carry both flags, since they are two claims: reconciliation clears `scanned`
#: on a declared node rather than deleting it.
DECLARED = "declared"


def rescan(tx, *, slug: str, section_id: str) -> dict:
    """Link a homebrew section to every entity its prose actually names.

    Reuses `spine.scan_mentions` (case rule, common-noun filter, chapter
    scoping, so chapter-scoped canon names cannot match). Canon entities are in
    scope: the mention points AT them on the campaign plane and canon reads are
    unaffected. Reconciles rather than appends, so it is safe to re-run.
    """
    from dataclasses import replace

    from backend.canon.spine import EntityNames, WriteSection, scan_mentions

    # Books read here from `DRAWS_ON` (there is no `books` property), so a
    # caller cannot scan against a book its table is not playing.
    books = [
        r["slug"]
        for r in tx.run(
            f"MATCH (:Campaign {{slug:$slug}})-[:{DRAWS_ON}]->(b:Book) "
            "RETURN b.slug AS slug",
            {"slug": slug},
        )
        if r["slug"]
    ]

    row = tx.run(
        """
        MATCH (s:Section {id:$id, plane:$plane, campaign:$slug})
        RETURN s.text AS text, s.heading AS heading
        """,
        {"id": section_id, "plane": CAMPAIGN_PLANE, "slug": slug},
    ).single()
    if row is None:
        raise NotEditable(section_id)

    candidates = [
        EntityNames(
            id=r["id"], name=r["name"], aliases=tuple(a for a in (r["aliases"] or []) if a)
        )
        for r in tx.run(
            """
            MATCH (e:Entity)
            WHERE (e.plane = $plane AND e.campaign = $slug)
               OR (e.plane = 'canon' AND any(b IN $books WHERE e.id STARTS WITH b + ':'))
            OPTIONAL MATCH (a:Alias)-[:ALIAS_OF]->(e)
            RETURN e.id AS id, e.name AS name, collect(a.name) AS aliases
            """,
            {"plane": CAMPAIGN_PLANE, "slug": slug, "books": list(books)},
        )
    ]

    section = WriteSection(
        id=section_id,
        # The campaign is the scope: `scannable_in` matches an id's middle
        # segment, so the table's own `hb:<slug>:` cast scans and
        # chapter-scoped canon ids do not.
        chapter_slug=slug,
        heading=dict(row)["heading"] or "",
        index=0,
        depth=0,
        parent_index=-1,
        text=dict(row)["text"] or "",
    )
    found = list(scan_mentions([section], candidates, chapter_slug=slug))

    # Again under the one chapter the scene sits in by position, so that
    # chapter's scoped entities can match; never the whole book (anthology rule).
    home = _anchor_chapter(tx, slug, section_id)
    if home:
        seen = {m.id for m in found}
        found += [
            m
            for m in scan_mentions([replace(section, chapter_slug=home)], candidates,
                                   chapter_slug=home)
            if m.id not in seen
        ]

    kept = set()
    for mention in found:
        tx.run(
            f"""
            MATCH (e:Entity {{id:$entity_id}}), (s:Section {{id:$section_id}})
            MERGE (m:Mention {{id:$id}})
            SET m += $props, m.plane = $plane, m.campaign = $slug, m.{SCANNED} = true
            MERGE (m)-[:{REFERS_TO}]->(e)
            MERGE (m)-[:{IN_SECTION}]->(s)
            """,
            {
                "id": mention.id,
                "entity_id": mention.entity_id,
                "section_id": section_id,
                "props": mention.properties,
                "plane": CAMPAIGN_PLANE,
                "slug": slug,
            },
        )
        kept.add(mention.id)

    # A name the DM deleted stops being a mention, unless also declared: then
    # only the scan's flag is withdrawn.
    unscanned = tx.run(
        f"""
        MATCH (m:Mention)-[:{IN_SECTION}]->(:Section {{id:$section_id}})
        WHERE m.{SCANNED} = true AND NOT m.id IN $kept AND m.{DECLARED} = true
        REMOVE m.{SCANNED}
        RETURN count(m) AS n
        """,
        {"section_id": section_id, "kept": list(kept)},
    ).single()["n"]
    dropped = tx.run(
        f"""
        MATCH (m:Mention)-[:{IN_SECTION}]->(:Section {{id:$section_id}})
        WHERE m.{SCANNED} = true AND NOT m.id IN $kept
        DETACH DELETE m
        RETURN count(m) AS n
        """,
        {"section_id": section_id, "kept": list(kept)},
    ).single()["n"]
    return {"scanned": len(kept), "dropped": dropped, "unscanned": unscanned}


def _anchor_chapter(tx, slug: str, section_id: str) -> str:
    """The chapter a homebrew section was inserted into, or "".

    By position (walking back to the first canon section), not citation: the
    played-in chapter is the one whose cast the prose will name.
    """
    row = tx.run(
        f"""
        MATCH path = (:Section {{id:$id}})<-[:{NEXT}*0..40 {{campaign:$slug}}]-(s:Section)
        WHERE s.plane = 'canon'
        WITH s, length(path) AS back ORDER BY back LIMIT 1
        MATCH (c:Chapter)-[:HAS_SECTION]->(s)
        RETURN c.slug AS chapter
        """,
        {"id": section_id, "slug": slug},
    ).single()
    return (dict(row)["chapter"] or "") if row else ""


#: The labels the constraint table has an opinion about, so a node wearing
#: something else is checked as `LORE` rather than crashing the lookup.
_ENTITY_TYPES = frozenset(member.value for member in EntityType)

PROPOSED = "proposed"

#: What a model calls a relationship, and the one this graph writes instead.
#: Rank is a property of membership, not a new type (widening the type table
#: would widen what the canon extractor may emit). Direction is preserved.
SYNONYMS: dict[str, tuple[RelationshipType, dict]] = {
    "LEADS": (RelationshipType.MEMBER_OF, {"role": "leads"}),
    "COMMANDS": (RelationshipType.MEMBER_OF, {"role": "leads"}),
}


def reject_edge(tx, *, slug: str, source: str, rel_type: str, target: str) -> dict:
    """Record that the DM read this guess and judged it wrong.

    A status, not a deletion, so `derive_edges` does not re-propose it.
    Refuses `authored` and `accepted` edges: those are not guesses.
    """
    from backend.canon.writer import ACCEPTED

    try:
        relationship = RelationshipType(rel_type)
    except ValueError:
        return {"rejected": 0, "note": f"{rel_type} is not a relationship this graph writes"}
    row = tx.run(
        f"""
        MATCH (a:Entity {{id:$a}})-[r:{relationship.value}]->(b:Entity {{id:$b}})
        WHERE r.campaign = $slug
        RETURN coalesce(r.status,'') AS status
        """,
        {"a": source, "b": target, "slug": slug},
    ).single()
    if row is None:
        return {"rejected": 0, "note": "no such edge here"}
    if row["status"] in (AUTHORED, ACCEPTED):
        return {"rejected": 0, "note": f"that edge is {row['status']}, not a guess"}
    tx.run(
        f"""
        MATCH (a:Entity {{id:$a}})-[r:{relationship.value}]->(b:Entity {{id:$b}})
        WHERE r.campaign = $slug
        SET r.status = $rejected
        """,
        {"a": source, "b": target, "slug": slug, "rejected": REJECTED},
    )
    return {"rejected": 1}


def derive_edges(tx, *, slug: str, section_id: str, edges) -> dict:
    """Write relationships READ BACK out of stored prose, as guesses.

    Status `proposed`, never `authored`: the reader shows them as guessed.
    Both endpoints must have a `scanned` mention in the section; declared-only
    mentions are claims about the manifest, not the text.
    """
    from backend.canon.constraints import report_edges
    from backend.canon.models import CandidateEdge, CandidateNode

    named = {}
    kinds = {}
    for row in tx.run(
        f"""
        MATCH (m:Mention)-[:{IN_SECTION}]->(:Section {{id:$s}})
        WHERE m.{SCANNED} = true
        MATCH (m)-[:{REFERS_TO}]->(e:Entity)
        RETURN DISTINCT e.id AS id, e.name AS name,
               [l IN labels(e) WHERE l <> 'Entity'] AS labels
        """,
        {"s": section_id},
    ):
        key = row["name"].casefold()
        named[key] = row["id"]
        # A node can wear several labels; check it as the first the table knows.
        kinds[key] = next(
            (label for label in row["labels"] if label in _ENTITY_TYPES), "LORE"
        )
    written, already, dropped = 0, 0, {}

    def drop(reason: str) -> None:
        dropped[reason] = dropped.get(reason, 0) + 1

    # Resolve (including synonyms) first, then type-check what it became.
    resolved: list[tuple[str, str, RelationshipType, dict]] = []
    for edge in edges or ():
        source = str(edge.get("source") or "").strip().casefold()
        target = str(edge.get("target") or "").strip().casefold()
        rel = str(edge.get("rel_type") or "").strip().upper()
        if source not in named or target not in named:
            drop("an endpoint is not named in this section")
            continue
        if source == target:
            drop("points at itself")
            continue
        extra: dict = {}
        if rel in SYNONYMS:
            relationship, extra = SYNONYMS[rel]
        else:
            try:
                relationship = RelationshipType(rel)
            except ValueError:
                drop(f"{rel or '(none)'} is not a relationship this graph writes")
                continue
        resolved.append((source, target, relationship, extra))

    # The same domain/range check canon runs: one table, no laxer path.
    nodes = [
        CandidateNode(name=name, entity_type=kinds[name]) for name in sorted(named)
    ]
    candidates = [
        CandidateEdge(source_name=s, target_name=t_, rel_type=rel.value)
        for s, t_, rel, _ in resolved
    ]
    refused = set()
    for violation in report_edges(nodes, candidates).violations:
        refused.add(violation.edge_index)
        # Named per reason, with reversals called out separately.
        turned = " (it would pass reversed)" if violation.reversal_would_pass else ""
        drop(f"{violation.rel_type}: {violation.reason}{turned}")

    # Rejected edges stay in the graph so they are never re-proposed.
    rejected = {
        (row["a"], row["rel"], row["b"])
        for row in tx.run(
            """
            MATCH (a:Entity)-[r]->(b:Entity)
            WHERE r.status = $rejected AND r.campaign = $slug
            RETURN a.id AS a, type(r) AS rel, b.id AS b
            """,
            {"rejected": REJECTED, "slug": slug},
        )
    }

    for index, (source, target, relationship, extra) in enumerate(resolved):
        if index in refused:
            continue
        if (named[source], relationship.value, named[target]) in rejected:
            drop(f"{relationship.value}: the DM rejected this one")
            continue
        layer = LAYER_MAP.get(relationship)
        # `r.status IS NULL` is the creation test: existing edges have a status.
        made = tx.run(
            f"""
            MATCH (a:Entity {{id:$a}}), (b:Entity {{id:$b}})
            MERGE (a)-[r:{relationship.value}]->(b)
            WITH r, r.status IS NULL AS made
            SET r.plane = coalesce(r.plane, $plane),
                r.campaign = coalesce(r.campaign, $slug),
                r.status = coalesce(r.status, $status),
                r.layer = coalesce(r.layer, $layer),
                // WHICH PROSE SAID SO, so deleting that prose can take its
                // claims with it. An edge between two CANON entities has no
                // minted endpoint to be deleted alongside, so it outlived the
                // scene that asserted it: discard a draft about Elra and the
                // book was left holding `Elra Lionheart THREATENS Markos
                // Delphi` from material that no longer exists.
                r.from_section = coalesce(r.from_section, $section)
            // ON CREATE ONLY, like the rest: a synonym's shading must not
            // overwrite a role the DM set by hand on an edge they authored.
            // A `WHERE made` here would filter the row away and leave the
            // already-existed case with nothing to return.
            SET r += CASE WHEN made THEN $extra ELSE {{}} END
            RETURN made
            """,
            {
                "a": named[source], "b": named[target], "plane": CAMPAIGN_PLANE,
                "slug": slug, "status": PROPOSED, "section": section_id,
                "layer": layer.value if layer else "", "extra": extra,
            },
        ).single()["made"]
        if made:
            written += 1
        else:
            already += 1
    # `written` counts creations, not merges. Coalesce keeps an `authored`
    # edge from being demoted to a guess on re-read.
    return {"written": written, "already": already, "dropped": dropped}


class NotEditable(Exception):
    """Asked to change prose this campaign does not own.

    Missing and canon sections share one message, so it never reveals whether
    an id exists.
    """

    def __init__(self, section_id: str) -> None:
        super().__init__(
            f"{section_id} is not this campaign's to edit; nothing was written"
        )
        self.section_id = section_id


def rename_role(tx, *, slug: str, entity_id: str, role: str) -> dict:
    """Change what a stub SAYS it is (its one-line role).

    Not a prose edit (see `edit`). The name is deliberately not changeable: it
    is the alias, id, mention surface and edge key; delete and rewrite instead.
    """
    row = tx.run(
        """
        MATCH (e:Entity {id:$id, plane:$plane, campaign:$slug})
        SET e.role = $role
        RETURN e.id AS id, e.role AS role
        """,
        {"id": entity_id, "plane": CAMPAIGN_PLANE, "slug": slug, "role": role.strip()},
    ).single()
    if row is None:
        raise NotStored(entity_id)
    return {"entity_id": dict(row)["id"], "role": dict(row)["role"]}


def edit(tx, *, slug: str, section_id: str, body: str) -> dict:
    """Change the prose of something already stored.

    `generated_body` is never touched; `edited` is re-derived from it.
    Citations are kept and may go stale. Canon is not editable: the plane check
    is in the MATCH itself.
    """
    row = tx.run(
        """
        MATCH (s:Section {id:$id, plane:$plane, campaign:$slug})
        RETURN s.generated_body AS generated, s.text AS text
        """,
        {"id": section_id, "plane": CAMPAIGN_PLANE, "slug": slug},
    ).single()
    if row is None:
        raise NotEditable(section_id)

    generated = dict(row)["generated"] or ""
    tx.run(
        "MATCH (s:Section {id:$id}) SET s.text = $body, s.edited = $edited",
        {"id": section_id, "body": body, "edited": body.strip() != generated.strip()},
    )
    return {
        "section_id": section_id,
        "edited": body.strip() != generated.strip(),
        "changed": body.strip() != (dict(row)["text"] or "").strip(),
        # Rescan in the same transaction, so mentions match the new text.
        **rescan(tx, slug=slug, section_id=section_id),
    }


class NotStored(Exception):
    """Asked to flesh out something this campaign does not hold."""

    def __init__(self, entity_id: str) -> None:
        super().__init__(f"{entity_id} is not in this campaign; nothing was written")
        self.entity_id = entity_id


class AlreadyExpanded(Exception):
    """It already has prose of its own. Refused rather than appended to."""

    def __init__(self, entity_id: str, section_id: str) -> None:
        super().__init__(
            f"{entity_id} already has its own section ({section_id}). Delete it "
            "first if you want to write a new one."
        )
        self.entity_id = entity_id
        self.section_id = section_id


def expand(
    tx,
    *,
    slug: str,
    entity_id: str,
    body: str,
    generated_body: str,
    from_canon,
    invented,
    from_context,
    sources,
    from_yours=(),
    anchor: str | None = None,
    model: str = "",
    log_path: Path | None = None,
) -> Stored:
    """Give something that already exists (e.g. a cluster stub) prose of its own.

    Unlike `write`, creates no entity or alias. Anchoring is off by default: a
    character write-up is not an episode to play.
    """
    book, yours = split_by_origin([*from_canon, *from_yours], sources)  # as in `write`
    row = tx.run(
        "MATCH (e:Entity {id:$id, plane:$plane, campaign:$slug}) "
        "RETURN e.name AS name, e.kind AS kind",
        {"id": entity_id, "plane": CAMPAIGN_PLANE, "slug": slug},
    ).single()
    if row is None:
        raise NotStored(entity_id)
    name = dict(row)["name"]
    kind = dict(row)["kind"] or "lore"

    section_id = f"{campaign_prefix(slug)}{slugify(name)}#0"
    existing = tx.run(
        "MATCH (s:Section {id:$id}) RETURN s.id AS id", {"id": section_id}
    ).single()
    if existing is not None:
        raise AlreadyExpanded(entity_id, section_id)

    tx.run(
        """
        MATCH (c:Campaign {slug:$slug})
        CREATE (s:Section {
            id:$id, heading:$heading, text:$body, generated_body:$generated,
            plane:$plane, campaign:$slug, kind:$kind, model:$model,
            from_canon:$from_canon, from_yours:$from_yours,
            invented:$invented, from_context:$from_context,
            edited:$edited, expands:$entity
        })
        MERGE (c)-[:HAS_SECTION]->(s)
        """,
        {
            "slug": slug, "id": section_id, "heading": name, "body": body,
            "generated": generated_body, "plane": CAMPAIGN_PLANE, "kind": kind,
            "model": model,
            "from_canon": json.dumps(book),
            "from_yours": json.dumps(yours),
            "invented": json.dumps(list(invented or ())),
            "from_context": json.dumps(list(from_context or ())),
            "edited": body.strip() != generated_body.strip(),
            "entity": entity_id,
        },
    )
    tx.run(
        f"""
        MATCH (e:Entity {{id:$e}}), (s:Section {{id:$s}})
        CREATE (m:Mention {{plane:$plane, campaign:$slug, surface:$name}})
        CREATE (m)-[:{REFERS_TO}]->(e)
        CREATE (m)-[:{IN_SECTION}]->(s)
        MERGE (s)-[:{DESCRIBES}]->(e)
        """,
        {"e": entity_id, "s": section_id, "plane": CAMPAIGN_PLANE,
         "slug": slug, "name": name},
    )

    # Both lists: `DERIVED_FROM` records what it was built on, whatever the plane.
    resolved, _bad = cited_sections([*from_canon, *from_yours], sources)
    for target in resolved:
        tx.run(
            f"""
            MATCH (s:Section {{id:$s}}), (canon:Section {{id:$t}})
            MERGE (s)-[r:{DERIVED_FROM}]->(canon)
            SET r.plane = $plane, r.campaign = $slug, r.status = $status
            """,
            {"s": section_id, "t": target, "plane": CAMPAIGN_PLANE,
             "slug": slug, "status": AUTHORED},
        )

    changes = 0
    if anchor:
        links, start = store.read_chain(tx, slug)
        in_chain = frozenset(walk(links, start, bound=len(links) + 2).order)
        plan = insert_plan(links, start, section_id, anchor)
        changes = store.apply_rewire(
            tx, slug, plan, in_chain | {section_id}, log_path=log_path
        )["changed"]

    # Last, so the prose and every element this write minted are scannable.
    rescan(tx, slug=slug, section_id=section_id)
    return Stored(
        entity_id=entity_id,
        section_id=section_id,
        citations=len(resolved),
        chain_changes=changes,
        anchored_after=anchor or "",
    )


def delete_cluster(tx, *, slug: str, entity_id: str, cascade: bool = False) -> dict:
    """Remove a cluster root, and refuse by default while its elements remain.

    Elements would be left with no section to be read from; `cascade` removes
    them too, counted.
    """
    section = tx.run(
        f"MATCH (s:Section)-[:{DESCRIBES}]->(:Entity {{id:$id}}) RETURN s.id AS id",
        {"id": entity_id},
    ).single()
    section_id = dict(section)["id"] if section else ""

    members = [
        dict(r)["id"]
        for r in tx.run(
            "MATCH (e:Entity {cluster:$s, plane:$p}) RETURN e.id AS id",
            {"s": section_id, "p": CAMPAIGN_PLANE},
        )
    ] if section_id else []

    if members and not cascade:
        raise ClusterHasElements(entity_id, tuple(sorted(members)))

    removed = 0
    for member in members:
        tx.run(
            """
            MATCH (e:Entity {id:$id, plane:$plane})
            OPTIONAL MATCH (m:Mention)-[:REFERS_TO]->(e)
            OPTIONAL MATCH (a:Alias)-[:ALIAS_OF]->(e)
            DETACH DELETE m, e
            WITH a WHERE a IS NOT NULL AND NOT (a)-[:ALIAS_OF]->()
            DELETE a
            """,
            {"id": member, "plane": CAMPAIGN_PLANE},
        )
        removed += 1

    root = delete(tx, slug=slug, entity_id=entity_id)
    return {**root, "elements": removed}


class ClusterHasElements(Exception):
    """Deleting the root would orphan the elements it minted."""

    def __init__(self, entity_id: str, members: tuple[str, ...]) -> None:
        super().__init__(
            f"refusing to delete {entity_id}: {len(members)} element(s) were minted "
            f"with it and would be left with no section to be read from "
            f"({', '.join(members[:3])}). Pass cascade to remove them too."
        )
        self.entity_id = entity_id
        self.members = members
