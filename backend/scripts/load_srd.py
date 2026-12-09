#!/usr/bin/env python3
"""Load the System Reference Document as the rules everybody may read.

    uv run python -m backend.scripts.load_srd --doc srd52 [--apply]

The licence permits redistribution, so `reference: true` on the `:Book` (read by
`player/reader.py`) makes it public; `licence` and `edition` are recorded beside it.
No model runs. Re-runs replace everything under the document's prefix only.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.canon.assembler import slugify
from backend.canon.outline import OutlineSpec
from backend.canon.outline import read as read_outline
from backend.canon.srd import Report, read
from backend.core.config import settings
from backend.core.database import neo4j_session
from backend.scripts.embed_sections import embed_book
from backend.system.dnd5e import RULE_DOCUMENTS, RuleDocument, edition_label

CLEAR = """
MATCH (n) WHERE n.id STARTS WITH $prefix DETACH DELETE n
RETURN count(n) AS n
"""

CLEAR_BOOK = "MATCH (b:Book {slug:$slug}) DETACH DELETE b RETURN count(b) AS n"

BOOK = """
MERGE (b:Book {slug:$slug})
SET b.id = $slug, b.title = $title, b.display_name = $title,
    b.plane = 'canon',
    // THE MARK THAT MAKES IT PUBLIC, and the reason it is allowed: the licence lets
    // everyone read it. A private book is stored with it false (RuleDocument.public).
    b.reference = $reference, b.licence = $licence, b.attribution = $attribution,
    b.edition = $edition
RETURN b.slug AS slug
"""

CHAPTER = """
MATCH (b:Book {slug:$slug})
MERGE (c:Chapter {id:$id})
SET c.slug = $chapter, c.title = $title, c.index = $index, c.plane = 'canon'
MERGE (b)-[:HAS_CHAPTER]->(c)
RETURN c.id AS id
"""

#: Labels can't be Cypher parameters, so a kind is interpolated only if listed here.
BRACKET_TAG = re.compile(r"\s*\[[^\]]*\]\s*$")
#: `Potions of Healing`, `Boots of Speed`: the entry is plural, a player asks for one.
PLURAL_OF = re.compile(r"^([A-Z][a-z]*[^s])s of ")

KINDS = ("SPELL", "ITEM", "MONSTER", "RULE")

#: Section, entity and the mention joining them, or `player/retrieval.py` can't reach it.

ENTRY_PLAIN = """
MATCH (c:Chapter {id:$chapter_id})
CREATE (s:Section {
  id:$section_id, heading:$name, text:$text, plane:'canon',
  index:$index, chapter_slug:$chapter, edition:$edition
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


def write_entry_alias(tx, entity_id: str, name: str, kind: str = "") -> None:
    from backend.canon.aliases import WriteAlias, write_aliases

    write_aliases(tx, [WriteAlias(entity_id, form) for form in _aliases(name, kind)],
                  plane="canon")


def _aliases(name: str, kind: str = "") -> list[str]:
    """`Blinded [Condition]` is asked for as `Blinded`, the item `Potions of Healing` as one."""
    bare = BRACKET_TAG.sub("", name).strip()
    one = PLURAL_OF.sub(r"\1 of ", bare) if kind == "ITEM" else bare
    return list(dict.fromkeys([name, bare, one]))


def write(report: Report, doc: RuleDocument, prefix: str | None = None) -> dict:
    """Replace everything under `prefix` (the document's own by default)."""
    prefix = prefix or doc.prefix
    # Names collide across kinds (`Shield`), so a repeat takes a suffix and is counted.
    seen: Counter[str] = Counter()
    seen_here: Counter[tuple[str, str]] = Counter()
    totals: dict = {}
    with neo4j_session() as session:
        removed = session.execute_write(
            lambda tx: tx.run(CLEAR, {"prefix": f"{prefix}:"}).single()["n"])
        session.execute_write(
            lambda tx: tx.run(CLEAR_BOOK, {"slug": prefix}).single()["n"])
        totals["removed_first"] = removed

        session.execute_write(lambda tx: tx.run(BOOK, {
            "slug": prefix, "title": doc.title, "licence": doc.licence,
            "attribution": doc.attribution, "edition": doc.edition,
            "reference": doc.public}).consume())

        chapters = {}
        for index, title in enumerate(report.chapters):
            slug = slugify(title)
            chapter_id = f"{prefix}:{slug}"
            session.execute_write(lambda tx, i=index, t=title,
                                  cid=chapter_id: tx.run(CHAPTER, {
                                      "slug": prefix, "id": cid, "chapter": cid,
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
            entity_id = f"{prefix}:{slug}"
            section_slug = slugify(entry.name)
            seen_here[(chapter_slug, section_slug)] += 1
            if seen_here[(chapter_slug, section_slug)] > 1:
                section_slug += f"-{seen_here[(chapter_slug, section_slug)]}"
            section_id = f"{prefix}:{chapter_slug}/{section_slug}"
            session.execute_write(lambda tx, e=entry, eid=entity_id,
                                  sid=section_id, cid=chapter_id,
                                  i=index: tx.run(
                                      ENTRY_PLAIN % e.kind, {
                                          "chapter_id": cid, "section_id": sid,
                                          "entity_id": eid, "name": e.name,
                                          "text": e.text, "kind": e.kind,
                                          "index": i, "chapter": cid,
                                          "edition": doc.edition,
                                          "mention_id": f"{eid}@{sid}",
                                      }).consume())
            session.execute_write(lambda tx, eid=entity_id, n=entry.name, k=entry.kind:
                                  write_entry_alias(tx, eid, n, k))
        totals["duplicate_names"] = duplicates
    return totals


def load(pdf: Path, doc: RuleDocument, apply: bool) -> dict:
    if isinstance(doc.spec, OutlineSpec):
        report = read_outline(pdf, doc.spec)
    else:
        report = read(pdf, doc.spec)
    counts = Counter(e.kind for e in report.entries)
    totals = {
        "entries": len(report.entries), "chapters": len(report.chapters),
        "dropped_footers": report.dropped_footers,
        "dropped_page_numbers": report.dropped_page_numbers,
        "passed_over": report.passed_over, **counts,
    }
    if apply:
        totals.update(write(report, doc))
        if settings.embeddings_enabled:
            totals["embedded"] = embed_book(doc.prefix)
    return totals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doc", default="srd51", choices=sorted(RULE_DOCUMENTS),
                        help="which rule document (srd51 = 2014, srd52 = 2024)")
    parser.add_argument("--pdf", help="default: data/<the document's file>")
    parser.add_argument("--apply", action="store_true",
                        help="write it; without this nothing is stored")
    args = parser.parse_args()

    doc = RULE_DOCUMENTS[args.doc]
    pdf = Path(args.pdf or Path("data") / doc.filename)
    if not pdf.exists():
        print(f"no such file: {pdf}", file=sys.stderr)
        return 1

    totals = load(pdf, doc, apply=args.apply)
    for key in sorted(totals):
        print(f"  {key:22} {totals[key]}")
    print("\nnothing written -- pass --apply" if not args.apply
          else f"\nwritten as '{doc.prefix}' ({edition_label(doc.edition)}), "
          f"marked reference under {doc.licence}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
