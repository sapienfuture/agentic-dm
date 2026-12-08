"""Who a seat plays, and the numbers a Thursday moves.

A `:Player` (seat) `PLAYS` an `:Entity:PC` in the campaign plane. Identity is
planed; vitals are table bookkeeping on a separate `:Vitals` apparatus node (no
`plane`, carries `campaign` for `delete_campaign`). Exactly one active character
per (player, campaign), enforced in the write. `by`/`at` stamp the last write.
"""

from __future__ import annotations

from backend.campaign.homebrew import slugify
from backend.campaign.model import mint_id

#: The whole surface a state write may touch. Other keys are refused, not ignored.
WRITABLE = frozenset({
    "hp_current", "hp_max", "temp", "hit_dice_left",
    "saves_ok", "saves_fail", "conditions", "notes",
})

#: A condition renders as an inline chip; long text breaks the row on a phone.
CONDITION_MAX_LEN = 24

#: A name becomes a URL segment and a graph id, so it is bounded, generously.
NAME_MAX_LEN = 80

#: Scoped by `campaign` explicitly, matching `create`'s message, rather than
#: trusting the id scheme to encode it.
EXISTS = """
MATCH (pc:Entity {id:$id, campaign:$slug}) RETURN count(pc) AS n
"""

#: MATCHes campaign and seat, never MERGE: a typo must not conjure a table.
#: `actives` is counted before the create, so only a seat's first PC is active.
CREATE = """
MATCH (c:Campaign {slug:$slug})
MATCH (p:Player {reader:$player, campaign:$slug})
OPTIONAL MATCH (p)-[o:PLAYS]->(:Entity:PC) WHERE o.active
WITH p, count(o) AS actives
CREATE (pc:Entity:PC {id:$id, name:$name, campaign:$slug, plane:'campaign',
                      status:'authored', kind:'pc'})
CREATE (v:Vitals {campaign:$slug, hp_current:$hp_max, hp_max:$hp_max, temp:0,
                  hit_dice_left:0, saves_ok:0, saves_fail:0, conditions:[],
                  notes:'', by:$by, at:$at})
CREATE (pc)-[:VITALS]->(v)
CREATE (p)-[:PLAYS {active: actives = 0}]->(pc)
RETURN pc.id AS id, pc.name AS name, actives = 0 AS active
"""

#: Check and clear in one query: if the reader doesn't play the target, the
#: SET never runs, so a refused switch clears nothing.
SET_ACTIVE = """
MATCH (p:Player {reader:$reader, campaign:$slug})
      -[:PLAYS]->(target:Entity:PC {id:$pc, campaign:$slug})
WITH p, target
MATCH (p)-[r:PLAYS]->(pc:Entity:PC)
SET r.active = (pc.id = $pc)
WITH DISTINCT target
RETURN target.id AS id, target.name AS name
"""

WRITE_STATE = """
MATCH (:Entity:PC {id:$pc, campaign:$slug})-[:VITALS]->(v:Vitals)
SET v += $fields, v.by = $by, v.at = $at
RETURN v{.hp_current, .hp_max, .temp, .hit_dice_left, .saves_ok,
         .saves_fail, .conditions, .notes} AS vitals
"""

ROSTER = """
MATCH (p:Player {campaign:$slug})-[r:PLAYS]->(pc:Entity:PC {campaign:$slug})
MATCH (pc)-[:VITALS]->(v:Vitals)
RETURN p.reader AS player, coalesce(r.active, false) AS active,
       pc.id AS id, pc.name AS name,
       v{.hp_current, .hp_max, .temp, .hit_dice_left, .saves_ok,
         .saves_fail, .conditions, .notes} AS vitals
ORDER BY p.reader, pc.name
"""

ONE = """
MATCH (p:Player {campaign:$slug})-[r:PLAYS]->(pc:Entity:PC {id:$pc, campaign:$slug})
MATCH (pc)-[:VITALS]->(v:Vitals)
RETURN p.reader AS player, coalesce(r.active, false) AS active,
       pc.id AS id, pc.name AS name,
       v{.hp_current, .hp_max, .temp, .hit_dice_left, .saves_ok,
         .saves_fail, .conditions, .notes} AS vitals,
       v.by AS by, v.at AS at
"""

PLAYER_OF = """
MATCH (p:Player {campaign:$slug})-[:PLAYS]->(:Entity:PC {id:$pc, campaign:$slug})
RETURN p.reader AS player
"""


def create(tx, *, slug: str, player: str, name: str, hp_max: int,
           by: str, at: str) -> dict:
    """Mint a character under a seat. The seat's first one is born active."""
    if not name.strip():
        raise ValueError("a character needs a name")
    if len(name) > NAME_MAX_LEN:
        raise ValueError(f"a character's name is at most {NAME_MAX_LEN} characters")
    if hp_max < 1:
        raise ValueError("a character needs at least 1 hit point to exist")
    pc_id = mint_id(slug, slugify(name))
    if tx.run(EXISTS, {"id": pc_id, "slug": slug}).single()["n"]:
        # Speaks in names, not ids, and offers no "delete it first": a player
        # character cannot be deleted.
        raise ValueError(
            f"{name!r} is already a character in this campaign -- "
            "try a different name.")
    row = tx.run(CREATE, {"slug": slug, "player": player, "id": pc_id,
                          "name": name, "hp_max": hp_max,
                          "by": by, "at": at}).single()
    if row is None:
        raise ValueError(f"no seat for {player!r} at table {slug!r}")
    return dict(row)


def set_active(tx, *, slug: str, reader: str, pc: str) -> dict:
    """Choose which of THIS reader's characters is the one they are playing.

    Clears siblings in the same write; refuses, clearing nothing, if the reader
    doesn't play it. Deliberately no DM override.
    """
    row = tx.run(SET_ACTIVE, {"slug": slug, "reader": reader, "pc": pc}).single()
    if row is None:
        raise ValueError(f"{reader!r} does not play {pc!r} at table {slug!r}")
    return dict(row)


def _clean(fields: dict) -> dict:
    """Refuse anything a vitals write may not say, loudly."""
    unknown = set(fields) - WRITABLE
    if unknown:
        raise ValueError(f"not vitals fields: {sorted(unknown)}")
    if not fields:
        raise ValueError("nothing to write")
    for key in ("hp_current", "hp_max", "temp", "hit_dice_left",
                "saves_ok", "saves_fail"):
        if key in fields and not isinstance(fields[key], int):
            raise ValueError(f"{key} must be a whole number")
    for key in ("saves_ok", "saves_fail"):
        if key in fields and not 0 <= fields[key] <= 3:
            raise ValueError(f"{key} is death saves: 0 to 3")
    #: Same floor as `create`.
    if "hp_max" in fields and fields["hp_max"] < 1:
        raise ValueError("a character needs at least 1 hit point to exist")
    if "conditions" in fields:
        if not (isinstance(fields["conditions"], list)
                and all(isinstance(c, str) for c in fields["conditions"])):
            raise ValueError("conditions is a list of words")
        too_long = [c for c in fields["conditions"] if len(c) > CONDITION_MAX_LEN]
        if too_long:
            raise ValueError(
                f"a condition is at most {CONDITION_MAX_LEN} characters: "
                f"{too_long[0]!r}")
        # Dedupe server-side, case-insensitively; first occurrence wins, order
        # kept, so re-sending an existing list is a no-op.
        seen: set[str] = set()
        deduped = []
        for c in fields["conditions"]:
            key = c.strip().lower()
            if key and key not in seen:
                seen.add(key)
                deduped.append(c)
        fields["conditions"] = deduped
    if "notes" in fields and not isinstance(fields["notes"], str):
        raise ValueError("notes is text")
    return fields


def write_state(tx, *, slug: str, pc: str, fields: dict, by: str,
                at: str) -> dict:
    """Write vitals, stamping who and when (a DM may move others' numbers)."""
    row = tx.run(WRITE_STATE, {"slug": slug, "pc": pc,
                               "fields": _clean(dict(fields)),
                               "by": by, "at": at}).single()
    if row is None:
        # The route already 404s a missing PC; here the PC exists but its
        # `:Vitals` is missing (a 400, so the message says so).
        raise ValueError(
            f"{pc!r} at table {slug!r} exists but has no vitals to write")
    return dict(row)


def roster(tx, *, slug: str) -> list[dict]:
    """Every character at the table, under the seat that plays it."""
    return [dict(r) for r in tx.run(ROSTER, {"slug": slug})]


def one(tx, *, slug: str, pc: str) -> dict | None:
    """One character with vitals and the attribution stamp."""
    row = tx.run(ONE, {"slug": slug, "pc": pc}).single()
    return dict(row) if row else None


def player_of(tx, *, slug: str, pc: str) -> str:
    """Whose seat this character hangs under -- the write-authority anchor."""
    row = tx.run(PLAYER_OF, {"slug": slug, "pc": pc}).single()
    return str(row["player"]) if row else ""
