"""Reconcile a solo session: the GM's words against the roll log, the sheet and its log.

The log is the record; the GM's prose is only a claim about it. For each turn this reads
what the reply says and reports what the record doesn't back:

- roll: a result written in the reply (`[1d20+4 = 17]`, "rolled a 17") with no roll event in
  that turn carrying it;
- number: an in-play number the reply gives for the character (HP, recoveries) that the
  sheet never held during that turn;
- condition: a condition the reply says the hero has or has lost that the sheet doesn't show;
- log: a `sheet_change` event with no matching `:SheetChange` entry on the sheet.

Sheet field names, labels and the condition list come from the campaign's system
(`SHEET_FIELDS`, `CONDITIONS`), never from this file. The check is loose on purpose: it reads
plain statements and nearby numbers, and ignores damage ("take 6 HP"), questions and ifs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend.campaign import characters, solo_log
from backend.system import FieldKind, SheetField, get_system

ROLL, NUMBER, CONDITION, LOG = "roll", "number", "condition", "log"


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
    out: list[Mismatch] = []
    for turn in _turns(events, _start(sheet, events)):
        reply = turn.event.get("reply") or ""
        player = str(turn.event.get("player") or "")
        claims = [(ROLL, _roll_claims(reply, turn.rolls, player)),
                  (NUMBER, _number_claims(reply, turn, aliases)),
                  (CONDITION, _condition_claims(reply, turn, system.SHEET_FIELDS, words))]
        out += [Mismatch(turn.event["seq"], kind, d) for kind, found_ in claims for d in found_]
    for event in events:
        if _landed(event):
            out += [Mismatch(event["seq"], LOG, d) for d in _log_claims(event, entries)]
    return sorted(out, key=lambda m: m.seq)


__all__ = ["Mismatch", "reconcile", "replay"]
