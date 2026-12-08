#!/usr/bin/env python3
"""Write one chapter's extracted canon candidates into Neo4j.

Separate from `extract_canon` so a failed write can be re-run without paying to
re-extract. Every candidate that does not reach the graph is counted and printed.

    uv run python -m backend.scripts.extract_canon "Chapter 3" -o ch3.json
    uv run python -m backend.scripts.write_canon ch3.json --chapter the-village-of-barovia
"""

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, fields
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.canon.aliases import plan_aliases
from backend.canon.books import SEEDS, BookScheme
from backend.canon.books import load as load_book
from backend.canon.gazetteer import load_gazetteer
from backend.canon.models import CandidateEdge, CandidateNode, Chapter, Section
from backend.canon.sections import KeyScheme, split_chapter
from backend.canon.seed_loader import (
    LOCATION_SUBTYPE_SEED,
    load_aliases,
    load_artifacts,
    load_location_subtypes,
)
from backend.canon.spine import ChapterSpine, plan_spine
from backend.canon.structure import place_from_chapter_title
from backend.canon.write_plan import plan_write
from backend.canon.write_types import (
    LOCATION_LABEL,
    FilterReport,
    WriteEdge,
    WriteNode,
    restrict_to_accepted,
)
from backend.canon.writer import (
    CampaignDataAttached,
    ChapterAlreadyWritten,
    ensure_schema,
    write_chapter,
)
from backend.core.database import neo4j_session
from backend.graph.schema import EntityType

DEFAULT_GAZETTEER = Path("data/gazetteer/curse-of-strahd.json")
#: Run artifacts for the verifier. `data/` stays gitignored: the corpus is copyrighted.
DEFAULT_RUNS_DIR = Path("data/canon/runs")

#: The book written when `--book` is not given; its YAML carries prefix, title and
#: scoping rule together. See `backend/canon/books.py`.
BOOKS_DIR = SEEDS
DEFAULT_BOOK = BOOKS_DIR / "cos.yaml"

#: The spine's splitter, not necessarily the extraction's: the spine is the book's
#: structure. So a candidate's `section_index` does NOT index the spine.
DEFAULT_SPLITTER = "depth"

#: Top entities by mention count to print. Junk is not filtered, so it shows here.
TOP_MENTIONS = 20

#: Examples per drop kind; the counts are always complete.
EXAMPLES = 8


def _only_known(raw: dict, cls) -> dict:
    """Keep the keys the dataclass declares; later stages add extra keys."""
    known = {f.name for f in fields(cls)}
    return {k: v for k, v in raw.items() if k in known}


def parse_artifact(document: dict) -> tuple[list[CandidateNode], list[CandidateEdge], dict]:
    """An extraction artifact's candidates plus its `run` block."""
    nodes = [CandidateNode(**_only_known(n, CandidateNode)) for n in document.get("nodes", [])]
    edges = [CandidateEdge(**_only_known(e, CandidateEdge)) for e in document.get("edges", [])]
    return nodes, edges, document.get("run", {})


def chapter_place_of_run(extraction_run: dict) -> str | None:
    """The place the chapter is about, re-derived from the title it recorded.

    Uses the extractor's own function so chapter-level CONTAINS edges don't dangle;
    the `run` block is the extraction's paid record and is never rewritten.
    """
    title = extraction_run.get("chapter") or ""
    return place_from_chapter_title(title)



def scheme_for(
    chapter_slug: str, corpus: str = "ddb", *, book_slug: str = "cos"
) -> KeyScheme:
    """The key shapes this chapter refers to, read off its own text.

    Per chapter, not per book: a book-wide scheme would turn `3. The Sunsword`
    into a room.
    """
    from backend.scripts.extract_canon import load_chapters

    for chapter in load_chapters(corpus, book_slug=book_slug):
        if chapter.slug == chapter_slug:
            return KeyScheme.infer(chapter.markdown)
    return KeyScheme(frozenset())


def book_names_of(
    corpus: str = "ddb", *, book_slug: str = "cos", structural_seed: str = ""
) -> frozenset[str]:
    """Every name the BOOK heads, anywhere in it, minus the structural seed.

    Book-wide, so admission doesn't depend on which chapter is written first.
    Keyed headings and chapter titles are excluded (handled elsewhere). An empty
    result means a misconfigured corpus, so it raises.
    """
    from backend.canon.aliases import normalize
    from backend.canon.seed_loader import SEED_DIR, load_structural_headings
    from backend.scripts.extract_canon import load_chapters

    # Per-book seed: books don't share structural exceptions.
    structural = (
        load_structural_headings(SEED_DIR / structural_seed)
        if structural_seed
        else load_structural_headings()
    )
    title = re.compile(r"^(chapter \d+|appendix [a-f])\b", re.IGNORECASE)
    names: set[str] = set()
    for chapter in load_chapters(corpus, book_slug=book_slug):
        # The chapter's own scheme, so keyed rooms are left to the keyed path.
        scheme = KeyScheme.infer(chapter.markdown)
        for line in chapter.markdown.splitlines():
            if not line.startswith("#"):
                continue
            heading = line.lstrip("#").strip()
            if not heading or scheme.match(heading) or title.match(heading):
                continue
            folded = normalize(heading)
            if folded and folded not in structural:
                names.add(folded)
    if not names:
        raise ValueError(
            f"corpus {corpus!r} yielded no headings; the book names nothing, "
            "which cannot be right"
        )
    return frozenset(names)


def chapter_places_of(
    corpus: str = "ddb", *, book_slug: str = "cos"
) -> frozenset[str]:
    """The place each chapter is ABOUT; a keyed area naming one is a cross-reference."""
    from backend.scripts.extract_canon import load_chapters

    return frozenset(
        p
        for c in load_chapters(corpus, book_slug=book_slug)
        if (p := place_from_chapter_title(c.title))
    )


def keyed_headings_of(
    chapter_slug: str, corpus: str, splitter: str, *, book_slug: str = "cos"
) -> list[tuple[str, str]]:
    """`(key, place name)` for every keyed section the chapter heads.

    Read from the book, not the candidates, so a room exists even when no
    candidate survived from its section.
    """
    from backend.scripts.extract_canon import load_chapters

    # A keyed area named after another chapter's place is a cross-reference stub,
    # not a second copy of that place.
    chapter_places = {
        place_from_chapter_title(c.title) for c in load_chapters(corpus, book_slug=book_slug)
    }
    chapter_places.discard(None)
    scheme = scheme_for(chapter_slug, corpus, book_slug=book_slug)

    _, _, sections = load_spine_sections(
        chapter_slug, corpus, splitter, book_slug=book_slug
    )
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for section in sections:
        match = scheme.match(section.heading)
        if not match:
            continue
        if match.name in chapter_places:
            continue
        key = match.key
        # First occurrence wins: a duplicated key is a transcription artifact.
        if key in seen:
            continue
        seen.add(key)
        found.append((key, match.name))
    return found


def load_spine_sections(
    chapter_slug: str, corpus: str, splitter: str, *, book_slug: str = "cos"
) -> tuple[Chapter, int, list[Section]]:
    """The chapter as the book wrote it, its manifest index, and its sections.

    `(chapter.index, section.index)` is book order. The import is local because
    `extract_canon` pulls in the whole extraction stack.
    """
    from backend.scripts.extract_canon import load_chapters

    chapters = load_chapters(corpus, book_slug=book_slug)
    for index, chapter in enumerate(chapters):
        if chapter.slug == chapter_slug:
            return chapter, index, split_chapter(chapter, splitter=splitter).sections
    raise ValueError(
        f"no chapter {chapter_slug!r} in the {corpus} corpus. Available: "
        + ", ".join(c.slug for c in chapters)
    )


def build_spine(
    *,
    chapter_slug: str,
    chapter: Chapter,
    chapter_index: int,
    sections: list[Section],
    nodes: list[WriteNode],
    book: BookScheme,
) -> ChapterSpine:
    """The spine for this chapter, with `DESCRIBES` resolved against the plan.

    Location ids come from the write plan, so a section only describes a place
    this transaction creates.
    """
    return plan_spine(
        book_slug=book.prefix,
        book_title=book.title,
        chapter_slug=chapter_slug,
        chapter_title=chapter.title,
        chapter_index=chapter_index,
        sections=sections,
        location_ids={n.id for n in nodes if LOCATION_LABEL in n.labels},
        book=book,
    )


def format_mentions(summary: dict) -> str:
    """The mention census: complete counts, capped examples, junk left visible."""
    counts = summary.get("mention_counts", [])
    lines = [
        f"  spine: {summary['sections']} sections, "
        f"{summary['describes']} of them describing a place",
        f"  mentions: {summary['mentions']} across "
        f"{len(counts)} of {summary['scanned_entities']} known entities, "
        f"under {summary.get('alias_uses', 0)} recorded spellings",
        f"  top {TOP_MENTIONS} by mention count (JUNK IS NOT FILTERED -- read this list):",
    ]
    lines.extend(f"    {count:4d}  {name}" for name, count in counts[:TOP_MENTIONS])
    if len(counts) > TOP_MENTIONS:
        lines.append(f"    ... and {len(counts) - TOP_MENTIONS} more entities with fewer")

    # Entities with zero mentions are absent from the Counter above; list them.
    silent = summary.get("minted_without_mention", [])
    if silent:
        lines.append(
            f"  {len(silent)} of {summary['nodes']} minted entities are NOT NAMED "
            "by this chapter's prose:"
        )
        lines.extend(f"    {name}" for name in silent[:TOP_MENTIONS])
        if len(silent) > TOP_MENTIONS:
            lines.append(f"    ... and {len(silent) - TOP_MENTIONS} more")
        lines.append(
            "    Keeping them is fine and is the ruling; keeping them SILENTLY "
            "is not. `mark_unnamed --apply` records it on each node."
        )
    return "\n".join(lines)


def format_co_occurrence(summary: dict) -> str:
    """The co-occurrence census, printed beside the mentions.

    Watch the widest sentence: edges are quadratic in it, so a sentence-boundary
    rule that swallows a paragraph shows up there first.
    """
    pairs = summary.get("co_occurrences", 0)
    mentions = summary.get("mentions", 0)
    counts = summary.get("co_occurrence_counts", [])
    per_mention = pairs / mentions if mentions else 0.0
    lines = [
        f"  co-occurrence: {pairs} CO_OCCURS_WITH over {mentions} mentions "
        f"({per_mention:.2f} per mention) -- WATCH THIS RATIO, it is quadratic "
        "in the widest sentence",
    ]
    widest = summary.get("widest_sentence")
    if widest is None:
        lines.append("    no sentence in this chapter names two entities")
    else:
        lines.append(
            f"    widest sentence: {widest.entities} entities "
            f"({widest.entities * (widest.entities - 1)} edges) "
            + ", ".join(widest.names)
        )
        lines.append(f"      {widest.passage!r}")
    lines.append(
        f"    top {TOP_MENTIONS} by co-occurring pairs "
        "(JUNK IS NOT FILTERED -- read this list):"
    )
    lines.extend(f"    {count:4d}  {name}" for name, count in counts[:TOP_MENTIONS])
    if len(counts) > TOP_MENTIONS:
        lines.append(f"    ... and {len(counts) - TOP_MENTIONS} more entities with fewer")
    return "\n".join(lines)


def format_report(report: FilterReport) -> str:
    """Every drop count, zeros included: a silent pass looks like a filter that never ran."""
    lines = [
        f"  candidates: {report.candidate_nodes} nodes, {report.candidate_edges} edges",
        "  nodes MINTED here (not candidates, not drops):",
        f"    the chapter's own place:                         {report.derived_nodes}",
        "      (the parent every top-level keyed area hangs from -- an extraction",
        "       candidate never names it, so it is written or the hierarchy is severed)",
        "  node drops:",
        f"    gazetteer (not a known name, not a keyed place): {report.gazetteer_dropped}",
        # Separate line: a book with no name index is filtered by shape instead.
        f"    shape (no capital letter -- a common noun):       {report.shape_dropped}",
        f"    unnameable (name slugifies to nothing):          {report.unnameable}",
        f"    undecidable keyed place (two keys, neither its):  {report.undecidable_keyed}",
        f"    duplicate (same id as an earlier candidate):     {report.duplicate_nodes}",
        "  edge drops:",
        f"    self-loops:                                      {report.self_loops}",
        f"    constraint violations (type-impossible):         {report.constraint_violations}",
        f"    dangling (an endpoint has no node):              {report.dangling_edges}",
        f"    ambiguous (endpoint name has two types):         {report.ambiguous_edges}",
        f"    duplicate (same source, type and target):        {report.duplicate_edges}",
        "  edges KEPT by endpoint resolution (not a drop):",
        f"    constraint-unique endpoint chosen:               {report.endpoint_resolved}",
        "      (the constraint check is vacuous on these -- they were CHOSEN to satisfy it,",
        "       and each carries endpoint_resolved='constraint' in the graph to say so)",
        "  contradictions KEPT (not a drop -- both halves are written):",
        f"    mutually exclusive pairs:                        {report.exclusive_conflicts}",
        f"    proposed edges demoted by an accepted one:       {report.conflicted_edges}",
        "      (which of two PROPOSED edges is right is not decided here: there is no oracle,",
        "       and a silent guess is how a wrong edge becomes indistinguishable from canon)",
        "  trust split:",
        f"    nodes:  {report.accepted_nodes} accepted, {report.proposed_nodes} proposed",
        f"    edges:  {report.accepted_edges} accepted, {report.proposed_edges} proposed"
        f" (of which {report.conflicted_edges} conflicted)",
        f"  to write: {report.written_nodes} nodes, {report.written_edges} edges",
    ]
    # Complete, not capped: kept contradictions are for a human to read.
    for conflict in report.conflicts:
        lines.append(f"    - conflict: {conflict}")
    for label, dropped in (
        ("gazetteer", report.dropped_gazetteer),
        ("undecidable keyed", report.dropped_undecidable_keyed),
        ("self-loop", report.dropped_self_loops),
        ("violation", report.dropped_violations),
        ("dangling", report.dropped_dangling),
        ("ambiguous", report.dropped_ambiguous),
        ("resolved", report.resolved_endpoints),
    ):
        for item in dropped[:EXAMPLES]:
            lines.append(f"    - {label}: {item}")
        if len(dropped) > EXAMPLES:
            lines.append(f"    - {label}: ... and {len(dropped) - EXAMPLES} more")
    if report.ambiguous_names:
        lines.append(
            "  names carrying two entity types (disputed type, not two entities): "
            + ", ".join(report.ambiguous_names)
        )
    return "\n".join(lines)


def run_artifact(
    *,
    chapter_slug: str,
    source: Path,
    extraction_run: dict,
    candidate_nodes: list[dict],
    candidate_edges: list[dict],
    report: FilterReport,
    nodes: list[WriteNode],
    edges: list[WriteEdge],
    replaced: dict,
    accepted_only: bool = False,
) -> dict:
    """The document the verifier reads to tell a complete run from a truncated one.

    `run` is the extraction's paid record, carried untouched; this stage's work
    goes under `write`. `nodes`/`edges` are the candidates, not the survivors, so
    the verifier's band check means something.
    """
    return {
        "run": extraction_run,
        "write": {
            "chapter_slug": chapter_slug,
            "source_artifact": str(source),
            "written_at": datetime.now(UTC).isoformat(),
            "filters": report.as_dict(),
            # Label counts: a disputed node counts under each type, so this
            # doesn't sum to `written_nodes`.
            "written_nodes_by_type": dict(
                sorted(Counter(t for n in nodes for t in n.entity_types).items())
            ),
            "written_edges_by_type": dict(
                sorted(Counter(e.rel_type.value for e in edges).items())
            ),
            # What reached the graph; unclassified places count under `""`.
            "written_locations_by_subtype": dict(
                sorted(
                    Counter(
                        n.subtype_label
                        for n in nodes
                        if EntityType.LOCATION.value in n.labels
                    ).items()
                )
            ),
            "deleted_nodes": replaced.get("deleted_nodes", 0),
            "deleted_edges": replaced.get("deleted_edges", 0),
            # `mention_counts` is complete here, unlike the terminal output.
            "sections": replaced.get("sections", 0),
            "describes": replaced.get("describes", 0),
            "mentions": replaced.get("mentions", 0),
            "scanned_entities": replaced.get("scanned_entities", 0),
            "mention_counts": replaced.get("mention_counts", []),
            # Recorded so the ratio can be compared across chapters.
            "co_occurrences": replaced.get("co_occurrences", 0),
            "co_occurrence_counts": replaced.get("co_occurrence_counts", []),
            "widest_sentence": (
                None
                if replaced.get("widest_sentence") is None
                else asdict(replaced["widest_sentence"])
            ),
            "aliases": replaced.get("aliases", 0),
            "alias_uses": replaced.get("alias_uses", 0),
            "ambiguous_names": report.ambiguous_names,
            # The edges on which the verifier's constraint check proves nothing.
            "resolved_endpoints": report.resolved_endpoints,
            # Read off the written objects: `--accepted-only` narrows after planning.
            "accepted_only": accepted_only,
            "written_nodes_by_status": dict(sorted(Counter(n.status for n in nodes).items())),
            "written_edges_by_status": dict(sorted(Counter(e.status for e in edges).items())),
            # Kept on purpose for a human at gate G3; nothing resolves them automatically.
            "conflicts": report.conflicts,
        },
        "nodes": candidate_nodes,
        "edges": candidate_edges,
    }


def build_parser() -> argparse.ArgumentParser:
    """Separate from `main` so the defaults are testable."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path, help="Candidate JSON from extract_canon")
    parser.add_argument(
        "--chapter",
        required=True,
        metavar="SLUG",
        help="Chapter slug to key the graph on, e.g. the-village-of-barovia",
    )
    # Gate G6: overwriting reviewed canon must be explicit.
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Delete this chapter's canon nodes and edges first, in the same transaction",
    )
    parser.add_argument(
        "--book",
        type=Path,
        default=DEFAULT_BOOK,
        help="book definition YAML: id prefix, title, and whether an unkeyed "
             "name is global to the book or to its chapter",
    )
    parser.add_argument(
        "--gazetteer", type=Path, default=None,
        help="name index. Defaults to whatever the --book names, which "
             "for a book with none means filtering by name shape instead.",
    )
    parser.add_argument(
        "--location-subtypes",
        type=Path,
        default=LOCATION_SUBTYPE_SEED,
        help=(
            "Hand-authored label seed: REGION/SETTLEMENT/WILD, and the items that "
            "wear :Artifact. SITE and AREA are derived and are not in it."
        ),
    )
    parser.add_argument(
        "--runs-dir",
        type=Path,
        default=DEFAULT_RUNS_DIR,
        help="Where to write <slug>.json, the run artifact the verifier reads",
    )
    parser.add_argument(
        "--corpus",
        default="ddb",
        help="Where to read the chapter's own text for the spine",
    )
    parser.add_argument(
        "--splitter",
        default=DEFAULT_SPLITTER,
        choices=("depth", "key"),
        help=(
            "How to cut the chapter into :Section nodes. Defaults to the "
            "document-general splitter, NOT whichever one the extraction ran under "
            "-- see DEFAULT_SPLITTER."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Plan and print every drop count; touch neither Neo4j nor the run artifact",
    )
    # Must stay off by default: it discards the proposed set before human review
    # and fools the loop's node-count goal.
    parser.add_argument(
        "--accepted-only",
        action="store_true",
        help="Write only derived (accepted) edges and the nodes they need. Off by default.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()

    document = json.loads(args.artifact.read_text())
    nodes, edges, extraction_run = parse_artifact(document)

    # The caller's slug wins over the extractor's; the difference is printed.
    artifact_slugs = {n.chapter_slug for n in nodes if n.chapter_slug} - {args.chapter}
    if artifact_slugs:
        print(
            f"  note: artifact says chapter_slug={', '.join(sorted(artifact_slugs))!r}; "
            f"writing as {args.chapter!r} (the requested slug wins)"
        )

    failed = extraction_run.get("failed")
    if failed != 0:
        print(
            "  !! the extraction artifact does not record a complete run "
            f"(run.failed={failed!r}) -- the verifier's check 6 will FAIL for this chapter !!"
        )

    book = load_book(args.book)
    # None means "filter by name shape", not "drop everything".
    gazetteer_path = args.gazetteer or (Path(book.gazetteer) if book.gazetteer else None)
    gazetteer = load_gazetteer(gazetteer_path) if gazetteer_path else None
    print(
        f"  gazetteer: {len(gazetteer)} entries from {gazetteer_path}"
        if gazetteer_path
        else "  gazetteer: none for this book -- filtering candidates by name shape"
    )

    subtypes = load_location_subtypes(args.location_subtypes)
    print(f"  location subtypes: {len(subtypes)} authored from {args.location_subtypes}")

    # One hand-authored seed for every authored label, so they can't drift apart.
    artifacts = load_artifacts(args.location_subtypes)
    print(f"  artifacts: {len(artifacts)} authored from {args.location_subtypes}")

    authored_aliases = load_aliases(args.location_subtypes)
    print(
        f"  aliases: {len(authored_aliases)} authored spellings from "
        f"{args.location_subtypes} (the scan looks for every one of them)"
    )

    chapter_place = chapter_place_of_run(extraction_run)
    print(f"  chapter place: {chapter_place!r} (parent of this chapter's top-level areas)")

    write_nodes, write_edges, report = plan_write(
        nodes,
        edges,
        gazetteer,
        args.chapter,
        chapter_place=chapter_place,
        subtypes=subtypes,
        artifacts=artifacts,
        # The id prefix doubles as the harvest directory name (`data/ddb/cos`).
        keyed_headings=keyed_headings_of(
            args.chapter, args.corpus, args.splitter, book_slug=book.prefix
        ),
        book_names=book_names_of(
            args.corpus,
            book_slug=book.prefix,
            structural_seed=book.structural_headings,
        ),
        cross_references=chapter_places_of(args.corpus, book_slug=book.prefix),
        scheme=scheme_for(args.chapter, args.corpus, book_slug=book.prefix),
        book=book,
    )
    print(format_report(report))

    if args.accepted_only:
        planned_nodes, planned_edges = len(write_nodes), len(write_edges)
        write_nodes, write_edges = restrict_to_accepted(write_nodes, write_edges)
        print(
            "  --accepted-only: dropped "
            f"{planned_edges - len(write_edges)} proposed edges and "
            f"{planned_nodes - len(write_nodes)} nodes left with nothing attached; "
            f"{len(write_nodes)} nodes and {len(write_edges)} edges remain"
        )

    if not write_nodes:
        print("  refusing to write: no node survived the filters", file=sys.stderr)
        sys.exit(1)

    chapter, chapter_index, sections = load_spine_sections(
        args.chapter, args.corpus, args.splitter, book_slug=book.prefix
    )
    spine = build_spine(
        chapter_slug=args.chapter,
        chapter=chapter,
        chapter_index=chapter_index,
        sections=sections,
        nodes=write_nodes,
        book=book,
    )
    print(
        f"  spine: chapter {chapter_index} of the {args.corpus} corpus, "
        f"{len(spine.sections)} sections [{args.splitter} splitter], "
        f"{len(spine.describes)} describing a place"
    )

    # From written nodes, so a dropped entity can't bring an authored alias along.
    canonical = {n.id: n.name for n in write_nodes}
    aliases = plan_aliases(canonical.items(), authored_aliases)
    extra = [a for a in aliases if a.name != canonical[a.entity_id]]
    print(
        f"  aliases: {len(aliases)} surface forms over {len(write_nodes)} nodes "
        f"({len(extra)} authored, the rest each node's own name). "
        "Every extra spelling is a hand-written claim -- read them:"
    )
    for alias in extra:
        print(f"    - {alias.name!r} -> {canonical[alias.entity_id]!r} ({alias.entity_id})")

    if args.dry_run:
        print("  --dry-run: nothing written (the mention scan runs inside the write)")
        return

    with neo4j_session() as session:
        ensure_schema(session)
        try:
            summary = write_chapter(
                session,
                args.chapter,
                write_nodes,
                write_edges,
                spine,
                aliases,
                replace=args.replace,
            )
        except ChapterAlreadyWritten as exc:
            print(f"  {exc}", file=sys.stderr)
            sys.exit(1)
        except CampaignDataAttached as exc:
            print(f"  {exc}", file=sys.stderr)
            sys.exit(1)

    if summary["deleted_nodes"] or summary["deleted_edges"]:
        print(
            f"  replaced: deleted {summary['deleted_nodes']} nodes "
            f"and {summary['deleted_edges']} edges"
        )
    print(f"  wrote {summary['nodes']} nodes and {summary['edges']} edges to {args.chapter}")
    print(format_mentions(summary))
    print(format_co_occurrence(summary))

    args.runs_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.runs_dir / f"{args.chapter}.json"
    out_path.write_text(
        json.dumps(
            run_artifact(
                chapter_slug=args.chapter,
                source=args.artifact,
                extraction_run=extraction_run,
                candidate_nodes=document.get("nodes", []),
                candidate_edges=document.get("edges", []),
                report=report,
                nodes=write_nodes,
                edges=write_edges,
                replaced=summary,
                accepted_only=args.accepted_only,
            ),
            indent=2,
        )
    )
    print(f"  wrote {out_path}")


if __name__ == "__main__":
    main()
