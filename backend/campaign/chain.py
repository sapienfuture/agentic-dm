"""The running order, planned as pointer rewires. Pure: no Neo4j, no I/O.

Each mutation returns a `Rewire` that a caller applies in one transaction and
checks with `integrity` before committing. A linked list can silently truncate
or loop, so walks are bounded and report why they stopped, and every rewire is
logged for replay. Campaign sections are recognised by id prefix only
(`model.is_campaign_id`), never a separate flag.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.campaign.model import is_campaign_id

#: A chain link, `from -> to`.
Link = tuple[str, str]

#: Step limit for a walk; callers pass the chain's own length, since a sound
#: chain cannot take more steps than it has links.
DEFAULT_BOUND = 10_000


@dataclass(frozen=True)
class Rewire:
    """One planned change: pointers out, pointers in, and where the head goes.

    `sets_start` says whether `start` is an instruction: `start=None` can mean
    "leave the head" or "the chain is now empty".
    """

    unlink: tuple[Link, ...] = ()
    link: tuple[Link, ...] = ()
    start: str | None = None
    sets_start: bool = False
    #: The reason, when the operation is a no-op; reported, not applied silently.
    noop: str = ""

    @property
    def changes(self) -> int:
        return len(self.unlink) + len(self.link)


@dataclass(frozen=True)
class Walk:
    """An ordered traversal, and why it ended."""

    order: tuple[str, ...] = ()
    #: `end` (ran out of links), `loop` (revisited a section), or `bound`
    #: (hit the step limit without either). Never silently truncated.
    stopped: str = "end"

    @property
    def looped(self) -> bool:
        return self.stopped == "loop"


def _forward(links: frozenset[Link]) -> dict[str, str]:
    return {a: b for a, b in links}


def _backward(links: frozenset[Link]) -> dict[str, str]:
    return {b: a for a, b in links}


def walk(links: frozenset[Link], start: str | None, bound: int = DEFAULT_BOUND) -> Walk:
    """The running order from `start`, bounded; returns what it found even on a bad stop."""
    if start is None:
        return Walk()
    nxt = _forward(links)
    order: list[str] = []
    seen: set[str] = set()
    current: str | None = start
    while current is not None:
        if current in seen:
            return Walk(tuple(order), "loop")
        if len(order) >= bound:
            return Walk(tuple(order), "bound")
        order.append(current)
        seen.add(current)
        current = nxt.get(current)
    return Walk(tuple(order), "end")


def integrity(
    links: frozenset[Link], start: str | None, expected: frozenset[str] | None = None
) -> tuple[str, ...]:
    """Every violation, named. Empty means the chain is sound.

    Pass `expected` (the intended membership): a section that fell out entirely
    leaves a shorter chain that is otherwise internally sound.
    """
    problems: list[str] = []

    out_counts: dict[str, int] = {}
    in_counts: dict[str, int] = {}
    for a, b in links:
        out_counts[a] = out_counts.get(a, 0) + 1
        in_counts[b] = in_counts.get(b, 0) + 1
        if a == b:
            problems.append(f"{a} points at itself")

    for node, n in sorted(out_counts.items()):
        if n > 1:
            problems.append(f"{node} has {n} outgoing links; a section has one successor")
    for node, n in sorted(in_counts.items()):
        if n > 1:
            problems.append(f"{node} has {n} incoming links; a section has one predecessor")

    nodes = {a for a, _ in links} | {b for _, b in links}
    if start is None and links:
        problems.append("the chain has links but no start")
    if start is not None and not links and start:
        pass  # a one-section chain has a start and no links: legal.
    if start is not None and links and start not in nodes:
        problems.append(f"start {start} is not in the chain")
    if start is not None and start in in_counts:
        problems.append(f"start {start} has a predecessor; it is not the head")

    if start is not None:
        found = walk(links, start, bound=len(links) + 2)
        if found.looped:
            problems.append("the chain loops")
        elif found.stopped == "bound":
            problems.append("the chain did not terminate within its own length")
        else:
            unreachable = nodes - set(found.order)
            if unreachable:
                problems.append(
                    f"{len(unreachable)} section(s) unreachable from the start: "
                    f"{sorted(unreachable)[:3]}"
                )

    if expected is not None:
        present = set(walk(links, start, bound=len(links) + 2).order)
        lost = expected - present
        gained = present - expected
        if lost:
            problems.append(
                f"{len(lost)} section(s) fell out of the chain: {sorted(lost)[:3]}"
            )
        if gained:
            problems.append(
                f"{len(gained)} unexpected section(s) in the chain: {sorted(gained)[:3]}"
            )
    return tuple(problems)


def seed_plan(section_ids: list[str]) -> Rewire:
    """The chain a new campaign starts with: the book's own order.

    The caller passes spine order (already pre-order); nesting stays on
    `parent_index`/`depth`, and the chain answers only what comes next.
    """
    if not section_ids:
        return Rewire(noop="no sections to seed from")
    links = tuple(zip(section_ids, section_ids[1:]))
    return Rewire(link=links, start=section_ids[0], sets_start=True)


def insert_plan(
    links: frozenset[Link], start: str | None, new_id: str, after: str | None
) -> Rewire:
    """Put `new_id` immediately after `after`, or at the head when it is None."""
    if new_id == after:
        return Rewire(noop=f"{new_id} cannot follow itself")
    nxt = _forward(links)
    if after is None:
        if start is None:
            # First section of a pure-homebrew campaign: `STARTS_AT` is born here.
            return Rewire(start=new_id, sets_start=True)
        return Rewire(link=((new_id, start),), start=new_id, sets_start=True)

    following = nxt.get(after)
    if following is None:
        return Rewire(link=((after, new_id),))
    return Rewire(unlink=((after, following),), link=((after, new_id), (new_id, following)))


def remove_plan(links: frozenset[Link], start: str | None, section_id: str) -> Rewire:
    """Splice the chain around `section_id`. Shared by skip and delete."""
    nxt, prev = _forward(links), _backward(links)
    before, after = prev.get(section_id), nxt.get(section_id)
    if before is None and after is None and section_id != start:
        return Rewire(noop=f"{section_id} is not in the chain")

    unlink = tuple(pair for pair in ((before, section_id), (section_id, after)) if None not in pair)
    if before is not None and after is not None:
        return Rewire(unlink=unlink, link=((before, after),))
    if before is None:
        # It was the head; `after` (maybe None, emptying the chain) takes over.
        return Rewire(unlink=unlink, start=after, sets_start=True)
    return Rewire(unlink=unlink)


def move_plan(
    links: frozenset[Link], start: str | None, section_id: str, after: str | None
) -> Rewire:
    """Take `section_id` out of its place and put it back after `after`.

    Composed as remove, then insert against the post-removal chain; the direct
    way corrupts the order when moving next to a neighbour.
    """
    if section_id == after:
        return Rewire(noop=f"{section_id} cannot follow itself")
    taken = remove_plan(links, start, section_id)
    if taken.noop:
        return taken

    after_removal = frozenset(set(links) - set(taken.unlink) | set(taken.link))
    head = taken.start if taken.sets_start else start
    remaining = {a for a, _ in after_removal} | {b for _, b in after_removal}
    if head is not None:
        remaining.add(head)
    if after is not None and after not in remaining:
        return Rewire(noop=f"{after} is not in the chain")

    put = insert_plan(after_removal, head, section_id, after)
    if put.noop:
        return put

    unlink = tuple(dict.fromkeys(taken.unlink + put.unlink))
    link = tuple(dict.fromkeys(taken.link + put.link))
    # A pair both removed and re-added is not a change.
    both = set(unlink) & set(link)
    # The later plan's view of the head is the current one.
    latest = put if put.sets_start else taken
    return Rewire(
        unlink=tuple(p for p in unlink if p not in both),
        link=tuple(p for p in link if p not in both),
        start=latest.start if latest.sets_start else None,
        sets_start=latest.sets_start and latest.start != start,
    )


def position_for(spine_order: list[str], in_chain: frozenset[str], section_id: str) -> str | None:
    """Where an unplaced canon section goes: after its nearest in-chain
    predecessor in the BOOK's order, or at the head if it has none.

    One rule for unskip and reconciliation; never moves what the DM placed.
    """
    if section_id not in spine_order:
        return None
    for earlier in reversed(spine_order[: spine_order.index(section_id)]):
        if earlier in in_chain:
            return earlier
    return None


def adjacent_homebrew(
    links: frozenset[Link], section_id: str, bound: int = 3
) -> tuple[tuple[str, ...], tuple[str, ...], int]:
    """Campaign sections chained immediately around `section_id`.

    Returns `(before, after, cut)`, `before` nearest-first. Relevance is
    positional (homebrew may share no words with the query), so it walks, not
    ranks. Both directions, stopping at the first canon section. `cut` counts
    what the bound dropped.
    """
    nxt, prev = _forward(links), _backward(links)
    cut = 0

    def collect(step: dict[str, str]) -> tuple[str, ...]:
        nonlocal cut
        found: list[str] = []
        seen: set[str] = {section_id}
        current = step.get(section_id)
        while current is not None and is_campaign_id(current) and current not in seen:
            if len(found) >= bound:
                cut += 1
                current = step.get(current)
                continue
            found.append(current)
            seen.add(current)
            current = step.get(current)
        return tuple(found)

    return collect(prev), collect(nxt), cut
