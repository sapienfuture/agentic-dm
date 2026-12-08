"""Derive spatial containment from the document hierarchy.

Keyed-area nesting is never written as a sentence, so extraction cannot state it;
deriving it is deterministic and cannot hallucinate. Depth first, key second: the
key stem only corrects sub-areas rendered at their parent's depth, so a book with
no keyed rooms still derives containment.
"""

import re
from dataclasses import dataclass

from backend.canon.models import CandidateEdge, CandidateNode, Section

# One definition, shared with the splitter (see KEYED_HEADING in sections.py).
from backend.canon.sections import LEGACY_SCHEME, KeyScheme

STRUCTURAL_EVIDENCE = "derived from document structure"

# "Chapter 3: The Village of Barovia" -> "The Village of Barovia".
_CHAPTER_PREFIX = re.compile(r"^(chapter\s+\d+|appendix\s+[a-z])\s*[:.]\s*", re.IGNORECASE)


def place_from_chapter_title(title: str) -> str | None:
    """The place a chapter's title names, or None if it names nothing.

    The one copy of this rule: extractor and writer must agree on the chapter
    node's name or every chapter-level CONTAINS dangles. The article is kept.
    """
    stripped = _CHAPTER_PREFIX.sub("", title).strip()
    return stripped or None


@dataclass
class StructureResult:
    """Derived edges, and which mechanism produced each CONTAINS.

    The split shows whether nesting, not the key, is doing the work.
    """

    edges: list[CandidateEdge]
    depth_derived: int
    key_derived: int
    chapter_derived: int
    #: Always 0: entity-in-section LOCATED_IN was removed as unsound. Kept so
    #: older run artifacts still parse.
    located_in: int = 0


def _same_place(a: str, b: str) -> bool:
    """Same place, ignoring case and edge spacing (corpus casing is unstable)."""
    return a.strip().lower() == b.strip().lower()


def place_of_section(
    section: Section, scheme: KeyScheme = LEGACY_SCHEME
) -> str | None:
    """The place a keyed section names, or None if it names no place.

    Only the key says a heading denotes a room at all; unkeyed prose sections
    are not places.
    """
    match = scheme.match(section.heading)
    return match.name if match else None


def _ancestor_place(
    index: int, by_index: dict[int, str | None], parents: dict[int, int]
) -> str | None:
    """The nearest enclosing section that names a place, walking outwards.

    Skips placeless ancestors (unkeyed dividers, sub-headings). For the `key`
    splitter, which reports no depths, it contributes nothing.
    """
    seen: set[int] = set()
    current = parents.get(index, -1)
    while current >= 0 and current not in seen:
        seen.add(current)
        place = by_index.get(current)
        if place:
            return place
        current = parents.get(current, -1)
    return None


def derive_structure(
    sections: list[Section],
    nodes: list[CandidateNode],
    chapter_place: str | None,
    scheme: KeyScheme = LEGACY_SCHEME,
) -> StructureResult:
    """Containment implied by the chapter/section hierarchy, with its provenance.

    Parent priority: nearest place-naming ancestor (**depth**), else the key
    stem (**key**), else the chapter's place (**chapter**). Exactly one parent
    per place, except a stem parent that disagrees with nesting. No LOCATED_IN:
    being named in a section is not being there. No chapter place, no
    chapter-level edges: inventing a parent would be a fabrication.
    """
    # Keyed on section_index, not heading text: headings repeat within a chapter.
    by_index = {s.index: place_of_section(s, scheme) for s in sections}
    parents = {s.index: s.parent_index for s in sections}
    tagged: list[tuple[str, CandidateEdge]] = []

    def add(
        source: str,
        target: str,
        rel_type: str,
        origin: str,
        *,
        section_index: int = -1,
        section_heading: str = "",
    ) -> None:
        tagged.append((
            origin,
            CandidateEdge(
                source_name=source,
                target_name=target,
                rel_type=rel_type,
                evidence=STRUCTURAL_EVIDENCE,
                layer="spatial",
                chapter_slug=sections[0].chapter_slug if sections else "",
                section_index=section_index,
                section_heading=section_heading,
            ),
        ))

    # Only a suffix-LESS section can be a stem (`E5a`, `E5b` are siblings).
    # First occurrence wins: a duplicated key is a transcription artifact.
    stems: dict[str, str] = {}
    for s in sections:
        match = scheme.match(s.heading)
        if match and not match.suffix:
            stems.setdefault(match.stem, match.name)

    for s in sections:
        place = by_index[s.index]
        if not place:
            continue
        nested = _ancestor_place(s.index, by_index, parents)
        match = scheme.match(s.heading)
        keyed = stems.get(match.stem) if match and match.suffix else None

        # Choose the parent first, check self-containment second: falling through
        # on the self-check would skip the real parent and claim the chapter.
        if nested:
            origin, parent = "depth", nested
        elif keyed:
            origin, parent = "key", keyed
        elif chapter_place:
            origin, parent = "chapter", chapter_place
        else:
            continue

        # A place does not contain itself; the corpus repeats names onto sub-areas.
        candidates: list[tuple[str, str]] = []
        if not _same_place(parent, place):
            candidates.append((origin, parent))
        if (
            origin == "depth"
            and keyed
            and not _same_place(keyed, parent)
            and not _same_place(keyed, place)
        ):
            candidates.append(("key", keyed))

        for origin, parent in candidates:
            add(
                parent, place, "CONTAINS", origin,
                section_index=s.index, section_heading=s.heading,
            )

    # NO `LOCATED_IN` IS DERIVED HERE, deliberately: being named in a section is
    # not being there, and structural provenance is stated to the DM as fact.
    # `:Mention` records where an entity is named; presence goes through review.

    # `section_index` is in the key: same-named rooms are common and must not
    # collapse. Counted after dedup, so the split describes the shipped edges.
    seen: set[tuple[str, str, str, int]] = set()
    unique: list[CandidateEdge] = []
    counts = {"depth": 0, "key": 0, "chapter": 0}
    for origin, edge in tagged:
        key = (edge.source_name, edge.target_name, edge.rel_type, edge.section_index)
        if key not in seen:
            seen.add(key)
            unique.append(edge)
            counts[origin] += 1

    return StructureResult(
        edges=unique,
        depth_derived=counts["depth"],
        key_derived=counts["key"],
        chapter_derived=counts["chapter"],
    )


def structural_edges(
    sections: list[Section],
    nodes: list[CandidateNode],
    chapter_place: str | None,
) -> list[CandidateEdge]:
    """Containment implied by the chapter/section hierarchy."""
    return derive_structure(sections, nodes, chapter_place).edges
