"""What a model may ask the graph for. Named tools, not free Cypher.

Each is a fixed, deterministic query over a session that cannot write, so these
invariants hold by construction:

  read-only   every call goes through `read_only_session` (exposes `run` only).
  status      every edge carries `accepted` or `proposed`; a guess never looks
              like a fact.
  plane       every query filters `plane`, so canon and campaign never blur.
  bounded     every tool takes a limit and reports what it cut.

`EDGES` and `MENTIONS` are the lookup's own queries, so direction and status agree.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.canon.aliases import normalize
from backend.canon.lookup import CANON_PLANE, EDGES, MENTIONS, type_labels
from backend.canon.retrieval import BY_ALIAS, book_prefix
from backend.core.database import read_only_session

#: What one call may return; a model reads the first few rows of a long list.
DEFAULT_LIMIT = 12


@dataclass(frozen=True)
class Result:
    """What a tool found, and what it did not return.

    `cut` is kept apart from `rows` so a truncated list never reads as complete.
    """

    rows: tuple[dict, ...]
    cut: int = 0

    @property
    def as_dict(self) -> dict:
        return {"rows": list(self.rows), "cut": self.cut}


def _bounded(rows: list[dict], limit: int) -> Result:
    return Result(tuple(rows[:limit]), max(0, len(rows) - limit))


def resolve(name: str, plane: str = CANON_PLANE,
            book: str | None = None) -> Result:
    """Which entities answer to a name. Several is a legitimate answer.

    The alias path only, never a fuzzy match: ambiguity travels to the caller
    (two rows means two entities), and a short name needs a recorded alias.
    """
    with read_only_session() as session:
        found = [
            dict(record)
            for record in session.run(
                BY_ALIAS,
                # `campaign_prefix: None` deliberately: these tools read canon only.
                {
                    "normalized": normalize(name),
                    "plane": plane,
                    # Scoped to the session's book, so no cross-book entity
                    # reaches the subgraph.
                    "books": None if book is None else [book_prefix(book)],
                    "campaign_prefix": None,
                },
            )
        ]
    # `BY_ALIAS` returns names as well as ids, both needed for the subgraph;
    # `type_labels` gives NPC/LOCATION rather than the raw label set.
    rows = [
        {
            "entity_id": row["id"],
            "name": row["name"],
            "labels": type_labels(row["labels"]),
            "status": row["node_status"],
        }
        for row in found
    ]
    return Result(tuple(rows))


def expand(entity_id: str, limit: int = DEFAULT_LIMIT,
           plane: str = CANON_PLANE, book: str | None = None) -> Result:
    """The relationships of one entity, in the direction the graph stores them.

    Both directions, with `direction` so the arrow is written the right way.
    Accepted first, then proposed, so a truncated list shows facts before guesses.
    """
    if book and not entity_id.startswith(book_prefix(book)):
        return Result(())
    with read_only_session() as session:
        rows = [
            dict(record)
            for record in session.run(EDGES, {"ids": [entity_id], "plane": plane})
        ]
    if book:
        # Kept inside the session's book (filtered here, since `EDGES` is the
        # lookup's), so an edge's far end cannot pull another book into the subgraph.
        rows = [r for r in rows if str(r.get("other_id", "")).startswith(book_prefix(book))]
    rows.sort(key=lambda r: (r.get("status") != "accepted", str(r.get("other"))))
    return _bounded(rows, limit)


def passages(entity_id: str, limit: int = DEFAULT_LIMIT,
             plane: str = CANON_PLANE, book: str | None = None) -> Result:
    """Where in the book an entity is named, loudest section first.

    Locations only, not text: retrieval already sends the prose, which is most
    of a turn's input.
    """
    with read_only_session() as session:
        found = [
            dict(record)
            for record in session.run(
                MENTIONS,
                {"ids": [entity_id], "plane": plane, "book_slug": book},
            )
        ]
    rows = [
        {
            # The section's own id, never rebuilt from a hard-coded book slug.
            "section_id": row["section_id"],
            "chapter": row["chapter"],
            "section": row["section"],
            "occurrences": row["occurrences"],
            "aliases": row["aliases"],
        }
        for row in found
    ]
    rows.sort(key=lambda r: (-(r["occurrences"] or 0), r["section_id"]))
    return _bounded(rows, limit)


#: What the model is offered, in the OpenAI tool API shape. Descriptions say when
#: to reach for each tool, written for the caller.
SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "resolve",
            "description": (
                "Find the canon entities a name refers to. Use when the "
                "conversation mentions something by name that is not already "
                "listed under IN THIS CONVERSATION. May return several "
                "entities for one name; that ambiguity is real."
            ),
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "expand",
            "description": (
                "List an entity's relationships. Use for questions about who "
                "serves, owns, opposes or is related to whom. Edges marked "
                "proposed are extractor guesses and about a third are wrong."
            ),
            "parameters": {
                "type": "object",
                "properties": {"entity_id": {"type": "string"}},
                "required": ["entity_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "passages",
            "description": (
                "List where in the book an entity is named, loudest first. Use "
                "to find which section to read; it returns locations, not text."
            ),
            "parameters": {
                "type": "object",
                "properties": {"entity_id": {"type": "string"}},
                "required": ["entity_id"],
            },
        },
    },
]

TOOLS = {"resolve": resolve, "expand": expand, "passages": passages}


def call(name: str, arguments: dict, book: str | None = None) -> Result:
    """Run one tool by name. An unknown name is an error, never a no-op.

    `book` is the session's, applied after the model's arguments, so a call cannot
    reach into another book. An unknown tool raises rather than returning empty,
    which would read as "the graph holds nothing".
    """
    tool = TOOLS.get(name)
    if tool is None:
        raise KeyError(f"no such tool {name!r}; offered: {sorted(TOOLS)}")
    return tool(**{**arguments, "book": book}) if book else tool(**arguments)
