"""Load hand-authored canon YAML into Neo4j.

Seeds live here, not under the gitignored data/, because a seed is reviewed source
and doubles as the golden set stage 2's extractor is graded against.
"""

from collections import Counter
from pathlib import Path

import yaml

from backend.canon.assembler import slugify
from backend.graph.schema import (
    DERIVED_LOCATION_SUBTYPES,
    LAYER_MAP,
    EntityType,
    LocationSubtype,
    RelationshipType,
)

SEED_DIR = Path(__file__).parent / "seeds"

#: The hand-authored half of the LOCATION hierarchy (`data/` holds the copyrighted corpus).
LOCATION_SUBTYPE_SEED = SEED_DIR / "location-subtypes.yaml"

#: Headings that name no thing (`Treasure`, `Light`); the write path otherwise
#: admits anything the book heads.
STRUCTURAL_HEADING_SEED = SEED_DIR / "structural-headings.yaml"

# Grading metadata, stripped before writing: a marked entry is not stated in the
# seed's own chapter, so a run over that chapter must not be scored against it.
EXTRACTABLE_FROM = "extractable_from"
EXTRACTABLE_SOURCES = {"ch1", "ch2"}

# The chapter this seed's unmarked entries are expected to come from.
DEFAULT_SOURCE = "ch3"

_GRADING_KEYS = {EXTRACTABLE_FROM}
RESERVED_EDGE_KEYS = {"source", "target", "type"} | _GRADING_KEYS


def validate_seed(data: dict) -> list[str]:
    """Return human-readable problems with a seed document. Empty means valid."""
    problems: list[str] = []
    known_types = {r.value for r in RelationshipType}
    known_entity_types = {t.value for t in EntityType}
    ids = {n.get("id") for n in data.get("nodes", [])}

    id_counts = Counter(n.get("id") for n in data.get("nodes", []))
    for dup_id, count in id_counts.items():
        if dup_id is not None and count > 1:
            problems.append(f"duplicate node id {dup_id!r} declared {count} times")

    for node in data.get("nodes", []):
        for field in ("id", "name", "entity_type"):
            if not node.get(field):
                problems.append(f"node missing {field}: {node}")
        entity_type = node.get("entity_type")
        if entity_type is not None and entity_type not in known_entity_types:
            problems.append(f"unknown entity_type {entity_type!r} in {node}")

    for e in data.get("edges", []):
        if e.get("type") not in known_types:
            problems.append(f"unknown relationship type {e.get('type')!r} in {e}")
        for end in ("source", "target"):
            if e.get(end) not in ids:
                problems.append(f"edge {end} not declared as a node: {e.get(end)!r}")

    for entry in [*data.get("nodes", []), *data.get("edges", [])]:
        marker = entry.get(EXTRACTABLE_FROM)
        if marker is not None and marker not in EXTRACTABLE_SOURCES:
            problems.append(
                f"unknown {EXTRACTABLE_FROM} {marker!r} "
                f"(expected one of {sorted(EXTRACTABLE_SOURCES)}) in {entry}"
            )

    return problems


def validate_location_subtypes(data: dict) -> list[str]:
    """Return human-readable problems with a location-subtype seed.

    Each refusal catches a failure that would be silent in the graph. SITE and
    AREA are refused because the key convention derives them and this file wins ties.
    """
    problems: list[str] = []
    known = {s.value for s in LocationSubtype}
    claimed: dict[str, str] = {}

    for entry in data.get("locations", []):
        name = entry.get("name")
        subtype = entry.get("subtype")
        if not name:
            problems.append(f"location missing name: {entry}")
        if not subtype:
            problems.append(f"location missing subtype: {entry}")
        elif subtype not in known:
            problems.append(f"unknown subtype {subtype!r} in {entry}")
        elif LocationSubtype(subtype) in DERIVED_LOCATION_SUBTYPES:
            problems.append(
                f"subtype {subtype!r} is derived from the book's key convention "
                f"and must not be hand-authored: {entry}"
            )

        for spelling in [name, *entry.get("aliases", [])]:
            if not spelling:
                continue
            slug = slugify(spelling)
            if not slug:
                problems.append(f"name {spelling!r} slugifies to nothing: {entry}")
                continue
            if slug in claimed and claimed[slug] != subtype:
                problems.append(
                    f"{slug!r} is claimed by two entries, as {claimed[slug]!r} and {subtype!r}"
                )
            claimed[slug] = subtype

    return problems


def load_location_subtypes(path: str | Path = LOCATION_SUBTYPE_SEED) -> dict[str, LocationSubtype]:
    """The authored rungs, keyed on the slug of every spelling that reaches one.

    Slugs so apostrophe variants match. Touches no database: `plan_write` is pure,
    so its caller reads the file and hands it in.
    """
    data = yaml.safe_load(Path(path).read_text()) or {}
    problems = validate_location_subtypes(data)
    if problems:
        raise ValueError("invalid location-subtype seed:\n  " + "\n  ".join(problems))

    subtypes: dict[str, LocationSubtype] = {}
    for entry in data.get("locations", []):
        subtype = LocationSubtype(entry["subtype"])
        for spelling in [entry["name"], *entry.get("aliases", [])]:
            subtypes[slugify(spelling)] = subtype
    return subtypes


def load_artifacts(path: str | Path = LOCATION_SUBTYPE_SEED) -> frozenset[str]:
    """The slugs of the items that wear `:Artifact`, from the same seed as the rungs.

    Matched EXACTLY, never by substring: a plain `Holy Symbol` must not become the
    Holy Symbol of Ravenkind. Only an empty slug is refused; duplicates are harmless.
    """
    data = yaml.safe_load(Path(path).read_text()) or {}

    slugs: set[str] = set()
    problems: list[str] = []
    for name in data.get("artifacts") or []:
        slug = slugify(name) if name else ""
        if not slug:
            problems.append(f"artifact name {name!r} slugifies to nothing")
            continue
        slugs.add(slug)

    if problems:
        raise ValueError("invalid artifact seed:\n  " + "\n  ".join(problems))
    return frozenset(slugs)


def validate_aliases(data: dict) -> list[str]:
    """Return human-readable problems with the alias block.

    Each refusal catches a failure that would be silent in the graph. Two entries
    reaching one slug conflict only if their spelling sets differ.
    """
    problems: list[str] = []
    claimed: dict[str, frozenset[str]] = {}

    for entry in data.get("aliases", []):
        name = entry.get("name")
        spellings = entry.get("aliases") or []
        if not name:
            problems.append(f"alias entry missing name: {entry}")
            continue
        if not spellings:
            problems.append(f"alias entry for {name!r} records no spellings: {entry}")
        for spelling in spellings:
            if not spelling or not slugify(spelling):
                problems.append(f"alias {spelling!r} slugifies to nothing: {entry}")

        forms = frozenset([name, *spellings])
        for key in [name, *spellings]:
            slug = slugify(key) if key else ""
            if not slug:
                problems.append(f"name {key!r} slugifies to nothing: {entry}")
                continue
            if slug in claimed and claimed[slug] != forms:
                problems.append(
                    f"{slug!r} is claimed by two alias entries, as "
                    f"{sorted(claimed[slug])} and {sorted(forms)}"
                )
            claimed[slug] = forms

    return problems


def load_aliases(path: str | Path = LOCATION_SUBTYPE_SEED) -> dict[str, tuple[str, ...]]:
    """The authored surface forms, keyed on the slug of the name and every alias.

    Keyed on every spelling because the node may have been minted under any of
    them; the value includes the canonical name for the same reason. No database.
    """
    data = yaml.safe_load(Path(path).read_text()) or {}
    problems = validate_aliases(data)
    if problems:
        raise ValueError("invalid alias seed:\n  " + "\n  ".join(problems))

    authored: dict[str, tuple[str, ...]] = {}
    for entry in data.get("aliases", []):
        forms = tuple(dict.fromkeys([entry["name"], *(entry.get("aliases") or [])]))
        for key in forms:
            authored[slugify(key)] = forms
    return authored


def extractable_subset(data: dict, source: str = DEFAULT_SOURCE) -> dict:
    """The nodes and edges an extraction run over `source` should be graded against.

    Strict per source (not cumulative) until a consumer needs otherwise. One exception:
    a kept edge's endpoints are kept whatever their marker, since an edge asserts both
    ends exist and `grade` cannot match an edge whose endpoint is missing.
    """
    if source == DEFAULT_SOURCE:
        keep = lambda entry: entry.get(EXTRACTABLE_FROM) is None  # noqa: E731
    else:
        keep = lambda entry: entry.get(EXTRACTABLE_FROM) == source  # noqa: E731

    edges = [e for e in data.get("edges", []) if keep(e)]
    needed = {n.get("id") for n in data.get("nodes", []) if keep(n)}
    needed.update(e.get(end) for e in edges for end in ("source", "target"))

    # Filtered rather than appended, so pulled-in endpoints keep seed order.
    return {
        "nodes": [n for n in data.get("nodes", []) if n.get("id") in needed],
        "edges": edges,
    }


def load_seed(path: str | Path, session) -> dict:
    """Load a seed into Neo4j, stamping canon provenance and edge layers; idempotent."""
    data = yaml.safe_load(Path(path).read_text())
    problems = validate_seed(data)
    if problems:
        raise ValueError("invalid seed:\n  " + "\n  ".join(problems))

    for node in data["nodes"]:
        props = {
            k: v
            for k, v in node.items()
            if k != "id" and k != "entity_type" and k not in _GRADING_KEYS
        }
        props.setdefault("plane", "canon")
        props.setdefault("source_book", "cos")
        # Browser caption; this path bypasses `WriteNode`, which normally sets it.
        if props.get("name"):
            props.setdefault("display_name", props["name"])
        # The type is a label, as `canon.writer` writes it. Coerced through the enum
        # because labels are interpolated into Cypher, not parameterized.
        raw_type = node.get("entity_type")
        label = f":{EntityType(raw_type).value}" if raw_type else ""
        session.run(
            f"MERGE (e:Entity {{id:$id}}) {f'SET e{label} ' if label else ''}SET e += $props",
            {"id": node["id"], "props": props},
        )

    for e in data["edges"]:
        rel = RelationshipType(e["type"])
        props = {k: v for k, v in e.items() if k not in RESERVED_EDGE_KEYS}
        layer = LAYER_MAP[rel]
        if layer is not None:
            props["layer"] = layer.value
        session.run(
            f"""
            MATCH (a:Entity {{id:$source}}), (b:Entity {{id:$target}})
            MERGE (a)-[r:{rel.value}]->(b)
            SET r += $props
            """,
            {"source": e["source"], "target": e["target"], "props": props},
        )

    return {"nodes": len(data["nodes"]), "edges": len(data["edges"])}


def load_structural_headings(
    path: str | Path = STRUCTURAL_HEADING_SEED,
) -> frozenset[str]:
    """Headings that are the book organising text, not the book naming a thing.

    Normalised with `aliases.normalize`, not slugified: these match candidate names,
    so punctuation is kept. Both seed groups merge into one set. No database.
    """
    from backend.canon.aliases import normalize

    data = yaml.safe_load(Path(path).read_text()) or {}
    headings: set[str] = set()
    problems: list[str] = []
    for group in ("apparatus", "features"):
        for name in data.get(group) or []:
            if not str(name).strip():
                problems.append(f"{group}: an empty heading refuses nothing")
                continue
            headings.add(normalize(str(name)))
    if problems:
        raise ValueError("invalid structural-heading seed: " + "; ".join(problems))
    return frozenset(headings)
