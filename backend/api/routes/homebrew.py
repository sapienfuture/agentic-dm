"""Approve a generation into the graph, or take it back out.

The card is the gate: nothing a model produces reaches the graph until a person
presses store. Drafts are not server state; the client posts the payload back,
and it is re-validated here (provenance lists, citations resolved against real
sections) because it has passed through a browser.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from backend import player
from backend.agents.generator import KINDS, SHAPES
from backend.api import auth
from backend.campaign import access, homebrew, ontology, reader, store
from backend.campaign.chain import move_plan, position_for, remove_plan, walk
from backend.campaign.model import PART_OF
from backend.core.config import settings
from backend.core.database import neo4j_session, read_only_session

logger = logging.getLogger(__name__)
router = APIRouter()


class StoreRequest(BaseModel):
    campaign: str
    #: Validated against `KINDS`, never a literal repeated here.
    kind: str
    title: str
    body: str
    #: The model's original, kept so "what did a person change" stays answerable.
    generated_body: str = ""
    from_canon: list[dict] = Field(default_factory=list)
    #: Claims the card re-filed as citing the DM's material; unioned with
    #: `from_canon` and re-split server-side, which may disbelieve either list.
    from_yours: list[dict] = Field(default_factory=list)
    invented: list[str] = Field(default_factory=list)
    from_context: list[str] = Field(default_factory=list)
    sources: list[dict] = Field(default_factory=list)
    #: Canon section this goes after; None means unplaced (always so with no book).
    anchor: str | None = None
    model: str = ""

    @field_validator("kind")
    @classmethod
    def _askable(cls, value: str) -> str:
        if value not in KINDS:
            raise ValueError(f"unknown kind {value!r}; expected one of {sorted(KINDS)}")
        return value


class ClusterRequest(StoreRequest):
    """A generation that declares what it contains.

    Extends `StoreRequest` so the two can't drift on shared fields.
    """

    elements: list[dict] = Field(default_factory=list)
    edges: list[dict] = Field(default_factory=list)
    #: Element names the DM kept; None means all (an untouched card).
    approved: list[str] | None = None
    #: Backwards edges (`cluster.edge_key`) the DM chose to reverse; never by default.
    accept_reversed: list[str] = Field(default_factory=list)
    #: Colliding name -> `link` or `rename`.
    resolutions: dict[str, str] = Field(default_factory=dict)


class OrderRequest(BaseModel):
    campaign: str
    section_id: str
    #: For a move. None puts it at the head.
    after: str | None = None


@router.get("/campaigns")
def campaigns(http: Request) -> dict:
    """The campaigns this reader may see, with what each draws on.

    Only the reader's own tables (seated or owned), never other people's games;
    the open deployment lists all. Uses the same `roles.tables_for` predicate as
    `/table/log`.
    """
    from backend.campaign import roles

    reader = auth.reader_of(http)
    try:
        with read_only_session() as session:
            found = store.read_campaigns(session)
            if reader:
                mine = roles.tables_for(session, reader=reader)
                found = [c for c in found if c.slug in mine]
            return {
                "campaigns": [
                    {
                        "slug": c.slug,
                        "name": c.name,
                        "books": list(c.books),
                        "sections": len(store.running_order(session, c.slug)),
                    }
                    for c in found
                ]
            }
    except Exception:  # noqa: BLE001 - a picker is not worth failing a page for
        logger.warning("could not list campaigns", exc_info=True)
        return {"campaigns": []}


@router.get("/running-order")
def running_order(http: Request, campaign: str) -> dict:
    """What this table plays, in order, with each section's origin.

    Skipped sections are returned in place, marked, so the DM can restore them.
    """
    # DM only: the running order is the plot of everything not yet reached.
    dm_only(http, campaign,
            "the running order is what your DM means to run, which is most of "
            "what has not happened yet.")
    with read_only_session() as session:
        links, start = store.read_chain(session, campaign)
        order = list(walk(links, start, bound=len(links) + 2).order)
        skipped = store.read_skipped(session, campaign)
        found = {c.slug: c for c in store.read_campaigns(session)}
        campaign_row = found.get(campaign)
        spine = (
            [s for b in campaign_row.books for s in store.spine_order(session, b)]
            if campaign_row
            else []
        )
        # Chapter (for grouping) and nesting (depth, parent) travel with each
        # heading, so an encounter can be placed inside its scene.
        found = {
            dict(r)["id"]: dict(r)
            for r in session.run(
                f"""
                MATCH (s:Section) WHERE s.id IN $ids
                OPTIONAL MATCH (c:Chapter)-[:HAS_SECTION]->(s)
                OPTIONAL MATCH (s)-[:{PART_OF}]->(inside:Section)
                RETURN s.id AS id, s.heading AS heading, c.slug AS chapter,
                       s.depth AS depth, s.index AS index,
                       s.parent_index AS parent_index,
                       s.kind AS kind, inside.id AS inside
                """,
                {"ids": order + sorted(skipped)},
            )
        }
        headings = {k: v["heading"] for k, v in found.items()}
        chapters = {k: v["chapter"] for k, v in found.items()}
        # Canon parents are by index within the chapter (keyed on a section's
        # OWN index); campaign parents are by edge.
        by_index = {
            (v["chapter"], v["index"]): k
            for k, v in found.items()
            if v["chapter"] is not None
        }
        parents = {
            k: (
                v["inside"]
                or by_index.get((v["chapter"], v["parent_index"]), "")
            )
            for k, v in found.items()
        }
        levels = {
            k: ontology.level_of(v["kind"] or "", v["depth"]) for k, v in found.items()
        }

    placed = {section_id: index for index, section_id in enumerate(order)}
    rows = [
        {
            "section_id": section_id,
            "heading": headings.get(section_id, section_id),
            "origin": "campaign" if section_id.startswith("hb:") else "canon",
            "skipped": False,
            "chapter": chapters.get(section_id) or "",
            "parent": parents.get(section_id) or "",
            "level": levels.get(section_id, "section"),
        }
        for section_id in order
    ]
    # Skipped sections slot back at their book position, marked as cuts.
    for section_id in sorted(skipped, key=lambda s: spine.index(s) if s in spine else 0):
        after = position_for(spine, frozenset(placed), section_id)
        at = placed.get(after, -1) + 1 if after else 0
        rows.insert(
            at,
            {
                "section_id": section_id,
                "heading": headings.get(section_id, section_id),
                "origin": "canon",
                "skipped": True,
                "chapter": chapters.get(section_id) or "",
                "parent": parents.get(section_id) or "",
                "level": levels.get(section_id, "section"),
            },
        )
    return {"campaign": campaign, "sections": rows}


def _plan_for(request: ClusterRequest):
    """Re-derive the plan from the payload and the graph. Never the client's.

    Collisions, id minting and drops are recomputed; the payload is untrusted.
    """
    from backend.campaign.cluster import plan_cluster
    from backend.campaign.homebrew import LABELS

    with read_only_session() as session:
        found = {c.slug: c for c in store.read_campaigns(session)}
        campaign = found.get(request.campaign)
        if campaign is None:
            raise HTTPException(status_code=404, detail=f"no campaign {request.campaign!r}")
        aliases = store.canon_aliases(session, campaign.books)
        rows = [
            dict(r)
            for r in session.run(
                "MATCH (e:Entity {plane:'campaign', campaign:$c}) "
                "RETURN e.id AS id, e.kind AS kind, labels(e) AS labels",
                {"c": request.campaign},
            )
        ]
        # `existing` keeps `:PC`: a generation naming a PC must be caught as a
        # reuse, not CREATEd against the id uniqueness constraint.
        existing = frozenset(r["id"] for r in rows)
        # `existing_kinds` excludes PCs, which would otherwise classify as LORE;
        # `_kind_of` falls back to "NPC" for them, the safer guess.
        existing_kinds = {
            r["id"]: LABELS.get(r["kind"] or "", "LORE")
            for r in rows if "PC" not in r["labels"]
        }
    # Reused-endpoint kinds are passed as a parameter so `plan_cluster` stays
    # pure (no shared module state across requests).
    return plan_cluster(
        reused_kinds=existing_kinds,
        campaign=request.campaign,
        elements=request.elements,
        edges=request.edges,
        # The generation itself is a node, the target of most declared edges.
        root_name=request.title,
        root_kind=request.kind,
        accept_reversed=frozenset(request.accept_reversed or ()),
        canon_aliases=aliases,
        approved=None if request.approved is None else frozenset(request.approved),
        existing_ids=existing,
        resolutions=request.resolutions,
    )


def guard(http: Request, campaign: str) -> str:
    """Refuse a write to a table this reader does not own. Returns the owner.

    Every mutating route here must call it (`test_every_write_route_is_guarded`).
    An unowned campaign is claimed by the first identified writer. On the open
    deployment nobody is identified, so it does nothing.
    """
    from backend.campaign import ownership

    reader = auth.reader_of(http)
    def ask(tx) -> tuple[bool, bool, str]:
        return (access.may_write(tx, slug=campaign, reader=reader),
                access.may_claim(tx, slug=campaign, reader=reader),
                ownership.owner_of(tx, campaign))

    refused = HTTPException(status_code=403, detail=f"{campaign!r} belongs to another reader")
    with neo4j_session() as session:
        allowed, claimable, owner = session.execute_read(ask)
        if not allowed:
            raise refused
        if claimable:
            won, owner = session.execute_write(
                lambda tx: access.claim(tx, slug=campaign, reader=reader))
            if not won:
                raise refused  # lost a claim race: another reader committed first
    return owner


def may_touch(http: Request, campaign: str) -> None:
    """Refuse a read-shaped probe of a table this reader may not write to.

    `guard` without the claim: dry runs leak names (collisions, aliases), so they
    need the same ownership rule, but must never claim a typo'd or unclaimed slug.
    """
    reader = auth.reader_of(http)
    with read_only_session() as session:
        allowed = access.may_write(session, slug=campaign, reader=reader)
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail=f"{campaign!r} belongs to another reader",
        )


#: What a player is told when a DM-only surface refuses them. Callers pass
#: their own reason so the message explains the refusal they actually hit.
WHY_DM_ONLY = (
    "that is your DM's to see. What your table has been shown is on the log "
    "and on the entity and scene pages."
)

#: What an identified reader who sits at and runs NO table is told on a
#: campaign-less Lab surface; "check the log" would be wrong for them.
WHY_NO_TABLE = (
    "the assistant answers a DM, and owning a table is what makes someone "
    "a DM. Create a campaign, and book-only chat opens up."
)


def dm_only(http: Request, campaign: str, why: str = WHY_DM_ONLY) -> None:
    """Refuse a surface that has not been taught to keep a secret.

    The assistant reads the whole book with no revealed-only path, so it is
    closed to players, not filtered: a model told to keep a secret already has
    it. Lift only once generation is seeded from `player.visible_ids`.

    No campaign is not no gate: an empty campaign passes only for a reader who
    runs a table (`roles.runs_a_table`) or on the open deployment. A brand-new
    DM with no table is refused on purpose (`WHY_NO_TABLE`); the fix is a
    table, not a wider gate. A seated player gets the caller's `why`; a reader
    seated nowhere gets `WHY_NO_TABLE`.
    """
    from backend.campaign import roles

    who = auth.reader_of(http)
    if not campaign:
        if not auth.gated():
            return
        with read_only_session() as session:
            if roles.runs_a_table(session, reader=who):
                return
            detail = why if roles.tables_for(session, reader=who) else WHY_NO_TABLE
        raise HTTPException(status_code=403, detail=detail)
    with read_only_session() as session:
        if not access.is_dm_chair(session, slug=campaign, reader=who):
            raise HTTPException(status_code=403, detail=why)


@router.post("/plan-cluster")
def plan_cluster_route(http: Request, request: ClusterRequest) -> dict:
    """What storing this WOULD do. Writes nothing.

    The card's dry run on every edit; `/store-cluster` applies. `may_touch`, not
    `guard`: no auto-claim from a dry run.
    """
    may_touch(http, request.campaign)
    return _plan_for(request).as_dict()


@router.post("/store-cluster")
def store_cluster(http: Request, request: ClusterRequest) -> dict:
    """Write an approved cluster. One transaction, or nothing."""
    guard(http, request.campaign)
    plan = _plan_for(request)
    if not plan.storable:
        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    f"{len(plan.collisions)} name(s) already exist in this "
                    "campaign's book. Choose what each one means before storing."
                ),
                "collisions": plan.as_dict()["collisions"],
            },
        )

    _resolved, bad = homebrew.cited_sections(
        [*request.from_canon, *request.from_yours], request.sources
    )
    if bad:
        raise HTTPException(
            status_code=400,
            detail=f"{len(bad)} citation(s) point at nothing that was shown: {bad[:3]}",
        )
    if request.anchor:
        with read_only_session() as session:
            found = session.run(
                "MATCH (s:Section {id:$id, plane:'canon'}) RETURN count(s) AS c",
                {"id": request.anchor},
            ).single()["c"]
        if not found:
            raise HTTPException(
                status_code=400, detail=f"anchor {request.anchor!r} is not a canon section"
            )

    try:
        with neo4j_session() as session:
            return session.execute_write(
                lambda tx: homebrew.write_cluster(
                    tx,
                    plan=plan,
                    kind=request.kind,
                    title=request.title,
                    body=request.body,
                    generated_body=request.generated_body or request.body,
                    from_canon=request.from_canon,
                    from_yours=request.from_yours,
                    invented=request.invented,
                    from_context=request.from_context,
                    sources=request.sources,
                    manifest={"elements": request.elements, "edges": request.edges},
                    anchor=request.anchor,
                    model=request.model,
                )
            )
    except homebrew.AlreadyStored as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except store.ChainCorrupted as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("storing a cluster failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.delete("/store-cluster")
def delete_cluster_route(
    http: Request, campaign: str, entity_id: str, cascade: bool = False
) -> dict:
    """Remove a cluster, refusing by default while its elements would orphan."""
    guard(http, campaign)
    try:
        with neo4j_session() as session:
            return session.execute_write(
                lambda tx: homebrew.delete_cluster(
                    tx, slug=campaign, entity_id=entity_id, cascade=cascade
                )
            )
    except homebrew.ClusterHasElements as exc:
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc), "elements": list(exc.members)},
        ) from exc


@router.post("/store")
def store_generation(http: Request, request: StoreRequest) -> dict:
    """Write an approved generation. One transaction, or nothing."""
    guard(http, request.campaign)
    if not request.from_canon and not request.invented:
        raise HTTPException(
            status_code=400,
            detail=(
                "a generation with neither a canon list nor an invented list has "
                "no provenance at all; nothing was stored"
            ),
        )

    with read_only_session() as session:
        known = {c.slug for c in store.read_campaigns(session)}
        if request.campaign not in known:
            raise HTTPException(status_code=404, detail=f"no campaign {request.campaign!r}")
        if request.anchor:
            found = session.run(
                "MATCH (s:Section {id:$id, plane:'canon'}) RETURN count(s) AS c",
                {"id": request.anchor},
            ).single()["c"]
            if not found:
                raise HTTPException(
                    status_code=400,
                    detail=f"anchor {request.anchor!r} is not a canon section",
                )

    _resolved, bad = homebrew.cited_sections(
        [*request.from_canon, *request.from_yours], request.sources
    )
    if bad:
        raise HTTPException(
            status_code=400,
            detail=(
                f"{len(bad)} citation(s) point at nothing that was shown: {bad[:3]}. "
                "A citation that resolves to no passage is a number, not a pointer."
            ),
        )

    try:
        with neo4j_session() as session:
            stored = session.execute_write(
                lambda tx: homebrew.write(
                    tx,
                    slug=request.campaign,
                    kind=request.kind,
                    title=request.title,
                    body=request.body,
                    generated_body=request.generated_body or request.body,
                    from_canon=request.from_canon,
                    from_yours=request.from_yours,
                    invented=request.invented,
                    from_context=request.from_context,
                    sources=request.sources,
                    anchor=request.anchor,
                    model=request.model,
                )
            )
    except homebrew.AlreadyStored as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except store.ChainCorrupted as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - surfaced, not swallowed
        logger.exception("storing homebrew failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return stored.as_dict()


@router.delete("/store")
def delete_generation(http: Request, campaign: str, entity_id: str) -> dict:
    """Remove a stored generation, splicing the running order shut."""
    guard(http, campaign)
    with neo4j_session() as session:
        return session.execute_write(
            lambda tx: homebrew.delete(tx, slug=campaign, entity_id=entity_id)
        )


class ExpandRequest(StoreRequest):
    """Prose for something the campaign already holds.

    `title` is ignored: the entity's own name is authoritative.
    """

    entity_id: str

    @field_validator("kind")
    @classmethod
    def _askable(cls, value: str) -> str:
        # Same name as the parent's so it REPLACES it (Pydantic would run a
        # differently named one beside it). Wider: `SHAPES` covers every kind
        # the generator can flesh out, including cluster-minted ones.
        if value not in SHAPES:
            raise ValueError(
                f"unknown kind {value!r}; expected one of {sorted(SHAPES)}"
            )
        return value


@router.get("/elements")
def elements(http: Request, campaign: str, unwritten: bool = False) -> dict:
    """What this campaign has made, and which of it is still a stub.

    How a DM picks work back up; `unwritten` narrows to stubs with no prose.
    Excludes `:PC`: a player's character is not material the DM owes.
    """
    # DM only: it names every invented NPC, place and quest, met or not.
    dm_only(http, campaign,
            "that list names everyone your DM has written, including people "
            "you have not met.")
    with read_only_session() as session:
        rows = [
            dict(r)
            for r in session.run(
                """
                MATCH (e:Entity {plane:'campaign', campaign:$c})
                WHERE NOT e:PC
                OPTIONAL MATCH (s:Section {expands:e.id})
                OPTIONAL MATCH (root:Section {id:e.cluster})
                RETURN e.id AS entity_id, e.name AS name, e.kind AS kind,
                       e.role AS role, root.heading AS introduced_in,
                       s.id AS own_section
                ORDER BY e.name
                """,
                {"c": campaign},
            )
        ]
    if unwritten:
        rows = [r for r in rows if not r["own_section"]]
    return {
        "campaign": campaign,
        "elements": rows,
        "unwritten": sum(1 for r in rows if not r["own_section"]),
    }


class DraftRequest(BaseModel):
    campaign: str
    entity_id: str
    model: str = ""
    #: Anything to respect that is in no book (e.g. what happened at the table).
    note: str = ""


@router.get("/section")
def read_section(http: Request, section_id: str,
                 campaign: str | None = None) -> dict:
    """The prose of one section, canon or campaign, for a person to read.

    Canon is readable by anyone; a campaign section only from its own campaign,
    and another campaign's is "not found", not refused.
    """
    # Gated via `player.section_for`, as `/entity` is: tokens reach every endpoint.
    dm_query = """
            MATCH (s:Section {id:$id})
            WHERE s.plane = 'canon' OR s.campaign = $campaign
            OPTIONAL MATCH (c:Chapter)-[:HAS_SECTION]->(s)
            OPTIONAL MATCH (s)-[:DERIVED_FROM]->(cited:Section)
            // WHAT THIS SECTION IS ABOUT, so a reader can tell the subject
            // apart from the company it keeps. Captain Saltmarrow's own write-
            // up listed her under "Connected", so her name appeared three
            // times on one screen -- as the heading, underlined in her own
            // prose, and again as something she is connected to.
            OPTIONAL MATCH (s)-[:DESCRIBES]->(subject:Entity)
            OPTIONAL MATCH (m:Mention)-[:IN_SECTION]->(s)
            OPTIONAL MATCH (m)-[:REFERS_TO]->(named:Entity)
            OPTIONAL MATCH (named)-[edge]->(far:Entity)
            // BOTH ENDS HAVE TO BE IN THIS SECTION. Reading `The Corsair
            // Ambush`, "Connected" listed `Revel's End contains Stables` and
            // two more of the same -- true of Revel's End, which the prose
            // mentions in passing, and nothing to do with the scene. One end
            // here is a second-order fact about somewhere else; both ends here
            // is a fact about what is happening in this section.
            WHERE (far.plane = 'canon' OR far.campaign = $campaign)
              AND (far)<-[:REFERS_TO]-(:Mention)-[:IN_SECTION]->(s)
              // A REJECTED GUESS IS GONE, not dimmed. The DM has read it and
              // said no; showing it faintly is showing it.
              AND coalesce(edge.status,'') <> 'rejected'
            RETURN s.id AS section_id, s.heading AS heading, s.text AS text,
                   subject.id AS describes,
                   s.plane AS plane, s.kind AS kind, s.invented AS invented,
                   s.from_canon AS from_canon, s.from_yours AS from_yours,
                   s.from_context AS from_context,
                   s.edited AS edited, c.slug AS chapter,
                   collect(DISTINCT cited.heading) AS cites,
                   // THE NAMES THIS PROSE ACTUALLY USES, from the mention
                   // triangle rather than from matching strings in the reader.
                   // The graph is the authority on which entity a word refers
                   // to; a client scanning for names of its own would disagree
                   // with retrieval the first time two things shared one.
                   //
                   // `display_name` OR `surface`: canon mentions carry the
                   // first, homebrew writers the second. One fact under two
                   // property names, which is worth knowing and not worth a
                   // migration in the middle of a feature.
                   collect(DISTINCT {
                     entity_id: named.id, name: named.name, kind: named.kind,
                     plane: named.plane,
                     surface: coalesce(m.display_name, m.surface, named.name)
                   }) AS mentions,
                   // ONE HOP OUT, for reference while reading. Everything this
                   // section names is already underlined in the prose; this is
                   // what those things are CONNECTED to, which the prose does
                   // not say and the graph does. A DM reading a scene wants
                   // "what else is this touching" without leaving it.
                   collect(DISTINCT {
                     from: named.name, from_id: named.id,
                     rel: type(edge), to: far.name,
                     to_id: far.id, plane: far.plane, status: edge.status
                   }) AS connections
            """
    with read_only_session() as session:
        row = player.section_for(
            session, slug=campaign or "", reader=auth.reader_of(http),
            section_id=section_id, dm_query=dm_query,
            dm_params={"id": section_id, "campaign": campaign})
    if row is None:
        raise HTTPException(status_code=404, detail=f"no section {section_id!r} here")

    found = dict(row)
    for field in ("invented", "from_canon", "from_yours", "from_context"):
        raw = found.get(field)
        # Stored as JSON; canon sections have none.
        found[field] = json.loads(raw) if raw else []
    found["cites"] = [c for c in found["cites"] if c]
    found["mentions"] = [m for m in found["mentions"] if m.get("entity_id")]
    found["connections"] = [
        c for c in found["connections"] if c.get("rel") and c.get("to")
    ]
    return found


@router.post("/draft-expansion")
async def draft_expansion(http: Request, request: DraftRequest) -> dict:
    """Write a draft for something the campaign already holds. Stores nothing.

    The stub's own record (kind, role, introducing scene) is the context.
    Separate from `/lab/generate`, which mints; this describes an existing thing.
    Gated by `may_touch`, not `guard`: it spends the DM's key on a specific
    entity, but must not let a drafter auto-claim an unclaimed slug.
    """
    may_touch(http, request.campaign)
    from backend.agents import canon_context, generator
    from backend.canon.retrieval import CanonRetriever
    from backend.core.config import settings

    with read_only_session() as session:
        row = session.run(
            """
            MATCH (e:Entity {plane:'campaign', id:$id, campaign:$c})
            OPTIONAL MATCH (root:Section {id:e.cluster})
            OPTIONAL MATCH (own:Section {expands:e.id})
            RETURN e.name AS name, e.kind AS kind, e.role AS role,
                   root.heading AS introduced_in, root.text AS scene,
                   own.id AS own_section
            """,
            {"id": request.entity_id, "c": request.campaign},
        ).single()
        if row is None:
            raise HTTPException(status_code=404, detail=f"no {request.entity_id!r} here")
        element = dict(row)
        found = {c.slug: c for c in store.read_campaigns(session)}
        campaign = found.get(request.campaign)

    if element["own_section"]:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{element['name']} already has a write-up. Delete it first if "
                "you want a new one."
            ),
        )

    book = (campaign.books[0] if campaign and campaign.books else "cos")
    retriever = CanonRetriever(book=book, campaign=request.campaign)
    retrieval = retriever.retrieve(element["name"])

    told = [f"{element['name']} is {element['role'] or 'something this table made'}"]
    if element["introduced_in"]:
        told.append(f"introduced in {element['introduced_in']}")
    if element["scene"]:
        told.append(f"which reads: {element['scene'][:400]}")
    if request.note.strip():
        told.append(request.note.strip())

    model = request.model or settings.openai_model
    drafted = await generator.generate(
        _client(),
        kind=element["kind"] or "lore",
        subject=element["name"],
        retrieval=retrieval,
        depth=canon_context.Depth(),
        model=model,
        context=generator.GenerationContext(
            entities=(element["name"],), note=". ".join(told) + "."
        ),
    )
    # Same `place_it` refinement the chat card gets.
    anchor, chapters = canon_context.suggest_anchor(retrieval)
    try:
        anchor = await canon_context.place_it(
            _client(), subject=element["name"],
            body=str(drafted.as_dict().get("body") or ""),
            shown=canon_context.sources(retrieval), model=model,
        ) or anchor
    except Exception:  # noqa: BLE001 -- a better anchor is not worth a 500
        logger.exception("could not place the expansion in the running order")
    return drafted.as_dict() | {
        "model": model,
        # Routes the card's Store to `/expand`, never the minting path.
        "expands": request.entity_id,
        "anchor": anchor,
        "relevant_chapters": list(chapters),
    }


def _client():
    from openai import AsyncOpenAI

    from backend.core.config import settings

    return AsyncOpenAI(api_key=settings.openai_api_key)


@router.post("/expand")
def expand_element(http: Request, request: ExpandRequest) -> dict:
    """Write prose for an existing element. Creates no entity."""
    guard(http, request.campaign)
    _resolved, bad = homebrew.cited_sections(
        [*request.from_canon, *request.from_yours], request.sources
    )
    if bad:
        raise HTTPException(
            status_code=400,
            detail=f"{len(bad)} citation(s) point at nothing that was shown: {bad[:3]}",
        )
    try:
        with neo4j_session() as session:
            stored = session.execute_write(
                lambda tx: homebrew.expand(
                    tx,
                    slug=request.campaign,
                    entity_id=request.entity_id,
                    body=request.body,
                    generated_body=request.generated_body or request.body,
                    from_canon=request.from_canon,
                    from_yours=request.from_yours,
                    invented=request.invented,
                    from_context=request.from_context,
                    sources=request.sources,
                    anchor=request.anchor,
                    model=request.model,
                )
            )
    except homebrew.NotStored as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except homebrew.AlreadyExpanded as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return stored.as_dict()


@router.get("/entity")
def read_entity(http: Request, entity_id: str,
                campaign: str | None = None) -> dict:
    """What the graph holds about one thing, for a reader who clicked its name.

    Both planes: canon is open, campaign material only to its own campaign.
    `named_in` uses the same mention triangle as the highlights, so they agree.
    """
    # The visibility choke point: tokens reach every endpoint, so screens alone
    # gate nothing. `player/reader.py` runs this DM query for a DM and a
    # reveal-anchored query for a player.
    dm_query = """
            MATCH (e:Entity {id:$id})
            WHERE e.plane = 'canon' OR e.campaign = $campaign
            OPTIONAL MATCH (own:Section {expands:e.id})
            OPTIONAL MATCH (e)<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(sec:Section)
            WHERE sec.plane = 'canon' OR sec.campaign = $campaign
            RETURN e.id AS entity_id, e.name AS name, e.kind AS kind,
                   e.plane AS plane, e.role AS role, e.invented AS invented,
                   labels(e) AS labels, own.id AS own_section,
                   e.named_by_book AS named_by_book,
                   collect(DISTINCT {
                     section_id: sec.id, heading: sec.heading, plane: sec.plane,
                     // The TEXT and the offsets, so the card can quote what
                     // each place actually says rather than only naming it.
                     text: sec.text, offsets: m.offsets
                   }) AS named_in,
                   // WHAT IT IS CONNECTED TO, for the profile's rail. The card
                   // never needed these -- it answers "who is this again" -- but
                   // a profile is where a DM grooms an entity's relationships,
                   // and forty edges scattered across the sections that mention
                   // it is not somewhere anyone can groom.
                   //
                   // `status` TRAVELS. A guessed edge renders dim and says so;
                   // laundering one into a tidy strip would make the profile the
                   // one screen that presents an extractor's guess as a fact.
                   [(e)-[r]->(far:Entity)
                     WHERE NOT type(r) IN $plumbing
                       AND (far.plane = 'canon' OR far.campaign = $campaign)
                     | {dir: 'out', rel: type(r), status: r.status,
                        other: far.name, other_id: far.id,
                        other_labels: labels(far), other_plane: far.plane}]
                   +
                   [(e)<-[r]-(near:Entity)
                     WHERE NOT type(r) IN $plumbing
                       AND (near.plane = 'canon' OR near.campaign = $campaign)
                     | {dir: 'in', rel: type(r), status: r.status,
                        other: near.name, other_id: near.id,
                        other_labels: labels(near), other_plane: near.plane}]
                   AS connections
            """
    dm_params = {
        "id": entity_id, "campaign": campaign,
        # Structural edges, not world facts a DM curates.
        "plumbing": access.PLUMBING,
    }
    with read_only_session() as session:
        row = player.entity_for(
            session, slug=campaign or "", reader=auth.reader_of(http),
            entity_id=entity_id, dm_query=dm_query, dm_params=dm_params)
    if row is None:
        raise HTTPException(status_code=404, detail=f"no entity {entity_id!r} here")
    # Shaped in `campaign/reader.py` so the rules are testable without HTTP.
    return reader.entity_card(row)


class RoleRequest(BaseModel):
    campaign: str
    entity_id: str
    role: str


@router.post("/role")
def set_role(http: Request, request: RoleRequest) -> dict:
    """Change the one line a stub is made of."""
    guard(http, request.campaign)
    with neo4j_session() as session:
        try:
            return session.execute_write(
                lambda tx: homebrew.rename_role(
                    tx,
                    slug=request.campaign,
                    entity_id=request.entity_id,
                    role=request.role,
                )
            )
        except homebrew.NotStored as refused:
            raise HTTPException(status_code=404, detail=str(refused)) from refused


class RejectRequest(BaseModel):
    campaign: str
    source: str
    rel_type: str
    target: str


@router.post("/reject-edge")
def reject_edge(http: Request, request: RejectRequest) -> dict:
    """Say no to a guess, so it stays said.

    Deleting a proposed edge only lasts until the next read-back re-proposes it;
    a rejection persists.
    """
    guard(http, request.campaign)
    with neo4j_session() as session:
        return session.execute_write(
            lambda tx: homebrew.reject_edge(
                tx, slug=request.campaign, source=request.source,
                rel_type=request.rel_type, target=request.target,
            )
        )


class DeriveRequest(BaseModel):
    campaign: str
    section_id: str
    model: str | None = None


@router.post("/derive-edges")
async def derive_edges(http: Request, request: DeriveRequest) -> dict:
    """Read a stored section back and propose the relationships in it.

    Run after a write, not inside one: a model call must not hold a transaction.
    Asks only for relationships between names the mention scan resolved (unlike
    `annotate`, which is element-first). Writes `proposed` edges, dimmed apart
    from the DM's own assertions.
    """
    guard(http, request.campaign)
    from openai import AsyncOpenAI

    from backend.agents import generator
    from backend.campaign.homebrew import SCANNED
    from backend.graph.schema import IN_SECTION, REFERS_TO

    with read_only_session() as session:
        row = session.run(
            "MATCH (s:Section {id:$id, plane:'campaign', campaign:$c}) "
            "RETURN s.text AS text",
            {"id": request.section_id, "c": request.campaign},
        ).single()
        if row is None:
            raise HTTPException(404, f"no section {request.section_id!r} here")
        body = row["text"] or ""
        # Scanned names only, as the closed set the answer may use: narrows the
        # question and makes out-of-scope edges impossible.
        names = tuple(
            r["name"]
            for r in session.run(
                f"""
                MATCH (m:Mention)-[:{IN_SECTION}]->(:Section {{id:$s}})
                WHERE m.{SCANNED} = true
                MATCH (m)-[:{REFERS_TO}]->(e:Entity)
                RETURN DISTINCT e.name AS name ORDER BY e.name
                """,
                {"s": request.section_id},
            )
        )
    if not body.strip():
        return {"written": 0, "dropped": {}, "note": "nothing written yet to read"}

    model = request.model or settings.openai_model
    # `read_back` itself refuses fewer than two names.
    edges, error = await generator.read_back(
        AsyncOpenAI(api_key=settings.openai_api_key),
        body=body,
        names=names,
        model=model,
    )
    if error:
        raise HTTPException(502, f"could not read it back: {error}")

    with neo4j_session() as session:
        return session.execute_write(
            lambda tx: homebrew.derive_edges(
                tx, slug=request.campaign, section_id=request.section_id, edges=edges
            )
        )



class NestRequest(BaseModel):
    campaign: str
    section_id: str
    #: What it now sits inside. Empty puts it at the top level.
    parent: str = ""


@router.post("/nest")
def nest(http: Request, request: NestRequest) -> dict:
    """Put a section INSIDE another, or take it out of one.

    Sequence is untouched (`/move` reorders; this re-parents). Checked against
    the ontology and refused in a sentence, since it reaches a person.
    """
    guard(http, request.campaign)
    with neo4j_session() as session:
        rows = {
            dict(r)["id"]: dict(r)
            for r in session.run(
                "MATCH (s:Section) WHERE s.id IN $ids "
                "RETURN s.id AS id, s.kind AS kind, s.depth AS depth, "
                "s.plane AS plane",
                {"ids": [request.section_id, request.parent] if request.parent
                        else [request.section_id]},
            )
        }
        child = rows.get(request.section_id)
        if child is None:
            raise HTTPException(404, f"no section {request.section_id!r}")
        if request.parent:
            parent = rows.get(request.parent)
            if parent is None:
                raise HTTPException(404, f"no section {request.parent!r}")
            refusal = ontology.refuse(
                ontology.level_of(parent["kind"] or "", parent["depth"]),
                ontology.level_of(child["kind"] or "", child["depth"]),
            )
            if refusal:
                raise HTTPException(422, refusal)
        try:
            return session.execute_write(
                lambda tx: store.set_parent(
                    tx, request.campaign, request.section_id, request.parent
                )
            )
        except ValueError as refused:
            raise HTTPException(404, str(refused)) from refused


class RescanRequest(BaseModel):
    campaign: str


@router.post("/rescan")
def rescan_campaign(http: Request, request: RescanRequest) -> dict:
    """Read every stored section's prose again, for this campaign.

    For prose that predates write-time scanning, or after a book's `global_names`
    grows. Idempotent: `rescan` reconciles rather than appends.
    """
    guard(http, request.campaign)
    with neo4j_session() as session:
        sections = [
            r["id"]
            for r in session.run(
                "MATCH (:Campaign {slug:$c})-[:HAS_SECTION]->(s:Section) "
                "RETURN s.id AS id ORDER BY s.id",
                {"c": request.campaign},
            )
        ]
        totals = {"sections": len(sections), "scanned": 0, "dropped": 0}
        for section_id in sections:
            result = session.execute_write(
                lambda tx, s=section_id: homebrew.rescan(
                    tx, slug=request.campaign, section_id=s
                )
            )
            totals["scanned"] += result["scanned"]
            totals["dropped"] += result["dropped"]
    return totals


class EditRequest(BaseModel):
    campaign: str
    section_id: str
    body: str


@router.post("/edit")
def edit_section(http: Request, request: EditRequest) -> dict:
    """Rewrite the prose of something this campaign already stored.

    Refuses anything not this campaign's, including the book, with a 404 so
    existence elsewhere isn't disclosed.
    """
    guard(http, request.campaign)
    with neo4j_session() as session:
        try:
            return session.execute_write(
                lambda tx: homebrew.edit(
                    tx,
                    slug=request.campaign,
                    section_id=request.section_id,
                    body=request.body,
                )
            )
        except homebrew.NotEditable as refused:
            raise HTTPException(status_code=404, detail=str(refused)) from refused


@router.post("/skip")
def skip(http: Request, request: OrderRequest) -> dict:
    """Cut a section from the running order, RECORDING that it was cut."""
    guard(http, request.campaign)
    with neo4j_session() as session:
        def run(tx):
            links, start = store.read_chain(tx, request.campaign)
            in_chain = frozenset(walk(links, start, bound=len(links) + 2).order)
            if request.section_id not in in_chain:
                return {"changed": 0, "noop": "already out of the running order"}
            plan = remove_plan(links, start, request.section_id)
            result = store.apply_rewire(
                tx, request.campaign, plan, in_chain - {request.section_id}
            )
            store.mark_skipped(tx, request.campaign, request.section_id)
            return result

        return session.execute_write(run)


@router.post("/unskip")
def unskip(http: Request, request: OrderRequest) -> dict:
    """Put a cut section back at its BOOK position, not at the end.

    Same rule as reconciliation: with no DM opinion, the book's position wins.
    """
    guard(http, request.campaign)
    with read_only_session() as session:
        found = {c.slug: c for c in store.read_campaigns(session)}
        campaign = found.get(request.campaign)
        spine = (
            [s for b in campaign.books for s in store.spine_order(session, b)]
            if campaign
            else []
        )

    with neo4j_session() as session:
        def run(tx):
            links, start = store.read_chain(tx, request.campaign)
            in_chain = frozenset(walk(links, start, bound=len(links) + 2).order)
            after = position_for(spine, in_chain, request.section_id)
            from backend.campaign.chain import insert_plan

            plan = insert_plan(links, start, request.section_id, after)
            result = store.apply_rewire(
                tx, request.campaign, plan, in_chain | {request.section_id}
            )
            store.clear_skipped(tx, request.campaign, request.section_id)
            return result

        return session.execute_write(run)


@router.post("/move")
def move(http: Request, request: OrderRequest) -> dict:
    """Put a section somewhere else in the running order."""
    guard(http, request.campaign)
    with neo4j_session() as session:
        def run(tx):
            links, start = store.read_chain(tx, request.campaign)
            in_chain = frozenset(walk(links, start, bound=len(links) + 2).order)
            plan = move_plan(links, start, request.section_id, request.after)
            if plan.noop:
                return {"changed": 0, "noop": plan.noop}
            return store.apply_rewire(tx, request.campaign, plan, in_chain)

        try:
            return session.execute_write(run)
        except store.ChainCorrupted as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
