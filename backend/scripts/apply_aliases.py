"""Fold the groupings in an alias seed into the graph.

    uv run python -m backend.scripts.apply_aliases --seed data/aliases/kftgv.yaml
    uv run python -m backend.scripts.apply_aliases --seed data/aliases/kftgv.yaml --apply

THE SECOND HALF OF `propose_aliases`, AND THE IRREVERSIBLE ONE. That script asks
a model which names are one thing and writes a file; this one carries the file
into Neo4j after a person has read it. The split is the whole design: a model
proposes, a human reads, a script applies.

DRY-RUN IS THE DEFAULT and `--apply` is spelled out, as in `merge_duplicates`.
Everything it deletes is regenerable by a re-write from the extraction
artifacts, but "regenerable" is a thing to know before rather than after.

IT MERGES THROUGH `merge_duplicates`, NOT THROUGH A SECOND IMPLEMENTATION. That
module already knows how to repoint every edge of an entity, move its mentions,
keep its spellings as aliases and fold the doubled mentions that repointing
leaves behind -- and it learned the last of those from a defect nobody caught
until they looked. A second merge here would be free to forget any of it.

A NAME THAT RESOLVES TO SEVERAL ENTITIES IS REFUSED, not guessed at. In an
anthology one name legitimately belongs to several adventures, and picking one
would silently move another adventure's mentions into a heist they have nothing
to do with. Refused whole, reported by name.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

import yaml

from backend.canon.aliases import normalize
from backend.canon.duplicates import Merge
from backend.canon.lookup import CANON_PLANE
from backend.core.database import neo4j_session, read_only_session
from backend.scripts.merge_duplicates import _DOUBLED_MENTIONS, _apply, _fold_mentions

_BY_NAME = """
MATCH (e:Entity {plane:$plane}) WHERE e.id STARTS WITH $prefix
RETURN e.name AS name, collect(e.id) AS ids
"""


#: A keyed area, read off the id -- `mint_id` resolves a keyed place to
#: `(book, chapter, key)`, so `p15-guest-bathroom` carries its map key.
_KEYED = re.compile(r"^[a-z]{1,2}\d+[a-z]?-")


def keyed(entity_id: str) -> bool:
    """Did the book give this place a key of its own?"""
    return bool(_KEYED.match(entity_id.rsplit(":", 1)[-1]))


def chapter_of(entity_id: str) -> str:
    """The adventure an id is scoped to, or "" for one the book holds book-wide.

    The middle segment IS the scope -- `kftgv:the-stygian-gambit:the-heist` is
    the Stygian Gambit's, and `kftgv:prisoner-13` has no middle segment because
    it is the adventure itself rather than something inside one.
    """
    parts = entity_id.split(":")
    return parts[1] if len(parts) > 2 else ""


def plan(
    groups: list[dict],
    by_name: dict[str, list[str]],
    structural: frozenset[str] = frozenset(),
) -> tuple[list[Merge], list[str]]:
    """Turn read groupings into merges. Returns `(merges, refusals)`.

    Pure over the name index, so what a seed WOULD do can be printed without a
    write transaction open.

    A STRUCTURAL HEADING IS NEVER A SPELLING OF ANYTHING. Its seed says so in
    its first line -- "headings the book writes that are NOT it naming a thing"
    -- and one got through anyway: `Planning the Heist` heads seven of the
    thirteen adventures and was grouped under `Heist for the Golden Vault`,
    which then held the heists of three of them and answered questions about
    all three as one job. The spanning refusal below could not see it, because
    that asks whether one NAME resolves across adventures and a heading resolves
    to nothing at all.
    """
    merges: list[Merge] = []
    refused: list[str] = []
    for group in groups:
        canonical = group["canonical"]
        names = list(group["names"])
        scaffolding = sorted({n for n in names if normalize(n) in structural})
        if scaffolding:
            refused.append(
                f"{canonical!r}: {scaffolding!r} -- the book's own scaffolding, "
                "not a name it gives a thing"
            )
            continue

        missing = [n for n in names if n not in by_name]
        if missing:
            # The seed was written against a graph that has since changed --
            # an earlier merge already folded this name, or a re-write dropped
            # it. Not an error, but not something to apply blind either.
            refused.append(f"{canonical!r}: no entity named {missing!r}")
            continue
        ambiguous = {n: by_name[n] for n in names if len(by_name[n]) > 1}
        if ambiguous:
            refused.append(f"{canonical!r}: {ambiguous!r} names more than one entity")
            continue

        # A GROUP MAY NOT SPAN ADVENTURES. Every heist in this book is a
        # heist, so `Heist`, `The Heist`, `Planning the Heist`, `Casino Heist`
        # and `Vidorant's Next Heist` came back as one thing -- and one QUEST
        # node scoped to the Stygian Gambit ended up holding the jobs of four
        # separate adventures, with mentions in chapters its own scope forbids
        # it from being scanned in.
        #
        # The existing refusal above catches a NAME that resolves to several
        # entities. This catches a GROUP that reaches across several, which is
        # the same anthology rule from the other side and did not fire because
        # each of those names resolved perfectly well on its own.
        #
        # A book-wide member does not conflict: it legitimately belongs to no
        # one adventure, which is why `chapter_of` returns "" rather than
        # guessing.
        chapters = {c for n in names if (c := chapter_of(by_name[n][0]))}
        if len(chapters) > 1:
            refused.append(
                f"{canonical!r}: spans {sorted(chapters)!r} -- one name in several adventures"
            )
            continue

        survivor = by_name[canonical][0]
        losers = tuple(sorted(by_name[n][0] for n in names if n != canonical))
        # A KEYED ROOM MAY NOT BE FOLDED AWAY. The book gave `P11` and `P15`
        # separate keys because they are separate rooms, and a grouping that
        # makes the main bathroom into the guest one is wrong however alike
        # the names read. Same for `G19` and `G22` -- a north balcony and a
        # south balcony -- and for the livery stables disappearing into the
        # keys that open them.
        #
        # THE LOSER SIDE ONLY. A keyed room absorbing an unkeyed spelling of
        # itself is the thing this script is for: `Reconstructed Shrine` really
        # is what the section calls `Shrine`.
        buried = [loser for loser in losers if keyed(loser)]
        if buried:
            refused.append(
                f"{canonical!r}: would fold the keyed {buried!r} away -- "
                "the book keys separate rooms separately"
            )
            continue
        if not losers:
            continue
        merges.append(
            Merge(
                survivor=survivor,
                survivor_name=canonical,
                losers=losers,
                aliases=tuple(sorted(n for n in names if n != canonical)),
            )
        )
    return merges, refused


def _structural_for(book: str) -> frozenset[str]:
    """This book's scaffolding headings, normalised for comparison.

    Read through `BookScheme` rather than from a path spelled here, because the
    two books name different files and one seed shared between them would be
    each book carrying the other's exceptions.
    """
    from backend.canon.books import LEGACY as LEGACY_BOOK
    from backend.canon.books import SEEDS
    from backend.canon.books import load as load_book
    from backend.canon.seed_loader import (
        STRUCTURAL_HEADING_SEED,
        load_structural_headings,
    )

    seed = SEEDS / f"{book}.yaml"
    scheme = load_book(seed) if seed.exists() else LEGACY_BOOK
    path = STRUCTURAL_HEADING_SEED.parent / scheme.structural_headings
    return load_structural_headings(path) if path.exists() else frozenset()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--plane", default=CANON_PLANE)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually merge. Without it the plan is printed and nothing changes.",
    )
    args = parser.parse_args()

    seed = yaml.safe_load(args.seed.read_text())
    book, groups = seed["book"], seed.get("groups") or []

    by_name: dict[str, list[str]] = defaultdict(list)
    with read_only_session() as session:
        for record in session.run(
            _BY_NAME, {"plane": args.plane, "prefix": f"{book}:"}
        ):
            row = dict(record)
            by_name[row["name"]] = row["ids"]

    merges, refused = plan(groups, by_name, _structural_for(book))
    print(f"{args.seed} proposes {len(groups)} groupings for {book}")
    print(f"  {len(merges)} applicable, {sum(len(m.losers) for m in merges)} nodes to fold")
    for refusal in refused:
        print(f"  REFUSED {refusal}")

    if not args.apply:
        print("\nNothing changed. Re-run with --apply to merge.")
        return 0

    # COUNTED BY WHATEVER `_apply` REPORTS, not by a list written out here. It
    # gained a `renamed` tally and this did not, so every apply died on a
    # KeyError after doing the merges -- the work landed and the summary
    # crashed, which is the worst way round.
    totals: dict[str, int] = defaultdict(int)
    with neo4j_session() as session:
        for merge in merges:
            tally = session.execute_write(_apply, merge, args.plane)
            for key, value in tally.items():
                totals[key] += value
        # After every merge, for the reason `merge_duplicates` gives: a section
        # only holds two mentions of one entity once its entities are folded.
        doubled = [
            dict(r) for r in session.run(_DOUBLED_MENTIONS, {"plane": args.plane})
        ]
        folded = sum(
            session.execute_write(
                _fold_mentions, row["entity"], row["section"], row["mentions"]
            )
            for row in doubled
        )
    print(
        f"\nmerged {len(merges)} groups: renamed {totals['renamed']} mentions, "
        f"moved {totals['mentions']}, "
        f"{totals['pairs']} co-occurrences, {totals['aliases']} aliases, "
        f"{totals['typed']} typed edges"
    )
    print(f"folded {folded} doubled mentions across {len(doubled)} sections")
    return 0


if __name__ == "__main__":
    sys.exit(main())
