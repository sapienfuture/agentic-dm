"""Mint the mentions a newly authored alias makes findable, and nothing else.

    uv run python -m backend.scripts.redeem_unnamed                 # plan
    uv run python -m backend.scripts.redeem_unnamed --apply
    uv run python -m backend.scripts.redeem_unnamed --entity cos:gunther-arasek

Does the half `sync_authored_aliases` defers to the next full write: mints the
mentions a new alias makes findable. Only ever adds (unlike `homebrew.rescan`), and
recomputes co-occurrence for every mention in each affected section. Passages wait
for the next full write. Default target: entities marked `named_by_book: false`.
"""

from __future__ import annotations

import argparse

from backend.canon.cooccurrence import plan_co_occurrences
from backend.canon.spine import (
    AliasUse,
    EntityNames,
    WriteMention,
    WriteSection,
    mention_id,
    scan_mentions,
)
from backend.canon.writer import CANON_PLANE
from backend.core.database import neo4j_session, read_only_session
from backend.graph.schema import NAMED_BY_BOOK

TARGETS = f"""
MATCH (e:Entity {{plane:$plane}})
WHERE ($ids = [] AND e.{NAMED_BY_BOOK} = false) OR e.id IN $ids
OPTIONAL MATCH (a:Alias)-[:ALIAS_OF]->(e)
RETURN e.id AS id, e.name AS name, collect(a.name) AS aliases
ORDER BY e.id
"""

SECTIONS = """
MATCH (c:Chapter)-[:HAS_SECTION]->(s:Section {plane:$plane})
RETURN c.slug AS chapter, s.id AS id, s.heading AS heading, s.text AS text,
       coalesce(s.index, 0) AS ix, coalesce(s.depth, 0) AS depth,
       coalesce(s.parent_index, -1) AS parent, coalesce(s.key, '') AS key
"""

#: MERGE, never CREATE: re-runs are idempotent and existing mentions untouched.
#: Every mention in a section, so recomputed co-occurrence covers the whole sentence.
SECTION_MENTIONS = """
MATCH (m:Mention {plane:$plane})-[:IN_SECTION]->(s:Section)
WHERE s.id IN $sections
MATCH (m)-[:REFERS_TO]->(e:Entity)
RETURN s.id AS section, m.id AS id, e.id AS entity, e.name AS entity_name,
       coalesce(m.offsets, []) AS offsets,
       coalesce(m.occurrences, 1) AS occurrences,
       coalesce(m.display_name, e.name) AS surface,
       coalesce(m.chapter_slug, '') AS chapter
"""

WRITE = """
MATCH (e:Entity {id:$entity}), (s:Section {id:$section})
MERGE (m:Mention {id:$id})
ON CREATE SET m.plane = $plane, m.chapter_slug = $chapter,
              m.occurrences = $occurrences, m.offsets = $offsets,
              m.display_name = $display_name
MERGE (m)-[:REFERS_TO]->(e)
MERGE (m)-[:IN_SECTION]->(s)
RETURN count(m) AS n
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entity", action="append", default=[],
                        help="Entity id to try. Repeatable. Defaults to every "
                             "entity marked as unnamed by the book.")
    parser.add_argument("--plane", default=CANON_PLANE)
    parser.add_argument("--apply", action="store_true",
                        help="Without this nothing is written.")
    args = parser.parse_args()

    with read_only_session() as session:
        targets = [
            EntityNames(id=r["id"], name=r["name"],
                        aliases=tuple(a for a in (r["aliases"] or []) if a))
            for r in session.run(TARGETS, {"plane": args.plane, "ids": args.entity})
        ]
        by_chapter: dict[str, list[WriteSection]] = {}
        for r in session.run(SECTIONS, {"plane": args.plane}):
            by_chapter.setdefault(r["chapter"], []).append(WriteSection(
                id=r["id"], chapter_slug=r["chapter"], heading=r["heading"] or "",
                index=r["ix"], depth=r["depth"], parent_index=r["parent"],
                text=r["text"] or "", key=r["key"] or ""))
        held = {r["id"] for r in session.run(
            "MATCH (m:Mention {plane:$plane}) RETURN m.id AS id",
            {"plane": args.plane})}

    print(f"{len(targets)} entities to try, across {len(by_chapter)} chapters")
    found: list[tuple[EntityNames, object]] = []
    for entity in targets:
        for chapter, sections in by_chapter.items():
            # `scan_mentions` applies `scannable_here`: chapter scope is kept.
            for mention in scan_mentions(sections, [entity], chapter_slug=chapter):
                if mention_id(entity.id, mention.section_id) not in held:
                    found.append((entity, mention))

    by_entity: dict[str, list] = {}
    for entity, mention in found:
        by_entity.setdefault(entity.name, []).append(mention)
    print(f"  {len(found)} mention(s) the book supports and the graph lacks, "
          f"for {len(by_entity)} entit(y/ies)\n")
    for name, mentions in sorted(by_entity.items()):
        spellings = sorted({m.uses[0].name for m in mentions if m.uses})
        print(f"  {name!r}: {len(mentions)} mention(s) as {spellings}")
        for m in mentions[:4]:
            print(f"      {m.section_heading!r}")

    if not args.apply:
        print("\n  Nothing was written. Re-run with --apply.")
        return 0

    written = 0
    with neo4j_session() as session:
        for entity, m in found:
            written += session.run(WRITE, {
                "entity": entity.id, "section": m.section_id, "id": m.id,
                "plane": args.plane, "chapter": m.chapter_slug,
                "occurrences": m.occurrences, "offsets": list(m.offsets),
                "display_name": m.uses[0].name if m.uses else entity.name,
            }).single()["n"]
    pairs = _recompute_co_occurrence(
        sorted({m.section_id for _, m in found}), by_chapter, args.plane)
    print(f"\n  wrote {written} mention(s), {pairs} co-occurrence pair(s). "
          "Run `mark_unnamed --apply` to clear the mark from anything that can "
          "now cite the book.")
    return 0


def _recompute_co_occurrence(section_ids, by_chapter, plane: str) -> int:
    """Redo sentence-level pairs from all mentions of each section that gained one."""
    from backend.canon.writer import _write_co_occurrence

    if not section_ids:
        return 0
    sections = {s.id: s for group in by_chapter.values() for s in group}
    wanted = [sections[sid] for sid in section_ids if sid in sections]

    with read_only_session() as session:
        rows = [dict(r) for r in session.run(
            SECTION_MENTIONS, {"plane": plane, "sections": section_ids})]
    mentions = [
        WriteMention(
            id=r["id"], entity_id=r["entity"], section_id=r["section"],
            chapter_slug=r["chapter"], occurrences=r["occurrences"],
            offsets=tuple(r["offsets"]), entity_name=r["entity_name"],
            section_heading=sections[r["section"]].heading if r["section"] in sections else "",
            uses=(AliasUse(name=r["surface"], occurrences=r["occurrences"]),),
        )
        for r in rows if r["section"] in sections
    ]
    planned = plan_co_occurrences(wanted, mentions)
    with neo4j_session() as session:
        for pair in planned:
            session.execute_write(lambda tx, p=pair: _write_co_occurrence(tx, p))
    return len(planned)


if __name__ == "__main__":
    raise SystemExit(main())
