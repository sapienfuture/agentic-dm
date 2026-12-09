"""Battle positions: who is in the fight, at what range from the hero, engaged with whom.

Positions are battle state in the solo log (`solo_log`), never sheet state: each move is a
`position` event, and the board is rebuilt from the log between the current battle's
`battle_start` and its `battle_end`. `place` is the one writer. It checks a move against the
campaign's system (`PositionSystem`: its range words, roles and intents) and refuses
anything else with a ValueError, writing nothing.

Each event stores what it did in full (the range each side ends at), so replaying the log
needs no system. Range words, roles and intents come from the system, never from here.

Actions:
- add: a combatant joins at a range apart from the hero, with a role; a foe may be set to
  flee once bloodied.
- engage: two combatants (or one and the hero) become engaged. A foe's engage carries its
  intent; an intercept is an engage made out of turn.
- disengage: a combatant (or the hero) tries to leave engagement, naming the logged roll
  for it. A failed try is logged and changes nothing.
- move: a combatant that is not engaged moves to another range apart from the hero.
- hold: a foe stays where it is, logging its intent.
- mark: a combatant is bloodied.
- remove: a combatant leaves the battle (defeated or fled).

Every foe move (engage, disengage, move, hold) carries an intent the system declares.
"""

from __future__ import annotations

from collections.abc import Iterator

from backend.campaign import solo_log
from backend.campaign.characters import system_of
from backend.system import PositionSystem, get_position_system

FOE, ALLY = "foe", "ally"
SIDES = (FOE, ALLY)
ACTIONS = ("add", "engage", "disengage", "move", "hold", "mark", "remove")
#: Foe actions that must carry an intent.
NEEDS_INTENT = ("engage", "disengage", "move", "hold")


# --- the board, replayed ------------------------------------------------------------------

def _add(board: dict[str, dict], event: dict, hero: str) -> None:
    board[event["who"]] = {
        "name": event["who"], "role": event.get("role") or "", "side": event["side"],
        "range": event["range"], "engaged_with": [], "flees": bool(event.get("flees")),
        "bloodied": False}


def _engage(board: dict[str, dict], event: dict, hero: str) -> None:
    who, target = event["who"], event["target"]
    for one, other in ((who, target), (target, who)):
        if one in board and other not in board[one]["engaged_with"]:
            board[one]["engaged_with"].append(other)
    for name, at in (event.get("ranges") or {}).items():
        if name in board:
            board[name]["range"] = at


def _disengage(board: dict[str, dict], event: dict, hero: str) -> None:
    if not event.get("success", True):
        return
    who, left = event["who"], list(event.get("left") or ())
    for other in left:
        for one, two in ((who, other), (other, who)):
            if one in board and two in board[one]["engaged_with"]:
                board[one]["engaged_with"].remove(two)
    for name in (left if who == hero else [who]):
        if name in board:
            board[name]["range"] = event["range"]


def _move(board: dict[str, dict], event: dict, hero: str) -> None:
    board[event["who"]]["range"] = event["range"]


def _mark(board: dict[str, dict], event: dict, hero: str) -> None:
    board[event["who"]]["bloodied"] = True


def _remove(board: dict[str, dict], event: dict, hero: str) -> None:
    board.pop(event["who"], None)
    for combatant in board.values():
        if event["who"] in combatant["engaged_with"]:
            combatant["engaged_with"].remove(event["who"])


_APPLY = {"add": _add, "engage": _engage, "disengage": _disengage, "move": _move,
          "mark": _mark, "remove": _remove}


def _apply(board: dict[str, dict], event: dict, hero: str) -> None:
    """Change `board` (name -> combatant) by one position event, as written. A hold only
    logs a foe's intent, so it changes nothing."""
    change = _APPLY.get(event["action"])
    if change is not None:
        change(board, event, hero)


def replay(events: list[dict], hero: str) -> Iterator[tuple[dict, dict[str, dict] | None]]:
    """Each event with the board just after it (None while no battle is on)."""
    board: dict[str, dict] | None = None
    for event in events:
        if event["kind"] == "battle_start":
            board = {}
        elif event["kind"] == "battle_end":
            board = None
        elif event["kind"] == "position" and board is not None:
            _apply(board, event, hero)
        yield event, board


def _now(events: list[dict], hero: str) -> dict[str, dict] | None:
    board = None
    for _, board in replay(events, hero):
        pass
    return board


def _listed(board: dict[str, dict] | None) -> list[dict] | None:
    if board is None:
        return None
    return [{**c, "engaged_with": list(c["engaged_with"])} for c in board.values()]


def board(tx, *, session_id: str) -> list[dict] | None:
    """Every combatant in the battle that is on, in the order they joined; None if none is."""
    found = solo_log.session(tx, session_id=session_id)
    if found is None:
        raise LookupError(f"no solo session {session_id!r}")
    return _listed(_now(solo_log.events(tx, session_id=session_id), found["name"]))


def describe(combatants: list[dict], system: PositionSystem, hero: str) -> list[str]:
    """The board for the GM's briefing, in the system's words: one line a combatant, then a
    line of guidance for each role on the board."""
    words = system.POSITIONING
    lines = [f"Board (ranges from {hero}):"]
    for c in combatants:
        where = (f"{words.engaged} with {', '.join(c['engaged_with'])}" if c["engaged_with"]
                 else c["range"])
        notes = [words.bloodied] if c["bloodied"] else []
        notes += [f"flees once {words.bloodied}"] if c["flees"] else []
        role = f"{c['role']}, {c['side']}" if c["role"] else c["side"]
        lines.append(f"- {c['name']} ({role}): {where}" + "".join(f"; {n}" for n in notes))
    if not combatants:
        lines.append("- nobody yet; add each combatant with `position` as it joins.")
    present = list(dict.fromkeys(c["role"] for c in combatants if c["role"]))
    if present:
        lines.append("Play each foe to its role, and log its intent before it moves:")
        lines += [f"- {role}: {system.ROLES[role]}" for role in present if role in system.ROLES]
    return lines


# --- the writer ---------------------------------------------------------------------------

def _text(args: dict, key: str) -> str:
    return str(args.get(key) or "").strip()


def _flag(args: dict, key: str, default: bool) -> bool:
    value = args.get(key, default)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ValueError(f"`{key}` is true or false, not {value!r}")
    return value


class _Check:
    """One move's checks against the system and the board as it stands."""

    def __init__(self, system: PositionSystem, board: dict[str, dict], hero: str, pc: str,
                 events: list[dict]):
        self.system, self.board, self.hero, self.pc = system, board, hero, pc
        self.events = events

    def is_hero(self, name: str) -> bool:
        return name.lower() in {self.hero.lower(), self.pc.lower()}

    def known(self, name: str) -> str:
        """The combatant's name as the board has it, or the hero's."""
        if not name:
            raise ValueError("name the combatant (`who`)")
        if self.is_hero(name):
            return self.hero
        for have in self.board:
            if have.lower() == name.lower():
                return have
        on = ", ".join(self.board) or "nobody"
        raise ValueError(f"no combatant {name!r} in this battle (on the board: {on})")

    def range(self, word: str, *, apart: bool = True) -> str:
        words = self.system.POSITIONING
        allowed = words.apart if apart else words.ranges
        for have in allowed:
            if have.lower() == word.lower():
                return have
        if apart and word.lower() == words.engaged.lower():
            raise ValueError(f"{words.engaged!r} is a link: use `engage` with a target")
        raise ValueError(f"unknown range {word!r}; {self.system.NAME} has: "
                         f"{', '.join(allowed)}")

    def role(self, word: str, *, required: bool) -> str:
        if not word and not required:
            return ""
        for have in self.system.ROLES:
            if have.lower() == word.lower():
                return have
        raise ValueError(f"unknown role {word!r}; {self.system.NAME} has: "
                         f"{', '.join(self.system.ROLES)}")

    def intent(self, who: str, action: str, word: str) -> str:
        if who == self.hero or self.board[who]["side"] != FOE:
            return self.intent_word(word) if word else ""
        if not word:
            if action in NEEDS_INTENT:
                raise ValueError(f"{who} is a foe: log its intent with this move "
                                 f"({', '.join(self.system.INTENTS)})")
            return ""
        intent = self.intent_word(word)
        if action not in self.system.INTENTS[intent]:
            fits = [i for i, acts in self.system.INTENTS.items() if action in acts]
            raise ValueError(f"intent {intent!r} doesn't fit a {action}; "
                             f"a {action} may be: {', '.join(fits) or 'none'}")
        return intent

    def intent_word(self, word: str) -> str:
        for have in self.system.INTENTS:
            if have.lower() == word.lower():
                return have
        raise ValueError(f"unknown intent {word!r}; {self.system.NAME} has: "
                         f"{', '.join(self.system.INTENTS)}")

    def roll(self, roll_id: str, who: str) -> str:
        check = self.system.POSITIONING.leave_check
        if not roll_id:
            raise ValueError(f"leaving engagement needs a {check} check: roll it, then name "
                             f"the roll's id as `roll`")
        if not any(e["kind"] == "roll" and e["id"] == roll_id for e in self.events):
            raise ValueError(f"no roll {roll_id!r} in this session")
        turn = max((e["seq"] for e in self.events if e["kind"] == "turn"), default=0)
        if not any(e["id"] == roll_id and e["seq"] > turn for e in self.events):
            raise ValueError(f"roll {roll_id!r} was made before this turn; roll the {check} "
                             "now")
        if any(e["kind"] == "position" and e.get("roll") == roll_id for e in self.events):
            raise ValueError(f"roll {roll_id!r} already decided a {check}")
        return roll_id

    def engaged(self, who: str) -> list[str]:
        if who == self.hero:
            return [n for n, c in self.board.items() if self.hero in c["engaged_with"]]
        return list(self.board[who]["engaged_with"])


def _event(check: _Check, args: dict) -> dict:
    """The position event a move writes, after every check; raises ValueError."""
    action = _text(args, "action").lower()
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}; use {', '.join(ACTIONS)}")
    words = check.system.POSITIONING
    asked = _text(args, "who")
    if action == "add":
        if not asked:
            raise ValueError("name the combatant (`who`)")
        if check.is_hero(asked) or any(n.lower() == asked.lower() for n in check.board):
            raise ValueError(f"{asked} is already in this battle")
        side = _text(args, "side").lower() or FOE
        if side not in SIDES:
            raise ValueError(f"unknown side {side!r}; use {' or '.join(SIDES)}")
        return {"action": action, "who": asked, "side": side,
                "role": check.role(_text(args, "role"), required=side == FOE),
                "range": check.range(_text(args, "range")), "flees": _flag(args, "flees", False)}
    who = check.known(asked)
    if action in ("hold", "move", "mark", "remove") and who == check.hero:
        raise ValueError(f"ranges are measured from {check.hero}: move the others instead")
    intent = check.intent(who, action, _text(args, "intent"))
    out = {"action": action, "who": who, **({"intent": intent} if intent else {})}
    if action == "engage":
        target = check.known(_text(args, "target"))
        if target == who:
            raise ValueError(f"{who} cannot engage itself")
        if target in check.engaged(who):
            raise ValueError(f"{who} is already {words.engaged} with {target}")
        if check.hero in (who, target):
            other = target if who == check.hero else who
            ranges = {other: words.engaged}
        else:
            ranges = {who: check.board[target]["range"]}
        return {**out, "target": target, "ranges": ranges}
    if action == "disengage":
        if not check.engaged(who):
            raise ValueError(f"{who} is not {words.engaged} with anyone")
        roll_id = check.roll(_text(args, "roll"), who)
        success = _flag(args, "success", True)
        to = check.range(_text(args, "range") or words.apart[0])
        return {**out, "roll": roll_id, "success": success, "range": to,
                "left": check.engaged(who) if success else []}
    if action == "move":
        if check.engaged(who):
            raise ValueError(f"{who} is {words.engaged}: leaving takes a {words.leave_check} "
                             f"check (`disengage`, naming the roll)")
        return {**out, "range": check.range(_text(args, "range"))}
    return out  # hold, mark, remove


def place(tx, *, session_id: str, args: dict, at: str) -> dict:
    """Make one move on the board; returns its event with the board after it."""
    held = solo_log.lock(tx, session_id=session_id, at=at)
    if held is None:
        raise LookupError(f"no solo session {session_id!r}")
    system = get_position_system(system_of(tx, slug=held["campaign"]))
    if solo_log.battle(tx, session_id=session_id) is None:
        raise ValueError("no battle is on; start one with the escalation die first")
    events = solo_log.events(tx, session_id=session_id)
    now = _now(events, held["name"]) or {}
    data = _event(_Check(system, now, held["name"], held["pc"], events), args)
    event = solo_log.append(tx, session_id=session_id, kind="position", data=data, at=at)
    _apply(now, event, held["name"])
    return {**event, "board": _listed(now)}


__all__ = ["ACTIONS", "board", "describe", "place", "replay"]
