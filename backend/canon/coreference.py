"""Which of a book's entity names are the same thing said differently.

Rules close one spelling family at a time and can't tell identical strings apart
by context (`the vault`), so a model reads. It only GROUPS NAMES IT IS GIVEN: it
never invents a name, types an entity or proposes a relationship, and its output
is a seed file a person reviews before anything touches the graph.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

#: Deliberately tiny: a word wrongly left in costs one extra question, not a wrong answer.
_STOPWORDS = frozenset(
    {"the", "a", "an", "of", "and", "or", "in", "on", "at", "to", "for", "s"}
)

_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def significant_words(name: str) -> frozenset[str]:
    """The words in a name that could tie it to another name."""
    return frozenset(
        word.casefold()
        for word in _WORD.findall(name)
        if word.casefold() not in _STOPWORDS
    )


def weak_words(names: Sequence[str], *, common: int = 6) -> frozenset[str]:
    """Words that group names WITHOUT being evidence they are one thing.

    Weak means frequent AND written lowercase somewhere (a kind, like `hallway`);
    a frequent proper name stays a strong blocking word. This chooses what to ask,
    never the answer: a block of five hallways invites merging them.
    """
    seen: dict[str, int] = {}
    lowercased: set[str] = set()
    for name in names:
        for word in _WORD.findall(name):
            folded = word.casefold()
            if folded in _STOPWORDS:
                continue
            seen[folded] = seen.get(folded, 0) + 1
            if word[:1].islower():
                lowercased.add(folded)
    return frozenset(
        word for word, count in seen.items()
        if count > common and word in lowercased
    )


#: A task is never the thing it is about, so these never block with other kinds.
_TASK_LABELS = frozenset({"QUEST"})


#: A group is never one of its members. The kind is the only signal: a clan is
#: named for the surname, so `shares_only_a_surname` can't separate them.
_GROUP_LABELS = frozenset({"FACTION"})


#: Straight or curly apostrophe: the book uses curly, the extractor straight.
_POSSESSIVE = re.compile(r"['\u2019]s\b", re.IGNORECASE)


def owns_something(name: str, word: str) -> bool:
    """Is `word` the OWNER in this name (before a possessive) rather than the thing named?

    Keeps a person from blocking with their portrait; the owned word still blocks.
    """
    match = _POSSESSIVE.search(name)
    if match is None:
        return False
    before = name[: match.start()].casefold()
    return word.casefold() in _WORD.findall(before)


def shares_only_a_surname(a: str, b: str) -> bool:
    """Two names ending in the same word but beginning differently.

    A shared surname means related, not identical (the model merged Sergei and
    Strahd von Zarovich); the given name is the discriminating position.
    """
    first = [w.casefold() for w in _WORD.findall(a)]
    second = [w.casefold() for w in _WORD.findall(b)]
    if len(first) < 2 or len(second) < 2:
        return False
    if first[-1] != second[-1] or first[0] == second[0]:
        return False
    # A title in front (`Curator Alda Arkin` / `Alda Arkin`) is one name said
    # longer; suffix matching needs no list of titles.
    shorter, longer = sorted((first, second), key=len)
    return longer[-len(shorter):] != shorter


def _partition(name: str, kinds: Mapping[str, frozenset[str]] | None) -> str:
    """`task`, `group`, or `thing`. Blocks never mix any two.

    Enforced at blocking because a prompt forbidding the merge did not stop it.
    """
    if not kinds:
        return "thing"
    labels = kinds.get(name, frozenset())
    if labels & _TASK_LABELS:
        return "task"
    if labels & _GROUP_LABELS:
        return "group"
    return "thing"


def blocks(
    names: Iterable[str],
    *,
    cap: int = 40,
    common: int = 6,
    kinds: Mapping[str, frozenset[str]] | None = None,
) -> list[tuple[str, tuple[str, ...]]]:
    """Names that COULD be one thing, grouped by a word they share (a blocking step).

    A name joins every block its words put it in; the caller merges the answers.
    The caller must report blocks over `cap`: an unasked block is not a no.
    Returns `(word, names)` sorted, so two runs propose the same work.
    """
    names = list(names)
    weak = weak_words(names, common=common)
    by_word: dict[tuple[str, str], set[str]] = {}
    for name in names:
        kind = _partition(name, kinds)
        for word in significant_words(name):
            if word in weak:
                continue
            # Owner and owned never block together; the side depends on the word.
            side = f"{kind}/owned" if owns_something(name, word) else kind
            by_word.setdefault((word, side), set()).add(name)
    out = []
    for (word, side), group in by_word.items():
        # Split families so each given name is asked about on its own.
        for family in _by_given_name(sorted(group)):
            if 2 <= len(family) <= cap:
                out.append(
                    (word if side == "thing" else f"{word}/{side}", tuple(family))
                )
    return sorted(out)


def _by_given_name(group: list[str]) -> list[list[str]]:
    """Split a block so no two members share only a surname."""
    families: list[list[str]] = []
    for name in group:
        for family in families:
            if not any(shares_only_a_surname(name, other) for other in family):
                family.append(name)
                break
        else:
            families.append([name])
    return families


@dataclass(frozen=True)
class AliasGroup:
    """One thing, and every name this book calls it.

    `canonical` is one OF the names, so the model can't introduce a name the book never used.
    """

    canonical: str
    names: tuple[str, ...]

    @property
    def others(self) -> tuple[str, ...]:
        return tuple(n for n in self.names if n != self.canonical)


PROMPT = """\
These names were extracted from one D&D adventure book. Some of them are
different ways of writing the SAME thing.

Group only the names that refer to the same entity. Use the book's own
conventions: a title and a bare name are one person (`Curator Alda Arkin`,
`Alda Arkin`, `Alda`); a full place name and its short form are one place
(`Varkenbluff Museum of Natural History`, `Varkenbluff Museum`).

DO NOT group:
- two different things that share a word (`Security Key` and `Master Key`)
- a thing and the place it is in, or a thing and a quest about it
  (`Murkmire Stone` and `Steal the Murkmire Stone` are an item and a task)
- names you are merely unsure about. Leaving a name ungrouped is the safe
  answer and costs nothing.

Pick `canonical` from the names given -- the fullest, most specific one. Never
write a name that is not in the list.

Names:
{names}

Return JSON: {{"groups": [{{"canonical": "...", "names": ["...", "..."]}}]}}
Return {{"groups": []}} if none of them are the same thing.
"""


def parse(payload: str, offered: Sequence[str]) -> tuple[list[AliasGroup], list[str]]:
    """Read one response. Returns `(groups, refusals)`.

    A group naming anything not offered is refused whole, not trimmed. Refusals
    are returned so drops are visible.
    """
    try:
        raw = json.loads(payload)
    except json.JSONDecodeError as exc:
        return [], [f"unparseable response: {exc}"]

    allowed = set(offered)
    groups: list[AliasGroup] = []
    refused: list[str] = []
    for entry in raw.get("groups") or []:
        names = tuple(dict.fromkeys(entry.get("names") or ()))
        canonical = entry.get("canonical") or ""
        invented = [n for n in names if n not in allowed]
        if invented:
            refused.append(f"invented {invented!r} in {list(names)!r}")
            continue
        if canonical not in names:
            refused.append(f"canonical {canonical!r} not among {list(names)!r}")
            continue
        if len(names) < 2:
            refused.append(f"a group of one: {list(names)!r}")
            continue
        groups.append(AliasGroup(canonical=canonical, names=names))
    return groups, refused


def merge_overlapping(
    groups: Iterable[AliasGroup], *, cap: int = 6
) -> tuple[list[AliasGroup], list[str]]:
    """Fold groups that share a name (transitively); canonical is the longest name."""
    parent: dict[str, str] = {}

    def find(name: str) -> str:
        parent.setdefault(name, name)
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    for group in groups:
        first = group.names[0]
        for name in group.names[1:]:
            parent[find(first)] = find(name)

    families: dict[str, set[str]] = {}
    for name in parent:
        families.setdefault(find(name), set()).add(name)

    kept, runaway = [], []
    for names in families.values():
        if len(names) < 2:
            continue
        # A runaway is one bad link welding families together (a real family is
        # 2-5 names). Refused whole: trimming would guess which link was bad.
        if len(names) > cap:
            runaway.append(
                f"{len(names)} names folded into one family, refused: "
                f"{sorted(names)[:4]}..."
            )
            continue
        kept.append(
            AliasGroup(
                canonical=max(sorted(names), key=len), names=tuple(sorted(names))
            )
        )
    return sorted(kept, key=lambda g: g.canonical), runaway
