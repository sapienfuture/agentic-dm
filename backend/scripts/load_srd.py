#!/usr/bin/env python3
"""Load the System Reference Document as the rules everybody may read.

    uv run python -m backend.scripts.load_srd --dry-run
    uv run python -m backend.scripts.load_srd --apply

The SRD's licence permits redistribution, so players may read it without the DM
revealing it; `reference: true` on its `:Book` (read by `player/reader.py`) and the
recorded `licence` say so. Owned books stay behind a token. No model runs:
`canon/srd.py` reads headings. Re-runs replace everything under `srd:` in one
transaction, and every write is bounded by that prefix, so no adventure is touched.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.canon.assembler import slugify
from backend.canon.srd import read
from backend.core.database import neo4j_session

PREFIX = "srd"
TITLE = "System Reference Document 5.1"

#: What makes it public, in the document's own words; recorded beside the mark.
LICENCE = "Open Gaming License v1.0a"
ATTRIBUTION = (
    "System Reference Document 5.1 Copyright 2023, Wizards of the Coast, LLC. "
    "Authors Mike Mearls, Jeremy Crawford, Chris Perkins, Rodney Thompson, "
    "Peter Lee, James Wyatt, Robert J. Schwalb, Bruce R. Cordell, "
    "Chris Sims, and Steve Townshend, based on original material by "
    "E. Gary Gygax and Dave Arneson."
)

CLEAR = """
MATCH (n) WHERE n.id STARTS WITH $prefix DETACH DELETE n
RETURN count(n) AS n
"""

CLEAR_BOOK = "MATCH (b:Book {slug:$slug}) DETACH DELETE b RETURN count(b) AS n"

BOOK = """
MERGE (b:Book {slug:$slug})
SET b.id = $slug, b.title = $title, b.display_name = $title,
    b.plane = 'canon',
    // THE MARK THAT MAKES IT PUBLIC, and the reason it is allowed.
    b.reference = true, b.licence = $licence, b.attribution = $attribution
RETURN b.slug AS slug
"""

CHAPTER = """
MATCH (b:Book {slug:$slug})
MERGE (c:Chapter {id:$id})
SET c.slug = $chapter, c.title = $title, c.index = $index, c.plane = 'canon'
MERGE (b)-[:HAS_CHAPTER]->(c)
RETURN c.id AS id
"""

#: Labels can't be Cypher parameters, so the kind is interpolated only after a
#: check against this tuple.
KINDS = ("SPELL", "ITEM", "MONSTER", "RULE")

#: One entry becomes a `:Section`, an `:Entity` and the `:Mention` joining them;
#: without the mention `player/retrieval.py` can't reach the passage.

ENTRY_PLAIN = """
MATCH (c:Chapter {id:$chapter_id})
CREATE (s:Section {
  id:$section_id, heading:$name, text:$text, plane:'canon',
  index:$index, chapter_slug:$chapter
})
MERGE (c)-[:HAS_SECTION]->(s)
CREATE (e:Entity:%s {id:$entity_id, name:$name, plane:'canon', kind:$kind,
                     status:'accepted'})
CREATE (m:Mention {id:$mention_id, plane:'canon', occurrences:1,
                   offsets:[0], display_name:$name, scanned:true})
CREATE (m)-[:REFERS_TO]->(e)
CREATE (m)-[:IN_SECTION]->(s)
CREATE (s)-[:DESCRIBES]->(e)
RETURN e.id AS id
"""

ALIAS = """
MATCH (e:Entity {id:$entity_id})
MERGE (a:Alias {name:$name})
ON CREATE SET a.normalized = $normalized, a.plane = 'canon'
MERGE (a)-[:ALIAS_OF]->(e)
"""


def load(pdf: Path, apply: bool) -> dict:
    from backend.canon.aliases import normalize

    report = read(pdf)
    counts = Counter(e.kind for e in report.entries)
    totals = {
        "entries": len(report.entries), "chapters": len(report.chapters),
        "dropped_footers": report.dropped_footers,
        "dropped_page_numbers": report.dropped_page_numbers,
        "passed_over": report.passed_over, **counts,
    }
    if not apply:
        return totals

    # Names collide across kinds (`Shield`), so a repeat takes a suffix and is counted.
    seen: Counter[str] = Counter()
    with neo4j_session() as session:
        removed = session.execute_write(
            lambda tx: tx.run(CLEAR, {"prefix": f"{PREFIX}:"}).single()["n"])
        session.execute_write(
            lambda tx: tx.run(CLEAR_BOOK, {"slug": PREFIX}).single()["n"])
        totals["removed_first"] = removed

        session.execute_write(lambda tx: tx.run(BOOK, {
            "slug": PREFIX, "title": TITLE, "licence": LICENCE,
            "attribution": ATTRIBUTION}).consume())

        chapters = {}
        for index, title in enumerate(report.chapters):
            slug = slugify(title)
            chapter_id = f"{PREFIX}:{slug}"
            session.execute_write(lambda tx, i=index, t=title, s=slug,
                                  cid=chapter_id: tx.run(CHAPTER, {
                                      "slug": PREFIX, "id": cid, "chapter": s,
                                      "title": t, "index": i}).consume())
            chapters[title] = (chapter_id, slug)

        duplicates = 0
        for index, entry in enumerate(report.entries):
            if entry.chapter not in chapters or entry.kind not in KINDS:
                continue
            chapter_id, chapter_slug = chapters[entry.chapter]
            slug = slugify(entry.name)
            seen[slug] += 1
            if seen[slug] > 1:
                slug = f"{slug}-{seen[slug]}"
                duplicates += 1
            entity_id = f"{PREFIX}:{slug}"
            section_id = f"{PREFIX}:{chapter_slug}#{index}"
            session.execute_write(lambda tx, e=entry, eid=entity_id,
                                  sid=section_id, cid=chapter_id,
                                  cs=chapter_slug, i=index: tx.run(
                                      ENTRY_PLAIN % e.kind, {
                                          "chapter_id": cid, "section_id": sid,
                                          "entity_id": eid, "name": e.name,
                                          "text": e.text, "kind": e.kind,
                                          "index": i, "chapter": cs,
                                          "mention_id": f"{eid}@{sid}",
                                      }).consume())
            session.execute_write(lambda tx, eid=entity_id, n=entry.name:
                                  tx.run(ALIAS, {
                                      "entity_id": eid, "name": n,
                                      "normalized": normalize(n)}).consume())
        totals["duplicate_names"] = duplicates
    return totals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", default="data/SRD-OGL_V5.1.pdf")
    parser.add_argument("--apply", action="store_true",
                        help="write it; without this nothing is stored")
    args = parser.parse_args()

    pdf = Path(args.pdf)
    if not pdf.exists():
        print(f"no such file: {pdf}", file=sys.stderr)
        return 1

    totals = load(pdf, apply=args.apply)
    for key in sorted(totals):
        print(f"  {key:22} {totals[key]}")
    print("\nnothing written -- pass --apply" if not args.apply
          else f"\nwritten as '{PREFIX}', marked reference under {LICENCE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
