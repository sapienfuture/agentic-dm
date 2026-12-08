"""The canon graph's vocabulary, read from the graph and told to the model.

Without it an empty `expand` result is unreadable (no `OWNS` edge, or no notion of
ownership?), and generated Cypher would invent labels. Read from the graph, never
hardcoded, so it cannot disagree with the corpus. `_RELATIONSHIPS` matches the same
entity-to-entity shape as `lookup.EDGES`, so mention plumbing is never advertised.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.canon.lookup import CANON_PLANE, type_labels

#: Every type label in use; `type_labels` strips them, so no second rule here.
_LABELS = """
MATCH (n:Entity {plane:$plane}) UNWIND labels(n) AS label
RETURN DISTINCT label AS label
"""

#: Relationship types between entities, with their accepted (structure-derived)
#: counts: a type with none may never be stated as fact.
_RELATIONSHIPS = """
MATCH (:Entity {plane:$plane})-[r]->(:Entity {plane:$plane})
RETURN type(r) AS rel,
       sum(CASE WHEN r.status = 'accepted' THEN 1 ELSE 0 END) AS accepted
"""


@dataclass(frozen=True)
class Ontology:
    """The vocabulary, split by trust.

    A relationship type the book's structure produced (`derived`) is a fact; one only
    an extractor produced (`guessed`) is a lead. Listing them together would mislead.
    """

    entity_types: tuple[str, ...] = ()
    derived: tuple[str, ...] = ()
    guessed: tuple[str, ...] = ()

    def render(self) -> str:
        """The block the model reads. Empty string when the graph holds nothing.

        An empty vocabulary would read as a positive claim that there are no types.
        """
        if not self.entity_types:
            return ""

        lines = [
            "THE CANON GRAPH's vocabulary. This is all of it -- a kind of thing "
            "not named here is not in the graph, so do not ask for one.",
            "",
            f"Entity types: {', '.join(self.entity_types)}",
        ]
        if self.derived:
            lines.append(
                "Relationships derived from the book's own structure, and "
                f"reliable: {', '.join(self.derived)}"
            )
        if self.guessed:
            lines.append(
                "Relationships an extractor guessed. About a third are wrong; "
                "offer one as a lead to check, never as fact: "
                f"{', '.join(self.guessed)}"
            )
        lines += [
            "",
            # The point of the block: it makes an empty result readable.
            "A relationship type listed here that does not appear in an "
            "entity's results means the graph records none of that kind FOR "
            "THAT ENTITY -- which is a fact about the entity, not a gap in the "
            "graph. Every relationship returned also carries its own "
            "accepted/proposed status; trust that over this summary.",
        ]
        return "\n".join(lines)


def read(session, plane: str = CANON_PLANE) -> Ontology:
    """Ask the graph what it holds.

    Not cached: ~50ms against a multi-second model call, and a stale vocabulary is the
    expensive failure.
    """
    labels = [record["label"] for record in session.run(_LABELS, {"plane": plane})]
    rows = [dict(record) for record in session.run(_RELATIONSHIPS, {"plane": plane})]
    return Ontology(
        entity_types=tuple(type_labels(labels)),
        derived=tuple(sorted(r["rel"] for r in rows if r["accepted"])),
        guessed=tuple(sorted(r["rel"] for r in rows if not r["accepted"])),
    )
