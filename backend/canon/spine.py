"""The narrative spine, and the scan that finds where an entity actually appears.

The spine is the document's own skeleton (Book -> Chapter -> Section), no judgment;
a section carries the only copy of its text so mentions can quote it. The scan
finds mentions by exact whole-word matching of every recorded name (canonical or
hand-authored alias): case-sensitive for one word, insensitive for several, no
fuzzy matching. The only folds are length-preserving (curly apostrophe), so offsets
index the original text. Junk is not filtered: it should stay visible.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Container, Iterable, Mapping, Sequence
from dataclasses import dataclass

from backend.canon.books import LEGACY as LEGACY_BOOK
from backend.canon.books import BookScheme
from backend.canon.models import Section
from backend.canon.sections import LEGACY_SCHEME, KeyScheme
from backend.canon.structure import place_of_section
from backend.canon.writer import CANON_PLANE, mint_id

#: The book's possessive and the extractor's. One-for-one, so offsets survive folding.
CURLY_APOSTROPHE = "’"
STRAIGHT_APOSTROPHE = "'"

#: "More of the same word" for the boundary lookarounds: `\w` minus `_`, because
#: `_` is markdown emphasis here (`_Tome of Strahd_`). `Ismar` still misses `Ismark`.
WORD_CHAR = r"[^\W_]"

#: U+00AD, which the book carries inside proper nouns. NEVER removed from section
#: text (that would shift stored offsets); `mention_pattern` absorbs it instead.
SOFT_HYPHEN = "­"


def fold_apostrophe(text: str) -> str:
    """U+2019 -> `'`. Length-preserving: callers index the original text with its offsets."""
    return text.replace(CURLY_APOSTROPHE, STRAIGHT_APOSTROPHE)


def strip_soft_hyphens(name: str) -> str:
    """Remove U+00AD from a NAME, never from section text (it would break stored offsets)."""
    return name.replace(SOFT_HYPHEN, "")


def section_id(
    chapter_slug: str, index: int, *, scheme: BookScheme = LEGACY_BOOK
) -> str:
    """`cos:<chapter>#<index>`.

    Keyed on index because headings repeat within a chapter; prefixed from the
    scheme, as `mint_id` is, so the graph has one source for the book.
    """
    return f"{scheme.prefix}:{chapter_slug}#{index}"


def mention_id(entity_id: str, section_id_: str) -> str:
    """`<entity>@<section>`: one node per pair, so a re-scan MERGEs rather than doubles."""
    return f"{entity_id}@{section_id_}"


@dataclass(frozen=True)
class WriteSection:
    """One section of the spine, carrying its own text."""

    id: str
    chapter_slug: str
    heading: str
    index: int
    depth: int
    parent_index: int
    text: str
    #: The place this section's heading keys, or `""`; parsed once, here.
    key: str = ""

    @property
    def properties(self) -> dict:
        """What lands on the node. `id` is the MERGE key, so it is not here.

        `text` is the ONLY copy of the prose in the graph; every passage derives
        from it. No `chapter_title`: the `:Chapter` holds it.
        """
        props = {
            "chapter_slug": self.chapter_slug,
            "plane": CANON_PLANE,
            "heading": self.heading,
            # Graph-wide caption (see `WriteNode.properties`): a section reads as its heading.
            "display_name": self.heading,
            "index": self.index,
            "depth": self.depth,
            "parent_index": self.parent_index,
            "text": self.text,
        }
        # Absent, not empty: `key: ""` would look like a lost key.
        if self.key:
            props["key"] = self.key
        return props


@dataclass(frozen=True)
class EntityNames:
    """An entity and every surface form recorded for it.

    `forms` always includes `name`, so the scan never misses an entity's own name.
    """

    id: str
    name: str
    aliases: tuple[str, ...] = ()

    @property
    def forms(self) -> tuple[str, ...]:
        """The canonical name first, then every alias, deduplicated exactly.

        Exactly, not by `normalize`: `USES_ALIAS` records which typography a section used.
        """
        seen: dict[str, None] = {}
        for form in (self.name, *self.aliases):
            seen.setdefault(form, None)
        return tuple(seen)


@dataclass(frozen=True)
class AliasUse:
    """One surface form the book used at one mention, and how often.

    An edge, not a scalar on the mention: a section may use several spellings.
    """

    name: str
    occurrences: int


@dataclass(frozen=True)
class WriteMention:
    """One entity, named in one section, and where in it.

    No stored passage: `backend/canon/passage.py` derives it from `offset` and the
    section's text. `offsets` holds EVERY occurrence, since co-occurrence pairs on them.
    """

    id: str
    entity_id: str
    section_id: str
    chapter_slug: str
    #: Times named in this section, counting a run of text once however many forms match.
    occurrences: int
    #: Offset of every occurrence into the section's own text, in reading order.
    offsets: tuple[int, ...]
    #: Required, not defaulted: a blank caption would hide a missing value.
    entity_name: str
    #: The heading of the section this mention sits in; required like `entity_name`.
    section_heading: str
    #: Which surface forms did the naming, most-used first; never empty when scanned.
    uses: tuple[AliasUse, ...] = ()

    @property
    def offset(self) -> int:
        """Where to start quoting: the first offset. Derived so it can't disagree with `offsets`."""
        return self.offsets[0]

    @property
    def properties(self) -> dict:
        """What lands on the node. `id` is the MERGE key, so it is not here.

        `chapter_slug` and `plane` travel because the replace path scopes deletes on them.
        """
        return {
            "plane": CANON_PLANE,
            "chapter_slug": self.chapter_slug,
            "occurrences": self.occurrences,
            # All of them: co-occurrence reads every offset.
            "offsets": list(self.offsets),
            # What it refers to. Captions say what a node is, not a unique key;
            # edges tell two mentions apart.
            "display_name": self.entity_name,
        }


@dataclass(frozen=True)
class ChapterSpine:
    """One chapter's skeleton: its place in the book, its sections, its places."""

    book_slug: str
    book_title: str
    chapter_slug: str
    chapter_title: str
    chapter_index: int
    sections: tuple[WriteSection, ...]
    #: `(section_id, location_id)` for every keyed section that IS the place it names.
    describes: tuple[tuple[str, str], ...]


def _key_of(heading: str, scheme: KeyScheme = LEGACY_SCHEME) -> str:
    """`e5g` for `E5g. Undercroft`, `""` for a prose heading; same key the place id uses."""
    match = scheme.match(heading)
    return match.key if match else ""


def plan_spine(
    *,
    book_slug: str,
    book_title: str,
    chapter_slug: str,
    chapter_title: str,
    chapter_index: int,
    sections: Sequence[Section],
    location_ids: Container[str],
    scheme: KeyScheme = LEGACY_SCHEME,
    #: See `plan_write`: which book, not how it numbers its areas.
    book: BookScheme = LEGACY_BOOK,
) -> ChapterSpine:
    """The spine for one chapter, and the places its sections describe.

    `location_ids` (handed in, so this stays pure) limits `DESCRIBES` to entities
    that really are `:LOCATION`, whatever the heading's shape.
    """
    written = tuple(
        WriteSection(
            id=section_id(chapter_slug, section.index, scheme=book),
            chapter_slug=chapter_slug,
            heading=section.heading,
            index=section.index,
            depth=section.depth,
            parent_index=section.parent_index,
            text=section.markdown,
            key=_key_of(section.heading, scheme),
        )
        for section in sections
    )

    describes: list[tuple[str, str]] = []
    for section, plain in zip(written, sections, strict=True):
        place = place_of_section(plain, scheme)
        if not place:
            continue
        place_id = mint_id(chapter_slug, place, section.key, scheme=book)
        if place_id in location_ids:
            describes.append((section.id, place_id))

    return ChapterSpine(
        book_slug=book_slug,
        book_title=book_title,
        chapter_slug=chapter_slug,
        chapter_title=chapter_title,
        chapter_index=chapter_index,
        sections=written,
        describes=tuple(describes),
    )


def mention_pattern(name: str, *, fold_case: bool = False) -> re.Pattern[str] | None:
    """The one matcher. Whole-word, exact, and case-folded only when multi-word.

    Single words are case-sensitive so `Light` (LORE) skips every lit torch.
    `fold_case` drops that rule for typed questions only; NOTHING IN THE SCAN MAY
    PASS IT. Returns None for an empty name, which would match everywhere.
    """
    folded = strip_soft_hyphens(fold_apostrophe(name)).strip()
    if not folded:
        return None
    flags = re.IGNORECASE if fold_case or len(folded.split()) > 1 else 0
    # Soft hyphens are tolerated anywhere inside, keeping offsets in the text's own
    # coordinates. A period is optional (`St.` vs `St`); the letters stay required.
    body = rf"{SOFT_HYPHEN}*".join(
        r"\.?" if ch == "." else re.escape(ch) for ch in folded
    )
    return re.compile(rf"(?<!{WORD_CHAR}){body}(?!{WORD_CHAR})", flags)


def _spell_rank(form: str, raw: str) -> int:
    """How closely a recorded form spells the text it matched. Lower is closer.

    0 identical; 1 equal after typography folds; 2 equal after case too. Exact
    equalities only, never a distance.
    """
    if form == raw:
        return 0
    if _plain(form) == _plain(raw):
        return 1
    return 2


def _plain(text: str) -> str:
    """Typography folded away: curly apostrophe, then soft hyphen."""
    return strip_soft_hyphens(fold_apostrophe(text))


def attribute_spans(
    text: str, folded: str, forms: Sequence[str]
) -> list[tuple[int, int, str]]:
    """The occurrences of an entity in one section, one form per run of text.

    Returns `(start, end, form)` in reading order, over `text`'s own offsets. The
    longest match wins an overlap (`Strahd` inside `Strahd von Zarovich` counts
    once), and each span goes to the form that spells it best (`_spell_rank`).
    """
    by_span: dict[tuple[int, int], list[str]] = {}
    for form in forms:
        pattern = mention_pattern(form)
        if pattern is None:
            continue
        for match in pattern.finditer(folded):
            by_span.setdefault((match.start(), match.end()), []).append(form)

    chosen = {
        span: min(candidates, key=lambda f: (_spell_rank(f, text[span[0]:span[1]]), f))
        for span, candidates in by_span.items()
    }

    kept: list[tuple[int, int, str]] = []
    taken: list[tuple[int, int]] = []
    for start, end in sorted(chosen, key=lambda s: (s[0] - s[1], s[0], chosen[s])):
        if any(start < high and low < end for low, high in taken):
            continue
        taken.append((start, end))
        kept.append((start, end, chosen[(start, end)]))
    return sorted(kept)


def scannable_here(entity_id: str, chapter_slug: str) -> bool:
    """Whether this entity's name may be matched in this chapter's text.

    Chapter-scoped ids (`cos:<chapter>:<key>-<name>`) only in their own chapter,
    since scoping says the name isn't unique; any other id shape is global.
    """
    parts = entity_id.split(":")
    if len(parts) < 3:
        return True
    return parts[1] == chapter_slug


def scan_mentions(
    sections: Iterable[WriteSection],
    entities: Iterable[EntityNames],
    chapter_slug: str,
) -> list[WriteMention]:
    """Every (entity, section) pair the text supports, with where it says so.

    `entities` is every canon entity in the book, not just this chapter's, except
    chapter-scoped ones (`scannable_here`). Ordered by (section, entity id) so run
    diffs are book diffs. Nothing is filtered.
    """
    ordered_entities = [
        e
        for e in sorted(set(entities), key=lambda e: e.id)
        if scannable_here(e.id, chapter_slug)
    ]

    mentions: list[WriteMention] = []
    for section in sections:
        # Length-preserving fold, so offsets index `section.text` unchanged.
        folded = fold_apostrophe(section.text)
        for entity in ordered_entities:
            spans = attribute_spans(section.text, folded, entity.forms)
            if not spans:
                continue
            used = Counter(form for _, _, form in spans)
            mentions.append(
                WriteMention(
                    id=mention_id(entity.id, section.id),
                    entity_id=entity.id,
                    section_id=section.id,
                    chapter_slug=chapter_slug,
                    occurrences=len(spans),
                    offsets=tuple(start for start, _, _ in spans),
                    entity_name=entity.name,
                    section_heading=section.heading,
                    # Most-used first, ties by name.
                    uses=tuple(
                        AliasUse(name=form, occurrences=count)
                        for form, count in sorted(used.items(), key=lambda p: (-p[1], p[0]))
                    ),
                )
            )
    return mentions


def mention_counts(
    mentions: Iterable[WriteMention], names_by_id: Mapping[str, str]
) -> list[tuple[str, int]]:
    """`(name, mentions)`, most-mentioned first, ties by name; printed so junk shows up."""
    counts = Counter(m.entity_id for m in mentions)
    return sorted(
        ((names_by_id.get(entity_id, entity_id), count) for entity_id, count in counts.items()),
        key=lambda pair: (-pair[1], pair[0]),
    )
