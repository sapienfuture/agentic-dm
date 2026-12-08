"""Fold the groupings in an alias seed into the graph.

    uv run python -m backend.scripts.apply_aliases --seed data/aliases/kftgv.yaml
    uv run python -m backend.scripts.apply_aliases --seed data/aliases/kftgv.yaml --apply

The irreversible half of `propose_aliases`: a model proposes, a human reads
the seed, this applies it. DELETES NODES: dry-run is the default (regenerable
from extraction artifacts). Merges go through `merge_duplicates`. Ambiguous
names, cross-adventure groups and keyed-room losers are refused, not guessed.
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


#: A keyed area's id carries its map key, e.g. `p15-guest-bathroom`.
_KEYED = re.compile(r"^[a-z]{1,2}\d+[a-z]?-")


def keyed(entity_id: str) -> bool:
    """Did the book give this place a key of its own?"""
    return bool(_KEYED.match(entity_id.rsplit(":", 1)[-1]))


def chapter_of(entity_id: str) -> str:
    """The adventure an id is scoped to (its middle segment), or "" if book-wide."""
    parts = entity_id.split(":")
    return parts[1] if len(parts) > 2 else ""


def plan(
    groups: list[dict],
    by_name: dict[str, list[str]],
    structural: frozenset[str] = frozenset(),
) -> tuple[list[Merge], list[str]]:
    """Turn read groupings into merges. Returns `(merges, refusals)`.

    Pure, so a plan prints without a write transaction. A structural heading is
    never a spelling of anything.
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
            # The graph changed since the seed was written; report, don't apply blind.
            refused.append(f"{canonical!r}: no entity named {missing!r}")
            continue
        ambiguous = {n: by_name[n] for n in names if len(by_name[n]) > 1}
        if ambiguous:
            refused.append(f"{canonical!r}: {ambiguous!r} names more than one entity")
            continue

        # A group may not span adventures (book-wide members don't count).
        chapters = {c for n in names if (c := chapter_of(by_name[n][0]))}
        if len(chapters) > 1:
            refused.append(
                f"{canonical!r}: spans {sorted(chapters)!r} -- one name in several adventures"
            )
            continue

        survivor = by_name[canonical][0]
        losers = tuple(sorted(by_name[n][0] for n in names if n != canonical))
        # A keyed room may not be a loser: separate keys are separate rooms.
        # It may absorb an unkeyed spelling of itself.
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
    """This book's scaffolding headings, normalised; each book names its own seed."""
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

    # Keyed by whatever `_apply` reports, so a new tally can't crash the summary.
    totals: dict[str, int] = defaultdict(int)
    with neo4j_session() as session:
        for merge in merges:
            tally = session.execute_write(_apply, merge, args.plane)
            for key, value in tally.items():
                totals[key] += value
        # After every merge, as in `merge_duplicates`.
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
