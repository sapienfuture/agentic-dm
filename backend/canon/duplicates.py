"""One place, minted twice. Which nodes are the same thing, and which are not.

Groups whose members are ALL keyed are distinct rooms (`Kitchen` x6) and are
never touched. An unkeyed node plus keyed ones is one place, and the unkeyed id
survives: it says what the thing is, not which chapter reached it first. This is
book-level because the two halves are minted by different chapters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: A leading article is never part of what a place IS.
_ARTICLE = re.compile(r"^the\s+", re.IGNORECASE)


def normalize(name: str) -> str:
    """The key two names share when they name one thing.

    Not `aliases.normalize`: folding more here would merge what the resolver keeps apart.
    """
    return _ARTICLE.sub("", name.strip()).casefold()


def is_keyed(entity_id: str) -> bool:
    """`cos:<chapter>:<key>-<slug>` rather than `cos:<slug>`. Two keyed ids are two rooms."""
    return entity_id.count(":") >= 2


@dataclass(frozen=True)
class Merge:
    """One survivor, and the nodes to fold into it."""

    survivor: str
    survivor_name: str
    losers: tuple[str, ...]
    #: Every other name in the group, kept as aliases so old spellings resolve.
    aliases: tuple[str, ...]
    #: The id the survivor should CARRY afterwards when its current one is
    #: wrong. Empty for an ordinary merge.
    rescope_to: str = ""


def _best_name(names: list[str]) -> str:
    """The name to keep: no leading article, not lowercase, then shortest, then
    alphabetical, so a re-run is stable."""
    return min(
        names,
        key=lambda n: (
            bool(_ARTICLE.match(n)),
            not n[:1].isupper(),
            len(n),
            n,
        ),
    )


def plan_globals(entities: list[dict], scheme) -> list[Merge]:
    """Which chapter-scoped nodes the book says are one thing after all.

    Repairs a loaded graph after a name joins `BookScheme.global_names`. The
    survivor (most mentions, then id) is renamed onto `rescope_to`, the id
    `mint_id` would mint now. Non-global names and area-keyed nodes are untouched.
    """
    from backend.canon.writer import mint_id

    groups: dict[str, list[dict]] = {}
    for entity in entities:
        if not scheme.is_global(entity["name"]) or is_area_keyed(
            entity["id"], entity["name"]
        ):
            continue
        groups.setdefault(normalize(entity["name"]), []).append(entity)

    merges: list[Merge] = []
    for members in groups.values():
        keep_name = _best_name([e["name"] for e in members])
        # No chapter: a global name has none. The shape is checked, not trusted.
        target = mint_id("", keep_name, scheme=scheme)
        if target.count(":") != 1:
            raise ValueError(f"{keep_name!r} minted {target!r}, which is not book-wide")
        # Already correct and alone: re-running must be a no-op.
        if len(members) == 1 and members[0]["id"] == target:
            continue
        survivor = max(members, key=lambda e: (e.get("mentions", 0), e["id"]))
        merges.append(
            Merge(
                survivor=survivor["id"],
                survivor_name=keep_name,
                losers=tuple(sorted(e["id"] for e in members if e["id"] != survivor["id"])),
                aliases=tuple(sorted({e["name"] for e in members if e["name"] != keep_name})),
                rescope_to=target,
            )
        )
    return sorted(merges, key=lambda m: m.rescope_to)


def is_area_keyed(entity_id: str, name: str) -> bool:
    """Does this id carry the book's OWN area key, or only this code's scoping?

    In an anthology, chapter scoping adds a colon without a key. A tail that is
    exactly the name-slug had no key (`armory`), one with a prefix did (`t7-armory`).
    """
    from backend.canon.assembler import slugify

    parts = entity_id.split(":")
    return len(parts) >= 3 and parts[-1] != slugify(name)


def plan_merges(entities: list[dict], schemes: dict | None = None) -> list[Merge]:
    """Which nodes to fold together. Pure, so the rule can be tested exactly.

    `entities` are dicts with `id` and `name`; one `Merge` per group, ordered by
    survivor id. `schemes` (book prefix -> `BookScheme`) skips names the book
    declares book-wide: there an unkeyed id plus a keyed area are different things.
    """
    groups: dict[str, list[dict]] = {}
    for entity in entities:
        groups.setdefault(normalize(entity["name"]), []).append(entity)

    merges: list[Merge] = []
    for members in groups.values():
        if len(members) < 2:
            continue
        unkeyed = [e for e in members if not is_keyed(e["id"])]
        # Every member keyed: distinct rooms that share a name.
        if not unkeyed:
            continue
        scheme = (schemes or {}).get(members[0]["id"].split(":")[0])
        if scheme is not None and scheme.is_global(members[0]["name"]):
            continue

        names = [e["name"] for e in members]
        keep_name = _best_name(names)
        # Prefer the unkeyed node carrying the kept name, so id and name agree;
        # else the first unkeyed by id.
        survivor = next(
            (e for e in sorted(unkeyed, key=lambda e: e["id"]) if e["name"] == keep_name),
            sorted(unkeyed, key=lambda e: e["id"])[0],
        )
        losers = tuple(sorted(e["id"] for e in members if e["id"] != survivor["id"]))
        merges.append(
            Merge(
                survivor=survivor["id"],
                survivor_name=keep_name,
                losers=losers,
                aliases=tuple(sorted({n for n in names if n != keep_name})),
            )
        )
    return sorted(merges, key=lambda m: m.survivor)
