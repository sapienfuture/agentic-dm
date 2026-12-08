"""What a declared cluster WOULD write, decided without touching Neo4j.

`plan_write`'s discipline for one generation's manifest: every rejection counted and
named, nothing coerced, refuse rather than guess. Pure (a test pins it): the card calls
it on every edit. Edges are type-checked by `constraints.report_edges`, the same check
canon runs; their instability is fine here because a person ticks every edge. Both
endpoints must be in the cluster: cross-plane edges are dropped and counted.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from backend.campaign.homebrew import LABELS, slugify
from backend.campaign.model import mint_id
from backend.canon.aliases import normalize
from backend.canon.constraints import report_edges
from backend.canon.models import CandidateEdge, CandidateNode


@dataclass(frozen=True)
class PlannedElement:
    """One thing a cluster declares, with the id it would be given."""

    name: str
    kind: str
    role: str
    entity_id: str
    from_canon: tuple[dict, ...] = ()
    invented: tuple[str, ...] = ()
    #: A same-named canon entity; makes the plan unstorable until resolved.
    collides_with: str = ""


#: What a DM may say about a name that already exists in the book.
_RESOLUTIONS = ("link", "rename")


@dataclass(frozen=True)
class Collision:
    """A declared element sharing a name with something in the drawn book.

    Never resolved automatically: minting a second node leaves two answers to one
    name, and folding in rewrites the book's NPC; either is a guess about identity.
    """

    name: str
    element_kind: str
    canon_id: str
    #: `link` uses the canon entity and mints nothing; `rename` gives the element a
    #: new name. No "mint anyway": `Alias.name` is globally unique.
    choices: tuple[str, ...] = _RESOLUTIONS


@dataclass(frozen=True)
class ClusterPlan:
    """Exactly what a store would write, and everything it would not."""

    campaign: str
    elements: tuple[PlannedElement, ...] = ()
    collisions: tuple[Collision, ...] = ()
    #: `(name, canon_id)` for elements the DM linked to the book's own: not a drop,
    #: the scene genuinely involves that entity.
    links: tuple[tuple[str, str], ...] = ()
    #: `(name, entity_id)` already in this campaign: nothing minted, still endpoints.
    reused: tuple[tuple[str, str], ...] = ()
    #: Reason -> count, never a bare total.
    dropped: dict = field(default_factory=dict)
    #: Type-checked relationships `(source, target, rel_type)` by name.
    edges: tuple[tuple[str, str, str], ...] = ()
    #: Declared relationships thrown away, by reason; the count the card prints.
    edges_dropped: dict = field(default_factory=dict)
    #: Backwards relationships, held in the legal direction and offered, not applied:
    #: flipping one silently would invent a fact.
    edges_reversible: tuple[tuple[str, str, str], ...] = ()

    @property
    def storable(self) -> bool:
        """False while any collision is unresolved. A plan is not a write."""
        return not self.collisions

    def as_dict(self) -> dict:
        return {
            "campaign": self.campaign,
            "elements": [
                {
                    "name": e.name,
                    "kind": e.kind,
                    "role": e.role,
                    "entity_id": e.entity_id,
                    "from_canon": list(e.from_canon),
                    "invented": list(e.invented),
                    "collides_with": e.collides_with,
                }
                for e in self.elements
            ],
            "collisions": [
                {
                    "name": c.name,
                    "kind": c.element_kind,
                    "canon_id": c.canon_id,
                    "choices": list(c.choices),
                }
                for c in self.collisions
            ],
            "links": [{"name": n, "canon_id": c} for n, c in self.links],
            "reused": [{"name": n, "entity_id": e} for n, e in self.reused],
            "dropped": dict(self.dropped),
            "edges": [
                {"source": s, "target": t, "rel_type": r} for s, t, r in self.edges
            ],
            "edges_dropped": dict(self.edges_dropped),
            # The server's key travels: JS `toLowerCase` and `casefold` can differ.
            "edges_reversible": [
                {"source": s, "target": t, "rel_type": r, "key": edge_key(s, t, r)}
                for s, t, r in self.edges_reversible
            ],
            "storable": self.storable,
        }


def plan_cluster(
    *,
    campaign: str,
    elements,
    edges=(),
    root_name: str = "",
    root_kind: str = "",
    accept_reversed: frozenset[str] = frozenset(),
    canon_aliases: frozenset[tuple[str, str]] = frozenset(),
    approved: frozenset[str] | None = None,
    existing_ids: frozenset[str] = frozenset(),
    resolutions: dict[str, str] | None = None,
    #: Kinds of what the campaign already holds, by id, read by the caller.
    reused_kinds: Mapping[str, str] | None = None,
) -> ClusterPlan:
    """Turn a declared manifest into the exact write it implies.

    `approved` is the subset of element NAMES the DM kept; None means all of
    them, which is the state a freshly generated card is in. `resolutions` maps
    a colliding name to the choice a DM made about it.

    `root_name`/`root_kind` are the generation itself, the node most edges point at.

    Order is fixed: reject unapproved, drop unusable, mint ids, then scan collisions,
    so nothing about to be dropped is reported as a collision.
    """
    approved_names = None if approved is None else {n.casefold() for n in approved}
    chosen = {k.casefold(): v for k, v in (resolutions or {}).items()}
    by_normalized = dict(canon_aliases)

    dropped: dict[str, int] = {}

    def drop(reason: str) -> None:
        dropped[reason] = dropped.get(reason, 0) + 1

    planned: list[PlannedElement] = []
    collisions: list[Collision] = []
    links: list[tuple[str, str]] = []
    reused: list[tuple[str, str]] = []
    minted: set[str] = set()
    # The root's id, so an element sharing its name cannot hit the uniqueness
    # constraint in `write_cluster` and abort the transaction.
    root_id = mint_id(campaign, slugify(root_name)) if root_name else ""

    for element in elements:
        name = str(element.get("name") or "").strip()
        kind = str(element.get("kind") or "").strip().lower()
        if approved_names is not None and name.casefold() not in approved_names:
            drop("rejected by the DM")
            continue

        slug = slugify(name)
        if not slug:
            # Punctuation alone has no id; don't invent one.
            drop("name slugifies to nothing")
            continue

        entity_id = mint_id(campaign, slug)
        if entity_id == root_id:
            drop("this is the generation itself, not something it contains")
            continue
        if entity_id in existing_ids:
            # Reused, not dropped: nothing minted, but it stays an edge endpoint
            # (like `link` for a canon collision).
            reused.append((name, entity_id))
            continue
        if entity_id in minted:
            drop("two elements mint the same id")
            continue

        canon_id = by_normalized.get(normalize(name), "")
        choice = chosen.get(name.casefold(), "")
        # An unrecognised choice leaves the collision standing: a typo must not
        # become a decision.
        if canon_id and choice not in _RESOLUTIONS:
            collisions.append(Collision(name=name, element_kind=kind, canon_id=canon_id))
        elif canon_id and choice == "link":
            # Recorded, not dropped: a mention will point AT the canon node, which
            # itself is never touched.
            links.append((name, canon_id))
            continue

        minted.add(entity_id)
        planned.append(
            PlannedElement(
                name=name,
                kind=kind,
                role=str(element.get("role") or "").strip(),
                entity_id=entity_id,
                from_canon=tuple(element.get("from_canon") or ()),
                invented=tuple(element.get("invented") or ()),
                collides_with=canon_id,
            )
        )

    kept_edges, edges_dropped, reversible = _plan_edges(
        edges, planned, root_name, root_kind, accept_reversed, reused,
        reused_kinds,
    )
    return ClusterPlan(
        campaign=campaign,
        elements=tuple(planned),
        collisions=tuple(collisions),
        links=tuple(links),
        reused=tuple(reused),
        dropped=dropped,
        edges=kept_edges,
        edges_dropped=edges_dropped,
        edges_reversible=reversible,
    )


def _kind_of(entity_id: str, kinds: Mapping[str, str] | None) -> str:
    """What a reused endpoint is, from the caller's graph read; absent means NPC.

    A parameter, never module state, so `plan_cluster` stays pure.
    """
    return (kinds or {}).get(entity_id, "NPC")


def edge_key(source: str, target: str, rel_type: str) -> str:
    """How a reversed edge is named when a DM accepts one. Folded, so the key
    the card sends back cannot miss on capitalisation the model chose."""
    return f"{source.casefold()}|{target.casefold()}|{rel_type.upper()}"


def _plan_edges(
    edges,
    planned: list[PlannedElement],
    root_name: str,
    root_kind: str,
    accept_reversed: frozenset[str] = frozenset(),
    reused: list[tuple[str, str]] | None = None,
    reused_kinds: Mapping[str, str] | None = None,
) -> tuple[tuple[tuple[str, str, str], ...], dict, tuple[tuple[str, str, str], ...]]:
    """Which declared relationships are writable. `(kept, dropped_by_reason)`.

    Same `RELATIONSHIP_DOMAIN_RANGE` check as canon, no laxer table for homebrew.
    Endpoints match by folded name against minted, reused and root nodes; others are
    cross-plane and dropped. A rejected element takes its edges with it. A backwards
    edge is offered, never flipped: `A SEEKS B` and its reverse are different claims.
    """
    dropped: dict[str, int] = {}

    def drop(reason: str) -> None:
        dropped[reason] = dropped.get(reason, 0) + 1

    nodes = [
        CandidateNode(name=e.name, entity_type=LABELS.get(e.kind, "LORE"))
        for e in planned
    ]
    # Reused things are endpoints too, typed by what they already are.
    for name, entity_id in reused or ():
        nodes.append(
            CandidateNode(name=name, entity_type=_kind_of(entity_id, reused_kinds))
        )
    if root_name:
        nodes.append(
            CandidateNode(name=root_name, entity_type=LABELS.get(root_kind, "LORE"))
        )
    known = {node.name.casefold() for node in nodes}

    candidates: list[CandidateEdge] = []
    for edge in edges or ():
        source = str(edge.get("source") or "").strip()
        target = str(edge.get("target") or "").strip()
        if source.casefold() not in known or target.casefold() not in known:
            drop("an endpoint is not in this cluster")
            continue
        candidates.append(
            CandidateEdge(
                source_name=source,
                target_name=target,
                rel_type=str(edge.get("rel_type") or "").strip().upper(),
            )
        )

    report = report_edges(nodes, candidates)
    bad = {violation.edge_index for violation in report.violations}
    reversible: list[tuple[str, str, str]] = []
    accepted: list[tuple[str, str, str]] = []
    for violation in report.violations:
        if violation.reversal_would_pass:
            edge = candidates[violation.edge_index]
            turned = (edge.target_name, edge.source_name, edge.rel_type)
            (accepted if edge_key(*turned) in accept_reversed else reversible).append(
                turned
            )
            continue
        # Named by reason, not lumped: a type miss is a fixable prompt problem.
        drop(f"{violation.rel_type}: {violation.reason}")

    kept = tuple(
        [
            (edge.source_name, edge.target_name, edge.rel_type)
            for index, edge in enumerate(candidates)
            if index not in bad
        ]
        + accepted
    )
    return kept, dropped, tuple(reversible)
