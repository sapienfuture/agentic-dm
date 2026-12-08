"""Dataclasses passed between canon pipeline stages."""

from dataclasses import dataclass


@dataclass
class PageImage:
    """One rendered or extracted page image from a source PDF."""

    page_number: int  # 1-indexed
    image_bytes: bytes
    ext: str  # "png", "jpeg", or "jpg" -- the only formats the vision API accepts
    width: int
    height: int
    sha256: str


@dataclass
class PageTranscript:
    """Markdown transcription of a single page."""

    page_number: int
    markdown: str
    image_sha256: str
    model: str
    status: str = "ok"  # "ok" | "failed"
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Chapter:
    """A run of consecutive pages under one chapter heading."""

    slug: str
    title: str
    start_page: int
    end_page: int
    markdown: str


@dataclass
class Section:
    """One section of a chapter, with its chapter provenance (see `sections.split_sections`)."""

    chapter_slug: str
    chapter_title: str
    heading: str
    index: int
    markdown: str
    # Heading level, or 0 for unknown (preamble, `key` splitter). `structure.py`
    # derives containment from nesting, so an unvouched depth is absent, not guessed.
    depth: int = 0
    # The index of the nearest enclosing section, or -1. Depth 0 never has one.
    parent_index: int = -1


@dataclass
class ExtractionUnit:
    """One section, sized to fit a single extraction pass."""

    chapter_slug: str
    chapter_title: str
    heading: str
    section_index: int
    markdown: str
    token_count: int


@dataclass
class CandidateNode:
    """A proposed canon entity, identified by name -- ids are minted in stage 2b."""

    name: str
    entity_type: str
    description: str = ""
    layer: str = ""
    chapter_slug: str = ""
    section_heading: str = ""
    # The unique key: headings repeat within a chapter (several "Treasure" sections).
    section_index: int = -1
    # Distinct extraction samples that produced this (`backend.canon.consensus`);
    # 0 means never voted on (single-sample run, or derived from structure).
    votes: int = 0


@dataclass
class CandidateEdge:
    """A proposed relationship between two candidate nodes, by name."""

    source_name: str
    target_name: str
    rel_type: str
    evidence: str = ""
    layer: str = ""
    chapter_slug: str = ""
    section_heading: str = ""
    section_index: int = -1
    # See CandidateNode.votes; a derived structural edge keeps 0.
    votes: int = 0


@dataclass
class GradeReport:
    """Recall against a golden subset, plus what to look at by hand.

    No precision: the golden set is not exhaustive, so scoring unmatched candidates
    would punish thoroughness. `node_ceiling` / `edge_ceiling` are the key graded
    against itself, the best recall achievable, so no bar is set above it.
    """

    node_recall: float
    edge_recall: float
    node_recall_unambiguous: float
    edge_recall_unambiguous: float
    node_ceiling: float
    edge_ceiling: float
    missing_nodes: list[str]
    missing_edges: list[str]
    unmatched_nodes: list[str]
    unmatched_edges: list[str]
    collisions: list[str]
    edge_collisions: list[str]
