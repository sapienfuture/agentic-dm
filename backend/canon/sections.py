"""Split a chapter into units small enough to extract from in one pass.

Sections split where the author put a heading, keeping related facts together
(prose chunks split mid-topic). ``depth`` (default) splits at the document's own
heading depth and subdivides oversize sections; it is book-agnostic. ``key`` splits
on keyed headings at any level, for the retired vision transcription and as an A/B
baseline; it is Curse of Strahd-specific.
"""

import logging
import re
from dataclasses import dataclass

import tiktoken

from backend.canon.models import Chapter, ExtractionUnit, Section

logger = logging.getLogger(__name__)

#: A heading's leading token, permissive on purpose (it matches `St.` too): this
#: parses and `KeyScheme` decides. Books separate keys with `.` or `:` (`V1: ...`).
KEY_PREFIX = re.compile(r"^(?P<key>[^\s.:]{1,4})[.:]\s+(?P<name>\S.*)$")

#: How the book points at its own keys: the evidence a scheme is inferred from.
_AREA_REFERENCE = re.compile(
    r"\b(?:area|areas|room|rooms)\s+(?P<key>[A-Za-z][0-9]{0,2}[a-z]?|[0-9]{1,3}[A-Za-z]?)\b"
)

#: A trailing letter after a digit is a sub-area (`E5g` under `E5`); bare `G` is not.
_SUBAREA = re.compile(r"^(?P<stem>.*[0-9])(?P<suffix>[A-Za-z])$")


def key_shape(token: str) -> str:
    """`K85` -> `A#`, `E5g` -> `A#a`, `G` -> `A`, `21` -> `#`, `St` -> `Aa`; runs collapse."""
    kinds: list[str] = []
    for character in token:
        kind = "#" if character.isdigit() else ("A" if character.isupper() else "a")
        if not kinds or kinds[-1] != kind:
            kinds.append(kind)
    return "".join(kinds)


@dataclass(frozen=True)
class KeyedHeading:
    """A heading parsed under a scheme: `E5g. Undercroft`."""

    key: str
    stem: str
    suffix: str
    name: str


@dataclass(frozen=True)
class KeyScheme:
    """Which leading tokens this book treats as area keys, inferred not hard-coded.

    A key exists so the book can point at it ("area E6"), so `infer` reads the
    shapes back from cross-references. Membership is by shape, not the literal
    keys referenced: many real rooms are never pointed at.
    """

    shapes: frozenset[str]

    def match(self, heading: str) -> KeyedHeading | None:
        """The heading's key and name, or `None` if it carries no key."""
        found = KEY_PREFIX.match(heading.strip())
        if not found or key_shape(found.group("key")) not in self.shapes:
            return None
        token = found.group("key")
        sub = _SUBAREA.match(token)
        stem = sub.group("stem") if sub else token
        suffix = sub.group("suffix") if sub else ""
        return KeyedHeading(
            key=f"{stem}{suffix}".lower(),
            stem=stem,
            suffix=suffix,
            name=found.group("name").strip(),
        )

    @classmethod
    def infer(cls, text: str) -> "KeyScheme":
        """Read a chapter's key shapes out of its own cross-references.

        No references means an empty scheme: no evidence the prefixes are keys.
        """
        return cls(
            frozenset(
                key_shape(m.group("key")) for m in _AREA_REFERENCE.finditer(text)
            )
        )


#: Curse of Strahd's shapes, for callers with no chapter text to infer from.
LEGACY_SCHEME = KeyScheme(frozenset({"A#", "A#a", "A"}))

# H1 to H6.
_HEADING = re.compile(r"^(#{1,6})\s+(?!#)(.+?)\s*$", re.MULTILINE)

PREAMBLE_HEADING = "(preamble)"

SPLITTERS = ("depth", "key")

# Tokens per extraction unit, derived from the corpus: p99 leaf body and p95 area
# span both land near 1000, so a larger section holds more than one area.
# Refinement only makes units smaller, so provenance never coarsens.
EXTRACTION_BUDGET_TOKENS = 1000

# Share of a depth's headings that must fit the budget for it to be the area depth.
_FIT_FRACTION = 0.75

_encoder = tiktoken.encoding_for_model("gpt-4")


def _count(text: str) -> int:
    return len(_encoder.encode(text))


@dataclass
class _Heading:
    depth: int
    text: str
    start: int
    span_end: int


@dataclass
class SplitResult:
    """Sections plus what the splitter had to do to get them.

    The counts expose the two failure modes: a wrong `area_depth`, and
    `unsplittable` sections over budget, left whole rather than truncated.
    """

    sections: list[Section]
    area_depth: int
    depth_qualified: bool
    before_refinement: int
    subdivided: int
    unsplittable: int


def _headings(markdown: str) -> list[_Heading]:
    """Every heading, with `span_end` at the next heading of the same depth or shallower."""
    matches = list(_HEADING.finditer(markdown))
    out: list[_Heading] = []
    for i, match in enumerate(matches):
        depth = len(match.group(1))
        span_end = len(markdown)
        for j in range(i + 1, len(matches)):
            if len(matches[j].group(1)) <= depth:
                span_end = matches[j].start()
                break
        out.append(_Heading(depth, match.group(2).strip(), match.start(), span_end))
    return out


def depth_table(
    markdown: str, budget: int = EXTRACTION_BUDGET_TOKENS
) -> list[tuple[int, int, int]]:
    """`(depth, headings at that depth, how many of their spans fit the budget)`.

    The evidence behind `area_depth`, so a wrong answer is legible.
    """
    rows: dict[int, list[int]] = {}
    for heading in _headings(markdown):
        rows.setdefault(heading.depth, []).append(
            _count(markdown[heading.start:heading.span_end])
        )
    return [
        (depth, len(spans), sum(1 for size in spans if size <= budget))
        for depth, spans in sorted(rows.items())
    ]


def area_depth(markdown: str, budget: int = EXTRACTION_BUDGET_TOKENS) -> int:
    """The heading depth at which this chapter's areas sit.

    The shallowest depth where three quarters of spans fit one pass: organising
    headings span several areas and blow the budget. Falls back to the deepest
    depth (flagged, not raised) so uncuttable single-heading chapters still load.
    """
    table = depth_table(markdown, budget)
    if not table:
        return 1
    for depth, total, fits in table:
        if fits >= total * _FIT_FRACTION:
            return depth
    return table[-1][0]


def _is_key_split_point(match: re.Match[str]) -> bool:
    """A heading that starts its own section under the `key` splitter.

    Keyed text splits at any level (transcribed levels were random), plus unkeyed
    `##`. Unkeyed H1 is chapter titles and running headers, so it never splits.
    """
    return len(match.group(1)) == 2 or LEGACY_SCHEME.match(match.group(2)) is not None


def _key_pieces(markdown: str) -> list[tuple[int, str, str]]:
    """`(depth, heading, body)` for the key splitter.

    Depth is 0 (unknown) by design: levels here are noise, and containment must
    not be derived from them.
    """
    matches = [m for m in _HEADING.finditer(markdown) if _is_key_split_point(m)]
    pieces: list[tuple[int, str, str]] = []

    first_start = matches[0].start() if matches else len(markdown)
    preamble = markdown[:first_start].strip()
    if preamble:
        pieces.append((0, PREAMBLE_HEADING, preamble))

    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(markdown)
        pieces.append((0, match.group(2).strip(), markdown[match.start():end].strip()))
    return pieces


def _refine(
    depth: int, heading: str, body: str, budget: int
) -> tuple[list[tuple[int, str, str]], int, int]:
    """Subdivide one over-budget section at the shallowest heading inside it, recursively.

    The head piece is always emitted, even bare, or its children would reattach to
    the chapter. Returns the pieces, subdivided count and unsplittable count.
    """
    if _count(body) <= budget:
        return [(depth, heading, body)], 0, 0

    inner = [m for m in _HEADING.finditer(body) if m.start() > 0]
    if not inner:
        # Surfaced rather than truncated; an oversize unit still extracts, less reliably.
        return [(depth, heading, body)], 0, 1

    next_depth = min(len(m.group(1)) for m in inner)
    cuts = [m for m in inner if len(m.group(1)) == next_depth]

    pieces: list[tuple[int, str, str]] = [(depth, heading, body[:cuts[0].start()].rstrip())]
    subdivided, unsplittable = 1, 0
    for i, match in enumerate(cuts):
        end = cuts[i + 1].start() if i + 1 < len(cuts) else len(body)
        sub, sub_divided, sub_stuck = _refine(
            next_depth, match.group(2).strip(), body[match.start():end].strip(), budget
        )
        pieces.extend(sub)
        subdivided += sub_divided
        unsplittable += sub_stuck
    return pieces, subdivided, unsplittable


def _depth_pieces(
    markdown: str, budget: int
) -> tuple[list[tuple[int, str, str]], int, bool, int, int, int]:
    """`(pieces, area_depth, qualified, before_refinement, subdivided, unsplittable)`."""
    table = depth_table(markdown, budget)
    depth = area_depth(markdown, budget)
    qualified = any(d == depth and fits >= total * _FIT_FRACTION for d, total, fits in table)

    tops = [h for h in _headings(markdown) if h.depth <= depth]
    coarse: list[tuple[int, str, str]] = []

    first_start = tops[0].start if tops else len(markdown)
    preamble = markdown[:first_start].strip()
    if preamble:
        coarse.append((0, PREAMBLE_HEADING, preamble))

    for i, heading in enumerate(tops):
        end = tops[i + 1].start if i + 1 < len(tops) else len(markdown)
        coarse.append((heading.depth, heading.text, markdown[heading.start:end].strip()))

    pieces: list[tuple[int, str, str]] = []
    subdivided = unsplittable = 0
    for piece_depth, heading, body in coarse:
        refined, divided, stuck = _refine(piece_depth, heading, body, budget)
        pieces.extend(refined)
        subdivided += divided
        unsplittable += stuck
    return pieces, depth, qualified, len(coarse), subdivided, unsplittable


def _parents(depths: list[int]) -> list[int]:
    """For each section, the index of the nearest enclosing section.

    Depth 0 is unknown and neither has a parent nor can be one.
    """
    parents: list[int] = []
    stack: list[tuple[int, int]] = []  # (depth, index)
    for index, depth in enumerate(depths):
        if depth <= 0:
            parents.append(-1)
            continue
        while stack and stack[-1][0] >= depth:
            stack.pop()
        parents.append(stack[-1][1] if stack else -1)
        stack.append((depth, index))
    return parents


def split_chapter(
    chapter: Chapter,
    *,
    splitter: str = "depth",
    budget: int = EXTRACTION_BUDGET_TOKENS,
) -> SplitResult:
    """Split a chapter into sections, and report how the split went."""
    if splitter not in SPLITTERS:
        raise ValueError(f"unknown splitter {splitter!r}; expected one of {SPLITTERS}")

    if not chapter.markdown.strip():
        return SplitResult([], 1, True, 0, 0, 0)

    if splitter == "key":
        pieces = _key_pieces(chapter.markdown)
        depth, qualified, before, subdivided, unsplittable = 0, True, len(pieces), 0, 0
    else:
        pieces, depth, qualified, before, subdivided, unsplittable = _depth_pieces(
            chapter.markdown, budget
        )
        if not qualified:
            logger.warning(
                "%s: no heading depth had %.0f%% of its spans inside the %d-token budget; "
                "falling back to the deepest depth present (h%d). Sections may be too large.",
                chapter.slug, _FIT_FRACTION * 100, budget, depth,
            )

    parents = _parents([piece_depth for piece_depth, _, _ in pieces])
    sections = [
        Section(
            chapter_slug=chapter.slug,
            chapter_title=chapter.title,
            heading=heading,
            index=index,
            markdown=body,
            depth=piece_depth,
            parent_index=parents[index],
        )
        for index, (piece_depth, heading, body) in enumerate(pieces)
    ]
    return SplitResult(sections, depth, qualified, before, subdivided, unsplittable)


def split_sections(
    chapter: Chapter,
    *,
    splitter: str = "depth",
    budget: int = EXTRACTION_BUDGET_TOKENS,
) -> list[Section]:
    """Split a chapter's markdown into sections; text before the first heading is `(preamble)`."""
    return split_chapter(chapter, splitter=splitter, budget=budget).sections


def units_from_sections(sections: list[Section]) -> list[ExtractionUnit]:
    """One extraction unit per section, so a candidate's provenance is exact.

    Packing sections saves cents but loses which section a candidate came from.
    """
    return [
        ExtractionUnit(
            chapter_slug=s.chapter_slug,
            chapter_title=s.chapter_title,
            heading=s.heading,
            section_index=s.index,
            markdown=s.markdown,
            token_count=_count(s.markdown),
        )
        for s in sections
    ]
