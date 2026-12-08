"""Sheet changes in solo play: applied at once, or held for the player's OK, and undoable.

A change is a `sheet_change` event. Its first event says what it does (`status` is
`applied`, or `proposed` when the system's `needs_ok` names a death); later events with
`change` set to its id say what became of it (`applied` on accept, `rejected`, `undone`).
Every write goes through `characters.write_state`, so the sheet stays the only record and
its `:SheetChange` log carries `why`: the turn or roll id, or `undo:<change id>`.
"""

from __future__ import annotations

from backend.campaign import characters, solo_log
from backend.system import FieldKind, get_system
from backend.system import sheet as sheet_checks

GM = "gm"


class Conflict(ValueError):
    """The change can't do that now; the message names what is in the way."""


def _session(tx, session_id: str, at: str) -> dict:
    """The session, locked first: two decisions on one change never both read it as open."""
    held = solo_log.lock(tx, session_id=session_id, at=at)
    if held is None:
        raise LookupError(f"no solo session {session_id!r}")
    return held


def _next(field, current: object, entry: dict) -> object:
    ways = [k for k in ("value", "delta", "add", "remove") if k in entry]
    if len(ways) != 1:
        raise ValueError(f"{field.name}: give exactly one of value, delta, add or remove")
    way = ways[0]
    if way == "value":
        return entry["value"]
    if way == "delta":
        if field.kind is not FieldKind.WHOLE or isinstance(entry["delta"], bool) \
                or not isinstance(entry["delta"], int):
            raise ValueError(f"{field.name}: a delta is a whole number, for number fields")
        return int(current) + entry["delta"]
    if field.kind is not FieldKind.WORDS:
        raise ValueError(f"{field.name}: add and remove are for lists of words")
    words = [str(w).strip() for w in entry[way]]
    if way == "add":
        return [*current, *words]
    gone = {w.lower() for w in words}
    return [w for w in current if w.strip().lower() not in gone]


def _plan(tx, slug: str, pc: str, changes: list[dict]) -> dict:
    """`{field: {from, to}}` for what would move; refuses, loudly, on any fault."""
    declared = {f.name: f for f in characters.sheet_fields(tx, slug=slug)}
    now = characters.one(tx, slug=slug, pc=pc)
    if now is None:
        raise LookupError(f"no character {pc!r} at table {slug!r}")
    sheet = now["vitals"]
    after = dict(sheet)
    if not changes:
        raise ValueError("no changes given")
    for entry in changes:
        name = str(entry.get("field") or "")
        field = declared.get(name)
        if field is None:
            raise ValueError(f"not a sheet field here: {name!r}")
        if not field.in_play:
            raise ValueError(f"{name} doesn't change in play; the player edits it")
        after[name] = _next(field, after[name], entry)
    moved = {n: v for n, v in after.items() if v != sheet[n]}
    # Checked like any write (ranges, list sizes); nothing is written yet.
    clean = sheet_checks.clean(declared.values(), moved) if moved else {}
    return {n: {"from": sheet[n], "to": v} for n, v in clean.items() if v != sheet[n]}


def _write(tx, held: dict, fields: dict, *, back: bool, by: str, why: str, at: str) -> list:
    values = {n: (d["from"] if back else d["to"]) for n, d in fields.items()}
    out = characters.write_state(tx, slug=held["campaign"], pc=held["pc"], fields=values,
                                 by=by, at=at, why=why)
    return out["log"]


def change(tx, *, session_id: str, changes: list[dict], reason: str, source: str, at: str,
           by: str = GM) -> dict:
    """Apply a change, or hold it as a proposal when the system says it needs an OK."""
    held = _session(tx, session_id, at)
    fields = _plan(tx, held["campaign"], held["pc"], changes)
    if not fields:
        raise ValueError("that changes nothing on the sheet")
    system = get_system(characters.system_of(tx, slug=held["campaign"]))
    why_ok = "; ".join(w for n, d in fields.items() if
                      (w := system.needs_ok(n, d["from"], d["to"])))
    data = {"status": "proposed" if why_ok else "applied", "change": None, "pc": held["pc"],
            "fields": fields, "reason": reason, "source": source, "by": by,
            "needs_ok": why_ok, "sheet_log": None}
    if not why_ok:
        data["sheet_log"] = _write(tx, held, fields, back=False, by=by, why=source, at=at)
    return solo_log.append(tx, session_id=session_id, kind="sheet_change", data=data, at=at)


def _changes(tx, session_id: str) -> list[dict]:
    return [e for e in solo_log.events(tx, session_id=session_id) if e["kind"] == "sheet_change"]


def _fate(all_changes: list[dict], change_id: str) -> tuple[dict, dict]:
    """The change's first event and its latest (itself, if nothing has followed)."""
    first = next((e for e in all_changes if e["id"] == change_id), None)
    if first is None or first.get("change"):
        raise LookupError(f"no change {change_id!r} in this session")
    later = [e for e in all_changes if e.get("change") == change_id]
    return first, (later[-1] if later else first)


def pending(tx, *, session_id: str) -> list[dict]:
    """Proposals still waiting for an OK, oldest first."""
    all_changes = _changes(tx, session_id)
    return [e for e in all_changes if not e.get("change")
            and _fate(all_changes, e["id"])[1]["status"] == "proposed"]


def _named(all_changes: list[dict], hit: dict) -> str:
    """Who made a logged sheet change: a change in this session by id, else who and when."""
    for e in all_changes:
        span = e.get("sheet_log")
        if span and span[0] <= hit["seq"] < span[1]:
            which = e.get("change") or e["id"]
            done = f"the undo of change {which}" if e["status"] == "undone" else f"change {which}"
            return f"{done} set {hit['field']} to {hit['to']}"
    return f"{hit['by']} set {hit['field']} to {hit['to']} at {hit['at']}"


def _in_the_way(tx, held: dict, all_changes: list[dict], field: str, since: int) -> str:
    """Name the change that moved `field` at sheet-log seq `since` or later, or ""."""
    hit = characters.first_change_since(tx, slug=held["campaign"], pc=held["pc"],
                                        seq=since, fields=[field])
    return _named(all_changes, hit) if hit else ""


def accept(tx, *, session_id: str, change_id: str, at: str) -> dict:
    held = _session(tx, session_id, at)
    all_changes = _changes(tx, session_id)
    first, latest = _fate(all_changes, change_id)
    if latest["status"] != "proposed":
        raise Conflict(f"{change_id} is {latest['status']}, not waiting for an OK")
    sheet = characters.one(tx, slug=held["campaign"], pc=held["pc"])["vitals"]
    for name, d in first["fields"].items():
        if sheet[name] != d["from"]:
            hit = characters.last_change(tx, slug=held["campaign"], pc=held["pc"], field=name)
            what = _named(all_changes, hit) if hit else "the sheet moved"
            raise Conflict(f"{name} is {sheet[name]} now, not {d['from']} ({what}). "
                           "Reject this one and make the change again.")
    span = _write(tx, held, first["fields"], back=False, by=first["by"],
                  why=first["source"], at=at)
    return solo_log.append(tx, session_id=session_id, kind="sheet_change", at=at, data={
        "status": "applied", "change": change_id, "pc": held["pc"], "fields": first["fields"],
        "reason": first["reason"], "source": first["source"], "by": first["by"],
        "needs_ok": first["needs_ok"], "sheet_log": span})


def reject(tx, *, session_id: str, change_id: str, at: str) -> dict:
    held = _session(tx, session_id, at)
    first, latest = _fate(_changes(tx, session_id), change_id)
    if latest["status"] != "proposed":
        raise Conflict(f"{change_id} is {latest['status']}, not waiting for an OK")
    return solo_log.append(tx, session_id=session_id, kind="sheet_change", at=at, data={
        "status": "rejected", "change": change_id, "pc": held["pc"],
        "fields": first["fields"], "sheet_log": None})


def undo(tx, *, session_id: str, change_id: str, at: str, by: str = GM) -> dict:
    """Write the earlier values back, once, unless a later change to a field is in the way."""
    held = _session(tx, session_id, at)
    all_changes = _changes(tx, session_id)
    first, latest = _fate(all_changes, change_id)
    if latest["status"] == "undone":
        raise Conflict(f"{change_id} was already undone by {latest['id']}")
    if latest["status"] != "applied":
        raise Conflict(f"{change_id} is {latest['status']}; only an applied change is undone")
    end = latest["sheet_log"][1]
    for name in first["fields"]:
        if blocker := _in_the_way(tx, held, all_changes, name, end):
            raise Conflict(f"can't undo {change_id}: {blocker} since")
    back = {n: {"from": d["to"], "to": d["from"]} for n, d in first["fields"].items()}
    span = _write(tx, held, first["fields"], back=True, by=by, why=f"undo:{change_id}", at=at)
    return solo_log.append(tx, session_id=session_id, kind="sheet_change", at=at, data={
        "status": "undone", "change": change_id, "pc": held["pc"], "fields": back,
        "by": by, "sheet_log": span})
