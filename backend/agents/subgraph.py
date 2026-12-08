"""What a conversation is holding: nodes, edges and passages, with provenance.

The transcript is not the memory: what carries across turns is what the
conversation is ABOUT, as graph entities with ids, so a pronoun needs no resolver.
Not a token cache (passage prose must be re-sent anyway); a continuity design.
Eviction is required: this is the only bound on a long campaign's working set.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace

#: How something got here. Ordered by how much a reader should trust it.
SEEDED = "seeded"  # deterministic retrieval resolved a name in the question
EXPANDED = "expanded"  # the graph agent went and fetched it
NAMED = "named"  # an answer actually used it

#: Characters per token for the default estimator; it only has to be stable.
_CHARS_PER_TOKEN = 4


def _estimate(text: str) -> int:
    return max(1, len(text) // _CHARS_PER_TOKEN)


@dataclass(frozen=True)
class Held:
    """One entity the conversation is holding.

    `turn` is when it was last touched, not when it arrived: a field, so eviction
    and rendering agree on which is older.
    """

    id: str
    name: str
    labels: tuple[str, ...] = ()
    how: str = SEEDED
    turn: int = 0

    @property
    def line(self) -> str:
        kinds = "/".join(self.labels) if self.labels else "?"
        return f"{self.name} ({kinds})"


@dataclass(frozen=True)
class HeldEdge:
    """One relationship, carrying the status it had in the graph.

    `status` travels so a proposed edge (a guess) never reads as a fact. Nothing
    in this module may drop it.
    """

    source: str
    rel_type: str
    target: str
    status: str
    how: str = SEEDED
    turn: int = 0

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.source, self.rel_type, self.target)

    @property
    def line(self) -> str:
        return f"{self.source} -{self.rel_type}-> {self.target}"


@dataclass
class Subgraph:
    """The conversation's working view of the canon graph.

    Mutable because it is the conversation's state.
    """

    nodes: dict[str, Held] = field(default_factory=dict)
    edges: dict[tuple[str, str, str], HeldEdge] = field(default_factory=dict)
    #: Section ids already read, and on which turn. The text is not held; retrieval
    #: re-sends it, and a copy would duplicate the prose.
    passages: dict[str, int] = field(default_factory=dict)
    turn: int = 0

    # -- building ----------------------------------------------------------

    def touch_node(
        self, id: str, name: str, labels: Iterable[str] = (), how: str = SEEDED
    ) -> None:
        """Add an entity, or bring an existing one forward to this turn.

        An entity already held keeps its original `how`, so evidence is never
        overstated or demoted.
        """
        existing = self.nodes.get(id)
        if existing is None:
            self.nodes[id] = Held(id, name, tuple(labels), how, self.turn)
        else:
            self.nodes[id] = replace(existing, turn=self.turn)

    def touch_edge(
        self, source: str, rel_type: str, target: str, status: str, how: str = SEEDED
    ) -> None:
        edge = HeldEdge(source, rel_type, target, status, how, self.turn)
        existing = self.edges.get(edge.key)
        self.edges[edge.key] = (
            edge if existing is None else replace(existing, turn=self.turn)
        )

    def touch_passage(self, section_id: str) -> None:
        self.passages[section_id] = self.turn

    def already_read(self, section_id: str) -> bool:
        """Has this conversation seen this section before?

        Not used to skip sending it (the model has no memory), but to mark
        ground already covered.
        """
        return section_id in self.passages

    # -- what a follow-up resolves through ---------------------------------

    def subjects(self, limit: int = 4) -> list[Held]:
        """What the conversation is about, most recently touched first.

        What a question naming nothing resolves through. Ties broken by name for
        a stable order.
        """
        return sorted(self.nodes.values(), key=lambda h: (-h.turn, h.name))[:limit]

    # -- keeping it bounded ------------------------------------------------

    def begin_turn(self) -> int:
        """Start a turn. Returns how many stale name-drops were expired.

        A method so the expiry, defined by the new turn, cannot be forgotten.
        """
        self.turn += 1
        return self.expire()

    def expire(self) -> int:
        """Drop the name-drops the following turn did not pick up.

        `note_named` holds names an answer used as a bet on the next question;
        one turn of grace (named on N, gone on N+2). The most recent subject is
        never expired: an empty subgraph is total amnesia.
        """
        subject = self.subjects(limit=1)
        pinned = {subject[0].id} if subject else set()
        doomed = [
            held
            for held in self.nodes.values()
            if held.how == NAMED and held.turn < self.turn - 1 and held.id not in pinned
        ]
        return sum(self._drop_node(held) for held in doomed)

    def _drop_node(self, held: Held) -> int:
        """Remove an entity and the edges that mentioned it. Returns the count.

        An edge whose endpoint is gone would dangle, so the two go together.
        """
        del self.nodes[held.id]
        dropped = 1
        for key in [
            k for k, e in self.edges.items() if held.name in (e.source, e.target)
        ]:
            del self.edges[key]
            dropped += 1
        return dropped

    def _is_residue(self, item: Held | HeldEdge) -> bool:
        """A name an answer used, that nothing here explains.

        The weakest thing held: a bare name line that says nothing new.
        """
        return (
            isinstance(item, Held)
            and item.how == NAMED
            and not any(
                item.name in (e.source, e.target) for e in self.edges.values()
            )
        )

    def evict(self, budget: int, estimate: Callable[[str], int] = _estimate) -> int:
        """Drop the weakest items until the rendering fits `budget`.

        Returns how many were dropped. Residue first (edgeless name-drops: the
        structure is the valuable part), then oldest-touched. Pinned: anything
        touched this turn, and the most recent subject whatever the budget, since
        an empty subgraph is total amnesia. Evicted is not deleted: the graph agent
        can fetch it again.
        """
        dropped = 0
        while estimate(self.render()) > budget:
            subject = self.subjects(limit=1)
            pinned = {subject[0].id} if subject else set()
            stale = [
                held
                for held in self.nodes.values()
                if held.turn < self.turn and held.id not in pinned
            ] + [edge for edge in self.edges.values() if edge.turn < self.turn]
            if not stale:
                return dropped
            weakest = min(
                stale, key=lambda item: (0 if self._is_residue(item) else 1, item.turn)
            )
            if isinstance(weakest, Held):
                dropped += self._drop_node(weakest)
            else:
                del self.edges[weakest.key]
                dropped += 1
        return dropped

    def as_dict(self) -> dict:
        """The working set, for a reader rather than for the model.

        Carries `how` and `turn`, which `render` omits: a person watching needs
        to see how each thing got there.
        """
        return {
            "nodes": [
                {
                    "id": held.id,
                    "name": held.name,
                    "labels": list(held.labels),
                    "how": held.how,
                    "turn": held.turn,
                }
                for held in self.subjects(limit=len(self.nodes))
            ],
            "edges": [
                {
                    "source": edge.source,
                    "rel_type": edge.rel_type,
                    "target": edge.target,
                    "status": edge.status,
                    "how": edge.how,
                    "turn": edge.turn,
                }
                for edge in sorted(self.edges.values(), key=lambda e: e.key)
            ],
            "passages": len(self.passages),
            "turn": self.turn,
        }

    # -- what survives a restart -------------------------------------------

    def snapshot(self) -> dict:
        """The whole state, round-trippable. NOT `as_dict`.

        `as_dict` is a view (passages as a count); restoring from it would drop
        the read-passage set.
        """
        return {
            "nodes": [
                {"id": h.id, "name": h.name, "labels": list(h.labels),
                 "how": h.how, "turn": h.turn}
                for h in self.nodes.values()
            ],
            "edges": [
                {"source": e.source, "rel_type": e.rel_type, "target": e.target,
                 "status": e.status, "how": e.how, "turn": e.turn}
                for e in self.edges.values()
            ],
            "passages": dict(self.passages),
            "turn": self.turn,
        }

    @classmethod
    def restore(cls, payload: dict | None) -> Subgraph:
        """A subgraph from a `snapshot`, or an empty one.

        Tolerant of a partial payload from an older build: a missing field takes
        its default rather than losing the reader's thread.
        """
        found = cls()
        if not payload:
            return found
        for node in payload.get("nodes") or ():
            if not node.get("id"):
                continue
            found.nodes[node["id"]] = Held(
                id=node["id"], name=node.get("name", ""),
                labels=tuple(node.get("labels") or ()),
                how=node.get("how", SEEDED), turn=int(node.get("turn", 0)),
            )
        for edge in payload.get("edges") or ():
            if not (edge.get("source") and edge.get("target")):
                continue
            held = HeldEdge(
                source=edge["source"], rel_type=edge.get("rel_type", ""),
                target=edge["target"], status=edge.get("status", ""),
                how=edge.get("how", SEEDED), turn=int(edge.get("turn", 0)),
            )
            found.edges[held.key] = held
        found.passages = {
            k: int(v) for k, v in (payload.get("passages") or {}).items()
        }
        found.turn = int(payload.get("turn", 0))
        return found

    # -- what the model sees -----------------------------------------------

    def render(self, include_proposed: bool = True) -> str:
        """A compact summary. Empty string when the conversation holds nothing.

        `include_proposed` is applied here, not at seeding, so the subgraph keeps
        the guesses and the knob needs no re-fetch. Not the passages' prose
        (retrieval sends that). Edges split by status under the same headings as
        `canon_context`, so a guess never reads as a fact.
        """
        if not self.nodes:
            return ""

        lines = ["IN THIS CONVERSATION so far:"]
        lines += [f"  {held.line}" for held in self.subjects(limit=len(self.nodes))]

        derived = [e for e in self.edges.values() if e.status == "accepted"]
        guessed = (
            [e for e in self.edges.values() if e.status != "accepted"]
            if include_proposed
            else []
        )
        for heading, group in (
            ("  Established relationships:", derived),
            ("  Unverified relationships (about a third are wrong):", guessed),
        ):
            if group:
                lines.append(heading)
                lines += [f"    {edge.line}" for edge in sorted(group, key=lambda e: e.key)]
        return "\n".join(lines)


def seed(graph: Subgraph, retrieval) -> None:
    """Fold one turn's deterministic retrieval into the subgraph.

    A module function so `Subgraph` imports nothing. Only anchors become nodes,
    and edges only when there are anchors: text-path edges are incidental to a
    keyword guess and, pinned as current-turn, would evict the real subject.
    Direction is read as `canon_context._edge_line` reads it.
    """
    for anchor in retrieval.anchors:
        graph.touch_node(anchor.entity_id, anchor.name, anchor.labels, SEEDED)
    for passage in retrieval.passages:
        graph.touch_passage(passage.section_id)
    if not retrieval.anchors:
        return
    for edges, status in ((retrieval.accepted, "accepted"), (retrieval.proposed, "proposed")):
        for edge in edges:
            source = edge.get("entity", "?")
            target = edge.get("other", "?")
            if edge.get("direction") == "in":
                source, target = target, source
            graph.touch_edge(source, edge.get("relationship", "?"), target,
                             edge.get("status", status))


def note_named(graph: Subgraph, answer: str, resolver) -> None:
    """Record the entities an ANSWER named: the way in for a question that resolved nothing.

    Scans the answer with the same matcher retrieval uses on a question, so "it"
    in a follow-up has something to resolve through. `resolver` is injected so
    this stays testable without a database.
    """
    for entity_id, name, labels in resolver(answer):
        graph.touch_node(entity_id, name, labels, how=NAMED)
