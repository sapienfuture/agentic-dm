"""Who a seat plays, and the numbers a Thursday moves.

A `:Player` (seat) `PLAYS` an `:Entity:PC` in the campaign plane. Identity is
planed; the sheet, as the campaign's system declares it, is bookkeeping on a
`:Vitals` apparatus node (no `plane`, carries `campaign` for `delete_campaign`).
One active character per (player, campaign). `by`/`at` stamp the last write; each
changed field appends a `:SheetChange`.
"""

from __future__ import annotations

import json

from backend.campaign.homebrew import slugify
from backend.campaign.model import mint_id
from backend.system import DEFAULT_SYSTEM, GameSystem, SheetField, get_system, sheet

#: A name becomes a URL segment and a graph id, so it is bounded, generously.
NAME_MAX_LEN = 80

SYSTEM_OF = """
OPTIONAL MATCH (c:Campaign {slug:$slug})
RETURN coalesce(head(collect(c.system)), $default) AS system
"""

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
CREATE (v:Vitals)
SET v = $vitals, v.campaign = $slug, v.by = $by, v.at = $at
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

#: Stamping first takes the write lock, so the values read back are the ones replaced.
STAMP = """
MATCH (:Entity:PC {id:$pc, campaign:$slug})-[:VITALS]->(v:Vitals)
SET v.by = $by, v.at = $at
RETURN properties(v) AS stored
"""

WRITE_STATE = """
MATCH (pc:Entity:PC {id:$pc, campaign:$slug})-[:VITALS]->(v:Vitals)
SET v += $fields
WITH pc, v, coalesce(v.log_seq, 0) AS base
SET v.log_seq = base + size($changes)
WITH pc, v, base
UNWIND range(0, size($changes) - 1) AS i
WITH pc, v, base, i, $changes[i] AS ch
CREATE (pc)-[:SHEET_CHANGE]->(:SheetChange {
    campaign:$slug, pc:$pc, field:ch.field, from:ch.from, to:ch.to,
    by:$by, at:$at, why:$why, seq:base + i})
RETURN count(*) AS n
"""

CHANGE_LOG = """
MATCH (:Entity:PC {id:$pc, campaign:$slug})-[:SHEET_CHANGE]->(s:SheetChange)
RETURN s.field AS field, s.from AS from, s.to AS to, s.by AS by, s.at AS at,
       s.why AS why, s.pc AS pc, s.campaign AS campaign
ORDER BY s.seq DESC
"""

#: The first logged change to any of `fields` at or after `seq`: what a later undo meets.
FIRST_SINCE = """
MATCH (:Entity:PC {id:$pc, campaign:$slug})-[:SHEET_CHANGE]->(s:SheetChange)
WHERE s.seq >= $seq AND s.field IN $fields
RETURN s.field AS field, s.to AS to, s.by AS by, s.at AS at, s.why AS why, s.seq AS seq
ORDER BY s.seq LIMIT 1
"""

#: The latest logged change to `field`: who last moved it.
LAST_OF = """
MATCH (:Entity:PC {id:$pc, campaign:$slug})-[:SHEET_CHANGE]->(s:SheetChange {field:$field})
RETURN s.field AS field, s.to AS to, s.by AS by, s.at AS at, s.why AS why, s.seq AS seq
ORDER BY s.seq DESC LIMIT 1
"""

ROSTER = """
MATCH (p:Player {campaign:$slug})-[r:PLAYS]->(pc:Entity:PC {campaign:$slug})
MATCH (pc)-[:VITALS]->(v:Vitals)
RETURN p.reader AS player, coalesce(r.active, false) AS active,
       pc.id AS id, pc.name AS name, properties(v) AS vitals
ORDER BY p.reader, pc.name
"""

ONE = """
MATCH (p:Player {campaign:$slug})-[r:PLAYS]->(pc:Entity:PC {id:$pc, campaign:$slug})
MATCH (pc)-[:VITALS]->(v:Vitals)
RETURN p.reader AS player, coalesce(r.active, false) AS active,
       pc.id AS id, pc.name AS name, properties(v) AS vitals,
       v.by AS by, v.at AS at
"""

PLAYER_OF = """
MATCH (p:Player {campaign:$slug})-[:PLAYS]->(:Entity:PC {id:$pc, campaign:$slug})
RETURN p.reader AS player
"""


def system_of(tx, *, slug: str) -> str:
    """The campaign's game-system key; a table made before systems existed is 5e."""
    return str(tx.run(SYSTEM_OF, {"slug": slug, "default": DEFAULT_SYSTEM}).single()["system"])


def sheet_fields(tx, *, slug: str) -> tuple[SheetField, ...]:
    return get_system(system_of(tx, slug=slug)).SHEET_FIELDS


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
    fields = sheet_fields(tx, slug=slug)
    start = sheet.defaults(fields)
    start.update({k: hp_max for k in ("hp_current", "hp_max") if k in start})
    vitals = sheet.encode(fields, start)
    row = tx.run(CREATE, {"slug": slug, "player": player, "id": pc_id,
                          "name": name, "vitals": vitals,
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


def _changes(before: dict, after: dict) -> list[dict]:
    return [{"field": name, "from": json.dumps(before[name], sort_keys=True),
             "to": json.dumps(value, sort_keys=True)}
            for name, value in after.items() if before[name] != value]


def write_state(tx, *, slug: str, pc: str, fields: dict, by: str,
                at: str, why: str | None = None) -> dict:
    """Write the sheet, checked first so a refusal writes nothing; log each change."""
    declared = sheet_fields(tx, slug=slug)
    clean = sheet.clean(declared, dict(fields))
    row = tx.run(STAMP, {"slug": slug, "pc": pc, "by": by, "at": at}).single()
    if row is None:
        # The route already 404s a missing PC; here the PC exists but its
        # `:Vitals` is missing (a 400, so the message says so).
        raise ValueError(
            f"{pc!r} at table {slug!r} exists but has no vitals to write")
    before = sheet.decode(declared, row["stored"])
    changes = _changes(before, clean)
    tx.run(WRITE_STATE, {"slug": slug, "pc": pc, "by": by, "at": at, "why": why,
                         "fields": sheet.encode(declared, clean),
                         "changes": changes}).consume()
    # The log entries this write made carry seq `log[0]` up to, not including, `log[1]`.
    base = int(row["stored"].get("log_seq") or 0)
    return {"vitals": {**before, **clean}, "log": [base, base + len(changes)]}


def change_log(tx, *, slug: str, pc: str) -> list[dict]:
    """A character's sheet changes, newest first."""
    rows = tx.run(CHANGE_LOG, {"slug": slug, "pc": pc})
    return [{**dict(r), "from": json.loads(r["from"]), "to": json.loads(r["to"])}
            for r in rows]


def first_change_since(tx, *, slug: str, pc: str, seq: int, fields: list[str]) -> dict | None:
    """The earliest logged change to any of `fields` with seq `seq` or later, or None."""
    row = tx.run(FIRST_SINCE, {"slug": slug, "pc": pc, "seq": seq, "fields": fields}).single()
    return {**dict(row), "to": json.loads(row["to"])} if row else None


def last_change(tx, *, slug: str, pc: str, field: str) -> dict | None:
    """The latest logged change to `field`, or None."""
    row = tx.run(LAST_OF, {"slug": slug, "pc": pc, "field": field}).single()
    return {**dict(row), "to": json.loads(row["to"])} if row else None


def _decoded(system: GameSystem, row) -> dict:
    """The row with its sheet decoded, and the states the system reads off it."""
    vitals = sheet.decode(system.SHEET_FIELDS, row["vitals"])
    return {**dict(row), "vitals": vitals, "labels": system.status_labels(vitals)}


def roster(tx, *, slug: str) -> list[dict]:
    """Every character at the table, under the seat that plays it."""
    rows = list(tx.run(ROSTER, {"slug": slug}))
    system = get_system(system_of(tx, slug=slug))
    return [_decoded(system, r) for r in rows]


def one(tx, *, slug: str, pc: str) -> dict | None:
    """One character with vitals, the attribution stamp and the system's labels."""
    row = tx.run(ONE, {"slug": slug, "pc": pc}).single()
    return _decoded(get_system(system_of(tx, slug=slug)), row) if row else None


def player_of(tx, *, slug: str, pc: str) -> str | None:
    """Whose seat this character hangs under -- the write-authority anchor."""
    row = tx.run(PLAYER_OF, {"slug": slug, "pc": pc}).single()
    return str(row["player"]) if row else None
