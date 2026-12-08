"""Read the canon graph, and log every question asked of it.

Three tools (where is this, what is here, tell me about this), no Cypher passthrough.
Every call appends a JSON line to `data/query-log.jsonl`; a miss records why it missed.
Invariants: names resolve only through `aliases.resolve_name` (exact on `normalized`,
no fuzzy matching); `accepted` and `proposed` stay separate lists; an unclassified place
reports rung `None`; evidence passages are derived from section text (`passage.py`).
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from backend.campaign.model import REJECTED
from backend.canon.aliases import resolve_name
from backend.canon.gazetteer import load_gazetteer
from backend.canon.ids import ACCEPTED, CANON_PLANE
from backend.canon.passage import derive_passage
from backend.canon.write_types import LOCATION_SUBTYPE_LABELS
from backend.graph.schema import ARTIFACT_LABEL, NAMED_BY_BOOK

logger = logging.getLogger(__name__)

#: Gitignored under `data/`. Appended to, never rewritten.
DEFAULT_LOG_PATH = Path("data/query-log.jsonl")

#: The book's index. Used ONLY to tell two kinds of miss apart, never to match.
DEFAULT_GAZETTEER_PATH = Path("data/gazetteer/curse-of-strahd.json")

#: No `:Alias` answers to this name, and the book's index does not know it either.
NAME_NOT_IN_GRAPH = "name_not_in_graph"

#: The entity is here; the relationship is not. The miss worth hand-authoring,
#: so it is diagnosed first.
NO_SUCH_RELATIONSHIP = "no_such_relationship"

#: The book's index knows this name; its chapter has not been extracted.
CHAPTER_NOT_EXTRACTED = "chapter_not_extracted"

#: `LOCATED_IN` points entity -> place, `CONTAINS` place -> entity: read both.
LOCATED_IN = "LOCATED_IN"
CONTAINS = "CONTAINS"

#: `:Entity` is on every node here and says nothing; the rest is the type.
_ENTITY_LABEL = "Entity"


class GazetteerLike(Protocol):
    """The one method this module needs off a gazetteer."""

    def lookup(self, name: str) -> Any: ...


def write_log_record(path: Path, record: dict) -> None:
    """Append one JSON line. Never raises: failing a mid-session lookup is worse."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.warning("canon query log unwritable at %s: %s", path, exc)


def rung_of(labels: list[str]) -> str | None:
    """The place's rung, or `None` when unclassified (never a guessed default).

    At most one rung is present; `sorted` only keeps a corrupted double deterministic.
    """
    rungs = sorted(set(labels) & LOCATION_SUBTYPE_LABELS)
    return rungs[0] if rungs else None


def type_labels(labels: list[str]) -> list[str]:
    """What the node is, sorted, minus `:Entity`. A list: a disputed type wears two."""
    return sorted(label for label in labels if label != _ENTITY_LABEL)


def split_by_status(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Accepted rows, then everything else.

    `conflicted` and status-less rows land in proposed: trust is never the default.
    """
    accepted = [row for row in rows if row.get("status") == ACCEPTED]
    proposed = [row for row in rows if row.get("status") != ACCEPTED]
    return accepted, proposed


# -- the queries ------------------------------------------------------------
#
# Written out in full so every MATCH is visibly free of fuzzy matching.
# EVERY EDGE READ FILTERS `r.plane`, not just its end nodes: a campaign edge between
# two canon entities must never read as canon. Equality, not coalesce: a plane-less
# edge fails closed. Labels are never interpolated beyond this module's constants.

SUBJECTS = f"""
MATCH (n:Entity {{plane:$plane}}) WHERE n.id IN $ids
RETURN n.id AS id, n.name AS name, labels(n) AS labels, n.status AS node_status,
       n.{NAMED_BY_BOOK} AS named_by_book
ORDER BY n.id
"""

#: Both directions of the spatial pair, from the entity's end.
PLACEMENTS = f"""
MATCH (n:Entity {{plane:$plane}})-[r:{LOCATED_IN}]->(p:Entity {{plane:$plane}})
WHERE n.id IN $ids AND r.plane = $plane
RETURN n.name AS entity, '{LOCATED_IN}' AS relationship,
       p.id AS place_id, p.name AS place, labels(p) AS place_labels, r.status AS status
UNION
MATCH (p:Entity {{plane:$plane}})-[r:{CONTAINS}]->(n:Entity {{plane:$plane}})
WHERE n.id IN $ids AND r.plane = $plane
RETURN n.name AS entity, '{CONTAINS}' AS relationship,
       p.id AS place_id, p.name AS place, labels(p) AS place_labels, r.status AS status
"""

#: Where the book discusses the thing, read off mentions (an entity has no one chapter).
PASSAGES = """
MATCH (n:Entity {plane:$plane})<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(s:Section)
WHERE n.id IN $ids
MATCH (c:Chapter)-[:HAS_SECTION]->(s)
WHERE $book_slug IS NULL OR (:Book {slug:$book_slug})-[:HAS_CHAPTER]->(c)
RETURN DISTINCT c.slug AS chapter, c.index AS chapter_index, c.title AS chapter_title,
       s.heading AS section, s.index AS section_index, s.key AS section_key
ORDER BY chapter_index, section_index
"""

#: The mirror of `PLACEMENTS`, read from the place's end.
OCCUPANTS = f"""
MATCH (p:Entity {{plane:$plane}})-[r:{CONTAINS}]->(x:Entity {{plane:$plane}})
WHERE p.id IN $ids AND r.plane = $plane
RETURN x.id AS id, x.name AS name, labels(x) AS labels,
       '{CONTAINS}' AS relationship, r.status AS status
UNION
MATCH (x:Entity {{plane:$plane}})-[r:{LOCATED_IN}]->(p:Entity {{plane:$plane}})
WHERE p.id IN $ids AND r.plane = $plane
RETURN x.id AS id, x.name AS name, labels(x) AS labels,
       '{LOCATED_IN}' AS relationship, r.status AS status
"""

#: Sections that DESCRIBE this place, and the other entities they mention.
DESCRIBING_SECTIONS = """
MATCH (s:Section)-[:DESCRIBES]->(p:Entity {plane:$plane})
WHERE p.id IN $ids
MATCH (c:Chapter)-[:HAS_SECTION]->(s)
OPTIONAL MATCH (s)<-[:IN_SECTION]-(:Mention)-[:REFERS_TO]->(o:Entity {plane:$plane})
WHERE NOT o.id IN $ids
RETURN c.slug AS chapter, c.index AS chapter_index, s.heading AS section,
       s.index AS section_index, s.key AS section_key,
       [name IN collect(DISTINCT o.name) WHERE name IS NOT NULL] AS also_mentions
ORDER BY chapter_index, section_index
"""

#: Every edge attached to the entity, both directions.
#: A REJECTED EDGE IS NEVER READ: excluded in the query, or it would surface as proposed.
EDGES = f"""
MATCH (n:Entity {{plane:$plane}})-[r]->(o:Entity {{plane:$plane}})
WHERE n.id IN $ids AND r.plane = $plane AND coalesce(r.status,'') <> '{REJECTED}'
RETURN n.name AS entity, 'out' AS direction, type(r) AS relationship,
       o.id AS other_id, o.name AS other, labels(o) AS other_labels, r.status AS status,
       r.evidence_check AS evidence_check
UNION
MATCH (o:Entity {{plane:$plane}})-[r]->(n:Entity {{plane:$plane}})
WHERE n.id IN $ids AND r.plane = $plane AND coalesce(r.status,'') <> '{REJECTED}'
RETURN n.name AS entity, 'in' AS direction, type(r) AS relationship,
       o.id AS other_id, o.name AS other, labels(o) AS other_labels, r.status AS status,
       r.evidence_check AS evidence_check
"""

#: Each mention with its evidence. The passage is DERIVED from `s.text` and
#: `m.offsets[0]`; the section text is consumed in `lookup` and never reaches a caller.
#: ONE ROW PER MENTION: the `WITH` collects a mention's several `USES_ALIAS` spellings
#: (`[]` when none) instead of repeating the row per alias.
MENTIONS = """
MATCH (n:Entity {plane:$plane})<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(s:Section)
WHERE n.id IN $ids
MATCH (c:Chapter)-[:HAS_SECTION]->(s)
OPTIONAL MATCH (m)-[:USES_ALIAS]->(a:Alias)
WITH n, m, c, s, collect(DISTINCT a.name) AS aliases
RETURN n.id AS entity_id, m.id AS mention_id, c.slug AS chapter, c.index AS chapter_index,
       // THE SECTION'S OWN ID, so no caller has to rebuild one out of the
       // chapter and the index. `graph_tools.passages` did, as
       // `f"cos:{chapter}#{index}"` -- correct for one book and a fabricated
       // id for the other, naming a section that does not exist.
       s.id AS section_id,
       s.heading AS section, s.index AS section_index, s.key AS section_key,
       aliases AS aliases, s.text AS section_text, m.offsets[0] AS offset,
       m.occurrences AS occurrences
ORDER BY chapter_index, section_index, mention_id
"""

#: Which of these entities the book names in one sentence, projected from mentions.
#: FOR A READER, NOT FOR THE MODEL: co-occurrence is not a relationship.
#: Both ends must be in the working set; `a.id < b.id` draws each pair once.
TOGETHER = """
MATCH (a:Entity {plane:$plane})<-[:REFERS_TO]-(m:Mention)
      -[:CO_OCCURS_WITH]->(b:Entity {plane:$plane})
WHERE a.id IN $ids AND b.id IN $ids AND a.id < b.id
RETURN a.name AS source, b.name AS target, count(DISTINCT m) AS sentences
ORDER BY sentences DESC, source, target
"""

#: Which chapters the graph holds, read off `:Chapter`.
CHAPTERS = """
MATCH (c:Chapter {plane:$plane}) RETURN c.slug AS slug ORDER BY c.index
"""


class CanonLookup:
    """Three read-only questions against the canon plane, all of them logged."""

    def __init__(
        self,
        log_path: Path | str = DEFAULT_LOG_PATH,
        gazetteer: GazetteerLike | None = None,
        gazetteer_path: Path | str = DEFAULT_GAZETTEER_PATH,
    ) -> None:
        self.log_path = Path(log_path)
        self.gazetteer = gazetteer if gazetteer is not None else _load(gazetteer_path)

    # -- the three tools ---------------------------------------------------

    def where_is(self, name: str) -> dict:
        """Where the book puts this entity, and where to read about it.

        `found` tracks the placement, not the passages: unplaced is a miss worth logging.
        """
        with self._session() as session:
            ids, entities = self._resolve(session, name)
            rows = self._run(session, PLACEMENTS, ids)
            placements = [
                {
                    "entity": row["entity"],
                    "relationship": row["relationship"],
                    "place_id": row["place_id"],
                    "place": row["place"],
                    "place_labels": type_labels(row["place_labels"]),
                    "place_rung": rung_of(row["place_labels"]),
                    "status": row["status"],
                }
                for row in rows
            ]
            passages = self._run(session, PASSAGES, ids)
            return self._finish(
                session,
                tool="where_is",
                args={"name": name},
                subject_key="entities",
                subjects=entities,
                rows=placements,
                extra={"passages": passages},
                extra_counts={"passages": len(passages)},
            )

    def whats_here(self, place: str) -> dict:
        """What the book puts in or under this place, and what else it says.

        Occupants are edges with a trust level; sections are document structure, so neither.
        """
        with self._session() as session:
            ids, places = self._resolve(session, place)
            rows = self._run(session, OCCUPANTS, ids)
            occupants = [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "labels": type_labels(row["labels"]),
                    "rung": rung_of(row["labels"]),
                    "relationship": row["relationship"],
                    "status": row["status"],
                }
                for row in rows
            ]
            sections = self._run(session, DESCRIBING_SECTIONS, ids)
            return self._finish(
                session,
                tool="whats_here",
                args={"place": place},
                subject_key="places",
                subjects=places,
                rows=occupants,
                extra={"sections": sections},
                extra_counts={"sections": len(sections)},
            )

    def lookup(self, name: str) -> dict:
        """The entity itself: labels, rung, mentions with evidence, and edges.

        `found` is the entity, not the edges: a node with nothing attached is a thin hit.
        """
        with self._session() as session:
            ids, entities = self._resolve(session, name)
            rows = self._run(session, EDGES, ids)
            edges = [
                {
                    "entity": row["entity"],
                    "direction": row["direction"],
                    "relationship": row["relationship"],
                    "other_id": row["other_id"],
                    "other": row["other"],
                    "other_labels": type_labels(row["other_labels"]),
                    "other_rung": rung_of(row["other_labels"]),
                    "status": row["status"],
                }
                for row in rows
            ]
            mentions = [self._mention(row) for row in self._run(session, MENTIONS, ids)]
            return self._finish(
                session,
                tool="lookup",
                args={"name": name},
                subject_key="entities",
                subjects=entities,
                rows=edges,
                found=bool(entities),
                extra={"mentions": mentions},
                extra_counts={"mentions": len(mentions)},
            )

    # -- the machinery ---------------------------------------------------

    @staticmethod
    def _mention(row: dict) -> dict:
        """One mention row, with its passage derived and its section text dropped.

        `pop` so section text cannot survive into the result and a missing key fails
        loudly. Not `offset or 0`: a first-word mention has a real offset of 0.
        """
        row = dict(row)
        text = row.pop("section_text") or ""
        offset = row.pop("offset")
        row["evidence"] = derive_passage(text, offset if offset is not None else 0)
        # `collect` gives no order guarantee.
        row["aliases"] = sorted(row["aliases"])
        return row

    def _session(self):
        """A session per call. No pooling of our own, no cache of answers."""
        from backend.core.database import neo4j_session

        return neo4j_session()

    def _resolve(self, session, name: str) -> tuple[list[str], list[dict]]:
        """Ids and descriptors for every entity that answers to `name`.

        One `resolve_name` call, no fallback tier. A list, never a best guess: one name
        can mean several things the book distinguishes.
        """
        ids = resolve_name(session, name, plane=CANON_PLANE)
        if not ids:
            return [], []
        return ids, [
            {
                "id": row["id"],
                "name": row["name"],
                "labels": type_labels(row["labels"]),
                "rung": rung_of(row["labels"]),
                "artifact": ARTIFACT_LABEL in row["labels"],
                "node_status": row["node_status"],
                # True unless the node says false; see `schema.NAMED_BY_BOOK`.
                "named_by_book": row["named_by_book"] is not False,
            }
            for row in self._rows(session, SUBJECTS, {"ids": ids})
        ]

    def _rows(self, session, query: str, params: dict | None = None) -> list[dict]:
        # `book_slug: None` means every book: the entity id already names its book,
        # and book scoping is the retriever's concern.
        merged = {"plane": CANON_PLANE, "book_slug": None, **(params or {})}
        return [dict(record) for record in session.run(query, merged)]

    def _run(self, session, query: str, ids: list[str]) -> list[dict]:
        """Run a query for the resolved subjects, or nothing if there are none."""
        return self._rows(session, query, {"ids": ids}) if ids else []

    def _finish(
        self,
        session,
        *,
        tool: str,
        args: dict,
        subject_key: str,
        subjects: list[dict],
        rows: list[dict],
        found: bool | None = None,
        extra: dict | None = None,
        extra_counts: dict | None = None,
    ) -> dict:
        """Assemble the answer, diagnose an empty one, and log the call."""
        accepted, proposed = split_by_status(rows)
        hit = bool(rows) if found is None else found
        result: dict = {
            "tool": tool,
            "query": next(iter(args.values())),
            "found": hit,
            subject_key: subjects,
            "accepted": accepted,
            "proposed": proposed,
            "count": len(rows),
            "miss_reason": None,
            "miss_detail": "",
            "chapters_in_graph": [],
            **(extra or {}),
        }
        if not hit:
            chapters = [row["slug"] for row in self._rows(session, CHAPTERS)]
            reason, detail = self._diagnose(result["query"], subjects, chapters)
            result["miss_reason"] = reason
            result["miss_detail"] = detail
            result["chapters_in_graph"] = chapters
        self._log(tool, args, result, extra_counts or {})
        return result

    def _diagnose(
        self, name: str, subjects: list[dict], chapters: list[str]
    ) -> tuple[str, str]:
        """Why the answer was empty. A held name with no edge is checked first, never masked."""
        if subjects:
            kinds = ", ".join(sorted({":".join(s["labels"]) or "Entity" for s in subjects}))
            return (
                NO_SUCH_RELATIONSHIP,
                f"{len(subjects)} canon node(s) answer to {name!r} ({kinds}), "
                "none with an edge of the kind asked for",
            )
        entry = self.gazetteer.lookup(name) if self.gazetteer else None
        if entry is not None:
            return (
                CHAPTER_NOT_EXTRACTED,
                f"the book's index knows {entry.name!r} ({entry.entity_type}); "
                f"the graph holds {len(chapters)} chapter(s)",
            )
        return (
            NAME_NOT_IN_GRAPH,
            f"no :Alias in the canon plane answers to {name!r}, "
            "and the book's index does not know it either",
        )

    def _log(self, tool: str, args: dict, result: dict, extra_counts: dict) -> None:
        """One line per call. Misses carry their reason; extra counts travel on hits too."""
        record: dict = {
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            "tool": tool,
            "args": args,
            "found": result["found"],
            "resolved": len(result.get("entities", result.get("places", []))),
            "results": result["count"],
            "accepted": len(result["accepted"]),
            "proposed": len(result["proposed"]),
            **extra_counts,
        }
        if not result["found"]:
            record["miss_reason"] = result["miss_reason"]
            record["miss_detail"] = result["miss_detail"]
            record["chapters_in_graph"] = result["chapters_in_graph"]
        write_log_record(self.log_path, record)


def _load(path: Path | str) -> GazetteerLike | None:
    """The book's index if on disk, else None (normal: `data/` is gitignored)."""
    try:
        return load_gazetteer(path)
    except (OSError, ValueError, KeyError) as exc:
        logger.info("canon gazetteer unavailable at %s: %s", path, exc)
        return None
