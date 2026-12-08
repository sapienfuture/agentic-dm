"""What kinds of thing a story is made of, and which of them can hold others.

Two axes kept apart: containment (parent, from the harvest's `depth`) and sequence
(the chain among siblings), so reordering never re-parents and vice versa. What may
hold what is authored here, not inferred: permissive about placement, strict about
nesting encounters.
"""

from __future__ import annotations

#: The book's own levels, from the harvest's `depth`.
CHAPTER = "chapter"
SECTION = "section"
SUBSECTION = "subsection"

#: What a DM adds. Only `scene` and `encounter` are positional; npcs, items, lore and
#: quests are reached through the scenes that name them, not slotted in the order.
SCENE = "scene"
ENCOUNTER = "encounter"

POSITIONAL = frozenset({CHAPTER, SECTION, SUBSECTION, SCENE, ENCOUNTER})

#: `depth` as the harvester recorded it, to the level it means.
BY_DEPTH = {1: CHAPTER, 2: SECTION, 3: SUBSECTION}

#: kind -> the levels it may sit INSIDE. Empty means top level. A scene goes where a
#: section goes; an encounter goes inside a scene or section, never an encounter.
MAY_SIT_INSIDE: dict[str, frozenset[str]] = {
    CHAPTER: frozenset(),
    SECTION: frozenset({CHAPTER}),
    SUBSECTION: frozenset({CHAPTER, SECTION}),
    SCENE: frozenset({CHAPTER, SECTION, SUBSECTION}),
    ENCOUNTER: frozenset({SECTION, SUBSECTION, SCENE}),
}


def level_of(kind: str, depth: int | None = None) -> str:
    """What level a thing sits at: campaign sections by kind, canon ones by `depth`."""
    if kind in (SCENE, ENCOUNTER):
        return kind
    return BY_DEPTH.get(depth or 0, SECTION)


def may_contain(parent: str, child: str) -> bool:
    """May a `parent`-level thing hold a `child`-level one? (One table, keyed by child.)"""
    return parent in MAY_SIT_INSIDE.get(child, frozenset())


def refuse(parent_level: str, child_level: str) -> str:
    """Why a move is not allowed, as a sentence for a DM's tooltip. `""` when it is."""
    if may_contain(parent_level, child_level):
        return ""
    allowed = MAY_SIT_INSIDE.get(child_level, frozenset())
    if not allowed:
        return f"{_a(child_level)} sits at the top and cannot go inside anything"
    return (
        f"{_a(child_level)} goes inside "
        + " or ".join(_a(x) for x in sorted(allowed))
        + f", not inside {_a(parent_level)}"
    )


def _a(word: str) -> str:
    """`an encounter`, not `a encounter`. It is read by a person."""
    return f"{'an' if word[:1] in 'aeiou' else 'a'} {word}"
