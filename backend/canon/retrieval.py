"""Question in, grounded canon out. No model writes anything.

Finds the names in a DM's question and hands them to `CanonLookup`'s queries.
No answer generation: a miss must point at a repairable defect (a missing alias, section
or edge) and stay countable. Names are found with the scan's own `spine.mention_pattern`;
a case-folded fallback runs only when that finds nothing, and marks the result `loose`.
Scores are never blended with graph ranking. Only when names settle nothing, in a book
that opted in, a local embedding model's ranking is merged with word search by rank.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from backend.canon.aliases import normalize
from backend.canon.embeddings import Embedder, get_embedder, reciprocal_rank_fusion
from backend.canon.lookup import (
    CANON_PLANE,
    EDGES,
    MENTIONS,
    rung_of,
    split_by_status,
    type_labels,
)
from backend.canon.passage import derive_passage, derive_section
from backend.canon.questions import content_terms, lucene_query, terms_present
from backend.canon.rerank import Reranker, get_reranker, rerank_passages
from backend.canon.spine import mention_pattern
from backend.core.config import settings

logger = logging.getLogger(__name__)

#: Every recorded surface form in the plane (and book), with its entity id, because
#: `anchorable_forms` decides per entity. Book only: a caller's names come as `ExtraNames`.
ALL_ALIASES = """
MATCH (a:Alias)-[:ALIAS_OF]->(e:Entity)
WHERE e.plane = $plane AND ($book IS NULL OR e.id STARTS WITH $book)
RETURN DISTINCT a.name AS name, e.id AS entity_id
"""

def book_prefix(book: str | None) -> str | None:
    """One book's id prefix: `cos:`, so a query never reaches `cosx`."""
    return None if book is None else f"{book}:"


#: Which entities a surface form names. Several is legitimate; the ambiguity travels.
BY_ALIAS = """
MATCH (a:Alias)-[:ALIAS_OF]->(e:Entity)
WHERE a.normalized = $normalized
  AND e.plane = $plane AND ($book IS NULL OR e.id STARTS WITH $book)
RETURN DISTINCT e.id AS id, e.name AS name, labels(e) AS labels, e.status AS node_status
ORDER BY e.id
"""

#: The prose search over the `section_text` full-text index, scoped to this book.
#: Its Lucene score is never merged into the graph path's ranking: a resolved name is a
#: fact about the book, a score a guess about the question.
SEARCH_SECTIONS = """
CALL db.index.fulltext.queryNodes('section_text', $query) YIELD node AS s, score
MATCH (:Book {slug:$book_slug})-[:HAS_CHAPTER]->(c:Chapter {plane:$plane})-[:HAS_SECTION]->(s)
RETURN s.id AS section_id, s.heading AS section, s.index AS section_index,
       s.text AS text, c.slug AS chapter, c.index AS chapter_index, score
ORDER BY score DESC
LIMIT $limit
"""

#: The nearest embedded sections of this book, by meaning. Over-fetched because the
#: index spans every embedded book and the book filter applies after the search.
SEARCH_SECTIONS_BY_MEANING = """
CALL db.index.vector.queryNodes('section_embedding', $fetch, $vector) YIELD node AS s, score
MATCH (:Book {slug:$book_slug})-[:HAS_CHAPTER]->(c:Chapter {plane:$plane})-[:HAS_SECTION]->(s)
RETURN s.id AS section_id, s.heading AS section, s.index AS section_index,
       s.text AS text, c.slug AS chapter, c.index AS chapter_index, score
ORDER BY score DESC
LIMIT $limit
"""

BOOK_EMBEDDED = "MATCH (b:Book {slug:$book_slug}) RETURN b.embedded = true AS embedded"

#: Only reference rulebooks are reranked; an adventure keeps the graph's own order.
BOOK_REFERENCE = "MATCH (b:Book {slug:$book_slug}) RETURN b.reference = true AS reference"

VECTOR_FETCH = 200

#: What the DM is looking at (a section or an entity), and what sits next to it.
#: Co-mention, not typed edges (outside entities often have none); `$extra_ids` may join.
FOCUS_NEIGHBOURHOOD = """
MATCH (focus) WHERE focus.id = $focus
OPTIONAL MATCH (focus)<-[:REFERS_TO]-(:Mention)-[:IN_SECTION]->(named:Section)
WITH focus, collect(DISTINCT named) AS named_in
WITH focus,
     CASE WHEN focus:Section THEN [focus] ELSE named_in END AS here
UNWIND here AS sec
MATCH (:Mention)-[:IN_SECTION]->(sec)
MATCH (m:Mention)-[:IN_SECTION]->(sec)
MATCH (m)-[:REFERS_TO]->(e:Entity)
WHERE e.id <> $focus
  AND (e.plane = 'canon' OR e.id IN $extra_ids)
RETURN DISTINCT e.id AS id
"""

#: The entities a set of sections names, so the text path still carries the graph's
#: edges. Those edges keep their own status; only which sections to read is a guess.
ENTITIES_IN_SECTIONS = """
MATCH (s:Section)<-[:IN_SECTION]-(:Mention)-[:REFERS_TO]->(e:Entity {plane:$plane})
WHERE s.id IN $section_ids
RETURN DISTINCT e.id AS id
"""

#: Slots meaning takes ahead of the names when the question names them only in lower case.
LEAD_SLOTS = 3

#: Default passage budget. A cost choice, not a tuned peak: recall keeps rising with
#: the budget, and 8 buys coverage, not precision.
DEFAULT_LIMIT = 8

#: How much of a section a passage carries.
WIDTH_SENTENCE = "sentence"
WIDTH_SECTION = "section"

#: A whole-section passage is cut here (bounds the worst case, spares the typical one).
#: Truncation is reported on the passage, never silent.
SECTION_MAX = 4000

#: How a retrieval was answered. Reported so text hits are never counted as graph hits.
PATH_GRAPH = "graph"
PATH_TEXT = "text"
#: Word search and embedding search, merged by rank.
PATH_FUSED = "fused"
#: Here because of what the DM has open, not because the question named it. A visible
#: label rather than a silent tilt, so focus bias can be seen.
PATH_FOCUS = "focus"
PATH_NONE = ""

#: What one matched question word is worth against one naming of an anchor. Chosen
#: from the middle of a flat plateau (1-8 all near-best), not fitted to a peak.
TERM_WEIGHT = 3

#: Bonus for a section in a chapter an anchor belongs to. Needed for anthologies, where
#: a book-wide name pulls a near-identical section from every adventure; a no-op in a
#: single-story book. A bonus, not a gate: it reorders, never adds or removes.
CHAPTER_WEIGHT = 4

#: Passage slots held for the text path even when a question anchored, so a question
#: anchored on the WRONG entity can still be rescued. The graph gets the rest and any
#: slack. 1 because larger reserves bought nothing measurable.
TEXT_SLOTS = 1


@dataclass(frozen=True)
class ExtraNames:
    """A caller's own names, as data. `aliases` rows: name, normalized, entity_id, entity_name,
    labels, node_status; also matched case-folded. `entity_ids` may join a focus."""

    aliases: tuple[dict, ...] = ()
    entity_ids: frozenset[str] = frozenset()


NO_EXTRA = ExtraNames()


@dataclass(frozen=True)
class Anchor:
    """One entity a question named, and the spelling it used to name it."""

    entity_id: str
    name: str
    labels: tuple[str, ...]
    rung: str | None
    surface: str
    node_status: str | None = None
    #: `PATH_GRAPH` when the question named it, `PATH_FOCUS` when it came from what is open.
    path: str = PATH_GRAPH


@dataclass(frozen=True)
class Passage:
    """One section a DM would read, and the sentence that anchors it."""

    section_id: str
    chapter: str
    chapter_index: int
    section: str
    section_index: int
    text: str
    occurrences: int
    entity_ids: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    #: How many of the question's non-name words this section contains (ranking input).
    term_hits: int = 0
    #: True when a whole-section passage hit `SECTION_MAX` and lost its tail.
    truncated: bool = False
    #: Whose word a line is. Canon writes `canon`; a caller's overlay may relabel.
    origin: str = "canon"
    #: Set by a caller's overlay (`in-chain`, `skipped`). A label, never a ranking input.
    chain_status: str = ""
    #: True when this section is in a chapter an anchor belongs to (ranking input).
    home_chapter: bool = False
    #: The section this passage rode in with, when it came by position and was not scored.
    rode_with: str = ""
    #: Lucene's score, on a text-path passage only. `None`, not 0.0, on a graph passage.
    #: The only signal that a text answer is thin, since any shared word returns a hit.
    score: float | None = None
    #: Which path put THIS passage here: a resolved name (fact) or a Lucene hit (guess).
    #: Defaulted so hand-built graph passages keep working; `_text_passages` sets it.
    path: str = PATH_GRAPH


@dataclass(frozen=True)
class Retrieval:
    """What a question retrieved, and what it did not."""

    question: str
    anchors: tuple[Anchor, ...] = ()
    passages: tuple[Passage, ...] = ()
    accepted: tuple[dict, ...] = ()
    proposed: tuple[dict, ...] = ()
    #: Passages the budget cut, counted so no filter is silent.
    dropped: int = 0
    miss_reason: str = ""
    ambiguous: tuple[str, ...] = field(default_factory=tuple)
    #: True when the case-folded fallback anchored the question. Surfaced, never hidden.
    loose: bool = False
    #: How the QUESTION was answered: `graph`, `text`, or empty. Coarser than
    #: `Passage.path`: a `graph` result also holds `TEXT_SLOTS` text passages.
    path: str = PATH_NONE
    #: The terms the text search used, so a bad text answer can be traced.
    terms: tuple[str, ...] = field(default_factory=tuple)
    #: True when the anchors came from the conversation's subjects, not the question.
    carried: bool = False
    #: Overlay-filled: everything this table made, so the chat knows before inventing.
    campaign_roster: tuple[dict, ...] = ()
    #: The prose of whatever the DM has open, outside the ranked passages and the budget.
    focus_prose: dict | None = None
    #: The DM's own record for campaign entities this question named (not prose).
    campaign_entities: tuple[dict, ...] = ()
    #: The book's display name, so prompts never hard-code a book title.
    book_title: str = ""

    @property
    def found(self) -> bool:
        return bool(self.passages)

    @property
    def section_ids(self) -> tuple[str, ...]:
        return tuple(p.section_id for p in self.passages)


def _path_of(passages: list[Passage]) -> str:
    if not passages:
        return PATH_NONE
    return PATH_FUSED if any(p.path == PATH_FUSED for p in passages) else PATH_TEXT


def home_chapters_of(rows: list[dict], ids: list[str]) -> set[str]:
    """The chapters the anchors themselves belong to, per entity, first signal wins.

    1. A chapter-scoped id names its chapter.
    2. A book-wide id whose slug is a chapter slug names that chapter (the adventure's
       title); identity beats counting, since a title is mostly named in the intro.
    3. Otherwise a strict majority of the entity's mentions, so a name shared by every
       chapter anchors none.
    Per entity, so one loud anchor cannot outvote another.
    """
    chapters = {row["chapter"] for row in rows}
    counts: dict[str, dict[str, int]] = {}
    for row in rows:
        by_chapter = counts.setdefault(row["entity_id"], {})
        chapter = row["chapter"]
        by_chapter[chapter] = by_chapter.get(chapter, 0) + (row["occurrences"] or 0)

    homes = set()
    for entity_id in ids:
        parts = entity_id.split(":")
        if len(parts) >= 3:
            homes.add(parts[1])
            continue
        if len(parts) == 2 and parts[1] in chapters:
            homes.add(parts[1])
            continue
        by_chapter = counts.get(entity_id) or {}
        if not by_chapter:
            continue
        total = sum(by_chapter.values())
        # Ties broken by name for stability; a tie cannot win a strict majority.
        chapter, loudest = max(by_chapter.items(), key=lambda kv: (kv[1], kv[0]))
        if total and loudest * 2 > total:
            homes.add(chapter)
    return homes


def dedupe_edges(rows: list[dict]) -> list[dict]:
    """One row per edge, whichever endpoints were asked about.

    `EDGES` reads both directions, so an edge between two anchors comes back twice.
    Keyed on the edge as stored, so the kept row's direction stays right; first wins.
    """
    seen: set[tuple[str, str, str]] = set()
    unique: list[dict] = []
    for row in rows:
        entity, other = row.get("entity"), row.get("other")
        if row.get("direction") == "in":
            entity, other = other, entity
        key = (str(entity), str(row.get("relationship")), str(other))
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def combine_passages(
    graph: list[Passage],
    text: list[Passage],
    limit: int,
    reserve: int = TEXT_SLOTS,
) -> list[Passage]:
    """One budget split between graph and text passages. Concatenation, never a blended score.

    The two orderings are in different units, so this only allots slots, which keeps
    `Passage.path` meaningful. `reserve` slots go to text; the graph takes the rest plus
    any slack. Graph first; a section reached by both paths appears once (first copy wins).
    The reservation never takes the graph's last slot: a guess may not evict every name.
    """
    if graph:
        reserve = min(reserve, limit - 1)
    kept = graph[: max(0, limit - reserve)]
    out: list[Passage] = list(kept)
    seen = {p.section_id for p in kept}
    for passage in [*text, *graph[max(0, limit - reserve) :]]:
        if len(out) >= limit:
            break
        if passage.section_id in seen:
            continue
        seen.add(passage.section_id)
        out.append(passage)
    return out


def is_common_noun(form: str) -> bool:
    """Is this surface form a thing-word rather than a name? One word, no capital.

    Single-word only, matching `mention_pattern`'s boundary: multi-word lower-case forms
    are mostly spell and item names (`dispel magic`), which questions really are about.
    """
    stripped = form.strip()
    return bool(stripped) and " " not in stripped and not any(
        character.isupper() for character in stripped
    )


def anchorable_forms(rows: list[dict]) -> list[str]:
    """The surface forms that may anchor a QUESTION, entity by entity.

    Generic props and creatures (`cos:coffin`, `cos:vampire`) carry lower-case aliases that
    the case rule cannot guard. Refusal is per ENTITY: dropping only the lower-case form let
    the fold-case pass match the entity's other alias. Not a deletion: mentions and edges stay.
    """
    by_entity: dict[str, list[str]] = {}
    for row in rows:
        by_entity.setdefault(row["entity_id"], []).append(row["name"])
    return sorted(
        {
            form
            for names in by_entity.values()
            if not any(is_common_noun(name) for name in names)
            for form in names
        }
    )


def named_in_lower_case(question: str, forms: list[str]) -> bool:
    """Does the question write every name it matched as an ordinary word, no capital?

    `half dead` matches the rule `Dead`, and `armor class` matches `Armor Class` (multi-word
    names always match case-folded), but neither asks about that rule by name.
    """
    spans = [
        match.group(0)
        for form in forms
        if (pattern := mention_pattern(form, fold_case=True)) is not None
        for match in pattern.finditer(question)
    ]
    return bool(spans) and not any(ch.isupper() for span in spans for ch in span)


def lead_with(lead: list[Passage], rest: list[Passage], limit: int) -> list[Passage]:
    """`LEAD_SLOTS` passages from `lead` first, then `rest`, then the rest of `lead`; once each.

    `lead` only sets the order: a section `rest` also holds keeps `rest`'s copy, with the
    names, counts and path the graph found it by.
    """
    found = {p.section_id: p for p in rest}
    out: list[Passage] = []
    seen: set[str] = set()
    for passage in [*lead[:LEAD_SLOTS], *rest, *lead[LEAD_SLOTS:]]:
        if len(out) >= limit:
            break
        if passage.section_id not in seen:
            seen.add(passage.section_id)
            out.append(found.get(passage.section_id, passage))
    return out


def find_names(question: str, forms: list[str], *, fold_case: bool = False) -> list[str]:
    """Every recorded form the question contains, longest first, non-overlapping.

    Longest match consumes its span, so `Ireena Kolyana` does not also anchor `Ireena`.
    """
    spans: list[tuple[int, int]] = []
    found: list[str] = []
    for form in sorted(forms, key=lambda f: (-len(f), f)):
        pattern = mention_pattern(form, fold_case=fold_case)
        if pattern is None:
            continue
        for match in pattern.finditer(question):
            start, end = match.span()
            if any(start < taken_end and taken_start < end for taken_start, taken_end in spans):
                continue
            spans.append((start, end))
            found.append(form)
            break  # one anchor per form; a question repeating a name means it once
    return found


class CanonRetriever:
    """Retrieve grounded canon for a question. Read-only, deterministic."""

    def __init__(
        self,
        limit: int = DEFAULT_LIMIT,
        passage_width: str = WIDTH_SECTION,
        book: str = "cos",
        embeddings: bool | None = None,
        embedder: Embedder | None = None,
        rerank: bool | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        """`book` is the ONE book this retriever reads.

        Book scoping: a session reads one book, nothing blends them, and a question another
        book would answer gets nothing rather than something from the wrong world.
        """
        self.limit = limit
        self.passage_width = passage_width
        self.book = book
        #: `None` follows the settings switch; a bool overrides it (the eval scores both).
        self.embeddings = embeddings
        self._embedder = embedder
        #: `None` follows the settings switch; a bool overrides it (the eval scores both).
        self.rerank = rerank
        self._reranker = reranker
        #: Whether this book's chapters are unrelated, read once on demand.
        self._is_anthology: bool | None = None
        self._book_wide: frozenset[str] = frozenset()
        self._title: str | None = None

    def retrieve(
        self,
        question: str,
        *,
        limit: int | None = None,
        carry: Sequence[str] = (),
        focus: str = "",
        extra: ExtraNames = NO_EXTRA,
    ) -> Retrieval:
        """Canon for a question, from this book plus any `extra` names; never a table's material."""
        return replace(
            self._retrieve(question, limit=limit, carry=carry, focus=focus, extra=extra),
            book_title=self.title,
        )

    def names_in(
        self, text: str, extra: ExtraNames = NO_EXTRA
    ) -> list[tuple[str, str, tuple[str, ...]]]:
        """Every entity prose names, as `(id, name, labels)`, by the matcher questions use."""
        with self._session() as session:
            rows = self._rows(session, ALL_ALIASES) + list(extra.aliases)
            return [
                (row["id"], row["name"], tuple(type_labels(row["labels"])))
                for surface in find_names(text, anchorable_forms(rows))
                for row in self._resolve(session, surface, extra)
            ]

    def _resolve(self, session, surface: str, extra: ExtraNames) -> list[dict]:
        """Which entities a surface form names, the book's and `extra`'s, one row each, by id."""
        normalized = normalize(surface)
        rows = self._rows(session, BY_ALIAS, {"normalized": normalized})
        held = {row["id"] for row in rows}
        for row in extra.aliases:
            if row["normalized"] == normalized and row["entity_id"] not in held:
                held.add(row["entity_id"])
                rows.append(
                    {
                        "id": row["entity_id"],
                        "name": row["entity_name"],
                        "labels": row["labels"],
                        "node_status": row["node_status"],
                    }
                )
        return sorted(rows, key=lambda row: row["id"])

    @property
    def title(self) -> str:
        """This book's display name, read from the graph and cached; falls back to the slug."""
        if self._title is None:
            try:
                with self._session() as session:
                    row = session.run(
                        "MATCH (b:Book {slug:$slug}) RETURN b.display_name AS title",
                        {"slug": self.book},
                    ).single()
                self._title = (dict(row)["title"] if row else "") or self.book
            except Exception:  # noqa: BLE001 - a title is not worth failing a question for
                self._title = self.book
        return self._title

    def _retrieve(
        self,
        question: str,
        *,
        limit: int | None = None,
        carry: Sequence[str] = (),
        focus: str = "",
        extra: ExtraNames = NO_EXTRA,
    ) -> Retrieval:
        """Canon for a question, optionally anchored on what came before.

        `carry` is the entity ids the conversation is already about. Used ONLY when the
        question resolves nothing itself, so a named subject is never overridden.
        """
        limit = self.limit if limit is None else limit
        with self._session() as session:
            # Filtered here: a rule about what may anchor a question, not what the graph holds.
            rows = self._rows(session, ALL_ALIASES) + list(extra.aliases)
            forms = anchorable_forms(rows)
            # Two passes: the scan's own case rule first; only when it finds NOTHING does
            # the case-folded pass run (keeps the LORE entity `Light` off "the light").
            # `loose` records that the weaker rule answered.
            named = find_names(question, forms)
            loose = False
            # Extra names always also match case-folded: people type their own in lower case.
            mine = [
                form
                for form in anchorable_forms(list(extra.aliases))
                if form not in named
            ]
            named = named + [
                found for found in find_names(question, mine, fold_case=True)
                if found not in named
            ]
            if not named:
                named = find_names(question, forms, fold_case=True)
                loose = bool(named)
            # Focus before conversation and text: what the DM has open is better evidence.
            if not named and focus:
                anchors = self._focus_anchors(session, focus, extra)
                if anchors:
                    return self._from_anchors(session, question, anchors, limit)
            if not named and carry:
                # The conversation's subjects as ids: nothing to match, no guess.
                anchors = self._anchors_by_id(session, carry)
                if anchors:
                    return self._from_anchors(
                        session, question, anchors, limit, carried=True
                    )
            if not named:
                return self._by_text(session, question, limit)

            anchors: list[Anchor] = []
            ambiguous: list[str] = []
            for surface in named:
                rows = self._resolve(session, surface, extra)
                if len(rows) > 1:
                    ambiguous.append(surface)
                for row in rows:
                    anchors.append(
                        Anchor(
                            entity_id=row["id"],
                            name=row["name"],
                            labels=tuple(type_labels(row["labels"])),
                            rung=rung_of(row["labels"]),
                            surface=surface,
                            node_status=row["node_status"],
                        )
                    )

            # The focus goes LAST, so what is on screen cannot outvote typed names.
            if focus:
                held = {a.entity_id for a in anchors}
                anchors += [
                    a for a in self._focus_anchors(session, focus, extra)
                    if a.entity_id not in held
                ]

            if not anchors:
                # A recorded spelling that names nothing is a broken graph, so this does NOT
                # fall through to text and hide the defect.
                return Retrieval(
                    question=question,
                    miss_reason=(
                        f"{named!r} matched a recorded spelling but resolved to no entity"
                    ),
                    ambiguous=tuple(ambiguous),
                    loose=loose,
                )

            return self._from_anchors(
                session, question, anchors, limit,
                ambiguous=tuple(ambiguous), loose=loose,
                in_lower_case=named_in_lower_case(question, named),
            )

    # -- internals ---------------------------------------------------------

    def _focus_anchors(self, session, focus: str, extra: ExtraNames) -> list[Anchor]:
        """`PATH_FOCUS` anchors beside what is open: the book's and `extra`'s, as scenes mix."""
        allowed = {"focus": focus, "extra_ids": sorted(extra.entity_ids)}
        ids = [row["id"] for row in self._rows(session, FOCUS_NEIGHBOURHOOD, allowed)]
        if not ids:
            return []
        rows = self._rows(
            session,
            """
            MATCH (e:Entity) WHERE e.id IN $ids
              AND (e.plane = 'canon' OR e.id IN $extra_ids)
            RETURN e.id AS id, e.name AS name, labels(e) AS labels,
                   e.status AS node_status
            ORDER BY e.id
            """,
            {"ids": ids, "extra_ids": allowed["extra_ids"]},
        )
        return [
            Anchor(
                entity_id=row["id"],
                name=row["name"],
                labels=tuple(type_labels(row["labels"])),
                rung=rung_of(row["labels"]),
                surface="",
                node_status=row["node_status"],
                path=PATH_FOCUS,
            )
            for row in rows
        ]

    def _anchors_by_id(self, session, ids: Sequence[str]) -> list[Anchor]:
        """Anchors for entity ids the conversation already holds.

        `surface` is the entity's own name, since nothing in this question produced it.
        """
        rows = self._rows(
            session,
            """
            MATCH (e:Entity {plane:$plane}) WHERE e.id IN $ids
            RETURN e.id AS id, e.name AS name, labels(e) AS labels,
                   e.status AS node_status
            ORDER BY e.id
            """,
            {"ids": list(ids)},
        )
        return [
            Anchor(
                entity_id=row["id"],
                name=row["name"],
                labels=tuple(type_labels(row["labels"])),
                rung=rung_of(row["labels"]),
                surface=row["name"],
                node_status=row["node_status"],
            )
            for row in rows
        ]

    def _from_anchors(
        self,
        session,
        question: str,
        anchors: list[Anchor],
        limit: int,
        *,
        ambiguous: tuple[str, ...] = (),
        loose: bool = False,
        carried: bool = False,
        in_lower_case: bool = False,
    ) -> Retrieval:
        """Everything downstream of having anchors, so ranking, text reservation and edge
        rules cannot differ between named, carried and focus anchors.

        `in_lower_case`: the question wrote every name as an ordinary word, so meaning (when
        this book is embedded) leads and the names follow.
        """
        ids = sorted({a.entity_id for a in anchors})
        # Minus the anchors' own words, so a name is not counted twice in ranking.
        anchor_words = {word for a in anchors for word in a.surface.lower().split()}
        terms = [t for t in content_terms(question) if t not in anchor_words]
        passages = self._passages(
            session,
            ids,
            terms,
            frozenset(a.entity_id for a in anchors if a.path == PATH_FOCUS),
        )

        # The text path runs even though a name resolved: anchoring on the wrong
        # entity needs a way back. Searched on the full question terms, since Lucene
        # never sees the graph's occurrence counts.
        text_terms = content_terms(question)
        text_passages = self._text_passages(session, text_terms, limit)
        # In an anthology, a keyword hit in another adventure is noise and risks a
        # false citation, so text hits are narrowed to the anchors' home chapters.
        # Only for anthologies and only when a name resolved.
        if anchors and self._anthology() and (home := home_chapters_of(
            list(self._rows(session, MENTIONS, {"ids": ids})), ids
        )):
            # Book-wide front matter stays reachable.
            allowed = home | self._book_wide_chapters()
            text_passages = [p for p in text_passages if p.chapter in allowed]
        kept = combine_passages(passages, text_passages, limit)
        names = [p for p in kept if p.path in (PATH_GRAPH, PATH_FOCUS)]
        if (ranked := self._reranked(session, question, names, limit)) is not None:
            kept = ranked
        # Not in an anthology: a nearest section may sit in another adventure.
        if ranked is None and in_lower_case and not self._anthology() and (
            meaning := self._by_meaning(session, question, limit)
        ):
            kept = lead_with(meaning, kept, limit)

        edges = dedupe_edges(self._rows(session, EDGES, {"ids": ids}))
        accepted, proposed = split_by_status(edges)

        # Edges stay anchored on the RESOLVED names, never on entities from text
        # passages: Lucene-chosen relationships must not read as what the graph knows.
        return Retrieval(
            question=question,
            anchors=tuple(anchors),
            passages=tuple(kept),
            accepted=tuple(accepted),
            proposed=tuple(proposed),
            # Graph candidates the budget cut; the text path is bounded at the query.
            dropped=max(0, len(passages) - sum(1 for p in kept if p.path == PATH_GRAPH)),
            ambiguous=ambiguous,
            loose=loose,
            carried=carried,
            path=PATH_GRAPH,
            terms=tuple(text_terms),
            miss_reason="" if kept else "anchored, but no section mentions the anchors",
        )

    def _anthology(self) -> bool:
        """Does this book say its chapters are unrelated? Read from its scheme, cached."""
        if self._is_anthology is None:
            from backend.canon.books import SEEDS
            from backend.canon.books import load as load_book

            try:
                scheme = load_book(SEEDS / f"{self.book}.yaml")
                self._is_anthology = scheme.anthology
                self._book_wide = scheme.book_wide_chapters
            except Exception:  # noqa: BLE001 - a missing scheme is not an anthology
                self._is_anthology = False
        return self._is_anthology

    def _book_wide_chapters(self) -> frozenset[str]:
        """Chapters this book holds in common, never confined to one adventure."""
        self._anthology()
        return self._book_wide or frozenset()

    def _by_meaning(self, session, question: str, limit: int) -> list[Passage]:
        """Sections nearest the question's meaning; empty unless this book is embedded."""
        on = settings.embeddings_enabled if self.embeddings is None else self.embeddings
        if not on:
            return []
        flag = self._rows(session, BOOK_EMBEDDED)
        if not (flag and flag[0]["embedded"]):
            return []
        try:
            vector = (self._embedder or get_embedder()).embed_query(question)
            rows = self._rows(session, SEARCH_SECTIONS_BY_MEANING,
                              {"vector": vector, "fetch": VECTOR_FETCH, "limit": limit})
        except Exception:
            logger.warning("embedding search failed; word search answers alone", exc_info=True)
            return []
        return [self._passage_of(row, PATH_FUSED) for row in rows]

    def _reranked(
        self, session, question: str, names: list[Passage], limit: int
    ) -> list[Passage] | None:
        """The final passages after the cross-encoder, or None when it does not apply.

        Applies to a reference rulebook only. It scores the word and meaning candidates
        (`reranker_pool` of them), drops those under the floor, and reorders; it never
        edits text. `names` are the sections the question's names found: in `first` mode
        they stay ahead of the reranked rest, in `pooled` mode they are scored with it.
        Any failure falls back to the order the search gave.
        """
        on = settings.reranker_enabled if self.rerank is None else self.rerank
        if not on:
            return None
        flag = self._rows(session, BOOK_REFERENCE)
        if not (flag and flag[0]["reference"]):
            return None
        try:
            held = {p.section_id for p in names}
            pool = [
                p for p in self._fused(
                    session, question, content_terms(question), settings.reranker_pool)
                if p.section_id not in held
            ]
            reranker = self._reranker or get_reranker()
            if settings.reranker_names == "pooled":
                return rerank_passages(
                    reranker, question, [*names, *pool], floor=settings.reranker_floor
                )[:limit]
            rest = rerank_passages(reranker, question, pool, floor=settings.reranker_floor)
            return [*names, *rest][:limit]
        except Exception:
            logger.warning("reranking failed; the search order answers", exc_info=True)
            return None

    def _passage_of(self, row: dict, path: str) -> Passage:
        return Passage(
            section_id=row["section_id"],
            chapter=row["chapter"],
            chapter_index=row["chapter_index"],
            section=row["section"],
            section_index=row["section_index"],
            text=self._render({"text": row["text"], "offset": 0}),
            truncated=self._truncated({"text": row["text"]}),
            occurrences=0,
            entity_ids=(),
            score=row["score"],
            path=path,
        )

    def _fused(self, session, question: str, terms: list[str], limit: int) -> list[Passage]:
        words = self._text_passages(session, terms, limit)
        meaning = self._by_meaning(session, question, limit)
        if not meaning:
            return words
        found = {p.section_id: p for p in [*meaning, *words]}
        merged = reciprocal_rank_fusion(
            [[p.section_id for p in words], [p.section_id for p in meaning]])
        return [replace(found[i], score=score, path=PATH_FUSED) for i, score in merged[:limit]]

    def _text_passages(self, session, terms: list[str], limit: int) -> list[Passage]:
        """The prose search itself, shared by the fallback and the `TEXT_SLOTS` reservation.

        Anchored at offset 0: Lucene scores a whole section, so the passage is the section
        (or, at sentence width, its opening topic sentence).
        """
        if not terms:
            return []
        rows = self._rows(
            session,
            SEARCH_SECTIONS,
            {"query": lucene_query(terms), "limit": limit},
        )
        return [
            Passage(
                section_id=row["section_id"],
                chapter=row["chapter"],
                chapter_index=row["chapter_index"],
                section=row["section"],
                section_index=row["section_index"],
                # Through `_render`, so `passage_width` applies here too.
                text=self._render({"text": row["text"], "offset": 0}),
                truncated=self._truncated({"text": row["text"]}),
                occurrences=0,
                entity_ids=(),
                score=row["score"],
                path=PATH_TEXT,
            )
            for row in rows
        ]

    def _by_text(self, session, question: str, limit: int) -> Retrieval:
        """The last resort: search the prose when the question names nothing.

        Reports `path='text'` with no anchors, but still carries the graph's edges for the
        entities those sections name. Passages anchor at offset 0, as in `_text_passages`.
        """
        terms = content_terms(question)
        passages = self._fused(session, question, terms, limit)
        ranked = self._reranked(session, question, [], limit)
        if ranked is not None:
            passages = ranked
        if not terms and not passages:
            return Retrieval(
                question=question,
                miss_reason=(
                    "the question names nothing and, once its question words are "
                    "removed, says nothing to search for"
                ),
            )
        section_ids = [p.section_id for p in passages]
        ids = sorted(
            row["id"]
            for row in self._rows(
                session, ENTITIES_IN_SECTIONS, {"section_ids": section_ids}
            )
        ) if section_ids else []
        accepted, proposed = split_by_status(
            dedupe_edges(self._rows(session, EDGES, {"ids": ids})) if ids else []
        )
        return Retrieval(
            question=question,
            accepted=tuple(accepted),
            proposed=tuple(proposed),
            passages=tuple(passages),
            path=_path_of(passages),
            terms=tuple(terms),
            miss_reason=(
                ""
                if passages
                else (
                    "no section scored well enough against the question"
                    if ranked is not None
                    else f"the question names nothing, and no section matches {terms}"
                )
            ),
        )

    def _passages(
        self,
        session,
        ids: list[str],
        terms: list[str],
        from_focus: frozenset[str] = frozenset(),
    ) -> list[Passage]:
        """One passage per SECTION, ranked.

        Occurrences add per section, so a section naming two anchors outranks one naming either.
        Rank: `occurrences + TERM_WEIGHT * terms + CHAPTER_WEIGHT * home`, then distinct anchors,
        then book order (total, so re-runs are stable). Terms only reorder candidates; every
        candidate mentions a resolved name, so a term can move a passage up, never conjure one.
        """
        rows = list(self._rows(session, MENTIONS, {"ids": ids}))
        home_chapters = home_chapters_of(rows, ids)

        merged: dict[str, dict] = {}
        for row in rows:
            slot = merged.setdefault(
                row["section_id"],
                {
                    "section_id": row["section_id"],
                    "chapter": row["chapter"],
                    "chapter_index": row["chapter_index"],
                    "section": row["section"],
                    "section_index": row["section_index"],
                    "text": row["section_text"],
                    "offset": row["offset"],
                    "occurrences": 0,
                    "entity_ids": [],
                    "aliases": [],
                },
            )
            slot["occurrences"] += row["occurrences"] or 0
            slot["entity_ids"].append(row["entity_id"])
            slot["aliases"].extend(row["aliases"] or [])
            # Anchor on the earliest mention in the section.
            slot["offset"] = min(slot["offset"], row["offset"])

        passages = [
            Passage(
                section_id=slot["section_id"],
                chapter=slot["chapter"],
                chapter_index=slot["chapter_index"],
                section=slot["section"],
                section_index=slot["section_index"],
                text=self._render(slot),
                truncated=self._truncated(slot),
                occurrences=slot["occurrences"],
                entity_ids=tuple(sorted(set(slot["entity_ids"]))),
                aliases=tuple(sorted(set(slot["aliases"]))),
                term_hits=terms_present(slot["text"], terms),
                home_chapter=slot["chapter"] in home_chapters,
                # `focus` only if nothing the DM typed put it there.
                path=(
                    PATH_FOCUS
                    if from_focus and set(slot["entity_ids"]) <= from_focus
                    else PATH_GRAPH
                ),
            )
            for slot in merged.values()
        ]
        passages.sort(
            key=lambda p: (
                -(
                    p.occurrences
                    + TERM_WEIGHT * p.term_hits
                    + CHAPTER_WEIGHT * p.home_chapter
                ),
                -len(p.entity_ids),
                p.chapter_index,
                p.section_index,
            )
        )
        return passages

    def _render(self, slot: dict) -> str:
        """The passage text at the configured width."""
        if self.passage_width == WIDTH_SECTION:
            return derive_section(slot["text"], SECTION_MAX)[0]
        return derive_passage(slot["text"], slot["offset"])

    def _truncated(self, slot: dict) -> bool:
        if self.passage_width != WIDTH_SECTION:
            return False
        return derive_section(slot["text"], SECTION_MAX)[1]

    def _session(self):
        from backend.core.database import neo4j_session

        return neo4j_session()

    def _rows(self, session, query: str, params: dict | None = None) -> list[dict]:
        # `book` beside `plane`: which slice of the graph this reader may see.
        # Injected once, so no query can forget it.
        merged = {
            "plane": CANON_PLANE,
            "book": book_prefix(self.book),
            "book_slug": self.book,
            **(params or {}),
        }
        return [dict(record) for record in session.run(query, merged)]
