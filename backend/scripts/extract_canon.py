#!/usr/bin/env python3
"""Extract canon candidates from a chapter and score them against the golden set.

Writes nothing to Neo4j: output is a candidate file plus a score. Paid: every unit
is a model call per layer per sample; try --limit or --report-structure first.
"""

import argparse
import asyncio
import json
import logging
import re
import sys
from dataclasses import asdict
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.canon.assembler import assemble_chapters
from backend.canon.cache import TranscriptCache
from backend.canon.consensus import Sample, consense, format_votes, vote_histograms
from backend.canon.constraints import enforce, format_report
from backend.canon.extract import (
    EXTRACTION_MODEL,
    EXTRACTION_SEED,
    CandidateExtractor,
    anchor_quests,
    merge_edges,
)
from backend.canon.grade import grade
from backend.canon.models import Chapter, Section
from backend.canon.page_extractor import PageExtractor
from backend.canon.sections import (
    EXTRACTION_BUDGET_TOKENS,
    SPLITTERS,
    split_chapter,
    units_from_sections,
)
from backend.canon.seed_loader import DEFAULT_SOURCE, EXTRACTABLE_FROM, SEED_DIR, extractable_subset
from backend.canon.structure import derive_structure, place_from_chapter_title, place_of_section
from backend.core.config import settings
from backend.graph.schema import Layer

DEFAULT_PDF = Path("data/cos.pdf")

CORPORA = ("ddb", "transcription")
DEFAULT_CORPUS = "ddb"

# D&D Beyond opens every chapter with exactly one H1.
_H1 = re.compile(r"^#\s+(?!#)(.+?)\s*$", re.MULTILINE)


def _known_sources(data: dict) -> list[str]:
    """Every `--grade` value this seed can answer: markers present, not merely valid."""
    markers = {
        entry.get(EXTRACTABLE_FROM)
        for entry in [*data.get("nodes", []), *data.get("edges", [])]
        if entry.get(EXTRACTABLE_FROM)
    }
    return sorted({DEFAULT_SOURCE, *markers})


def _gradeable_subset(data: dict, source: str) -> dict:
    """The golden subset for `source`, or an error naming what exists.

    An empty subset would score a meaningless perfect 1.00, so a bad --grade fails here.
    """
    subset = extractable_subset(data, source)
    if not subset["nodes"] and not subset["edges"]:
        available = ", ".join(_known_sources(data))
        raise ValueError(
            f"--grade {source!r} matches no golden entries in this seed. "
            f"Available sources: {available}"
        )
    return subset


def chapter_place(chapter: Chapter, sections: list[Section]) -> str | None:
    """The place a chapter is about, or None if it has no letter-keyed rooms.

    A title alone is not evidence: some chapters key sections to non-places.
    """
    if not any(place_of_section(s) for s in sections):
        return None
    return place_from_chapter_title(chapter.title)


def _load_ddb_chapters(root: Path, book_slug: str) -> list[Chapter]:
    """Read the harvested D&D Beyond cache: one markdown file per chapter.

    The manifest fixes book order. Titles come from each file's H1, not the
    manifest's "Ch. 3:" label, which `find_chapter` and `chapter_place` can't parse.
    """
    book = root / book_slug
    manifest = book / "manifest.json"
    if not manifest.exists():
        raise FileNotFoundError(
            f"no harvested corpus at {book}. Run "
            f"`uv run python -m backend.scripts.harvest_ddb` to build it, or pass "
            f"--corpus transcription."
        )

    chapters: list[Chapter] = []
    for entry in json.loads(manifest.read_text())["chapters"]:
        path = book / f"{entry['slug']}.md"
        if not path.exists():
            continue
        markdown = path.read_text()
        heading = _H1.search(markdown)
        chapters.append(
            Chapter(
                slug=entry["slug"],
                title=heading.group(1).strip() if heading else entry["title"],
                # DDB has no page numbers; nothing downstream reads them.
                start_page=0,
                end_page=0,
                markdown=markdown,
            )
        )
    return chapters


def _load_transcription_chapters(pdf_path: Path, book_slug: str) -> list[Chapter]:
    """Rebuild chapters from the transcript cache. No API calls: cache only.

    The PDF repeats every page, so pages group by image hash and `get_best` picks one.
    """
    cache = TranscriptCache(settings.canon_dir / book_slug)
    extractor = PageExtractor(pdf_path)
    try:
        pages_by_hash: dict[str, list[int]] = {}
        for page in extractor.extract(dedup=False):
            pages_by_hash.setdefault(page.sha256, []).append(page.page_number)

        transcripts = [
            t
            for sha256, numbers in pages_by_hash.items()
            if (t := cache.get_best(numbers, sha256)) is not None
        ]
    finally:
        extractor.close()
    return assemble_chapters(transcripts)


def load_chapters(
    corpus: str = DEFAULT_CORPUS,
    *,
    pdf_path: Path = DEFAULT_PDF,
    book_slug: str = "cos",
    ddb_root: Path | None = None,
) -> list[Chapter]:
    """Every chapter of the book. `ddb` is the default; `transcription` is the fallback."""
    if corpus == "ddb":
        return _load_ddb_chapters(ddb_root or settings.ddb_dir, book_slug)
    if corpus == "transcription":
        return _load_transcription_chapters(pdf_path, book_slug)
    raise ValueError(f"unknown corpus {corpus!r}; expected one of {CORPORA}")


def find_chapter(chapters: list[Chapter], needle: str) -> Chapter:
    """Find one chapter by case-insensitive title prefix."""
    hits = [c for c in chapters if c.title.lower().startswith(needle.lower())]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ValueError(
            f"no chapter matching {needle!r}. Available: "
            + ", ".join(c.title for c in chapters)
        )
    raise ValueError(
        f"{needle!r} is ambiguous: " + ", ".join(c.title for c in hits)
    )


async def run(
    chapter_title: str,
    grade_against: str | None,
    layers: list[Layer] | None,
    out_path: Path | None,
    limit: int | None = None,
    samples: int = 1,
    node_k: int = 1,
    edge_k: int = 1,
    reject_violations: bool = False,
    corpus: str = DEFAULT_CORPUS,
    splitter: str = "depth",
    concurrency: int = 6,
    book_slug: str = "cos",
) -> dict:
    # Validated before any paid call.
    golden: dict | None = None
    if grade_against:
        data = yaml.safe_load((SEED_DIR / "village-of-barovia.yaml").read_text())
        golden = _gradeable_subset(data, grade_against)

    chapter = find_chapter(load_chapters(corpus, book_slug=book_slug), chapter_title)
    split = split_chapter(chapter, splitter=splitter)
    sections = split.sections
    units = units_from_sections(sections)
    units_available = len(units)
    if limit is not None:
        units = units[:limit]
    print(f"{chapter.title} [{corpus} corpus, {splitter} splitter]: "
          f"{len(units)} of {units_available} units")
    if splitter == "depth":
        # Always printed: the derived depth is the splitter's one assumption.
        print(f"  area depth: h{split.area_depth}"
              f"{'' if split.depth_qualified else ' (NO DEPTH QUALIFIED -- deepest present)'}"
              f"; {split.before_refinement} sections before refinement, "
              f"{len(sections)} after, {split.subdivided} subdivided")
        if split.unsplittable:
            print(f"  !! {split.unsplittable} section(s) over the "
                  f"{EXTRACTION_BUDGET_TOKENS}-token budget with no deeper heading to "
                  "cut at -- left whole !!")

    # Distinct seeds: one seed would only vote on API nondeterminism.
    seeds = [EXTRACTION_SEED + i for i in range(samples)]
    calls_per_sample = len(units) * len(layers or list(Layer))
    total_calls = calls_per_sample * samples

    drawn: list[Sample] = []
    sample_failures: list[int] = []
    rejected_entity_types = 0
    model = EXTRACTION_MODEL
    temperature = 0.0
    for i, seed in enumerate(seeds):
        extractor = CandidateExtractor(seed=seed, concurrency=concurrency)
        s_nodes, s_edges, s_failed = await extractor.extract_units(units, layers=layers)
        sample_failures.append(s_failed)
        model, temperature = extractor.model, extractor.temperature
        # A sample with any failed call is dropped from the vote (it would make
        # candidates look rarer). A single sample is kept, flagged partial.
        votes = samples == 1 or s_failed == 0
        if samples > 1:
            if votes:
                print(
                    f"  sample {i + 1} (seed {seed}): "
                    f"{len(s_nodes)} nodes, {len(s_edges)} edges"
                )
            else:
                print(
                    f"  !! sample {i + 1} (seed {seed}): {s_failed} of {calls_per_sample} "
                    "calls FAILED -- excluded from the vote entirely !!"
                )
        if votes:
            drawn.append((s_nodes, s_edges))
            # Counted only for samples that vote.
            rejected_entity_types += extractor.rejected_entity_types
    failed = sum(sample_failures)

    if samples > 1:
        node_hist, edge_hist = vote_histograms(drawn)
        print(f"  nodes  by votes: {format_votes(node_hist)}")
        print(f"  edges  by votes: {format_votes(edge_hist)}")
        # Warned per side: node_k and edge_k are separate knobs.
        for label, k in (("node_k", node_k), ("edge_k", edge_k)):
            if k > len(drawn):
                print(
                    f"  !! {label}={k} over {len(drawn)} voting sample(s): no candidate "
                    f"can reach it, so an empty {label[:4]} set below means the threshold, "
                    "not the chapter !!"
                )
        nodes, edges = consense(drawn, node_k, edge_k)
    else:
        nodes, edges = drawn[0]

    print(f"  {len(nodes)} candidate nodes, {len(edges)} candidate edges")
    if failed:
        print(
            f"\n  !! {failed} of {total_calls} extraction calls FAILED -- "
            "results below are incomplete, not a low-quality passage !!\n"
        )
    if rejected_entity_types:
        print(f"  rejected {rejected_entity_types} nodes with an unknown entity_type")

    # Derived once, after the vote: deterministic, so never voted on (`votes` stays 0).
    structure = derive_structure(sections, nodes, chapter_place(chapter, sections))
    derived = structure.edges
    print(f"  {len(derived)} derived structural edges "
          f"({structure.depth_derived} CONTAINS from depth, "
          f"{structure.key_derived} from the key stem, "
          f"{structure.chapter_derived} from the chapter, "
          f"{structure.located_in} LOCATED_IN)")
    before_dedup = len(edges) + len(derived)
    edges = merge_edges(edges, derived)
    if before_dedup != len(edges):
        print(f"  merged {before_dedup - len(edges)} duplicate edges")

    # Chapter level, after all layers merge: a quest's anchor may come from another layer.
    nodes, edges, dropped_quests, dropped_edges = anchor_quests(nodes, edges)
    if dropped_quests:
        print(
            f"  dropped {dropped_quests} unanchored QUEST nodes "
            f"and {dropped_edges} edge(s) with them"
        )

    # Here for the same reason: every node exists by now. Reports by default.
    edges, constraints = enforce(nodes, edges, reject=reject_violations)
    print(format_report(constraints))
    if reject_violations and constraints.violations:
        print(f"  dropped {len(constraints.violations)} type-violating edges")

    # Provenance travels with the candidates: the artifact alone must show a partial run.
    run_meta = {
        "chapter": chapter.title,
        "corpus": corpus,
        "splitter": splitter,
        "area_depth": split.area_depth,
        "area_depth_qualified": split.depth_qualified,
        "sections_before_refinement": split.before_refinement,
        "sections_subdivided": split.subdivided,
        "sections_over_budget_unsplittable": split.unsplittable,
        "derived_from_depth": structure.depth_derived,
        "derived_from_key": structure.key_derived,
        "derived_from_chapter": structure.chapter_derived,
        "model": model,
        "temperature": temperature,
        "seed": EXTRACTION_SEED,
        "samples": samples,
        "seeds": seeds,
        "node_k": node_k,
        "edge_k": edge_k,
        "sample_failures": sample_failures,
        "samples_voting": len(drawn),
        "layers": [layer.value for layer in (layers or list(Layer))],
        "units": len(units),
        "units_available": units_available,
        "total_calls": total_calls,
        "failed": failed,
        "complete": failed == 0 and len(units) == units_available,
        # Shows whether violations were dropped or are still in the edge list.
        "reject_violations": reject_violations,
        "constraint_violations": len(constraints.violations),
        "constraint_unchecked": constraints.unchecked,
        # Evidence for whether an auto-repair pass is worth building.
        "constraint_reversals_would_pass": constraints.reversals_would_pass,
    }

    # Is THIS output truncated? With samples > 1 failed samples never voted, so the
    # output is clean unless none survived. Never clobber a good file with a bad one.
    output_truncated = failed > 0 if samples == 1 else not drawn

    if out_path:
        if output_truncated and out_path.exists():
            print(
                f"  NOT writing {out_path}: this run had failures and would "
                "clobber the last good output"
            )
        else:
            out_path.write_text(
                json.dumps(
                    {
                        "run": run_meta,
                        "nodes": [asdict(n) for n in nodes],
                        "edges": [asdict(e) for e in edges],
                    },
                    indent=2,
                )
            )
            print(f"  wrote {out_path}")

    summary: dict = {
        "nodes": len(nodes),
        "edges": len(edges),
        "units": len(units),
        "failed": failed,
        "samples": samples,
        "samples_voting": len(drawn),
        "node_k": node_k,
        "edge_k": edge_k,
        "rejected_entity_types": rejected_entity_types,
        "dropped_quests": dropped_quests,
        "dropped_edges": dropped_edges,
        "derived_edges": len(derived),
        "derived_from_depth": structure.depth_derived,
        "derived_from_key": structure.key_derived,
        "derived_from_chapter": structure.chapter_derived,
        "constraint_violations": len(constraints.violations),
        "constraint_unchecked": constraints.unchecked,
        "constraint_reversals_would_pass": constraints.reversals_would_pass,
    }

    if golden is not None:
        report = grade(nodes, edges, golden)
        # The ceiling (what the key admits at all) sits beside every score.
        print(
            f"\n  node recall: {report.node_recall:.2f} "
            f"(unambiguous: {report.node_recall_unambiguous:.2f}, "
            f"ceiling: {report.node_ceiling:.2f})"
        )
        print(
            f"  edge recall: {report.edge_recall:.2f} "
            f"(unambiguous: {report.edge_recall_unambiguous:.2f}, "
            f"ceiling: {report.edge_ceiling:.2f})"
        )
        if report.node_ceiling < 1.0 or report.edge_ceiling < 1.0:
            print(
                "  !! a ceiling below 1.00 is a defect in the GOLDEN SET, not the "
                "extractor: some entries are indistinguishable under the matcher"
            )
        if report.missing_nodes:
            print(f"  MISSING nodes ({len(report.missing_nodes)}): "
                  f"{', '.join(report.missing_nodes)}")
        if report.missing_edges:
            print(f"  MISSING edges ({len(report.missing_edges)}):")
            for m in report.missing_edges:
                print(f"    {m}")
        print(f"\n  unmatched candidate nodes ({len(report.unmatched_nodes)}) "
              "-- NOT scored, spot-check for fabrication:")
        for name in report.unmatched_nodes:
            print(f"    {name}")
        print(f"\n  unmatched candidate edges ({len(report.unmatched_edges)}) "
              "-- NOT scored, spot-check for fabrication:")
        for e in report.unmatched_edges:
            print(f"    {e}")
        if report.collisions:
            print(f"\n  NODE COLLISIONS ({len(report.collisions)}):")
            for c in report.collisions:
                print(f"    {c}")
        if report.edge_collisions:
            print(f"\n  EDGE COLLISIONS ({len(report.edge_collisions)}):")
            for c in report.edge_collisions:
                print(f"    {c}")
        summary["node_recall"] = report.node_recall
        summary["edge_recall"] = report.edge_recall
        summary["node_recall_unambiguous"] = report.node_recall_unambiguous
        summary["edge_recall_unambiguous"] = report.edge_recall_unambiguous
        summary["node_ceiling"] = report.node_ceiling
        summary["edge_ceiling"] = report.edge_ceiling

    return summary


def report_structure(chapters: list[Chapter], splitter: str = "depth") -> list[dict]:
    """What the splitter derives for every chapter, free, before a paid run.

    Area depth is derived per chapter, so one chapter proves nothing about the rest.
    """
    rows: list[dict] = []
    for chapter in chapters:
        split = split_chapter(chapter, splitter=splitter)
        keyed = sum(1 for s in split.sections if place_of_section(s))
        rows.append({
            "slug": chapter.slug,
            "title": chapter.title,
            "area_depth": split.area_depth,
            "qualified": split.depth_qualified,
            "before": split.before_refinement,
            "after": len(split.sections),
            "subdivided": split.subdivided,
            "unsplittable": split.unsplittable,
            "keyed_sections": keyed,
        })
    return rows


def print_structure_report(rows: list[dict]) -> None:
    print(f"{'chapter':34s} depth  before  after  split  stuck  keyed")
    for row in rows:
        depth = f"h{row['area_depth']}" + ("" if row["qualified"] else "!")
        print(
            f"{row['slug']:34s} {depth:>5s}  {row['before']:6d}  {row['after']:5d}  "
            f"{row['subdivided']:5d}  {row['unsplittable']:5d}  {row['keyed_sections']:5d}"
        )
    off = [r["slug"] for r in rows if r["area_depth"] != 3]
    stuck = sum(r["unsplittable"] for r in rows)
    print(f"\n  {len(rows)} chapters; {len(rows) - len(off)} derived h3")
    if off:
        print("  NOT h3: " + ", ".join(f"{r['slug']} (h{r['area_depth']})"
                                       for r in rows if r["area_depth"] != 3))
    print("  `!` marks a chapter where no depth qualified and the deepest was used.")
    print(f"  {stuck} section(s) over budget with no deeper heading to cut at.")


def build_parser() -> argparse.ArgumentParser:
    """Separate from `main` so tests can see the defaults without a paid run."""
    parser = argparse.ArgumentParser(description=__doc__)
    # Optional: --report-structure needs none.
    parser.add_argument("chapter", nargs="?",
                        help="Chapter title prefix, e.g. 'Chapter 3'")
    parser.add_argument("--grade", dest="grade_against", metavar="SOURCE",
                        help="Grade against the seed subset for this source, e.g. ch3")
    parser.add_argument("--layer", action="append", dest="layers",
                        choices=[layer.value for layer in Layer],
                        help="Restrict to one layer; repeatable")
    parser.add_argument("-o", "--out", type=Path, help="Write candidates as JSON")
    # Try a few units first: this is the path that spends money.
    parser.add_argument("--limit", type=int, metavar="N",
                        help="Process only the first N extraction units")
    # Default 1 keeps cost proportional to what was asked for.
    parser.add_argument("--samples", type=int, default=1, metavar="N",
                        help="Draw N extraction samples (seed EXTRACTION_SEED+i) and vote")
    # Default 1 keeps everything; not a recommended threshold.
    parser.add_argument("--node-k", type=int, default=1, metavar="K",
                        help="Keep nodes found in at least K samples (default 1: no filtering)")
    parser.add_argument("--edge-k", type=int, default=1, metavar="K",
                        help="Keep edges found in at least K samples (default 1: no filtering)")
    # Off by default: the domain/range table reports before it is trusted to filter.
    parser.add_argument("--reject-violations", action="store_true",
                        help="Drop edges violating RELATIONSHIP_DOMAIN_RANGE (default: report)")
    parser.add_argument(
        "--book-slug",
        default="cos",
        help="which harvested book under the corpus root, e.g. kftgv. "
             "Defaults to cos, which is what every run meant before the "
             "harvest held more than one book.",
    )
    parser.add_argument("--corpus", choices=CORPORA, default=DEFAULT_CORPUS,
                        help=f"Which corpus to read (default {DEFAULT_CORPUS})")
    # `key` is Curse of Strahd-specific; kept to separate corpus from splitter effects.
    parser.add_argument("--splitter", choices=SPLITTERS, default="depth",
                        help="How to cut chapters into sections (default depth)")
    # Raising it raises 429 risk; a call out of retries drops its whole sample.
    parser.add_argument("--concurrency", type=int, default=6,
                        help="In-flight extraction calls (default 6)")
    # Free: no model, no network.
    parser.add_argument("--report-structure", action="store_true",
                        help="Print the derived area depth and section counts for every "
                             "chapter, then exit without extracting")
    return parser


def main() -> None:
    # The only handler in this chain; extract.py logs swallowed exceptions.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    parser = build_parser()
    args = parser.parse_args()

    if args.report_structure:
        print_structure_report(report_structure(load_chapters(args.corpus), args.splitter))
        sys.exit(0)

    if not args.chapter:
        parser.error("a chapter is required unless --report-structure is given")
    if args.samples < 1:
        parser.error("--samples must be at least 1")
    if args.node_k < 1 or args.edge_k < 1:
        parser.error("--node-k and --edge-k must be at least 1")

    layers = [Layer(v) for v in args.layers] if args.layers else None
    try:
        summary = asyncio.run(
            run(
                args.chapter, args.grade_against, layers, args.out, args.limit,
                samples=args.samples, node_k=args.node_k, edge_k=args.edge_k,
                reject_violations=args.reject_violations,
                corpus=args.corpus, splitter=args.splitter,
                concurrency=args.concurrency, book_slug=args.book_slug,
            )
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)

    sys.exit(1 if summary["failed"] else 0)


if __name__ == "__main__":
    main()
