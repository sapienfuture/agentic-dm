"""Remove canon entities no section of the book names.

    uv run python -m backend.scripts.drop_unsupported --book kftgv          # plan
    uv run python -m backend.scripts.drop_unsupported --book kftgv --apply

THIS DELETES CANON. It is NOT the fix for the "named by the book" invariant:
the standard repair is `mark_unnamed` (the DM ruled most such entities keep
real facts). Use this only on entities a person has read and judged junk.
Nothing runs it automatically; dry-run is the default.

Only canon-plane mentions count, so a DM's scene can't protect an entity. Every
dropped edge is printed. A name whose capitalised word its chapter prints is
held back for an alias instead. Anything a campaign touches is refused.
"""

from __future__ import annotations

import argparse
import re
from collections import Counter

from backend.canon.writer import CANON_PLANE
from backend.core.database import neo4j_session, read_only_session

#: The invariant's query, unlimited and per book: a repair must see every row.
FIND = """
MATCH (e:Entity {plane:$plane})
WHERE NOT (e)<-[:REFERS_TO]-(:Mention {plane:$plane})
  AND ($prefix = '' OR e.id STARTS WITH $prefix)
OPTIONAL MATCH (e)-[r]-(o) WHERE NOT o:Alias
WITH e, collect({type: type(r), other: coalesce(o.name, o.id),
                 campaign: r.campaign, plane: o.plane}) AS rels
RETURN e.id AS id, e.name AS name,
       [l IN labels(e) WHERE l <> 'Entity'] AS kind,
       [x IN rels WHERE x.type IS NOT NULL] AS edges
ORDER BY e.id
"""

#: An alias may serve several entities, so it goes only when nothing else uses it.
PROSE = """
MATCH (c:Chapter)-[:HAS_SECTION]->(s:Section)
WHERE ($prefix = '' OR c.slug STARTS WITH $slug OR s.id STARTS WITH $prefix)
RETURN c.slug AS chapter, collect(s.text) AS texts
"""

DROP_ALIASES = """
MATCH (a:Alias)-[:ALIAS_OF]->(e:Entity {id:$id, plane:$plane})
WHERE NOT EXISTS {
    MATCH (a)-[:ALIAS_OF]->(other:Entity) WHERE other.id <> $id
}
DETACH DELETE a
RETURN count(*) AS dropped
"""

DROP_ENTITY = """
MATCH (e:Entity {id:$id, plane:$plane})
WHERE NOT (e)<-[:REFERS_TO]-(:Mention {plane:$plane})
DETACH DELETE e
RETURN count(*) AS dropped
"""


#: Words that carry no identity. Kept short: each addition drops a real signal.
_EMPTY_WORDS = frozenset(
    "the a an of in on at to and or for by with from area room".split()
)


def _distinctive(name: str) -> list[str]:
    """The words of a name that could identify it, longest first."""
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'’-]+", name or "")
             if len(w) > 3 and w.lower() not in _EMPTY_WORDS]
    return sorted(set(words), key=len, reverse=True)


def _book_may_name_it(name: str, prose: str) -> str:
    """The capitalised word of `name` that `prose` prints, or `""`.

    Case-sensitive and whole-word, to agree with `spine.mention_pattern`.
    """
    for word in _distinctive(name):
        if not word[:1].isupper():
            continue
        if re.search(rf"(?<![A-Za-z]){re.escape(word)}(?![A-Za-z])", prose):
            return word
    return ""


def _held_by_a_campaign(row: dict) -> bool:
    """True when any edge names a campaign or reaches a campaign-plane node."""
    return any(
        e.get("campaign") is not None or e.get("plane") == "campaign"
        for e in row["edges"]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--book", default="", help="Book slug, e.g. kftgv. "
                        "Omitted means every book.")
    parser.add_argument("--plane", default=CANON_PLANE)
    parser.add_argument("--apply", action="store_true",
                        help="Without this nothing is written.")
    args = parser.parse_args()

    prefix = f"{args.book}:" if args.book else ""
    with read_only_session() as session:
        rows = [dict(r) for r in session.run(
            FIND, {"plane": args.plane, "prefix": prefix})]

    with read_only_session() as session:
        prose = {r["chapter"]: " ".join(t or "" for t in r["texts"])
                 for r in session.run(PROSE, {"prefix": prefix,
                                              "slug": args.book})}
    everything = " ".join(prose.values())

    def _prose_for(entity_id: str) -> str:
        """Chapter-scoped ids are judged against their chapter, others the whole book."""
        parts = entity_id.split(":")
        return prose.get(parts[1], everything) if len(parts) > 2 else everything

    keep = [r for r in rows if _held_by_a_campaign(r)]
    rest = [r for r in rows if not _held_by_a_campaign(r)]
    for row in rest:
        row["said"] = _book_may_name_it(row["name"], _prose_for(row["id"]))
    review = [r for r in rest if r["said"]]
    drop = [r for r in rest if not r["said"]]

    where = args.book or "every book"
    print(f"{len(rows)} canon entities in {where} that no section names")
    if keep:
        print(f"  {len(keep)} REFUSED -- a campaign hangs off them:")
        for row in keep:
            print(f"    {row['name']!r}  {row['id']}")
    if review:
        print(f"  {len(review)} HELD BACK -- their chapter prints a capitalised "
              "word of the name, so the book may be saying it another way.")
        print("     These want an alias the scan can match, not a delete:")
        for row in review:
            print(f"       {row['name']!r}  -- the book prints {row['said']!r}")
    if not drop:
        print("  nothing to drop.")
        return 0

    kinds = Counter(r["kind"][0] if r["kind"] else "-" for r in drop)
    edges = Counter(e["type"] for r in drop for e in r["edges"])
    print(f"  {len(drop)} to drop: " +
          ", ".join(f"{n} {k}" for k, n in kinds.most_common()))
    print(f"  carrying {sum(edges.values())} edges: " +
          (", ".join(f"{n} {t}" for t, n in edges.most_common()) or "none"))
    print()

    for row in drop:
        kind = row["kind"][0] if row["kind"] else "-"
        print(f"  {kind:9} {row['name']!r}")
        # Every edge by name, so the DM can decide to put one back.
        for edge in row["edges"]:
            print(f"            {edge['type']} -- {edge['other']!r}")

    if not args.apply:
        print(f"\n  Nothing was written. {len(drop)} entities and "
              f"{sum(edges.values())} edges would go. Re-run with --apply.")
        return 0

    gone = aliases = 0
    with neo4j_session() as session:
        for row in drop:
            params = {"id": row["id"], "plane": args.plane}
            aliases += session.run(DROP_ALIASES, params).single()["dropped"]
            # Re-checked here: the read and the write are separate transactions.
            gone += session.run(DROP_ENTITY, params).single()["dropped"]

    print(f"\n  dropped {gone} entities and {aliases} aliases")
    if gone != len(drop):
        print(f"  {len(drop) - gone} were left: they gained a mention "
              "between the read and the write, and are no longer unsupported")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
