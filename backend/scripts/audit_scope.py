"""Find entities holding mentions in adventures their own scope forbids.

    uv run python -m backend.scripts.audit_scope --book kftgv

Reports, never writes. `spine.scannable_in` keeps a chapter-scoped id inside its
chapter, so a foreign mention came from an alias merge. Two repairs look alike: a
bad merge (`split_entity`) or a name used book-wide (`merge_duplicates --globals`).
Deleting the mentions is wrong for the second, so a human picks.
"""

from __future__ import annotations

import argparse
import re
from collections import defaultdict

from backend.canon.aliases import normalize
from backend.canon.lookup import CANON_PLANE
from backend.core.database import read_only_session

#: A keyed area, read off the id (`mint_id` puts the map key in the last segment).
#: Rooms are keyed per adventure, so a foreign mention of one is always a bad merge.
#: `_names_its_own_room` is the other no-judgement verdict.
_KEYED = re.compile(r"^[a-z]{1,2}\d+[a-z]?-")


def _heading_name(heading: str, key: str) -> str:
    """`Rooftop` for `C18: Rooftop`. The key is stripped, not re-derived."""
    found = re.match(rf"\s*{re.escape(key)}\s*[.:)\-]?\s*", heading.strip(), re.I)
    return heading.strip()[found.end():].strip() if found else ""


def _same_noun(left: str, right: str) -> bool:
    """`Stone Golem` and `Stone Golems` are one name, for this report's purpose.

    A trailing `s` is folded here and nowhere else (`aliases.normalize` refuses fuzz);
    safe because this file only decides what a person is shown.
    """
    left, right = normalize(left), normalize(right)
    return left == right or left.rstrip("s") == right.rstrip("s")


def _spells_another_name(name: str, where_seen) -> str:
    """A foreign surface that is not this entity's name, or `""`.

    Whether the foreign mention even spells this entity's name separates most cases.
    Evidence, not a verdict: a variant spelling of one real thing reads the same.
    """
    for where in where_seen or ():
        surface = (where.get("surface") or "").strip()
        if surface and not _same_noun(surface, name):
            return surface
    return ""


def _names_its_own_room(where_seen) -> str:
    """The keyed room a foreign mention is actually naming, or `""`.

    The other no-judgement verdict: an unkeyed entity whose mention spells the keyed
    room it sits in. The surface must match; a book-wide name may appear in any room.
    """
    for where in where_seen or ():
        key = (where.get("key") or "").strip()
        if not key:
            continue
        room = _heading_name(where.get("heading") or "", key)
        surface = (where.get("surface") or "").strip()
        if room and normalize(surface) == normalize(room):
            return where.get("heading") or room
    return ""


_FOREIGN = """
MATCH (m:Mention {plane:$plane})-[:REFERS_TO]->(e:Entity {plane:$plane})
WHERE e.id STARTS WITH $prefix
MATCH (m)-[:IN_SECTION]->(sec:Section)
MATCH (c:Chapter)-[:HAS_SECTION]->(sec)
WITH e, c.slug AS found_in, count(m) AS mentions,
     // `sec.key` was computed by the one `KEYED_HEADING` match that minted the
     // room, so reading it back is not a second parse of the same heading.
     collect({surface: m.display_name, key: sec.key, heading: sec.heading})
       AS where_seen,
     CASE WHEN size(split(e.id, ':')) > 2 THEN split(e.id, ':')[1] ELSE '' END AS scope
WHERE scope <> '' AND found_in <> scope
RETURN e.id AS id, e.name AS name, scope, found_in, mentions, where_seen
ORDER BY e.id, found_in
"""

#: Mentions the entity has at home. Evidence only: counts misjudge keyed rooms.
_AT_HOME = """
MATCH (m:Mention {plane:$plane})-[:REFERS_TO]->(e:Entity {id:$id})
MATCH (m)-[:IN_SECTION]->(sec:Section)
MATCH (c:Chapter)-[:HAS_SECTION]->(sec)
WHERE c.slug = $scope
RETURN count(m) AS n
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--book", default="kftgv", help="Book slug, e.g. kftgv")
    parser.add_argument("--plane", default=CANON_PLANE)
    args = parser.parse_args()

    with read_only_session() as session:
        rows = [
            dict(r)
            for r in session.run(
                _FOREIGN, {"plane": args.plane, "prefix": f"{args.book}:"}
            )
        ]
        at_home = {
            row["id"]: session.run(
                _AT_HOME, {"plane": args.plane, "id": row["id"], "scope": row["scope"]}
            ).single()["n"]
            for row in rows
        }

    by_entity: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_entity[row["id"]].append(row)

    print(f"{len(rows)} (entity, foreign adventure) pairs across "
          f"{len(by_entity)} entities in {args.book}")
    if not rows:
        print("  the anthology scope holds everywhere. Nothing to decide.")
        return
    print()
    for entity_id, found in sorted(by_entity.items()):
        home = at_home[entity_id]
        abroad = sum(f["mentions"] for f in found)
        # The keyed case is decided; the rest is a guess, printed as one.
        room = ""
        for where in found:
            room = room or _names_its_own_room(where.get("where_seen"))
        if _KEYED.match(entity_id.rsplit(":", 1)[-1]):
            reads_as = "BAD MERGE -- a keyed area belongs to one adventure"
        elif room:
            reads_as = f"BAD MERGE -- that mention names {room!r}, one room"
        else:
            other = ""
            for where in found:
                other = other or _spells_another_name(found[0]["name"], where.get("where_seen"))
            reads_as = (
                f"the foreign mention spells {other!r}, not this name"
                if other
                else "the same name recurring -- a common noun, and this book "
                     "keys those per adventure"
            )
        print(f"  {found[0]['name']}")
        print(f"    {entity_id}")
        print(f"    {home} at home in {found[0]['scope']}, {abroad} abroad -- reads as {reads_as}")
        for f in found:
            # What the section says decides nearly all of these.
            spellings = sorted({
                (w.get("surface") or "").strip()
                for w in (f.get("where_seen") or ()) if (w.get("surface") or "").strip()
            })
            says = f" -- as {', '.join(repr(x) for x in spellings)}" if spellings else ""
            print(f"      {f['mentions']:3} in {f['found_in']}{says}")
    print()
    print("  Nothing was written. A bad merge is undone with `split_entity`;")
    print("  a name the book uses book-wide is rescoped with")
    print("  `merge_duplicates --globals`.")


if __name__ == "__main__":
    main()
