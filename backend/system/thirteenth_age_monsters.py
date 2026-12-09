"""13th Age 2e foes: the stat-block shape and the one place a foe attack is resolved.

Code rolls the d20, compares it to the target's defense, and decides which triggers the
natural roll earned; the GM only narrates the result. Monster data from the books never
lives here: a block is built from plain data (`Monster.from_dict`) read from a local cache.
"""

from __future__ import annotations

import random
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from backend.system.dice import roll

#: What a save must roll on a d20 to end an effect.
SAVE_TARGETS = {"easy": 6, "normal": 11, "hard": 16}

TRIGGER_KINDS = (
    "natural_at_least",  # n: natural n or higher, hit or miss
    "natural_range",  # low..high: natural in the range, hit or miss
    "even_hit",
    "odd_hit",
    "even_miss",
    "odd_miss",
    "natural_1",
    "natural_20",  # a critical hit: needs a hit
    "any_hit",  # every hit, whatever the natural roll
)
EFFECT_KINDS = ("damage", "ongoing", "condition")
#: An attack against the lower of the target's PD and MD.
LOWER_PD_MD = "PD or MD"
DEFENSES = ("AC", "PD", "MD", LOWER_PD_MD)


@dataclass(frozen=True)
class Effect:
    """What a trigger does that code can apply; the rest stays in the trigger's text."""

    kind: str
    dice: str | None = None  # damage: an expression such as "1d6+2"
    amount: int = 0  # ongoing: damage each turn
    condition: str | None = None  # condition: what the target gets
    save: str | None = None  # ongoing/condition: "easy", "normal" or "hard"
    #: An immediate save that stops the effect landing at all, rolled by code.
    immediate: str | None = None

    def __post_init__(self) -> None:
        if self.kind not in EFFECT_KINDS:
            raise ValueError(f"unknown effect kind {self.kind!r}; known: {', '.join(EFFECT_KINDS)}")
        for save in (self.save, self.immediate):
            if save is not None and save not in SAVE_TARGETS:
                raise ValueError(f"unknown save {save!r}; known: {', '.join(SAVE_TARGETS)}")
        if self.kind == "damage" and not self.dice:
            raise ValueError("a damage effect needs dice")
        if self.kind == "condition" and not self.condition:
            raise ValueError("a condition effect needs a condition")


@dataclass(frozen=True)
class Trigger:
    """A power an attack earns from its natural roll."""

    kind: str
    n: int | None = None
    low: int | None = None
    high: int | None = None
    text: str = ""  # the rider the code can't apply, for the GM to narrate
    effects: tuple[Effect, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in TRIGGER_KINDS:
            known = ", ".join(TRIGGER_KINDS)
            raise ValueError(f"unknown trigger kind {self.kind!r}; known: {known}")
        if self.kind == "natural_at_least" and self.n is None:
            raise ValueError("a natural_at_least trigger needs n")
        if self.kind == "natural_range" and (self.low is None or self.high is None):
            raise ValueError("a natural range trigger needs both low and high")

    def fires(self, natural: int, hit: bool) -> bool:
        even = natural % 2 == 0
        match self.kind:
            case "natural_at_least":
                return natural >= (self.n or 0)
            case "natural_range":
                return (self.low or 0) <= natural <= (self.high or 0)
            case "even_hit":
                return hit and even
            case "odd_hit":
                return hit and not even
            case "even_miss":
                return not hit and even
            case "odd_miss":
                return not hit and not even
            case "natural_1":
                return natural == 1
            case "any_hit":
                return hit
            case _:  # natural_20
                return natural == 20 and hit


@dataclass(frozen=True)
class Attack:
    name: str
    bonus: int
    defense: str  # which of the target's defenses it aims at: AC, PD or MD
    hit_damage: str
    miss_damage: str | None = None
    reach: str = "close"  # "close" or "ranged"
    quick_action: bool = False
    limited_use: str | None = None  # e.g. "once per battle"; the battle state tracks use
    triggers: tuple[Trigger, ...] = ()

    def __post_init__(self) -> None:
        if self.defense not in DEFENSES:
            raise ValueError(f"unknown defense {self.defense!r}; known: {', '.join(DEFENSES)}")
        if self.reach not in ("close", "ranged"):
            raise ValueError(f"reach must be close or ranged, not {self.reach!r}")


@dataclass(frozen=True)
class Monster:
    name: str
    level: int
    role: str
    strength: str  # normal, mook, weakling, elite, double, triple
    initiative: int
    ac: int
    pd: int
    md: int
    hp: int
    tags: tuple[str, ...] = ()
    size: str = "normal"
    mook: bool = False
    attacks: tuple[Attack, ...] = ()
    specials: tuple[str, ...] = ()
    nastier_specials: tuple[str, ...] = ()

    def attack(self, name: str) -> Attack:
        for attack in self.attacks:
            if attack.name == name:
                return attack
        known = ", ".join(a.name for a in self.attacks) or "none"
        raise ValueError(f"{self.name} has no attack {name!r}; it has: {known}")

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Monster:
        fields = dict(data)
        fields["tags"] = tuple(fields.get("tags", ()))
        fields["specials"] = tuple(fields.get("specials", ()))
        fields["nastier_specials"] = tuple(fields.get("nastier_specials", ()))
        fields["attacks"] = tuple(_attack(a) for a in fields.get("attacks", ()))
        return cls(**fields)


def _plain(value: Any) -> Any:
    if hasattr(value, "__dataclass_fields__"):
        return {k: _plain(getattr(value, k)) for k in value.__dataclass_fields__}
    if isinstance(value, tuple | list):
        return [_plain(v) for v in value]
    return value


def _attack(data: Mapping[str, Any]) -> Attack:
    fields = dict(data)
    triggers = []
    for t in fields.get("triggers", ()):
        t = dict(t)
        t["effects"] = tuple(Effect(**e) for e in t.get("effects", ()))
        triggers.append(Trigger(**t))
    fields["triggers"] = tuple(triggers)
    return Attack(**fields)


@dataclass(frozen=True)
class EffectResult:
    kind: str
    damage: int = 0  # damage: rolled now
    amount: int = 0  # ongoing: each turn
    condition: str | None = None
    save_target: int | None = None  # the d20 number that ends it
    first_amount: int = 0  # ongoing: the first turn's damage (doubled on a crit)
    immediate_roll: int | None = None  # the natural d20 of an immediate save, if one was due
    resisted: bool = False  # the immediate save succeeded, so the effect never landed


@dataclass(frozen=True)
class FiredTrigger:
    trigger: Trigger
    effects: tuple[EffectResult, ...] = ()
    rider: str = ""  # the stat block's own words the code can't apply

    @property
    def kind(self) -> str:
        return self.trigger.kind


@dataclass(frozen=True)
class AttackResult:
    monster: str
    attack: str
    natural: int
    total: int
    target_defense: int
    hit: bool
    critical: bool
    damage: int
    fired: tuple[FiredTrigger, ...] = field(default=())

    def to_record(self) -> dict[str, Any]:
        """Plain data for the log: the roll, the outcome, and each fired trigger."""
        return {
            "monster": self.monster, "attack": self.attack, "natural": self.natural,
            "total": self.total, "target_defense": self.target_defense,
            "hit": self.hit, "critical": self.critical, "damage": self.damage,
            "fired": [{"kind": f.kind, "rider": f.rider, "effects": [_plain(e) for e in f.effects]}
                      for f in self.fired],
        }

    def describe(self) -> str:
        outcome = "hit" if self.hit else "miss"
        text = (
            f"{self.monster}: {self.attack} rolled {self.natural} (total {self.total}) "
            f"against {self.target_defense}: {outcome}, {self.damage} damage"
        )
        if self.critical:
            text += ", critical"
        for fired in self.fired:
            text += f"; {fired.kind}" + (f" ({fired.rider})" if fired.rider else "")
        return text


def resolve_attack(
    block: Monster, attack: Attack, target_defense: int, *, rng: random.Random | None = None
) -> AttackResult:
    """Roll `attack` against a defense number: d20, damage, then each fired trigger's effects.

    Heroes' Handbook, combat: a natural 20 that hits is a crit for double damage (rolled once
    and doubled), and doubles ongoing damage for its first turn only; a natural 1 does nothing
    to the target, not even miss damage. Triggers still fire on either."""
    d20 = roll(f"1d20+{attack.bonus}" if attack.bonus >= 0 else f"1d20{attack.bonus}", rng=rng)
    natural = d20.dice[0].value
    hit = d20.total >= target_defense
    critical = natural == 20 and hit
    damage_dice = attack.hit_damage if hit else attack.miss_damage
    damage = roll(damage_dice, rng=rng).total if damage_dice and natural != 1 else 0
    if critical:
        damage *= 2
    fired = tuple(
        FiredTrigger(t, tuple(_apply(e, rng, critical) for e in t.effects), t.text)
        for t in attack.triggers
        if t.fires(natural, hit)
    )
    return AttackResult(
        monster=block.name, attack=attack.name, natural=natural, total=d20.total,
        target_defense=target_defense, hit=hit, critical=critical,
        damage=damage, fired=fired,
    )


def _apply(effect: Effect, rng: random.Random | None, critical: bool) -> EffectResult:
    save = SAVE_TARGETS[effect.save] if effect.save else None
    if effect.immediate:
        natural = roll("1d20", rng=rng).dice[0].value
        guard = {"immediate_roll": natural,
                 "resisted": natural >= SAVE_TARGETS[effect.immediate]}
    else:
        guard = {}
    if effect.kind == "damage":
        return EffectResult("damage", damage=roll(effect.dice or "0", rng=rng).total, **guard)
    if effect.kind == "ongoing":
        first = effect.amount * 2 if critical else effect.amount
        return EffectResult("ongoing", amount=effect.amount, save_target=save,
                            first_amount=first, **guard)
    return EffectResult("condition", condition=effect.condition, save_target=save, **guard)


# --- a foe in battle ------------------------------------------------------------------------

_LIMIT = re.compile(r"^\s*(\d+)\s*/\s*(battle|round)\b", re.IGNORECASE)


def limit(limited_use: str | None) -> tuple[int, str] | None:
    """`(uses, per)` for a counted limit ("1/battle", "1/round"); None for any other words,
    which the GM honours by reading them."""
    m = _LIMIT.match(limited_use or "")
    return (int(m.group(1)), m.group(2).lower()) if m else None


def new_foe(block: Monster, *, count: int = 1, extras: bool = False) -> dict[str, Any]:
    """A foe's battle state as it joins: its hit points, or a mook mob's shared pool (a
    `group`); `extras` turns its nastier specials on. Keys are plain words for callers."""
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("a mob's count is a whole number, 1 or more")
    if count > 1 and not block.mook:
        raise ValueError(f"{block.name} is not a mook, so it can't share a pool: add others "
                         "one by one")
    return {"hp": block.hp * count, "max_hp": block.hp * count, "each": block.hp,
            "count": count, "fallen": 0, "group": block.mook, "extras": bool(extras),
            "bloodied": False, "down": False}


def hurt(state: Mapping[str, Any], amount: int) -> dict[str, Any]:
    """The state after `amount` damage. A mob's damage spills from one mook to the next, so
    the mooks left are its pool over one mook's hit points, rounded up (GM's Guide,
    monsters). A single foe is staggered (`bloodied`) at half its hit points or less."""
    if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
        raise ValueError("damage is a whole number, 0 or more")
    hp = max(0, int(state["hp"]) - amount)
    count = -(-hp // int(state["each"])) if state.get("group") else (1 if hp > 0 else 0)
    return {**state, "hp": hp, "count": count, "fallen": int(state["count"]) - count,
            "bloodied": not state.get("group") and 0 < hp and 2 * hp <= int(state["max_hp"]),
            "down": hp == 0}


_TERM = re.compile(r"([+-]?)\s*(?:(\d+)d(\d+)|(\d+))")


def _bounds(expression: str | None) -> tuple[int, int]:
    """The least and most a damage expression ("2d6+3") can roll; (0, 0) for none."""
    low = high = 0
    for sign, count, sides, flat in _TERM.findall((expression or "").replace(" ", "")):
        lo, hi = ((int(count), int(count) * int(sides)) if count else (int(flat), int(flat)))
        if sign == "-":
            lo, hi = -hi, -lo
        low, high = low + lo, high + hi
    return low, high


def _audit_effects(trigger: Trigger, logged: list[Mapping[str, Any]], where: str) -> list[str]:
    """A fired trigger's logged effects against the stat block's: what each is, its damage
    within its dice, and an immediate save's outcome from its own roll."""
    if len(logged) != len(trigger.effects):
        return [f"{where} logs {len(logged)} effects; the stat block gives {len(trigger.effects)}"]
    problems = []
    for want, got in zip(trigger.effects, logged, strict=True):
        save = SAVE_TARGETS[want.save] if want.save else None
        same = (got.get("kind") == want.kind and got.get("save_target") == save
                and (want.kind != "condition" or got.get("condition") == want.condition)
                and (want.kind != "ongoing" or got.get("amount") == want.amount))
        if not same:
            problems.append(f"{where} logs an effect the stat block doesn't give: {dict(got)}")
            continue
        if want.kind == "damage":
            low, high = _bounds(want.dice)
            if not low <= int(got.get("damage") or 0) <= high:
                problems.append(f"{where} deals {got.get('damage')}, outside {want.dice}")
        if want.immediate:
            rolled = got.get("immediate_roll")
            if rolled is None or bool(got.get("resisted")) != (
                    int(rolled) >= SAVE_TARGETS[want.immediate]):
                problems.append(f"{where}'s immediate save doesn't follow its roll ({rolled})")
        elif got.get("resisted"):
            problems.append(f"{where} is resisted with no immediate save to make")
    return problems


def audit(block: Monster, record: Mapping[str, Any]) -> list[str]:
    """What a logged attack says that its own roll doesn't back: the total, the hit, the crit,
    the damage (within its dice, doubled on a crit, none on a natural 1), and each trigger
    fired or left out, with the effects the stat block gives it."""
    attack = block.attack(str(record["attack"]))
    natural, total = int(record["natural"]), int(record["total"])
    problems = []
    if total != natural + attack.bonus:
        problems.append(f"total {total} is not natural {natural} + {attack.bonus}")
    hit = total >= int(record["target_defense"])
    if bool(record["hit"]) != hit:
        problems.append(f"says {'hit' if record['hit'] else 'miss'}, but {total} against "
                        f"{record['target_defense']} is a {'hit' if hit else 'miss'}")
    critical = natural == 20 and hit
    if bool(record.get("critical")) != critical:
        problems.append(f"says {'a' if record.get('critical') else 'no'} crit on natural "
                        f"{natural}")
    damage = int(record.get("damage") or 0)
    dice = attack.hit_damage if hit else attack.miss_damage
    low, high = (0, 0) if natural == 1 else _bounds(dice)
    times = 2 if critical else 1
    if not low * times <= damage <= high * times:
        problems.append(f"deals {damage} damage; natural {natural} allows {low * times} to "
                        f"{high * times}")
    earned = [t for t in attack.triggers if t.fires(natural, hit)]
    for fired in record.get("fired") or ():
        match = next((t for t in earned if t.kind == fired["kind"]), None)
        if match is None:
            problems.append(f"fires {fired['kind']}, which natural {natural} didn't earn")
            continue
        earned.remove(match)
        problems += _audit_effects(match, list(fired.get("effects") or ()), fired["kind"])
    problems += [f"leaves out {t.kind}, which natural {natural} earned" for t in earned]
    return problems
