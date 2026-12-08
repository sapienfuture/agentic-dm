"""Things that must be true of the graph, checked rather than remembered.

Most checks catch one shape: a campaign-plane thing joining nodes the campaign does
not own, outliving whatever made it. `UNSUPPORTED_ENTITIES` instead guards the core
promise, that canon entities are ones the book names. Each check returns rows, not a
boolean, so a person can act on it.
"""

from __future__ import annotations

from dataclasses import dataclass

#: A mention is a triangle (entity, section, joining node); half of one is invisible
#: to every read that traverses the pair, so it accumulates silently.
DANGLING_MENTIONS = """
MATCH (m:Mention)
WHERE NOT (m)-[:REFERS_TO]->(:Entity) OR NOT (m)-[:IN_SECTION]->(:Section)
RETURN m.id AS id, m.campaign AS campaign,
       CASE WHEN NOT (m)-[:REFERS_TO]->(:Entity)
            THEN 'names no entity' ELSE 'sits in no section' END AS why
LIMIT 50
"""

#: One node per (entity, section): `mention_id` makes a re-scan MERGE, not double.
DOUBLED_MENTIONS = """
MATCH (m:Mention)-[:IN_SECTION]->(sec:Section)
MATCH (m)-[:REFERS_TO]->(e:Entity)
WITH e, sec, count(m) AS held WHERE held > 1
RETURN e.id AS id, sec.id AS campaign, held + ' mentions of one pair' AS why
LIMIT 50
"""

#: A relationship whose `campaign` slug no longer answers to a campaign.
ORPHANED_CLAIMS = """
MATCH ()-[r]->()
WHERE r.campaign IS NOT NULL
  AND NOT EXISTS { MATCH (c:Campaign {slug: r.campaign}) }
RETURN DISTINCT r.campaign AS campaign, type(r) AS id,
       'relationship of a campaign that does not exist' AS why
LIMIT 50
"""

#: The same for nodes: a section or entity whose table is gone.
ORPHANED_NODES = """
MATCH (n)
WHERE n.campaign IS NOT NULL AND NOT n:Campaign
  AND NOT EXISTS { MATCH (c:Campaign {slug: n.campaign}) }
RETURN n.id AS id, n.campaign AS campaign,
       'node of a campaign that does not exist' AS why
LIMIT 50
"""

#: A claim outliving the section that asserted it (`from_section`), while its
#: campaign is fine, so the campaign checks cannot see it.
CLAIMS_WITHOUT_PROSE = """
MATCH ()-[r]->()
WHERE r.from_section IS NOT NULL
  AND NOT EXISTS { MATCH (s:Section {id: r.from_section}) }
RETURN DISTINCT r.from_section AS id, r.campaign AS campaign,
       'asserted by a section that no longer exists' AS why
LIMIT 50
"""

#: The id must spell the pair it joins, or a re-ingest makes a second mention
#: beside the stale one.
MISFILED_MENTIONS = """
MATCH (m:Mention)-[:IN_SECTION]->(sec:Section)
MATCH (m)-[:REFERS_TO]->(e:Entity)
WHERE m.id IS NOT NULL AND m.id <> e.id + '@' + sec.id
RETURN m.id AS id, m.campaign AS campaign,
       'id does not spell ' + e.id + '@' + sec.id AS why
LIMIT 50
"""

#: A canon entity no canon mention names, and that does not say so. A DM must be able
#: to tell the book from invention, and a mention is the whole of that evidence.
#: Fails only on unmarked ones: `schema.NAMED_BY_BOOK` (written by `mark_unnamed`)
#: makes keeping one a stated decision. Only `{plane:'canon'}` mentions count, so a
#: DM's own `expand` prose cannot satisfy it. Quests are not exempt. `canon` is
#: spelled here to keep this module light; `test_invariants` asserts it matches.
UNSUPPORTED_ENTITIES = """
MATCH (e:Entity {plane:'canon'})
WHERE NOT (e)<-[:REFERS_TO]-(:Mention {plane:'canon'})
  AND e.named_by_book IS NULL
RETURN e.id AS id, e.campaign AS campaign,
       'no section names ' + coalesce(e.name, e.id) +
       ', and it does not say so' AS why
LIMIT 50
"""


#: A canon mention joins one book: entities merge across chapters, never across
#: books. Nothing surfaces these (retrieval filters by book), hence the check.
#: Campaign mentions of canon entities are normal and excluded.
CROSS_BOOK_MENTIONS = """
MATCH (m:Mention {plane:'canon'})-[:REFERS_TO]->(e:Entity)
MATCH (m)-[:IN_SECTION]->(sec:Section)
WITH m, e, sec, split(e.id,':')[0] AS ebook, split(sec.id,':')[0] AS sbook
WHERE ebook <> sbook
RETURN m.id AS id, m.campaign AS campaign,
       ebook + ' entity named by a ' + sbook + ' section' AS why
LIMIT 50
"""

#: A canon edge carries `evidence` (its sentence); one without was not made by the
#: canon writer (e.g. forged through `POST /api/campaign/relationships`) yet reads to
#: a DM exactly like the book's own.
UNSOURCED_CANON_CLAIMS = """
MATCH (a:Entity {plane:'canon'})-[r]->(b:Entity {plane:'canon'})
WHERE r.plane = 'canon'
  AND NOT type(r) IN ['REFERS_TO','IN_SECTION','ALIAS_OF','CO_OCCURS_WITH']
  AND r.evidence IS NULL
RETURN a.id AS id, r.campaign AS campaign,
       type(r) + ' to ' + b.id + ' cites no sentence' AS why
LIMIT 50
"""

#: An asset's `origin` is `plane` for pixels: book, uploaded, and generated must never
#: render alike. A generated asset must name its generator.
UNSOURCED_ASSETS = """
MATCH (a:Asset)
WHERE a.origin IS NULL
   OR NOT a.origin IN ['book', 'uploaded', 'generated']
   OR (a.origin = 'generated' AND coalesce(a.generator, '') = '')
RETURN a.id AS id, a.campaign AS campaign,
       'origin ' + coalesce(a.origin, 'unset') + ' does not say where it came from'
       AS why
LIMIT 50
"""

#: A pin whose coordinates are not fractions of its image. Silent otherwise: a
#: hand-written import skips `maps.pin`, and an off-image pin cannot be clicked to
#: delete. NULL counts as broken (it renders at the origin).
STRAY_PINS = """
MATCH (e:Entity)-[p:PINNED_ON]->(m:Map)
WHERE p.x IS NULL OR p.y IS NULL
   OR p.x < 0.0 OR p.x > 1.0 OR p.y < 0.0 OR p.y > 1.0
RETURN e.id AS id, m.id AS map, p.x AS x, p.y AS y,
       'a pin is a fraction of the image, not a pixel' AS why
LIMIT 50
"""

#: An item two holders both currently carry. No single read looks broken, and
#: `inventory.give` cannot cause it, but hand-written Cypher or imports can.
DOUBLE_HELD = """
MATCH (holder:Entity)-[h:HOLDS]->(item:Entity)
WHERE h.until_session IS NULL
WITH item, h.campaign AS campaign, collect(holder.name) AS holders
WHERE size(holders) > 1
RETURN item.id AS id, campaign, holders,
       'two people are both currently carrying this' AS why
LIMIT 50
"""

#: Every query above ends `LIMIT 50`; named so the runner can tell a capped result
#: from a complete one. `test_invariants` asserts they agree.
ROW_LIMIT = 50


@dataclass(frozen=True)
class Check:
    """One thing that must be true, and the query that finds it untrue."""

    name: str
    cypher: str
    #: What a reader should do about it.
    fix: str


CHECKS: tuple[Check, ...] = (
    Check("a mention is a triangle", DANGLING_MENTIONS,
          "delete them -- half a triangle is invisible to every read that "
          "traverses the pair"),
    Check("a mention is one per pair", DOUBLED_MENTIONS,
          "fold them; `mention_id` is the pair, so two is not a state the scan "
          "can produce"),
    Check("a claim outlives no prose", CLAIMS_WITHOUT_PROSE,
          "delete them; the section that asserted them is gone, and `delete` "
          "takes them along now"),
    Check("a claim belongs to a campaign that exists", ORPHANED_CLAIMS,
          "delete them, or recreate the campaign they name"),
    Check("a node belongs to a campaign that exists", ORPHANED_NODES,
          "`delete_campaign` removes these; one run by hand leaves them"),
    Check("a mention's id spells its pair", MISFILED_MENTIONS,
          "rename them -- `merge_duplicates --mention-ids` does exactly this"),
    Check("an asset says where it came from", UNSOURCED_ASSETS,
          "delete it, or restore the origin its writer should have pinned; a "
          "picture whose provenance is unknown reads as the book's"),
    Check("a mention joins one book", CROSS_BOOK_MENTIONS,
          "delete them; the scan that made them read every book's entities "
          "against one book's prose, and `_known_entities` now filters"),
    Check("a canon claim carries its evidence", UNSOURCED_CANON_CLAIMS,
          "delete them -- a canon edge citing no sentence was not written by "
          "the canon writer, and reads to a DM exactly like one that was"),
    Check("an item has one holder at a time", DOUBLE_HELD,
          "close the older holding -- `give` does this in one transaction, and "
          "an item with two open holders reads as two facts rather than as a "
          "defect"),
    Check("a pin is a fraction of its image", STRAY_PINS,
          "re-pin it through `maps.pin`, which divides by the image dimensions; "
          "a pin off the edge cannot be clicked, so it cannot be removed by "
          "the DM who put it there"),
    Check("a canon entity says whether the book names it", UNSUPPORTED_ENTITIES,
          "`mark_unnamed --apply` records it on the node, which is what makes "
          "keeping one a stated decision rather than a gap a reader must spot"),
)


def run(session) -> list[tuple[Check, list[dict]]]:
    """Every check, with the rows that break it. Empty rows means it holds."""
    found = []
    for check in CHECKS:
        rows = [dict(r) for r in session.run(check.cypher)]
        found.append((check, rows))
    return found
