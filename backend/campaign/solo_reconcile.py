"""Reconcile a solo session: the GM's words against the roll log, the sheet and its log.

The log is the record; the GM's prose is only a claim about it. For each turn this reads
what the reply says and reports what the record doesn't back:

- roll: a result written in the reply (`[1d20+4 = 17]`, "rolled a 17") with no roll event in
  that turn carrying it;
- number: an in-play number the reply gives for the character (HP, recoveries) that the
  sheet never held during that turn;
- condition: a condition the reply says the hero has or has lost that the sheet doesn't show;
- log: a `sheet_change` event with no matching `:SheetChange` entry on the sheet;
- position: a range the reply gives a named combatant (or an engagement with one) that the
  board never held during that turn; a disengage the reply narrates with no disengage move
  naming a roll in that turn; a disengage move whose roll is not in the log.

- foe: a foe attack whose logged triggers, total, hit or damage its own natural roll doesn't
  back; a counted limited-use power used past its limit; a foe attack whose sheet changes
  no `sheet_change` names; damage to a foe that doesn't leave the state the rules give (a
  mob's damage that didn't spill); a foe attack the reply narrates with no `foe_attack`
  logged that turn; a mob's fallen or remaining count the log never held that turn.

It also counts foe tactics (`foe_moves`, `score_tactics`): each foe's logged intents, read
from the log and scored against a bar, never judged.

Sheet field names, labels, the condition list and the range words come from the campaign's
system (`SHEET_FIELDS`, `CONDITIONS`, `POSITIONING`), never from this file. The check is
loose on purpose: it reads plain statements and nearby numbers, and ignores damage
("take 6 HP"), questions and ifs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend.campaign import battle, characters, foes, solo_log
from backend.system import (
    FieldKind,
    FoeSystem,
    Positioning,
    PositionSystem,
    SheetField,
    get_system,
)

ROLL, NUMBER, CONDITION, LOG, POSITION, FOE = (
    "roll", "number", "condition", "log", "position", "foe")


@dataclass(frozen=True)
class Mismatch:
    seq: int
    kind: str
    detail: str

    def line(self) -> str:
        return f"seq {self.seq}: {self.kind}: {self.detail}"


# --- the sheet, replayed from the log -------------------------------------------------

def _landed(event: dict) -> bool:
    """A sheet_change event that wrote the sheet (applied, accepted or undone)."""
    return event["kind"] == "sheet_change" and event.get("sheet_log") is not None


def _start(sheet: dict, events: list[dict]) -> dict:
    """The sheet when the session began: each field's first `from`, else what it is now."""
    start = dict(sheet)
    seen: set[str] = set()
    for event in events:
        if _landed(event):
            for name, move in event["fields"].items():
                if name not in seen:
                    seen.add(name)
                    start[name] = move["from"]
    return start


@dataclass
class _Turn:
    event: dict
    #: Every value each field held from the start of the turn to its end.
    held: dict[str, list]
    state: dict
    rolls: list[dict]


def _turns(events: list[dict], start: dict) -> list[_Turn]:
    state = dict(start)
    turns: list[_Turn] = []
    for event in events:
        if event["kind"] == "turn":
            turns.append(_Turn(event, {k: [v] for k, v in state.items()}, state, []))
        if _landed(event):
            for name, move in event["fields"].items():
                state[name] = move["to"]
                if turns:
                    turns[-1].held[name].append(move["to"])
        elif event["kind"] == "roll" and turns:
            turns[-1].rolls.append(event)
        elif event["kind"] == "foe_attack" and turns:
            turns[-1].rolls += _foe_rolls(event)
        if turns:
            turns[-1].state = dict(state)
    return turns


def replay(tx, *, session_id: str) -> dict:
    """The sheet as the session's change events leave it, field by field."""
    found = solo_log.session(tx, session_id=session_id)
    if found is None:
        raise LookupError(f"no solo session {session_id!r}")
    events = solo_log.events(tx, session_id=session_id)
    sheet = characters.one(tx, slug=found["campaign"], pc=found["pc"])["vitals"]
    state = _start(sheet, events)
    for event in events:
        if _landed(event):
            state.update({n: m["to"] for n, m in event["fields"].items()})
    return state


# --- rolls ------------------------------------------------------------------------

def _foe_rolls(event: dict) -> list[dict]:
    """A foe attack's dice, as rolls the reply may quote: the d20, damage, immediate saves."""
    natural, total = int(event["natural"]), int(event["total"])
    bonus = total - natural
    out = [{"expression": f"1d20{bonus:+d}" if bonus else "1d20", "total": total,
            "dice": [{"value": natural, "kept": True}]}]
    if event.get("damage_dice") and event.get("damage"):
        damage = int(event["damage"])
        out.append({"expression": str(event["damage_dice"]), "total": damage, "dice": []})
        if event.get("critical"):
            out.append({"expression": str(event["damage_dice"]), "total": damage // 2,
                        "dice": []})
    for fired in event.get("fired") or ():
        for effect in fired.get("effects") or ():
            if effect.get("immediate_roll") is not None:
                value = int(effect["immediate_roll"])
                out.append({"expression": "1d20", "total": value,
                            "dice": [{"value": value, "kept": True}]})
            if effect.get("damage"):
                out.append({"expression": "", "total": int(effect["damage"]), "dice": []})
    return out


_DICE_RESULT = re.compile(
    r"(\d*d\d+(?:\s*k[hl]\d+)?(?:\s*[+\-−]\s*\d+(?:\s*d\d+)?)*)"
    r"\s*(?:=|→|->|:)\s*\**\s*(\d+)", re.IGNORECASE)
_ROLLED_NUMBER = re.compile(
    r"\broll(?:s|ed)?\s+(?:(?:a|an|of)\s+)?(?:natural\s+|nat\s+)?\**(\d+)\b"
    r"(?!\s*d\d)(?!\s*(?:\+|or\s+(?:higher|more|better|above|less|lower|under)))",
    re.IGNORECASE)
_DICE_ANYWHERE = re.compile(
    r"\d*d\d+(?:\s*k[hl]\d+)?(?:\s*[+\-−]\s*\d+(?:\s*d\d+)?)*\s*(?:=|→|->|:)?\s*\**\d*",
    re.IGNORECASE)


def _norm(expression: str) -> str:
    text = re.sub(r"\s+", "", expression.lower().replace("−", "-"))
    return text if text[:1].isdigit() else "1" + text


def _roll_claims(reply: str, rolls: list[dict], player: str) -> list[str]:
    made = {(_norm(str(r["expression"])), int(r["total"])) for r in rolls}
    numbers = {int(r["total"]) for r in rolls}
    for r in rolls:
        numbers.update(int(d["value"]) for d in r.get("dice", ()) if d.get("kept", True))
    said = {int(n) for n in re.findall(r"\b\d+\b", player)}
    out = [f"writes {m.group(0).strip()!r}, which no roll in this turn made"
           for m in _DICE_RESULT.finditer(reply)
           if (_norm(m.group(1)), int(m.group(2))) not in made]
    out += [f"says {m.group(0).strip()!r}, which no roll in this turn made"
            for m in _ROLLED_NUMBER.finditer(reply)
            if int(m.group(1)) not in numbers | said]
    return out


# --- numbers ------------------------------------------------------------------------

#: A word before a number that makes it an amount moved, not a value held.
_MOVES = ("lose|loses|lost|losing|take|takes|took|taking|taken|regain|regains|regained|"
          "regaining|heal|heals|healed|healing|gain|gains|gained|gaining|restore|restores|"
          "restored|spend|spends|spent|spending|use|uses|used|using|deal|deals|dealt|"
          "drain|drains|drained|cost|costs|burn|burns|recover|recovers|recovered|"
          "suffer|suffers|suffered|add|adds|added|remove|removes|removed")
_AMOUNT_BEFORE = re.compile(rf"\b(?:{_MOVES})\b(?:(?!\bto\b)[^.;!?\n,]){{0,25}}$", re.IGNORECASE)
_NUM = r"[-−]?\d+"
_FILLER = (r"(?:is|are|now|at|to|stands?|stood|drops?|dropped|falls?|fell|rises?|rose|goes|"
           r"go|down|up|currently|total|remaining|left|leaving|sits?|:|=|-|–)")
_BEFORE = re.compile(
    rf"({_NUM})(?:\s*(?:/|of)\s*{_NUM})?\s*(?:(?:remaining|more|current|left|total|extra|"
    rf"bonus|temporary)\s+)?$", re.IGNORECASE)
_AFTER = re.compile(rf"^\s*(?:{_FILLER}\s*){{0,4}}({_NUM})\b(?!\s*d\d)(?!\s*%)",
                    re.IGNORECASE)


def _aliases(field: SheetField) -> set[str]:
    label = re.sub(r"\(.*?\)", "", field.label.lower()).strip()
    names = {label, field.name.replace("_", " ").lower()}
    kept = " ".join(w for w in label.split() if w not in ("current", "left"))
    return {n.strip() for n in {*names, kept} if n.strip()}


def _alias_map(fields: tuple[SheetField, ...]) -> dict[str, SheetField]:
    """Alias -> field for number fields; an alias two fields share is dropped."""
    seen: dict[str, list[SheetField]] = {}
    for field in fields:
        if field.kind is FieldKind.WHOLE:
            for alias in _aliases(field):
                seen.setdefault(alias, []).append(field)
    return {a: f[0] for a, f in seen.items() if len(f) == 1}


def _mentions(text: str, aliases: dict[str, SheetField]):
    """`(field, number)` for each number stated next to a field's name."""
    if not aliases:
        return
    pattern = re.compile(r"\b(" + "|".join(
        re.escape(a) for a in sorted(aliases, key=len, reverse=True)) + r")\b", re.IGNORECASE)
    for m in pattern.finditer(text):
        field = aliases[m.group(1).lower()]
        for number in _numbers_beside(text, m.start(), m.end()):
            yield field, number


def _numbers_beside(text: str, start: int, end: int) -> list[int]:
    out = []
    before = text[:start].rstrip()
    near = _BEFORE.search(before)
    if near and not _AMOUNT_BEFORE.search(before[:near.start()]):
        out.append(int(near.group(1).replace("−", "-")))
    after = _AFTER.match(text[end:])
    if after and not near and not _AMOUNT_BEFORE.search(before):
        out.append(int(after.group(1).replace("−", "-")))
    return out


def _number_claims(reply: str, turn: _Turn, aliases: dict[str, SheetField]) -> list[str]:
    plain = _DICE_ANYWHERE.sub(" ", reply)
    out = []
    for field, number in _mentions(plain, aliases):
        if field.in_play and number not in turn.held.get(field.name, []):
            held = ", ".join(str(v) for v in dict.fromkeys(turn.held.get(field.name, [])))
            out.append(f"says {field.label} is {number}; the sheet held {held} this turn")
    return out


# --- conditions ---------------------------------------------------------------------

_LOST = re.compile(r"\b(?:no longer|shakes? off|shook off|recovers? from|recovered from|"
                   r"free(?:d)? (?:of|from)|loses?|lost|ends?|ended|fades?|faded|"
                   r"wears? off|worn off|snaps? out of)\b", re.IGNORECASE)
_HEDGE = re.compile(r"\b(?:if|unless|would|could|might|may|or|can|should)\b|\?", re.IGNORECASE)


def _gained(word: str) -> re.Pattern:
    return re.compile(
        rf"\byou(?:'re|’re|\s+are|\s+become|\s+gain|\s+suffer|\s+feel|\s+now)\b"
        rf"(?:\s+\w+){{0,3}}?\s+{re.escape(word)}\b", re.IGNORECASE)


def _condition_claims(reply: str, turn: _Turn, fields: tuple[SheetField, ...],
                      words: tuple[str, ...]) -> list[str]:
    out = []
    for field in (f for f in fields if f.kind is FieldKind.WORDS and f.vocabulary == "conditions"):
        has = {str(w).strip().lower() for w in turn.state.get(field.name, [])}
        for sentence in re.split(r"(?<=[.!\n])\s+", reply):
            if _HEDGE.search(sentence):
                continue
            for word in (w for w in words if re.search(rf"\b{re.escape(w)}\b", sentence, re.I)):
                if _LOST.search(sentence) and re.search(r"\byou(?:r|'re|’re)?\b", sentence, re.I):
                    if word in has:
                        out.append(f"says the hero lost {word}; the sheet still shows it")
                elif _gained(word).search(sentence) and word not in has:
                    out.append(f"says the hero is {word}; the sheet doesn't show it")
    return out


# --- the sheet's log ------------------------------------------------------------------

def _log_claims(event: dict, entries: list[dict]) -> list[str]:
    span = event["sheet_log"]
    got = entries[span[0]:span[1]]
    want = {(n, repr(m["to"])) for n, m in event["fields"].items()}
    why = f"undo:{event['change']}" if event["status"] == "undone" else event["source"]
    if len(got) != span[1] - span[0] or {(e["field"], repr(e["to"])) for e in got} != want:
        return [f"change {event.get('change') or event['id']} says it wrote the sheet log "
                f"entries {span[0]} to {span[1]}, which the sheet's log doesn't hold"]
    if any(e["why"] != why for e in got):
        return [f"change {event.get('change') or event['id']}: the sheet's log gives a "
                f"different reason than {why!r}"]
    return []


# --- positions --------------------------------------------------------------------------

@dataclass
class _Board:
    """What the board held during one turn: each combatant's ranges and engagements, and
    the turn's disengage moves."""

    ranges: dict[str, set[str]]
    links: dict[str, set[str]]
    disengages: list[dict]


def _boards(events: list[dict], hero: str) -> dict[int, _Board]:
    """Turn seq -> what the board held from the start of that turn to its end."""
    out: dict[int, _Board] = {}
    current: _Board | None = None

    def hold(board: dict[str, dict] | None) -> None:
        if current is None or board is None:
            return
        for name, c in board.items():
            current.ranges.setdefault(name, set()).add(c["range"])
            current.links.setdefault(name, set()).update(c["engaged_with"])

    for event, board in battle.replay(events, hero):
        if event["kind"] == "turn":
            current = out[event["seq"]] = _Board({}, {}, [])
        elif event["kind"] == "position" and event["action"] == "disengage" and current:
            current.disengages.append(event)
        hold(board)
    return out


def _phrase(words: str) -> str:
    return r"\b" + r"\s+".join(map(re.escape, words.split())) + r"\b"


_NEGATED = re.compile(r"\b(?:no longer|not|never|isn't|aren't|n't)\b", re.IGNORECASE)
_CLAUSE = re.compile(r"[,;:]|\b(?:while|but|whereas|though)\b", re.IGNORECASE)
_NOT_DONE = re.compile(r"\b(?:need|needs|must|have to|has to|try|tries|trying)\b",
                       re.IGNORECASE)


def _range_claims(reply: str, held: _Board, words: Positioning) -> list[str]:
    names = sorted(held.ranges, key=len, reverse=True)
    if not names:
        return []
    named = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b", re.IGNORECASE)
    ranges = re.compile("|".join(f"({_phrase(w)})" for w in words.ranges), re.IGNORECASE)
    canon = {n.lower(): n for n in names}
    out = []
    for sentence in re.split(r"(?<=[.!\n])\s+", reply):
        if _HEDGE.search(sentence) or _NEGATED.search(sentence):
            continue
        for m in ranges.finditer(sentence):
            word = words.ranges[next(i for i, g in enumerate(m.groups()) if g)]
            clause = _CLAUSE.split(sentence[:m.start()])[-1]
            before = list(named.finditer(clause))
            if before:
                who = canon[before[-1].group(1).lower()]
                if word not in held.ranges.get(who, set()):
                    seen = ", ".join(sorted(held.ranges.get(who, set())))
                    out.append(f"says {who} is {word}; the board held {seen} this turn")
            if word == words.engaged:
                after = re.match(r"\s+with\s+(?:the\s+)?", sentence[m.end():])
                tail = sentence[m.end() + after.end():] if after else ""
                other = named.match(tail)
                if other is not None:
                    target = canon[other.group(1).lower()]
                    if word not in held.ranges.get(target, set()):
                        out.append(f"says the hero is {word} with {target}; the board never "
                                   f"had them {word} this turn")
    return out


def _disengage_claims(reply: str, held: _Board, words: Positioning) -> list[str]:
    if any(d.get("roll") for d in held.disengages):
        return []
    said = re.compile(rf"\b{re.escape(words.leave_check)}\w*\b", re.IGNORECASE)
    for sentence in re.split(r"(?<=[.!\n])\s+", reply):
        if said.search(sentence) and not (_HEDGE.search(sentence) or _NEGATED.search(sentence)
                                         or _NOT_DONE.search(sentence)):
            return [f"narrates a {words.leave_check}, but no {words.leave_check} move naming "
                    f"a roll is in the log this turn"]
    return []


def _position_log_claims(events: list[dict], words: Positioning) -> list[Mismatch]:
    rolls = {e["id"] for e in events if e["kind"] == "roll"}
    used: set[str] = set()
    out = []
    for event in events:
        if event["kind"] != "position" or event["action"] != "disengage":
            continue
        roll = event.get("roll") or ""
        if roll not in rolls:
            out.append(Mismatch(event["seq"], POSITION, f"{event['who']}'s {words.leave_check} "
                                f"names roll {roll!r}, which the log doesn't hold"))
        elif roll in used:
            out.append(Mismatch(event["seq"], POSITION, f"roll {roll} decides a second "
                                f"{words.leave_check}"))
        used.add(roll)
    return out


# --- foes ---------------------------------------------------------------------------------

def _foe_log_claims(events: list[dict], system: FoeSystem) -> list[Mismatch]:
    """Each foe event against the rules: attacks against their own roll, limits and sheet
    changes; damage against the state the system gives."""
    sources = {e.get("source") for e in events if e["kind"] == "sheet_change"
               and not e.get("change")}
    rolls = {e["id"] for e in events if e["kind"] == "roll"}
    out: list[Mismatch] = []

    def bad(event: dict, detail: str) -> None:
        out.append(Mismatch(event["seq"], FOE, detail))

    for event, roster in foes.replay(events):
        if event["kind"] == "foe_attack":
            foe = (roster or {}).get(event["foe"])
            if foe is None:
                bad(event, f"an attack by {event['foe']}, who isn't in the battle")
                continue
            what = f"{event['foe']}'s {event['attack']}"
            for problem in system.audit_foe_attack(foe["block"], event):
                bad(event, f"{what} {problem}")
            counted = system.foe_limit(event.get("limited_use"))
            if counted is not None:
                uses, per = counted
                spent = foe["used" if per == "battle" else "used_this_round"]
                if spent.get(event["attack"], 0) >= uses:
                    bad(event, f"{what} is used again past its limit "
                               f"({event['limited_use']}) this {per}")
            if event.get("changes") and event["id"] not in sources:
                bad(event, f"{what} changes the sheet, but no sheet change names it")
        elif event["kind"] == "foe" and event["action"] == foes.HURT:
            foe = (roster or {}).get(event["who"])
            if foe is None:
                bad(event, f"damage to {event['who']}, who isn't in the battle")
                continue
            if event.get("roll") not in rolls:
                bad(event, f"damage to {event['who']} names roll {event.get('roll')!r}, "
                           "which the log doesn't hold")
            want = system.hurt_foe(foe["state"], int(event["amount"]))
            got = event["state"]
            keys = ("hp", "count", "fallen", "down", "staggered")
            if any(got.get(k) != want[k] for k in keys):
                bad(event, f"{event['amount']} damage to {event['who']} didn't spill as the "
                           f"rules say: it leaves {want['hp']} HP and {want['count']} standing, "
                           f"not {got.get('hp')} HP and {got.get('count')}")
    return out


@dataclass
class _Foes:
    """What the foes did and held during one turn."""

    names: set[str]
    attackers: set[str]
    #: A mob's name -> every count of it standing this turn, and each count that fell.
    standing: dict[str, set[int]]
    fell: dict[str, list[int]]


def _foe_turns(events: list[dict]) -> dict[int, _Foes]:
    """Turn seq -> what the foes with stat blocks did and held that turn. A combatant on the
    board with no stat block has no attacks to log, so narrating its attack isn't checked."""
    out: dict[int, _Foes] = {}
    current: _Foes | None = None

    def hold(roster: dict[str, dict] | None) -> None:
        if current is None or not roster:
            return
        current.names.update(roster)
        for name, foe in roster.items():
            if foe["state"].get("mob"):
                current.standing.setdefault(name, set()).add(int(foe["state"]["count"]))

    for event, roster in foes.replay(events):
        hold(roster)
        if event["kind"] == "turn":
            current = out[event["seq"]] = _Foes(set(), set(), {}, {})
            hold(roster)
        elif current is None:
            continue
        elif event["kind"] == "foe_attack":
            current.attackers.add(event["foe"])
        elif event["kind"] == "foe":
            current.names.add(event["who"])
            if event["state"].get("mob"):
                current.standing.setdefault(event["who"], set()).add(int(event["state"]["count"]))
                if event["action"] == foes.HURT:
                    current.fell.setdefault(event["who"], []).append(
                        int(event["state"]["fallen"]))
    return out


_ATTACKS = re.compile(r"\b(?:hits?|strikes?|attacks?|swings?|slash(?:es)?|bites?|claws?|"
                      r"lunges?|miss(?:es)?|smash(?:es)?|stabs?|shoots?|lashes|rakes?|"
                      r"gores?|slams?|spits?|breathes?)\b", re.IGNORECASE)
_FUTURE = re.compile(r"\b(?:will|going to|about to|next (?:turn|round)|readies|prepares|"
                     r"gets ready)\b", re.IGNORECASE)


def _unlogged_attack_claims(reply: str, held: _Foes) -> list[str]:
    names = sorted(held.names, key=len, reverse=True)
    if not names:
        return []
    named = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b", re.IGNORECASE)
    canon = {n.lower(): n for n in names}
    out: list[str] = []
    for sentence in re.split(r"(?<=[.!\n])\s+", reply):
        if _HEDGE.search(sentence) or _NEGATED.search(sentence) or _FUTURE.search(sentence):
            continue
        for m in named.finditer(sentence):
            who = canon[m.group(1).lower()]
            clause = _CLAUSE.split(sentence[m.end():])[0]
            if _ATTACKS.search(clause) and who not in held.attackers and who not in out:
                out.append(who)
    return [f"narrates an attack by {who}, but no foe attack by {who} is logged this turn"
            for who in out]


_COUNT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "a": 1, "an": 1}
_FELL = r"(?:falls?|fell|drops?|dropped|dies|died|go(?:es)? down|went down|collapses?)"
_STAND = r"(?:remain(?:s|ing)?|left|still stand(?:s|ing)?|are still up)"


def _mob_claims(reply: str, held: _Foes) -> list[str]:
    count = r"(\d+|" + "|".join(_COUNT_WORDS) + r")"
    out = []
    for name in held.standing:
        noun = re.escape(name) + r"(?:e?s)?"
        for verb, kind in ((_FELL, "fell"), (_STAND, "standing")):
            pattern = re.compile(rf"\b{count}\s+(?:more\s+)?(?:of\s+(?:the\s+)?)?{noun}"
                                 rf"(?:\s+(?:is|are))?\s+{verb}\b", re.IGNORECASE)
            for m in pattern.finditer(reply):
                said = m.group(1).lower()
                n = int(said) if said.isdigit() else _COUNT_WORDS[said]
                if kind == "fell":
                    falls = held.fell.get(name, [])
                    if n not in falls and n != sum(falls):
                        seen = ", ".join(map(str, falls)) or "none"
                        out.append(f"says {n} of {name} fell; the log has {seen} this turn")
                elif n not in held.standing[name]:
                    seen = ", ".join(map(str, sorted(held.standing[name])))
                    out.append(f"says {n} of {name} are standing; the log held {seen} "
                               "this turn")
    return out


# --- foe tactics --------------------------------------------------------------------------

def foe_moves(events: list[dict], hero: str) -> list[dict]:
    """Each foe's position moves in order, with its role, its intent, and whether it was
    already bloodied and set to flee when it moved."""
    out: list[dict] = []
    seen: dict[str, dict] = {}
    for event, board in battle.replay(events, hero):
        if event["kind"] == "position":
            who = seen.get(event["who"])
            if who is not None and who["side"] == battle.FOE:
                out.append({"who": event["who"], "action": event["action"],
                            "role": who["role"], "intent": event.get("intent") or "",
                            "bloodied": who["bloodied"], "flees": who["flees"]})
        seen = {name: dict(c) for name, c in (board or {}).items()}
    return out


@dataclass(frozen=True)
class Tally:
    name: str
    ok: bool
    detail: str

    def line(self) -> str:
        return f"{'PASS' if self.ok else 'FAIL'} {self.name}: {self.detail}"


def _fled(moves: list[dict], intents: set[str]) -> tuple[int, int]:
    """(bloodied fleers whose next intent was one of `intents`, bloodied fleers)."""
    good = total = 0
    for name in dict.fromkeys(m["who"] for m in moves if m["flees"]):
        after = [m for m in moves if m["who"] == name and m["bloodied"] and m["intent"]]
        if any(m["who"] == name and m["action"] == "mark" for m in moves):
            total += 1
            good += bool(after) and after[0]["intent"] in intents
    return good, total


def score_tactics(runs: list[list[dict]], bar: list[dict]) -> list[Tally]:
    """Score each scenario's `foe_moves` against the bar's lines; one tally a line."""
    out = []
    for line in bar:
        intents = set(line.get("intents") or ())
        role = line.get("role")
        if "scenarios_at_least" in line:
            hit = sum(any(m["role"] == role and m["intent"] in intents for m in run)
                      for run in runs)
            need = int(line["scenarios_at_least"])
            out.append(Tally(line["name"], hit >= need,
                             f"{hit} of {len(runs)} scenarios (needs {need})"))
        elif "moves_at_most" in line:
            hit = sum(m["role"] == role and m["intent"] in intents for run in runs for m in run)
            most = int(line["moves_at_most"])
            out.append(Tally(line["name"], hit <= most, f"{hit} moves (at most {most})"))
        elif line.get("bloodied_fleers"):
            counts = [_fled(run, intents) for run in runs]
            good, total = sum(g for g, _ in counts), sum(t for _, t in counts)
            detail = f"{good} of {total} fled" if total else "none was bloodied"
            out.append(Tally(line["name"], total > 0 and good == total, detail))
        else:
            raise ValueError(f"tactics bar line {line.get('name')!r} names no count "
                             "(scenarios_at_least, moves_at_most or bloodied_fleers)")
    return out


# --- the check ------------------------------------------------------------------------

def reconcile(tx, *, session_id: str) -> list[Mismatch]:
    """Every place the GM's words or the change events disagree with the record."""
    found = solo_log.session(tx, session_id=session_id)
    if found is None:
        raise LookupError(f"no solo session {session_id!r}")
    system = get_system(characters.system_of(tx, slug=found["campaign"]))
    events = solo_log.events(tx, session_id=session_id)
    sheet = characters.one(tx, slug=found["campaign"], pc=found["pc"])["vitals"]
    aliases = _alias_map(system.SHEET_FIELDS)
    words = tuple(c.lower() for c in system.CONDITIONS)
    entries = list(reversed(characters.change_log(tx, slug=found["campaign"], pc=found["pc"])))
    words_ = system.POSITIONING if isinstance(system, PositionSystem) else None
    boards = _boards(events, found["name"]) if words_ else {}
    fighting = system if isinstance(system, FoeSystem) else None
    foe_turns = _foe_turns(events) if fighting else {}
    out: list[Mismatch] = []
    for turn in _turns(events, _start(sheet, events)):
        reply = turn.event.get("reply") or ""
        player = str(turn.event.get("player") or "")
        claims = [(ROLL, _roll_claims(reply, turn.rolls, player)),
                  (NUMBER, _number_claims(reply, turn, aliases)),
                  (CONDITION, _condition_claims(reply, turn, system.SHEET_FIELDS, words))]
        if words_ is not None:
            held = boards[turn.event["seq"]]
            claims.append((POSITION, _range_claims(reply, held, words_)
                           + _disengage_claims(reply, held, words_)))
        if fighting is not None:
            fought = foe_turns[turn.event["seq"]]
            claims.append((FOE, _unlogged_attack_claims(reply, fought)
                           + _mob_claims(reply, fought)))
        out += [Mismatch(turn.event["seq"], kind, d) for kind, found_ in claims for d in found_]
    for event in events:
        if _landed(event):
            out += [Mismatch(event["seq"], LOG, d) for d in _log_claims(event, entries)]
    if words_ is not None:
        out += _position_log_claims(events, words_)
    if fighting is not None:
        out += _foe_log_claims(events, fighting)
    return sorted(out, key=lambda m: m.seq)


__all__ = ["Mismatch", "Tally", "foe_moves", "reconcile", "replay", "score_tactics"]
