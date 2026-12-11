"""The solo play log: one `:SoloSession` per sitting, and its `:SoloEvent`s in order.

Apparatus, like `:Vitals` (no `plane`; carries `campaign` for `delete_campaign`). An
event is `{id, seq, at, kind, ...}`; what else it holds depends on its kind and is stored
as one JSON string. The escalation die is battle state here, read back from the log,
never sheet state; its rules are the campaign's system's (`ESCALATION`). So are battle
positions: `position` events, written and replayed by `backend/campaign/battle.py`, and
foes: `foe` and `foe_attack` events, written and replayed by `backend/campaign/foes.py`.
"""

from __future__ import annotations

import json
import uuid

from backend.campaign.characters import system_of
from backend.system import get_system

KINDS = ("turn", "roll", "sheet_change", "battle_start", "round", "battle_end", "position",
         "foe", "foe_attack")
BATTLE_KINDS = ("battle_start", "round", "battle_end")

PC_NAME = """
MATCH (pc:Entity:PC {id:$pc, campaign:$slug}) RETURN pc.name AS name
"""

LATEST = """
MATCH (s:SoloSession {campaign:$slug, pc:$pc})
RETURN properties(s) AS s ORDER BY s.number DESC LIMIT 1
"""

CREATE = """
OPTIONAL MATCH (old:SoloSession {campaign:$slug})
WITH count(old) AS before
CREATE (s:SoloSession {id:$id, campaign:$slug, pc:$pc, name:$name, started_at:$at,
                       number: before + 1, next_seq: 0})
RETURN properties(s) AS s
"""

ONE = "MATCH (s:SoloSession {id:$id}) RETURN properties(s) AS s"

#: Takes the session's write lock, so a decision on a change is made on what it reads.
LOCK = "MATCH (s:SoloSession {id:$id}) SET s.locked_at = $at RETURN properties(s) AS s"

#: Taking the session's write lock first, so two writers can't share a seq.
APPEND = """
MATCH (s:SoloSession {id:$session})
SET s.next_seq = s.next_seq + 1
WITH s
CREATE (s)-[:SOLO_EVENT]->(e:SoloEvent {
    id: s.id + '#' + toString(s.next_seq), session: s.id, campaign: s.campaign,
    seq: s.next_seq, at: $at, kind: $kind, data: $data})
RETURN properties(e) AS e
"""

EVENTS = """
MATCH (e:SoloEvent {session:$session}) WHERE e.seq > $after
RETURN properties(e) AS e ORDER BY e.seq
"""

EVENT = "MATCH (e:SoloEvent {id:$id, session:$session}) RETURN properties(e) AS e"

SET_DATA = "MATCH (e:SoloEvent {id:$id}) SET e.data = $data"

LAST_BATTLE = """
MATCH (e:SoloEvent {session:$session}) WHERE e.kind IN $kinds
RETURN properties(e) AS e ORDER BY e.seq DESC LIMIT 1
"""


def _session(props: dict) -> dict:
    return {k: props[k] for k in ("id", "campaign", "pc", "name", "started_at")}


def _event(props: dict) -> dict:
    return {**json.loads(props["data"]),
            **{k: props[k] for k in ("id", "seq", "at", "kind")}}


def start(tx, *, slug: str, pc: str, at: str, fresh: bool = False) -> dict:
    """The character's latest session at this table, or a new one when `fresh` or none."""
    row = tx.run(PC_NAME, {"slug": slug, "pc": pc}).single()
    if row is None:
        raise ValueError(f"no character {pc!r} at table {slug!r}")
    if not fresh:
        latest = tx.run(LATEST, {"slug": slug, "pc": pc}).single()
        if latest is not None:
            return _session(latest["s"])
    made = tx.run(CREATE, {"id": f"solo-{uuid.uuid4().hex[:12]}", "slug": slug, "pc": pc,
                           "name": row["name"], "at": at}).single()
    return _session(made["s"])


def session(tx, *, session_id: str) -> dict | None:
    row = tx.run(ONE, {"id": session_id}).single()
    return _session(row["s"]) if row else None


def lock(tx, *, session_id: str, at: str) -> dict | None:
    """The session, write-locked until the transaction ends."""
    row = tx.run(LOCK, {"id": session_id, "at": at}).single()
    return _session(row["s"]) if row else None


def append(tx, *, session_id: str, kind: str, data: dict, at: str) -> dict:
    if kind not in KINDS:
        raise ValueError(f"unknown event kind {kind!r}; known: {', '.join(KINDS)}")
    row = tx.run(APPEND, {"session": session_id, "kind": kind, "at": at,
                          "data": json.dumps(data, sort_keys=True)}).single()
    if row is None:
        raise LookupError(f"no solo session {session_id!r}")
    return _event(row["e"])


def events(tx, *, session_id: str, after: int = 0) -> list[dict]:
    """The session's events in order; only those after seq `after` when given."""
    return [_event(r["e"]) for r in tx.run(EVENTS, {"session": session_id, "after": after})]


def event(tx, *, session_id: str, event_id: str) -> dict | None:
    row = tx.run(EVENT, {"session": session_id, "id": event_id}).single()
    return _event(row["e"]) if row else None


def finish_turn(tx, *, event_id: str, reply: str, checks: list, at: str,
                quotes: list | None = None, rulings: list | None = None,
                local_command: bool = False) -> dict:
    """Fill a turn's reply in place: the turn keeps its seq ahead of its rolls.

    `quotes` are the ones the checks verified (`checks.verified_quotes`), each with
    the book's own words, so a screen draws the book from the server, not the model.
    `rulings` are the GM's `make_ruling` calls, which a screen draws as invented.
    """
    row = tx.run("MATCH (e:SoloEvent {id:$id, kind:'turn'}) RETURN properties(e) AS e",
                 {"id": event_id}).single()
    if row is None:
        raise LookupError(f"no turn {event_id!r}")
    data = {**json.loads(row["e"]["data"]), "reply": reply, "checks": checks,
            "quotes": quotes or [], "rulings": rulings or [], "replied_at": at}
    if local_command:
        data["local_command"] = True
    tx.run(SET_DATA, {"id": event_id, "data": json.dumps(data, sort_keys=True)}).consume()
    return {**_event(row["e"]), **data}


def battle(tx, *, session_id: str) -> dict | None:
    """`{round, escalation}` while a battle is on, else None."""
    row = tx.run(LAST_BATTLE, {"session": session_id, "kinds": list(BATTLE_KINDS)}).single()
    if row is None or row["e"]["kind"] != "round":
        return None
    last = _event(row["e"])
    return {"round": last["round"], "escalation": last["escalation"]}


def escalate(tx, *, session_id: str, action: str, at: str, hold: bool = False) -> dict:
    """Start a battle, advance it a round, or end it; the die follows the system's rule."""
    held = lock(tx, session_id=session_id, at=at)
    if held is None:
        raise LookupError(f"no solo session {session_id!r}")
    system = get_system(system_of(tx, slug=held["campaign"]))
    die = system.ESCALATION
    if die is None:
        raise ValueError(f"{system.NAME} has no escalation die")
    now = battle(tx, session_id=session_id)

    def log(kind: str, data: dict) -> dict:
        return append(tx, session_id=session_id, kind=kind, data=data, at=at)

    if action == "start":
        if now is not None:
            raise ValueError(f"a battle is already on (round {now['round']})")
        log("battle_start", {})
        return log("round", {"round": 1, "escalation": die.start, "at_cap": False})
    if now is None:
        raise ValueError("no battle is on; start one first")
    if action == "advance":
        value = now["escalation"] if hold else min(die.cap, now["escalation"] + die.step)
        return log("round", {"round": now["round"] + 1, "escalation": value,
                             "held": hold, "at_cap": value >= die.cap})
    if action == "end":
        return log("battle_end", {"rounds": now["round"]})
    raise ValueError(f"unknown action {action!r}; use start, advance or end")
