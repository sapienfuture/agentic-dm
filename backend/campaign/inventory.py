"""Who is carrying what, and who was carrying it before.

A holding is a `HOLDS` edge carrying its campaign, with `since_session`/`until_session`;
the current one is `until_session IS NULL`, and past ones stay readable. `give` closes
the open holding before opening the new one in the same transaction (invariant 11
catches strays). The party is an entity (`hb:<slug>:the-party`). Canon nodes are
pointed at, never changed.
"""

from __future__ import annotations

PARTY = "the-party"


def party_id(slug: str) -> str:
    return f"hb:{slug}:{PARTY}"


#: Campaign-scoped by `plane`/`campaign` properties, as `homebrew.py` does, so
#: `delete_campaign` has one convention to know.
ENSURE_PARTY = """
MATCH (c:Campaign {slug:$slug})
MERGE (p:Entity {id:$id})
ON CREATE SET p:FACTION, p.name = 'The party', p.plane = 'campaign',
              p.campaign = $slug, p.status = 'authored',
              p.kind = 'faction'
RETURN p.id AS id, p.name AS name
"""

#: Close whatever is open, in the same transaction as the open. `coalesce($at, '')`
#: is load-bearing: SET to NULL removes the property and would leave it open.
CLOSE = """
MATCH (:Entity)-[h:HOLDS {campaign:$slug}]->(:Entity {id:$item})
WHERE h.until_session IS NULL
SET h.until_session = coalesce($at, '')
RETURN count(h) AS n
"""

OPEN = """
MATCH (holder:Entity {id:$holder}), (item:Entity {id:$item})
CREATE (holder)-[h:HOLDS {campaign:$slug, since_session:$at,
                          note:$note}]->(item)
RETURN holder.name AS holder, item.name AS item, h.since_session AS since
"""

#: `OPEN`, but the response names holder and item as the table learned them
#: (`as_name`), since a seated player may move party items. The DM keeps `OPEN`.
OPEN_PLAYER = """
MATCH (c:Campaign {slug:$slug})
MATCH (holder:Entity {id:$holder}), (item:Entity {id:$item})
CREATE (holder)-[h:HOLDS {campaign:$slug, since_session:$at,
                          note:$note}]->(item)
WITH c, holder, item, h
OPTIONAL MATCH (c)-[gh:REVEALED]->(holder)
OPTIONAL MATCH (c)-[gi:REVEALED]->(item)
WITH h,
     CASE WHEN coalesce(gh.as_name, '') <> '' THEN gh.as_name
          ELSE holder.name END AS holder_name,
     CASE WHEN coalesce(gi.as_name, '') <> '' THEN gi.as_name
          ELSE item.name END AS item_name
RETURN holder_name AS holder, item_name AS item, h.since_session AS since
"""

#: What a holder is carrying now; "now" is in the pattern, not a caller's filter.
HELD_BY = """
MATCH (holder:Entity {id:$holder})-[h:HOLDS {campaign:$slug}]->(item:Entity)
WHERE h.until_session IS NULL
RETURN item.id AS item_id, item.name AS name, item.plane AS plane,
       [l IN labels(item) WHERE l <> 'Entity'] AS labels,
       h.since_session AS since_session, coalesce(h.note, '') AS note
ORDER BY item.name
"""

#: What the party is holding, for players. Not the full ledger: an NPC's pockets are
#: the DM's material. The item prints under its granted `as_name` when there is one.
PARTY_LEDGER = """
MATCH (c:Campaign {slug:$slug})
MATCH (holder:Entity {id:$party})-[h:HOLDS {campaign:$slug}]->(item:Entity)
WHERE h.until_session IS NULL
OPTIONAL MATCH (c)-[gi:REVEALED]->(item)
RETURN holder.id AS holder_id, holder.name AS holder,
       item.id AS item_id,
       CASE WHEN coalesce(gi.as_name, '') <> '' THEN gi.as_name
            ELSE item.name END AS name,
       item.plane AS plane,
       h.since_session AS since_session, coalesce(h.note, '') AS note
ORDER BY name
"""

#: Everything this table is holding, whoever is holding it.
LEDGER = """
MATCH (holder:Entity)-[h:HOLDS {campaign:$slug}]->(item:Entity)
WHERE h.until_session IS NULL
RETURN holder.id AS holder_id, holder.name AS holder,
       item.id AS item_id, item.name AS name, item.plane AS plane,
       h.since_session AS since_session, coalesce(h.note, '') AS note
ORDER BY holder.name, item.name
"""

#: Every hand this item has passed through, oldest first.
PROVENANCE = """
MATCH (holder:Entity)-[h:HOLDS {campaign:$slug}]->(:Entity {id:$item})
RETURN holder.id AS holder_id, holder.name AS holder,
       h.since_session AS since_session, h.until_session AS until_session
ORDER BY h.since_session, holder.name
"""

#: Same `coalesce` as `CLOSE`: a NULL stamp would leave the holding open.
DROP = """
MATCH (:Entity {id:$holder})-[h:HOLDS {campaign:$slug}]->(:Entity {id:$item})
WHERE h.until_session IS NULL
SET h.until_session = coalesce($at, '')
RETURN count(h) AS n
"""


def ensure_party(tx, *, slug: str) -> dict:
    """The party, minted on demand. MATCHes the campaign so a slug typo cannot
    conjure a table."""
    row = tx.run(ENSURE_PARTY, {"slug": slug, "id": party_id(slug)}).single()
    if row is None:
        raise ValueError(f"no table {slug!r} to have a party")
    return dict(row)


def give(tx, *, slug: str, item: str, holder: str, at_session: str = "",
         note: str = "", for_player: bool = False) -> dict:
    """Hand an item to somebody, closing whoever had it.

    An empty `at_session` records the move without inventing a date. `for_player`
    picks only the response: a player gets aliased names, never true ones.
    """
    if holder == party_id(slug):
        ensure_party(tx, slug=slug)
    closed = tx.run(CLOSE, {"slug": slug, "item": item,
                            "at": at_session or None}).single()["n"]
    query = OPEN_PLAYER if for_player else OPEN
    row = tx.run(query, {"slug": slug, "item": item, "holder": holder,
                        "at": at_session or None, "note": note}).single()
    if row is None:
        raise ValueError(f"no holder {holder!r} or item {item!r}")
    return {**dict(row), "took_from": closed}


def drop(tx, *, slug: str, item: str, holder: str, at_session: str = "") -> int:
    """Put it down. The holding closes, never deleted: past custody is a fact."""
    return tx.run(DROP, {"slug": slug, "item": item, "holder": holder,
                         "at": at_session or None}).single()["n"]


def held_by(tx, *, slug: str, holder: str) -> list[dict]:
    return [dict(r) for r in tx.run(HELD_BY, {"slug": slug, "holder": holder})]


def ledger(tx, *, slug: str) -> list[dict]:
    """Everything this table is carrying, by holder. The DM's view."""
    return [dict(r) for r in tx.run(LEDGER, {"slug": slug})]


def party_ledger(tx, *, slug: str) -> list[dict]:
    """What the party is carrying. The players'."""
    return [dict(r) for r in tx.run(PARTY_LEDGER,
                                    {"slug": slug, "party": party_id(slug)})]


def provenance(tx, *, slug: str, item: str) -> list[dict]:
    """Every hand it has passed through. The reason time is a property."""
    return [dict(r) for r in tx.run(PROVENANCE, {"slug": slug, "item": item})]


#: Two gates. Item: a history only for an item the party holds or ever held, or that
#: was revealed (any `$item` id is obtainable via `SEARCH_PLAYER`). Holder: only the
#: party or revealed holders, printed under their `as_name`, so an unrevealed NPC's
#: custody stays hidden. Wider than `read_inventory` (closed party holdings count).
#: Known over-cut: an unrevealed campaign PC is withheld, and an item held only by
#: PCs passes neither gate; decide on purpose once campaign PCs get minted.
PROVENANCE_PLAYER = """
MATCH (c:Campaign {slug:$slug}), (item:Entity {id:$item})
WHERE (c)-[:REVEALED]->(item)
   OR EXISTS {
     MATCH (:Entity {id:$party})-[:HOLDS {campaign:$slug}]->(item)
   }
MATCH (holder:Entity)-[h:HOLDS {campaign:$slug}]->(item)
WHERE holder.id = $party OR (c)-[:REVEALED]->(holder)
OPTIONAL MATCH (c)-[gh:REVEALED]->(holder)
WITH holder, h,
     CASE WHEN coalesce(gh.as_name, '') <> '' THEN gh.as_name
          ELSE holder.name END AS holder_name
RETURN holder.id AS holder_id, holder_name AS holder,
       h.since_session AS since_session, h.until_session AS until_session
ORDER BY h.since_session, holder_name
"""


def provenance_player(tx, *, slug: str, item: str) -> list[dict]:
    """`provenance`'s player-safe twin; see `PROVENANCE_PLAYER` for both gates."""
    return [dict(r) for r in tx.run(PROVENANCE_PLAYER,
                                    {"slug": slug, "item": item,
                                     "party": party_id(slug)})]


#: The edge, not the item, carries the campaign. `until_session IS NULL` is
#: load-bearing: this bounds what a player may move, so it must ask what the party
#: holds now, not what it gave away.
PARTY_HOLDS = """
MATCH (:Entity {id:$party})-[h:HOLDS {campaign:$slug}]->(:Entity {id:$item})
WHERE h.until_session IS NULL
RETURN count(*) AS n
"""


def party_holds(tx, *, slug: str, item: str) -> bool:
    """Whether the party, rather than one person, is carrying this: the boundary of
    what a player may move."""
    row = tx.run(PARTY_HOLDS, {"slug": slug, "party": party_id(slug), "item": item}).single()
    return bool(row and row["n"])


#: The other half of spec 6's reach ("by the party or by a PC of that campaign"), so
#: a player can hand back an item they took. Matches `:Entity:PC {campaign}` only;
#: the older `entity_type:'PC'` nodes carry no campaign and stay out on purpose.
#: Open holdings only, as `PARTY_HOLDS`.
PC_HOLDS = """
MATCH (:Entity:PC {campaign:$slug})-[h:HOLDS {campaign:$slug}]->(:Entity {id:$item})
WHERE h.until_session IS NULL
RETURN count(*) AS n
"""


def pc_holds(tx, *, slug: str, item: str) -> bool:
    """Whether a PC of this table is carrying this. Scoped by `campaign`, so one
    table's players cannot move another table's gear."""
    row = tx.run(PC_HOLDS, {"slug": slug, "item": item}).single()
    return bool(row and row["n"])


#: The same question asked of an id rather than of a holding.
IS_PC = """
MATCH (:Entity:PC {id:$holder, campaign:$slug})
RETURN count(*) AS n
"""


def of_this_table(tx, *, slug: str, holder: str) -> bool:
    """Whether this id is the party, or a PC of this campaign.

    A player may put a thing down only where they could pick one up: `OPEN` matches
    any `:Entity` by id, and a closed holding is never deleted. DMs (via `guard`)
    keep latitude to hand items to NPCs.
    """
    if holder == party_id(slug):
        return True
    row = tx.run(IS_PC, {"slug": slug, "holder": holder}).single()
    return bool(row and row["n"])
