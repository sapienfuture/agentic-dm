"""What a campaign IS, as constants and predicates. No queries, no I/O.

A campaign is top-level and draws on zero or more books. Canon order is integer
properties (re-derived whole, baked into section ids); a campaign's order is human
decisions, so it is a rewireable `NEXT` chain. A chain fails worse than an index, which
is accepted only because it is small, bounded, checked per transaction, and logged.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.canon import ids as canon_ids
from backend.system import DEFAULT_SYSTEM, get_system

#: Everything a campaign writes.
CAMPAIGN_PLANE = "campaign"

#: Asserted by the DM: authoritative at this table, no claim about the book. Its own
#: status because the model reads status to decide trust: `accepted` would say the book
#: said it, `proposed` would hedge facts the DM owns.
AUTHORED = "authored"

#: Read by the DM and judged wrong. A status, not a deletion, so `derive_edges` does
#: not re-propose it and "not looked at" stays distinct from "said no". Never surfaced:
#: read queries exclude it. Canon owns the value, since canon's reads filter on it.
REJECTED = canon_ids.REJECTED

#: The campaign's first section; exists iff the chain is non-empty.
STARTS_AT = "STARTS_AT"

#: The chain. `campaign` is a property, never part of the type: two campaigns may
#: chain the same canon sections, and dynamic types are refused on principle.
NEXT = "NEXT"

#: The DM cut this section. Recorded, never inferred from absence, so reconcile can
#: tell "removed" from "new since seeding".
SKIPPED = "SKIPPED"

#: Which books the campaign takes as canon; zero means a wholly invented world.
DRAWS_ON = "DRAWS_ON"

#: What a campaign section sits inside. Separate from `NEXT` (sequence): reordering
#: and re-parenting stay independent.
PART_OF = "PART_OF"

#: Ids minted by a campaign. `hb:` makes citations self-identifying and keeps campaign
#: slugs from colliding with book prefixes (`books.BookScheme` owns bare ones).
ID_PREFIX = "hb"


def campaign_prefix(slug: str) -> str:
    """The id prefix every node this campaign mints carries."""
    return f"{ID_PREFIX}:{slug}:"


def mint_id(slug: str, name_slug: str) -> str:
    """`hb:<campaign>:<name>`. Names merge across a campaign: one continuous world."""
    return f"{campaign_prefix(slug)}{name_slug}"


def is_campaign_id(node_id: str) -> bool:
    return node_id.startswith(f"{ID_PREFIX}:")


@dataclass(frozen=True)
class Campaign:
    """One table. `books` is what it draws on -- possibly nothing."""

    slug: str
    name: str
    books: tuple[str, ...] = ()
    #: The game system's key (`backend.system`); a table made before this existed is 5e.
    system: str = DEFAULT_SYSTEM

    def __post_init__(self) -> None:
        if not self.slug:
            raise ValueError("a campaign needs a slug")
        get_system(self.system)  # an unknown key raises, naming the known ones

    @property
    def prefix(self) -> str:
        return campaign_prefix(self.slug)

    @property
    def is_pure_homebrew(self) -> bool:
        return not self.books


# -- invariants -------------------------------------------------------------
#
# Pure predicates over plain data, so the rules can be tested and asserted
# inside a write transaction without either place restating them.


def start_matches_chain(has_start: bool, chain_length: int) -> bool:
    """`STARTS_AT` exists exactly when the chain is non-empty."""
    return has_start == (chain_length > 0)


def every_section_placed(
    spine_ids: frozenset[str], in_chain: frozenset[str], skipped: frozenset[str]
) -> frozenset[str]:
    """Sections of a drawn book that are neither in the chain nor skipped.

    Empty is the invariant; non-empty usually means a chapter harvested after seeding.
    """
    return spine_ids - in_chain - skipped


def authored_is_never_canon(status: str, plane: str) -> bool:
    """No `authored` edge may sit on the canon plane.

    Claims about the book go through `accept_edges`, which checks the book's sentence;
    a table cannot promote its invention to canon by writing a different word.
    """
    return not (status == AUTHORED and plane != CAMPAIGN_PLANE)
