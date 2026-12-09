"""The foe half of the solo reconcile check (`solo_reconcile`).

Against the rules, from the log alone: each `foe_attack` against its own roll (the system's
`audit_foe_attack`), the hero's defense, its counted limit and the sheet change it names;
each foe's damage against its roll and the state the system gives (a mob's spill); a foe
added twice. Against the GM's words, a turn at a time: a foe attack narrated with no
`foe_attack` logged (a sentence that names the foe; a future or hedged one, or one that
says only "it", is not read), and a mob's fallen or remaining count the log never held.
Game rules come from the campaign's system (`FoeSystem`), never from here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend.campaign import foes
from backend.system import FoeSystem

_HEDGE = re.compile(r"\b(?:if|unless|would|could|might|may|or|can|should)\b|\?", re.IGNORECASE)
_NEGATED = re.compile(r"\b(?:no longer|not|never|isn't|aren't|n't)\b", re.IGNORECASE)
_CLAUSE = re.compile(r"[,;:]|\b(?:while|but|whereas|though)\b", re.IGNORECASE)


def foe_rolls(event: dict) -> list[dict]:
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

def _sheet_claims(changes: list[dict], change: dict | None) -> str:
    """Whether the sheet change an attack names holds the changes it planned, or why not."""
    if change is None:
        return "changes the sheet, but no sheet change names it"
    fields = change["fields"]
    for entry in changes:
        moved = fields.get(entry["field"])
        if moved is None:
            return f"plans a change to {entry['field']} that its sheet change doesn't make"
        if "delta" in entry and moved["to"] - moved["from"] != entry["delta"]:
            return (f"plans {entry['field']} {entry['delta']:+d}; its sheet change moves "
                    f"{moved['from']} to {moved['to']}")
        lower = {str(w).lower() for w in moved["to"]} if "add" in entry else set()
        if any(str(w).lower() not in lower for w in entry.get("add") or ()):
            return f"plans {entry['add']} on {entry['field']}; its sheet change doesn't add it"
    if set(fields) - {e["field"] for e in changes}:
        return "its sheet change moves fields the attack didn't plan"
    return ""


def _attack_claims(event: dict, foe: dict | None, system: FoeSystem, sheet: dict,
                   change: dict | None) -> list[str]:
    if foe is None:
        return [f"an attack by {event['foe']}, who isn't in the battle"]
    what = f"{event['foe']}'s {event['attack']}"
    out = [f"{what} {p}" for p in system.audit_foe_attack(foe["block"], event, sheet)]
    counted = system.foe_limit(event.get("limited_use"))
    if counted is not None:
        uses, per = counted
        used = foe["used" if per == "battle" else "used_this_round"]
        if used.get(event["attack"], 0) >= uses:
            out.append(f"{what} is used again past its limit ({event['limited_use']}) "
                       f"this {per}")
    if event.get("changes") and (why := _sheet_claims(event["changes"], change)):
        out.append(f"{what} {why}")
    return out


def _hurt_claims(event: dict, foe: dict | None, system: FoeSystem, rolled: dict | None,
                 spent: set[str]) -> list[str]:
    who = event["who"]
    if foe is None:
        return [f"damage to {who}, who isn't in the battle"]
    out = []
    if rolled is None:
        out.append(f"damage to {who} names roll {event.get('roll')!r}, which the log "
                   "doesn't hold")
    elif event["roll"] in spent:
        out.append(f"roll {event['roll']} hurts a second time")
    elif foes.damage_of(rolled, event.get("scale") or "") != int(event["amount"]):
        out.append(f"{event['amount']} damage to {who} is not what roll {event['roll']} "
                   f"dealt ({rolled['total']})")
    want = system.hurt_foe(foe["state"], int(event["amount"]))
    got = event["state"]
    if any(got.get(k) != want[k] for k in ("hp", "count", "fallen", "down", "bloodied")):
        out.append(f"{event['amount']} damage to {who} didn't spill as the rules say: it "
                   f"leaves {want['hp']} HP and {want['count']} standing, not "
                   f"{got.get('hp')} HP and {got.get('count')}")
    return out


def foe_log_claims(events: list[dict], system: FoeSystem,
                   sheet: dict) -> list[tuple[int, str]]:
    """`(seq, what)` for each foe event the rules don't back: attacks against their own roll,
    the hero's defense, limits and sheet changes; damage against its roll and the state the
    system gives; a foe added twice."""
    changes = {e.get("source"): e for e in events if e["kind"] == "sheet_change"
               and not e.get("change")}
    rolls = {e["id"]: e for e in events if e["kind"] == "roll"}
    spent: set[str] = set()
    out: list[tuple[int, str]] = []
    for event, roster in foes.replay(events):
        found: list[str] = []
        if event["kind"] == "foe" and event["action"] == foes.ADD and event["who"] in (
                roster or {}):
            found = [f"{event['who']} is added again, which starts its uses afresh"]
        elif event["kind"] == "foe_attack":
            found = _attack_claims(event, (roster or {}).get(event["foe"]), system, sheet,
                                   changes.get(event["id"]))
        elif event["kind"] == "foe" and event["action"] == foes.HURT:
            found = _hurt_claims(event, (roster or {}).get(event["who"]), system,
                                 rolls.get(event.get("roll") or ""), spent)
            spent.add(event.get("roll") or "")
        out += [(event["seq"], f) for f in found]
    return out


@dataclass
class _Foes:
    """What the foes did and held during one turn."""

    names: set[str]
    attackers: set[str]
    #: A mob's name -> every count of it standing this turn, and each count that fell.
    standing: dict[str, set[int]]
    fell: dict[str, list[int]]


def foe_turns(events: list[dict]) -> dict[int, _Foes]:
    """Turn seq -> what the foes with stat blocks did and held that turn. A combatant on the
    board with no stat block has no attacks to log, so narrating its attack isn't checked."""
    out: dict[int, _Foes] = {}
    current: _Foes | None = None

    def hold(roster: dict[str, dict] | None) -> None:
        if current is None or not roster:
            return
        current.names.update(roster)
        for name, foe in roster.items():
            if foe["state"].get("group"):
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
            if event["state"].get("group"):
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




def foe_words(reply: str, held: _Foes) -> list[str]:
    """What one turn's reply says about the foes that its log doesn't hold."""
    return _unlogged_attack_claims(reply, held) + _mob_claims(reply, held)
