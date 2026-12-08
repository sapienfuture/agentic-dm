"""Render a `Retrieval` into the block the model is asked to answer from.

Pure (no database, model or I/O), so what the agent grounds on can be tested exactly.
The passage prose itself travels, not just source names, and each kind of claim
(resolved name vs keyword match, derived vs guessed vs authored edge) is labelled
with what it is worth, so guesses never wear the book's clothes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Any

from backend.canon.retrieval import (
    DEFAULT_LIMIT,
    PATH_FUSED,
    PATH_GRAPH,
    PATH_TEXT,
    Retrieval,
)


@dataclass(frozen=True)
class Depth:
    """How much canon reaches the model; each field trades context against tokens.

    `include_proposed` is not a size knob: turning off extractor guesses (wrong
    about a third of the time) shows whether a bad answer came from a false edge.
    """

    #: Defaulted from the retriever's budget so the eval measures what the agent gets.
    passages: int = DEFAULT_LIMIT
    max_edges: int = 12
    #: Token budget for the working subgraph before oldest-touched items are evicted;
    #: kept an order of magnitude below passage prose (a summary, not the book).
    subgraph_budget: int = 400
    include_proposed: bool = True
    #: Withhold a guessed edge whose own cited sentence does not support it
    #: (`evidence_check`). Off by default until measured: it is a model grading a model.
    only_supported_edges: bool = False
    #: `section` sends each passage's whole section; `sentence` one sentence around
    #: the mention. Section by default: answers often sit far from the mention, and
    #: sections are cheap (median ~840 chars).
    passage_width: str = "section"


def apply(retrieval: Retrieval, depth: Depth) -> Retrieval:
    """The retrieval as `depth` allows it to be seen.

    Passage count is applied by the retriever; only what the model may read is
    filtered here, so the retrieval still reports what it found.
    """
    kept = retrieval.proposed if depth.include_proposed else ()
    if kept and depth.only_supported_edges:
        # An unjudged edge stays: a missing verdict is not a failed one.
        kept = tuple(
            e for e in kept
            if e.get("evidence_check") not in {"unsupported", "reversed"}
        )
    return replace(retrieval, proposed=kept)

#: What the model is told before the block. Takes the book's name rather than
#: hard-coding one, so a second loaded book is never introduced as the first.
def _preamble(book_title: str) -> str:
    book = book_title or "the loaded canon"
    return (
        f"CANON — passages retrieved from {book} for this question.\n"
        "Answer from these passages, and CITE THE ONE YOU USED, like [1]. Cite "
        "every fact you take from them, however short the answer, and cite it "
        "even inside an answer that says the canon is thin — if you can state "
        "the fact, you can name where it came from. A DM checks your answer "
        "against the book, and an uncited claim is indistinguishable from one "
        "you remembered.\n"
        "If they do not cover what was asked, say so plainly rather than filling "
        "the gap from memory — a DM acting on an invented detail finds out at the "
        "table."
    )

#: Reached when no name resolved: any question sharing one word with a section
#: returns it, so the model is told the answer may not be here.
_TEXT_WARNING = (
    "These sections were found by KEYWORD MATCH ONLY — nothing in the question "
    "named anything the canon graph knows. They share words with the question "
    "and may be about something else entirely. Use one only if it plainly "
    "answers what was asked, and say the canon does not cover it otherwise."
)

#: Marks a single keyword-matched passage among resolved ones, which
#: `_TEXT_WARNING` (whole-retrieval only) would not label.
_KEYWORD_MARK = "  (keyword match — may be about something else)"

#: What the model is told when retrieval came back empty. No corpus counts here:
#: a number describing database state goes stale in a string constant.
_NO_CANON = (
    "CANON — nothing retrieved for this question. Say plainly that the canon "
    "graph did not return anything on it. Do not answer from memory of the "
    "published adventure: retrieval missing something is not the same as the "
    "book not containing it, and a DM cannot tell an invented detail from a "
    "real one until it fails at the table."
)

#: Relationship trust, in words a model will act on rather than a status string.
_ACCEPTED_HEADING = (
    "Relationships DERIVED from the book's own structure. These are reliable:"
)
_PROPOSED_HEADING = (
    "Relationships GUESSED by an extractor. Roughly a third are wrong — treat "
    "each as a lead to check, never state one as fact:"
)

#: Authored material is neither derived nor guessed: authoritative at this table,
#: and no claim about the published book.
_AUTHORED_HEADING = (
    "Relationships the DM AUTHORED for this campaign. True at this table; the "
    "published book does not say them:"
)

#: Marks on a passage, for what the DM's own decisions did to it.
_CAMPAIGN_MARK = "  ← YOUR CAMPAIGN, written by you. Not the published book."
_SKIPPED_MARK = "  ← SKIPPED in this campaign: not in play at this table."
#: A rider is here because of where the DM put it, not because it was scored.
_RODE_MARK = "  ← in this campaign's running order beside [{}]. Positional, not a keyword match."


def _roster(entries: tuple[dict, ...]) -> str:
    """Everything this table has made, whether or not the question named it.

    The model must know what exists before it offers to invent it. Names and
    roles only, labelled as an index so the model never paraphrases a role as
    though it had read the scene.
    """
    lines = [
        "EVERYTHING THIS TABLE HAS MADE — the DM's own, not the published "
        "book. This is an INDEX, not the text: a line here means the thing "
        "exists, never that you have read it. When they ask about one, use the "
        "numbered passages below if it is there, and say you have the name but "
        "not the words if it is not."
    ]
    for entry in entries:
        role = (entry.get("role") or "").strip()
        line = f"  {entry['name']} ({entry.get('kind') or 'thing'})"
        if role:
            line += f" — {role}"
        line += "" if entry.get("written") else "  [no prose written yet]"
        lines.append(line)
    return "\n".join(lines)


def _your_material(entities: tuple[dict, ...]) -> str:
    """What the DM has made, said as a record rather than as prose.

    States when nothing is written yet: a stub and a gap look identical to a
    model otherwise, and "the book does not mention this" would be wrong.
    """
    lines = [
        "YOUR CAMPAIGN — things this table has made. These are the DM's own, "
        "not the published book. Speak about them as established at this "
        "table, and never as canon."
    ]
    for entity in entities:
        described = [d for d in (entity.get("described_in") or ()) if d]
        role = (entity.get("role") or "").strip()
        line = f"  {entity['name']} ({entity.get('kind') or 'thing'})"
        if role:
            line += f" — {role}"
        if described:
            line += f". Appears in: {', '.join(described)}."
        else:
            line += ". Nothing has been written about it yet."
        lines.append(line)
    lines.append(
        "  If the DM asks for more about one of these and there is no prose "
        "above, say what is known and offer to flesh it out."
    )
    return "\n".join(lines)


def _authored(edge: dict) -> bool:
    """An edge the DM asserted, rather than one derived or guessed."""
    return edge.get("status") == "authored"


def render(retrieval: Retrieval, *, max_edges: int = 12, for_chat: bool = True) -> str:
    """The context block, or a statement that there is none.

    `max_edges` bounds each relationship list so edges do not bury passages;
    what is cut is counted, never dropped silently.
    """
    if not retrieval.passages:
        return _NO_CANON

    parts = [_preamble(retrieval.book_title)]
    if retrieval.path in (PATH_TEXT, PATH_FUSED):
        parts.append(_TEXT_WARNING)
        if retrieval.terms:
            parts.append(f"Words searched for: {', '.join(retrieval.terms)}.")

    # What the DM has open goes first, whole and unnumbered: it is not competing
    # for a retrieval slot, and they should not have to describe it back.
    if retrieval.focus_prose and for_chat:
        open_now = retrieval.focus_prose
        mine = open_now.get("plane") == "campaign"
        parts.append(
            f"WHAT THE DM IS READING RIGHT NOW — {open_now.get('heading') or ''}"
            f"{'  ← their own, not the published book' if mine else '  ← the book'}\n"
            "Answer about this unless they clearly mean something else, and do "
            "not ask them to describe it back to you.\n"
            # The rule sits next to the fact: "this" means the thing open, and
            # changing it is a revision, not a second generated copy.
            "WHEN THEY SAY this, it, him, her, this character, this scene -- "
            "they mean the thing named on the line above, not something else "
            "from the list below that seems to fit better.\n"
            "IF THEY ASK TO CHANGE, EXTEND, BUILD OUT, ADD TO, FLESH OUT OR "
            "SHORTEN THIS, "
            "that is `revise_my_material` and never `generate_homebrew` -- "
            "generating would leave them with two of it. Only reach for "
            "`generate_homebrew` when what they want is a SEPARATE thing that "
            "did not exist before.\n\n"
            f"{open_now.get('text') or ''}"
        )

    # The roster says what exists at this table; chat only, since a generator
    # given a list of other names wrote about one of them instead of its subject.
    if retrieval.campaign_roster and for_chat:
        parts.append(_roster(retrieval.campaign_roster))
    if retrieval.campaign_entities:
        parts.append(_your_material(retrieval.campaign_entities))

    numbers = {p.section_id: n for n, p in enumerate(retrieval.passages, start=1)}
    for number, passage in enumerate(retrieval.passages, start=1):
        heading = f"[{number}] {passage.chapter} › {passage.section}"
        # Not when the whole block is already labelled a text retrieval.
        if passage.path == PATH_TEXT and retrieval.path not in (PATH_TEXT, PATH_FUSED):
            heading += _KEYWORD_MARK
        # Whose word it is: a DM's own scene must never read as published canon.
        if passage.origin == "campaign":
            heading += _CAMPAIGN_MARK
        elif passage.chain_status == "skipped":
            heading += _SKIPPED_MARK
        if passage.rode_with:
            heading += _RODE_MARK.format(numbers.get(passage.rode_with, "?"))
        parts.append(f"{heading}\n{passage.text}")

    for heading, edges in (
        (_ACCEPTED_HEADING, tuple(e for e in retrieval.accepted if not _authored(e))),
        (_PROPOSED_HEADING, retrieval.proposed),
        (
            _AUTHORED_HEADING,
            tuple(e for e in retrieval.accepted + retrieval.proposed if _authored(e)),
        ),
    ):
        if not edges:
            continue
        shown = edges[:max_edges]
        lines = [_edge_line(e) for e in shown]
        cut = len(edges) - len(shown)
        if cut:
            lines.append(f"  … and {cut} more, not shown")
        parts.append(heading + "\n" + "\n".join(lines))

    return "\n\n".join(parts)


def suggest_anchor(retrieval: Retrieval) -> tuple[str, tuple[str, ...]]:
    """Where a generation grounded in this retrieval belongs, and near what.

    Returns `(section_id, chapters)`: the passage to put it after, and every
    chapter the retrieval touched. The DM's own material named by the question
    wins outright (a decision a person made). Otherwise the chapter is chosen
    first, ordered by holding a resolved name and then by rank weight (a keyword
    hit is a guess), then the best passage within it. This answers "which section
    names the subject most", not "which beat is this", so it stays a first guess;
    the card shows the shortlist beside it. Always proposes something.
    """
    shown = sources(retrieval)
    if not shown:
        return "", ()

    # Resolved by name, not merely riding along positionally.
    mine = [
        s
        for s in shown
        if s.get("type") == "campaign" and s.get("path") == PATH_GRAPH
    ]

    weight: dict[str, int] = {}
    resolved: set[str] = set()
    for rank, source in enumerate(shown):
        chapter = source.get("chapter")
        if not chapter:
            continue
        # Rank breaks ties within the weighting.
        weight[chapter] = weight.get(chapter, 0) + (len(shown) - rank)
        if source.get("path") == PATH_GRAPH:
            resolved.add(chapter)

    chapters = tuple(
        sorted(weight, key=lambda c: (c not in resolved, -weight[c]))
    )
    if mine:
        return str(mine[0].get("source") or ""), chapters
    home = chapters[0]
    within = [s for s in shown if s.get("chapter") == home]
    by_graph = [s for s in within if s.get("path") == PATH_GRAPH]
    best = (by_graph or within)[0]
    return str(best.get("source") or ""), chapters


_PLACE = """A Dungeon Master has had this written for their game.

WHAT IT IS: {subject}

{body}

Their running order is the book's own sections, in order. These are the ones
this material was written against:

{shortlist}

Which one does it come immediately AFTER in play?

AFTER MEANS THE BEAT BEFORE IT, and that is the whole question. Material about
travelling somewhere comes after whatever sends them and BEFORE the place they
have not reached yet -- a fight on the voyage to a prison comes after the
voyage begins, not after the prison, however much the prison is mentioned.
Material about a place they are at comes after that place is introduced.

Reply with JSON only: {{"after": <the number>}}
Pick from the list. If none of them is the beat before this, pick the one
closest to it."""


async def place_it(
    client: Any,
    *,
    subject: str,
    body: str,
    shown: list[dict],
    model: str,
    temperature: float = 0.0,
) -> str:
    """Which shown passage this material comes after. `""` when unanswerable.

    Asks a model "which beat", the question `suggest_anchor` cannot answer
    deterministically (travel scenes land after the destination). The answer is
    an index into a closed shortlist, so no unseen slot can be invented; out of
    range is discarded. A suggestion only: callers fall back to `suggest_anchor`.
    """
    if not shown:
        return ""
    lines = []
    for index, source in enumerate(shown, start=1):
        # `sources` calls it `section`; the card calls it `heading`.
        heading = str(
            source.get("section") or source.get("heading") or source.get("source") or ""
        )
        lines.append(f"  {index}. {heading}")
    prompt = _PLACE.format(
        subject=subject or "(unsaid)",
        # Enough to tell the beat; the opening says where it sits.
        body=(body or "")[:700],
        shortlist="\n".join(lines),
    )
    try:
        response = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature,
            max_tokens=60,
        )
        raw = json.loads((response.choices[0].message.content or "").strip())
        choice = int(raw.get("after", 0))
    except Exception:  # noqa: BLE001 - a failed placement falls back, never fails a card
        return ""
    if not 1 <= choice <= len(shown):
        return ""
    return str(shown[choice - 1].get("source") or "")


def sources(retrieval: Retrieval) -> list[dict]:
    """Citations for the UI, one per passage, in the order the model saw them.

    `path` and `type` are read off each passage, not the retrieval, so a keyword
    match or a DM's own material is never presented as a resolved canon citation.
    """
    return [
        {
            "source": passage.section_id,
            "type": passage.origin,
            "chapter": passage.chapter,
            "section": passage.section,
            "path": passage.path,
            "citation": f"[{number}]",
            # Empty without a campaign; whether it is in play, cut, or unplaced.
            # Never used to rank.
            "chain_status": passage.chain_status,
            "rode_with": passage.rode_with,
        }
        for number, passage in enumerate(retrieval.passages, start=1)
    ]


def _edge_line(edge: dict) -> str:
    """`A -RELATIONSHIP-> B`, in the direction the graph stores it.

    Written as an arrow because reversal is one of the extractor's measured failures.
    """
    entity = edge.get("entity", "?")
    other = edge.get("other", "?")
    relationship = edge.get("relationship", "?")
    if edge.get("direction") == "in":
        entity, other = other, entity
    return f"  {entity} -{relationship}-> {other}"
