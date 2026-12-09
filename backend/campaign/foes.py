"""Foes in a solo battle: their stat blocks, hit points and attacks, as events in the log.

A foe is battle state, like a position (`battle`): it lives between the current battle's
`battle_start` and `battle_end` and is rebuilt from the log. Three writers, each one event:

- `add`: copies a stat block into the battle (`foe` event, action `add`) with its starting
  state from the system (hit points, or a mob's shared pool; extra powers on or off),
  and puts it on the board as a combatant through `battle.place`.
- `attack`: code resolves one of a foe's attacks against the hero's own defense, logs it
  (`foe_attack`: the roll, the outcome, each trigger fired, the sheet changes), and writes
  those changes through `solo_changes.change`, whose source is the attack's event id. A
  limited-use power the system counts is refused once spent.
- `hurt`: the damage a logged roll dealt to a foe (`foe` event, action `hurt`): the roll's
  total, doubled or halved when asked, each roll spent once; with the state after it as the
  system works it out (a mob's damage spills). A foe the system calls
  bloodied is marked on the board; one that is down leaves it.

Every event stores what it did in full, so replaying needs no system. The rules (pools,
limits, defenses, triggers) are the campaign's system's (`FoeSystem`), never this file's.
A refusal raises ValueError and writes nothing.
"""

from __future__ import annotations

import random
from collections.abc import Iterator

from backend.campaign import battle, characters, solo_changes, solo_log
from backend.system import FoeSystem, get_foe_system

ADD, HURT = "add", "hurt"


# --- the roster, replayed -----------------------------------------------------------------

def _apply(roster: dict[str, dict], event: dict) -> None:
    if event["kind"] == "round":
        for foe in roster.values():
            foe["used_this_round"] = {}
    elif event["kind"] == "foe" and event["action"] == ADD:
        roster[event["who"]] = {"name": event["who"], "block": event["block"],
                                "state": dict(event["state"]), "used": {},
                                "used_this_round": {}}
    elif event["kind"] == "foe" and event["who"] in roster:
        roster[event["who"]]["state"] = dict(event["state"])
    elif event["kind"] == "foe_attack" and event["foe"] in roster:
        foe = roster[event["foe"]]
        for spent in (foe["used"], foe["used_this_round"]):
            spent[event["attack"]] = spent.get(event["attack"], 0) + 1


def replay(events: list[dict]) -> Iterator[tuple[dict, dict[str, dict] | None]]:
    """Each event with the foes as they stood just before it, the roster it was written
    against (None while no battle is on). The roster is live: copy what you keep."""
    roster: dict[str, dict] | None = None
    for event in events:
        yield event, roster
        if event["kind"] == "battle_start":
            roster = {}
        elif event["kind"] == "battle_end":
            roster = None
        elif roster is not None:
            _apply(roster, event)


def _now(events: list[dict]) -> dict[str, dict] | None:
    roster = None
    for event, roster in replay([*events, {"kind": "end of log"}]):
        pass
    return roster


def roster(tx, *, session_id: str) -> list[dict] | None:
    """Every foe added to the battle that is on, in the order they joined (down ones too);
    None if no battle is on."""
    if solo_log.session(tx, session_id=session_id) is None:
        raise LookupError(f"no solo session {session_id!r}")
    now = _now(solo_log.events(tx, session_id=session_id))
    return None if now is None else [dict(f) for f in now.values()]


# --- the writers --------------------------------------------------------------------------

def _text(args: dict, key: str) -> str:
    return str(args.get(key) or "").strip()


class _Battle:
    """The session, locked, in a battle, with its system, foes and board."""

    def __init__(self, tx, session_id: str, at: str):
        held = solo_log.lock(tx, session_id=session_id, at=at)
        if held is None:
            raise LookupError(f"no solo session {session_id!r}")
        self.tx, self.session_id, self.at, self.held = tx, session_id, at, held
        self.system: FoeSystem = get_foe_system(characters.system_of(tx, slug=held["campaign"]))
        self.round = solo_log.battle(tx, session_id=session_id)
        if self.round is None:
            raise ValueError("no battle is on; start one with the escalation die first")
        self.foes = _now(solo_log.events(tx, session_id=session_id)) or {}
        self.board = {c["name"]: c for c in battle.board(tx, session_id=session_id) or []}

    def foe(self, asked: str) -> dict:
        if not asked:
            raise ValueError("name the foe (`foe`)")
        for name, foe in self.foes.items():
            if name.lower() == asked.lower():
                if foe["state"].get("down"):
                    raise ValueError(f"{name} is down")
                if name not in self.board:
                    raise ValueError(f"{name} has left the board")
                return foe
        have = ", ".join(n for n, f in self.foes.items() if not f["state"].get("down"))
        raise ValueError(f"no foe {asked!r} in this battle (foes: {have or 'none'})")

    def is_hero(self, asked: str) -> bool:
        return asked.lower() in {self.held["name"].lower(), self.held["pc"].lower()}

    def place(self, **args) -> dict:
        return battle.place(self.tx, session_id=self.session_id, args=args, at=self.at)

    def log(self, kind: str, data: dict) -> dict:
        return solo_log.append(self.tx, session_id=self.session_id, kind=kind, data=data,
                               at=self.at)


def _free_name(fight: _Battle, base: str) -> str:
    taken = {n.lower() for n in [*fight.board, *fight.foes, fight.held["name"]]}
    name, n = base, 1
    while name.lower() in taken:
        n += 1
        name = f"{base} {n}"
    return name


def add(tx, *, session_id: str, block: dict, args: dict, at: str) -> dict:
    """Copy a stat block into the battle and put the foe on the board. `args`: `range`, and
    optionally `who` (a name; default the block's, numbered if taken), `role` (default the
    system's for the block), `count` (a group sharing one pool), `extras`, `flees`."""
    fight = _Battle(tx, session_id, at)
    count = args.get("count") or 1
    extras = args.get("extras") or False
    if not isinstance(extras, bool):
        raise ValueError(f"`extras` is true or false, not {extras!r}")
    state = fight.system.new_foe(block, count=count, extras=extras)
    name = _text(args, "who")
    if any(name.lower() == had.lower() for had in fight.foes):
        raise ValueError(f"{name} has already been in this battle; give this foe its own name")
    name = name or _free_name(fight, str(block["name"]))
    placed = fight.place(action="add", who=name, side=battle.FOE,
                         role=_text(args, "role") or fight.system.foe_role(block),
                         range=_text(args, "range"), flees=args.get("flees") or False)
    event = fight.log("foe", {"action": ADD, "who": placed["who"], "monster": block["name"],
                              "block": dict(block), "state": state})
    return {**event, "board": placed["board"]}


def _attack_of(block: dict, asked: str) -> dict:
    for attack in block.get("attacks") or ():
        if str(attack["name"]).lower() == asked.lower():
            return attack
    have = ", ".join(a["name"] for a in block.get("attacks") or ()) or "none"
    raise ValueError(f"{block['name']} has no attack {asked!r}; it has: {have}")


def _check_limit(fight: _Battle, foe: dict, attack: dict) -> None:
    counted = fight.system.foe_limit(attack.get("limited_use"))
    if counted is None:
        return
    uses, per = counted
    spent = (foe["used"] if per == "battle" else foe["used_this_round"]).get(attack["name"], 0)
    if spent >= uses:
        raise ValueError(f"{foe['name']} has already used {attack['name']} "
                         f"({attack['limited_use']}) this {per}")


def attack(tx, *, session_id: str, args: dict, at: str,
           rng: random.Random | None = None) -> dict:
    """Resolve one foe attack on the hero; returns `{event, sheet_change}` (the change is
    None when the attack changes nothing, and `proposed` when it waits for an OK)."""
    fight = _Battle(tx, session_id, at)
    foe = fight.foe(_text(args, "foe"))
    target = _text(args, "target")
    if not fight.is_hero(target):
        raise ValueError(f"in solo play a foe attacks {fight.held['name']}; narrate attacks "
                         f"on others")
    chosen = _attack_of(foe["block"], _text(args, "attack"))
    _check_limit(fight, foe, chosen)
    held = fight.held
    sheet = characters.one(tx, slug=held["campaign"], pc=held["pc"])["vitals"]
    defense = fight.system.hero_defense(sheet, chosen["defense"])
    result = fight.system.resolve_foe_attack(foe["block"], chosen["name"], defense, rng=rng)
    changes = fight.system.foe_attack_changes(sheet, result)
    event = fight.log("foe_attack", {
        **result.to_record(), "foe": foe["name"], "attack": chosen["name"],
        "target": held["name"], "defense": chosen["defense"],
        "limited_use": chosen.get("limited_use"), "round": fight.round["round"],
        "damage_dice": chosen.get("hit_damage") if result.hit else chosen.get("miss_damage"),
        "changes": changes})
    change = None
    if changes:
        change = solo_changes.change(tx, session_id=session_id, changes=changes,
                                     reason=f"{foe['name']}: {chosen['name']}",
                                     source=event["id"], at=at)
    return {"event": event, "sheet_change": change}


#: How a damage roll's total becomes the damage dealt.
SCALES = {"": lambda total: total, "double": lambda total: total * 2,
          "half": lambda total: total // 2}


def damage_of(rolled: dict, scale: str) -> int:
    """The damage a logged roll deals: its total, doubled or halved (rounded down)."""
    if scale not in SCALES:
        raise ValueError(f"unknown `scale` {scale!r}; use double or half")
    return max(0, SCALES[scale](int(rolled["total"])))


def hurt(tx, *, session_id: str, args: dict, at: str) -> dict:
    """Take a logged damage `roll` off a foe: its total, or `scale` double or half. An
    `amount`, if given, must be that damage. Each roll hurts one foe once."""
    fight = _Battle(tx, session_id, at)
    foe = fight.foe(_text(args, "foe"))
    roll_id = _text(args, "roll")
    if not roll_id:
        raise ValueError("name the logged damage roll (`roll`)")
    rolled = solo_log.event(tx, session_id=session_id, event_id=roll_id)
    if rolled is None or rolled["kind"] != "roll":
        raise ValueError(f"no roll {roll_id!r} in this session")
    spent = [e for e in solo_log.events(tx, session_id=session_id)
             if e["kind"] == "foe" and e.get("roll") == roll_id]
    if spent:
        raise ValueError(f"roll {roll_id} already hurt {spent[0]['who']}; roll damage for "
                         "each foe")
    scale = _text(args, "scale").lower()
    amount = damage_of(rolled, scale)
    asked = args.get("amount")
    if asked is not None and asked != amount:
        raise ValueError(f"roll {roll_id} deals {amount} damage, not {asked!r}")
    before = foe["state"]
    after = fight.system.hurt_foe(before, amount)
    event = fight.log("foe", {"action": HURT, "who": foe["name"], "amount": amount,
                              "roll": roll_id, "scale": scale, "why": _text(args, "why"),
                              "state": after})
    on_board = fight.board[foe["name"]]
    if after["down"]:
        fight.place(action="remove", who=foe["name"])
    elif after["bloodied"] and not on_board["bloodied"]:
        fight.place(action="mark", who=foe["name"])
    return event


__all__ = ["add", "attack", "hurt", "replay", "roster"]
