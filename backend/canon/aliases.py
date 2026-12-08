"""The names a thing is called by, recorded rather than guessed.

One `:Alias` node per distinct surface form the book uses::

    (:Entity) <-[:ALIAS_OF]- (:Alias {name, normalized})
    (:Mention) -[:USES_ALIAS]-> (:Alias)

The canonical name is always an `:Alias` too, so lookup is ONE path. No fuzzy
matching of any kind: a variant is AUTHORED (in `seeds/location-subtypes.yaml`),
never inferred.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from backend.canon.assembler import slugify
from backend.canon.spine import fold_apostrophe, strip_soft_hyphens
from backend.canon.writer import CANON_PLANE
from backend.graph.schema import ALIAS_LABEL, ALIAS_OF


def normalize(name: str) -> str:
    """Lowercase, trimmed, U+2019 folded to `'`, U+00AD dropped. Nothing else.

    Not slug equality: that would collapse names differing by punctuation. An
    abbreviation's period is kept: `normalized` is STORED on every `:Alias`, so
    changing this rule invalidates the graph; caller spelling is the matcher's job.
    """
    folded = strip_soft_hyphens(fold_apostrophe(name))
    trimmed = folded.strip()
    return trimmed.lower()


@dataclass(frozen=True)
class WriteAlias:
    """One surface form, and the entity it names.

    `name` is GLOBAL (shared by every entity answering to it); `ALIAS_OF` is
    per-entity. No `chapter_slug`: no chapter owns what a thing is called.
    """

    entity_id: str
    name: str

    @property
    def normalized(self) -> str:
        return normalize(self.name)

    @property
    def properties(self) -> dict:
        """What lands on the node. `name` is the MERGE key, so it is not here.

        `display_name` restates it anyway: the caption rule has no exceptions.
        """
        return {"normalized": self.normalized, "display_name": self.name}


def _forms(name: str, authored: Sequence[str]) -> list[str]:
    """The canonical name first, then the authored forms, deduplicated.

    On the EXACT string: forms that normalize alike are still distinct surface
    forms for `USES_ALIAS`. Blank forms are dropped (nothing could match them).
    """
    seen: dict[str, None] = {}
    for form in (name, *authored):
        if form and form.strip():
            seen.setdefault(form, None)
    return list(seen)


def plan_aliases(
    entities: Iterable[tuple[str, str]],
    authored: Mapping[str, Sequence[str]] | None = None,
) -> list[WriteAlias]:
    """Every `(entity, surface form)` this chapter's write is responsible for.

    `authored` is keyed on the SLUG of a name, like the location rungs. Every
    entity gets at least its own name: the invariant lookup rests on. Sorted so
    diffs between runs show authoring changes only.
    """
    authored = authored or {}
    planned: list[WriteAlias] = []
    for entity_id, name in entities:
        forms = _forms(name, authored.get(slugify(name), ()))
        planned.extend(WriteAlias(entity_id=entity_id, name=form) for form in forms)
    return sorted(set(planned), key=lambda a: (a.entity_id, a.name))


#: Resolve a name to entities: THE read path. No `e.name` check (the canonical
#: name is an alias) and exact match on `normalized` only, no fuzzy matching.
RESOLVE_BY_NAME = """
MATCH (a:Alias {normalized:$normalized})-[:ALIAS_OF]->(e:Entity {plane:$plane})
RETURN DISTINCT e.id AS id
ORDER BY id
"""


def resolve_name(session, name: str, plane: str = "canon") -> list[str]:
    """The ids of every entity that answers to `name`. Empty if none does.

    A LIST, never a best guess: one name can denote two things the book distinguishes.
    """
    return [
        record["id"]
        for record in session.run(
            RESOLVE_BY_NAME, {"normalized": normalize(name), "plane": plane}
        )
    ]


#: The one statement that writes an alias. `normalized` and `display_name` follow from
#: `name`, so they are set every time. `a.plane` belongs to the node's first writer, so
#: a canon alias a campaign reuses stays canon and campaign delete's orphan sweep (by
#: `a.plane`) never takes it. Only canon fills a missing plane: aliases written before
#: this writer have none, and a campaign must not claim them. The edge carries the
#: writer's plane. A missing entity is counted short and raises below.
WRITE_ALIASES = f"""
UNWIND $rows AS row
MATCH (e:Entity {{id: row.entity_id}})
MERGE (a:{ALIAS_LABEL} {{name: row.name}})
ON CREATE SET a.plane = $plane
SET a.normalized = row.normalized,
    a.display_name = row.name,
    a.plane = CASE WHEN $plane = $canon THEN coalesce(a.plane, $plane) ELSE a.plane END
MERGE (a)-[r:{ALIAS_OF}]->(e)
SET r.plane = $plane
RETURN count(a) AS c
"""


def write_aliases(tx, aliases: Iterable[WriteAlias], *, plane: str) -> int:
    """Write each surface form and its `ALIAS_OF` edge, in one statement.

    The only place an `:Alias` node is created. Raises if any entity is missing:
    a silent MATCH miss would leave an entity unreachable by name.
    """
    rows = [
        {"entity_id": a.entity_id, "name": a.name, "normalized": a.normalized}
        for a in aliases
    ]
    if not rows:
        return 0
    params = {"rows": rows, "plane": plane, "canon": CANON_PLANE}
    written = tx.run(WRITE_ALIASES, params).single()["c"]
    if written != len(rows):
        found = {
            r["id"]
            for r in tx.run(
                "MATCH (e:Entity) WHERE e.id IN $ids RETURN e.id AS id",
                {"ids": [row["entity_id"] for row in rows]},
            )
        }
        missing = [(r["name"], r["entity_id"]) for r in rows if r["entity_id"] not in found]
        raise ValueError(f"alias endpoint missing: {missing!r}")
    return written
