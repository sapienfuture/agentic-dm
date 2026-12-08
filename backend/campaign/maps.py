"""Maps, and the things a DM has put on them.

A map is an image attached to a LOCATION, so the graph is the atlas. Pin coordinates
are fractions of the image, never pixels, so a re-uploaded scan keeps every pin. A pin
is a `PINNED_ON` edge (MERGE moves it) and a campaign claim even between book nodes.
Pins are born hidden; a hidden pin does not exist on the player's view at all (a
blurred one would spoil existence).
"""

from __future__ import annotations


def map_id(slug: str, name: str) -> str:
    """`hb:<campaign>:map-<slug>`, self-identifying like every campaign node."""
    from backend.canon.assembler import slugify

    return f"hb:{slug}:map-{slugify(name)}"


CREATE = """
MATCH (place:Entity {id:$place})
WHERE 'LOCATION' IN labels(place)
MATCH (a:Asset {id:$asset})
MERGE (m:Map {id:$id})
ON CREATE SET m.name = $name, m.campaign = $slug, m.created_at = $created_at
MERGE (m)-[:IMAGE]->(a)
MERGE (m)-[r:MAP_OF]->(place)
SET r.campaign = $slug
RETURN m.id AS id, m.name AS name
"""

MAPS_OF = """
MATCH (m:Map {campaign:$slug})-[:MAP_OF]->(place:Entity)
OPTIONAL MATCH (m)-[:IMAGE]->(a:Asset)
RETURN m.id AS id, m.name AS name, place.id AS place_id, place.name AS place,
       a.id AS asset_id, a.origin AS origin
ORDER BY m.name
"""

PIN = """
MATCH (e:Entity {id:$entity}), (m:Map {id:$map, campaign:$slug})
MERGE (e)-[p:PINNED_ON]->(m)
SET p.x = $x, p.y = $y, p.campaign = $slug, p.note = $note,
    p.revealed = coalesce(p.revealed, false)
RETURN p.x AS x, p.y AS y, p.revealed AS revealed
"""

UNPIN = """
MATCH (:Entity {id:$entity})-[p:PINNED_ON]->(:Map {id:$map, campaign:$slug})
DELETE p RETURN count(p) AS n
"""

#: Every pin a DM sees, with `revealed`, alias, and `known` (whether the table has the
#: grant), so the DM can tell why a face-up pin is invisible to players.
PINS_DM = """
MATCH (e:Entity)-[p:PINNED_ON]->(:Map {id:$map, campaign:$slug})
OPTIONAL MATCH (:Campaign {slug:$slug})-[g:REVEALED]->(e)
RETURN e.id AS entity_id, e.name AS name, e.plane AS plane,
       [l IN labels(e) WHERE l <> 'Entity'] AS labels,
       p.x AS x, p.y AS y, p.note AS note,
       coalesce(p.revealed, false) AS revealed,
       g IS NOT NULL AS known,
       coalesce(g.as_name, p.as_name, '') AS as_name
ORDER BY e.name
"""

#: What the table may see. The filter is in the pattern, so no caller argument can
#: return a hidden pin. Both the face-up pin and the `REVEALED` grant are required:
#: the grant is the one authority on a name, so `player.conceal` also hides pins.
PINS_PLAYER = """
MATCH (c:Campaign {slug:$slug})-[g:REVEALED]->(e:Entity)
MATCH (e)-[p:PINNED_ON]->(:Map {id:$map, campaign:$slug})
WHERE p.revealed = true
RETURN e.id AS entity_id,
       // THE NAME THE TABLE KNOWS IT BY, read off the GRANT. A DM showing
       // Strahd as "the coachman" is the ordinary case, and the alias lives in
       // one place so the map and the entity page cannot call him two things.
       CASE WHEN coalesce(g.as_name, '') <> '' THEN g.as_name ELSE e.name END
         AS name,
       [l IN labels(e) WHERE l <> 'Entity'] AS labels,
       p.x AS x, p.y AS y
ORDER BY name
"""

REVEAL = """
MATCH (:Entity {id:$entity})-[p:PINNED_ON]->(:Map {id:$map, campaign:$slug})
SET p.revealed = $revealed, p.as_name = $as_name, p.at_session = $at_session
RETURN coalesce(p.revealed, false) AS revealed
"""


def create(tx, *, slug: str, name: str, place: str, asset: str,
           created_at: str) -> dict:
    """Attach a map image to the place it depicts; `MAP_OF` targets a LOCATION only."""
    row = tx.run(CREATE, {
        "slug": slug, "id": map_id(slug, name), "name": name,
        "place": place, "asset": asset, "created_at": created_at,
    }).single()
    if row is None:
        raise ValueError(
            f"no LOCATION {place!r} or no asset {asset!r} to make a map from")
    return dict(row)


def maps_of(tx, *, slug: str) -> list[dict]:
    return [dict(r) for r in tx.run(MAPS_OF, {"slug": slug})]


def pin(tx, *, slug: str, map_ref: str, entity: str, x: float, y: float,
        note: str = "") -> dict:
    """Put something on the map, hidden. Refused outside 0..1: an off-image pin
    could never be found or deleted."""
    if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
        raise ValueError(
            f"a pin is a fraction of the image, not a pixel: got ({x}, {y})")
    row = tx.run(PIN, {"slug": slug, "map": map_ref, "entity": entity,
                       "x": float(x), "y": float(y), "note": note}).single()
    if row is None:
        raise ValueError(f"no map {map_ref!r} or entity {entity!r} to pin")
    return dict(row)


def unpin(tx, *, slug: str, map_ref: str, entity: str) -> int:
    return tx.run(UNPIN, {"slug": slug, "map": map_ref,
                          "entity": entity}).single()["n"]


def pins(tx, *, slug: str, map_ref: str, for_player: bool) -> list[dict]:
    """What this audience may see on this map.

    Two queries, not one with a flag: the player query cannot express a hidden pin,
    so no wrong argument can widen it.
    """
    query = PINS_PLAYER if for_player else PINS_DM
    return [dict(r) for r in tx.run(query, {"slug": slug, "map": map_ref})]


def reveal(tx, *, slug: str, map_ref: str, entity: str, revealed: bool = True,
           as_name: str = "", at_session: str = "") -> bool:
    """Turn a pin face-up, optionally under another name (the coachman before Strahd).

    Face-up tells the table the name, so it writes the grant too. Hiding the pin
    does not untell them: the grant stays. `player.conceal` takes the knowledge
    back and hides every pin of that entity.
    """
    # Local import: `player.reader` imports `campaign.roles` (circular).
    from backend.player import reader as visibility

    row = tx.run(REVEAL, {
        "slug": slug, "map": map_ref, "entity": entity,
        "revealed": bool(revealed), "as_name": as_name,
        "at_session": at_session,
    }).single()
    if row is None:
        raise ValueError(f"no pin for {entity!r} on {map_ref!r}")
    if revealed:
        visibility.reveal(tx, slug=slug, target=entity, as_name=as_name,
                          at_session=at_session)
    return bool(row["revealed"])
