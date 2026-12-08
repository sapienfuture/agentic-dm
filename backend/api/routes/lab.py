"""The agent lab: one agent, exposed knobs, and what every call cost.

Separate from the app's chat: every knob is a request field and every response
carries cost and retrieval. Sessions live in process memory; a restart clearing
them is fine for a comparison tool.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from backend.agents import canon_context, generator
from backend.agents.dm_agent import DMAgent, DMResponse
from backend.api.routes.homebrew import dm_only
from backend.campaign.overlay import CampaignRetriever
from backend.canon import books
from backend.core import pricing
from backend.core.config import settings
from backend.model.chat import chat_client
from backend.model.front import pick_model

logger = logging.getLogger(__name__)

#: The assistant reads the whole book, so it can't be narrowed to what a table
#: was shown; telling a model to keep a secret has already leaked it.
_ASSISTANT_IS_THE_DMS = (
    "the assistant reads the whole book, so it answers the DM only. What your "
    "table has been shown is on the log and on the entity and scene pages."
)

router = APIRouter()

#: Conversations kept per process; well above a table, since eviction loses a thread.
_MAX_SESSIONS = 64

#: Per-process, per-session agents, oldest use first. Each browser mints its own
#: session id (a shared id once mixed readers' histories). Bounded by count with
#: LRU eviction rather than a timeout, so a returning reader keeps their thread.
_SESSIONS: OrderedDict[str, DMAgent] = OrderedDict()


async def _placed(client, subject: str, body: str, retrieval, model: str) -> str:
    """The model's read of which beat this comes after, or `""`.

    Never fails the generation; `suggest_anchor` remains the fallback.
    """
    from backend.agents import canon_context

    try:
        return await canon_context.place_it(
            client, subject=subject, body=body,
            shown=canon_context.sources(retrieval), model=model,
        )
    except Exception:  # noqa: BLE001 -- a better anchor is not worth a 500
        logger.exception("could not place the generation in the running order")
        return ""


def _remember(session_id: str, agent: DMAgent) -> DMAgent:
    """Store the agent as most-recently-used, evicting the coldest over the cap."""
    _SESSIONS[session_id] = agent
    _SESSIONS.move_to_end(session_id)
    while len(_SESSIONS) > _MAX_SESSIONS:
        evicted, _ = _SESSIONS.popitem(last=False)
        logger.info("evicted lab session %s (cap %d)", evicted, _MAX_SESSIONS)
    return agent


class Depth(BaseModel):
    """The context knobs, mirroring `canon_context.Depth`.

    Bounded, not trusted: an unbounded `passages` from a browser spends real money.
    """

    passages: int = Field(default=canon_context.Depth.passages, ge=0, le=20)
    max_edges: int = Field(default=12, ge=0, le=50)
    include_proposed: bool = True
    passage_width: Literal["sentence", "section"] = "section"

    def to_domain(self) -> canon_context.Depth:
        return canon_context.Depth(
            passages=self.passages,
            max_edges=self.max_edges,
            include_proposed=self.include_proposed,
            passage_width=self.passage_width,
        )


class ChatRequest(BaseModel):
    message: str
    session_id: str = "lab"
    model: str | None = None
    #: The one book this session runs (see `CanonRetriever`, which `CampaignRetriever` wraps).
    book: str = "cos"
    #: Campaign material alongside canon; None (default) means canon only.
    campaign: str | None = None
    depth: Depth = Field(default_factory=Depth)
    #: What the DM has open (section or entity id). A prior, not a filter: it only
    #: fills anchor slots the question left empty, and its passages are labelled
    #: `focus` so the bias is visible.
    focus: str = ""


class GenerateRequest(BaseModel):
    """A cold ask. `kind` must be in `generator.KINDS`, narrower than `expand`.

    Locations and lore are minted by a cluster then fleshed out, never asked bare.
    """

    kind: str  # validated against `generator.KINDS`, never repeated here
    subject: str
    book: str = "cos"
    campaign: str | None = None
    model: str | None = None
    depth: Depth = Field(default_factory=Depth)
    #: The draft being replaced and the one change wanted: both or neither.
    #: Retrieval re-runs on the same subject so a revision cites the same passages.
    previous: str = ""
    note: str = ""

    @field_validator("kind")
    @classmethod
    def _askable(cls, value: str) -> str:
        if value not in generator.KINDS:
            raise ValueError(
                f"unknown kind {value!r}; expected one of {sorted(generator.KINDS)}"
            )
        return value


@router.get("/config")
def config() -> dict:
    """Models on offer, their rates, how old those rates are, and what is loaded.

    `books` (which, titles, how much) is counted from the graph, never hard-coded,
    so it can't go stale.
    """
    return {
        "models": pricing.models(),
        "default_model": settings.model_dm,
        "kinds": list(generator.KINDS),
        "defaults": Depth().model_dump(),
        "books": _books_loaded(),
    }


def _books_loaded() -> list[dict]:
    """Every book in the graph, with its title and how much of it is here.

    Counted from the graph for the reason `config` gives.
    """
    from backend.core.database import read_only_session

    try:
        with read_only_session() as session:
            rows = [
                dict(record)
                for record in session.run(
                    """
                    MATCH (b:Book {plane:'canon'})
                    OPTIONAL MATCH (b)-[:HAS_CHAPTER]->(c:Chapter)
                    RETURN b.slug AS slug, b.display_name AS title,
                           count(c) AS chapters
                    ORDER BY chapters DESC
                    """
                )
            ]
    except Exception:  # noqa: BLE001 - a picker is not worth failing a page for
        logger.warning("could not list loaded books", exc_info=True)
        return []

    # Starter subjects come from each book's own seed; missing seed offers none.
    for row in rows:
        seed = books.SEEDS / f"{row['slug']}.yaml"
        try:
            row["examples"] = books.load(seed).examples if seed.exists() else {}
        except Exception:  # noqa: BLE001
            logger.warning("could not read examples for %s", row["slug"], exc_info=True)
            row["examples"] = {}
    return rows


@router.post("/chat")
async def chat(http: Request, request: ChatRequest) -> dict:
    """One grounded turn, with its cost and its retrieval laid open.

    DM only: retrieval reads the whole book, so this can't be narrowed to what a
    table was shown (see `homebrew.dm_only`).
    """
    dm_only(http, request.campaign or "", _ASSISTANT_IS_THE_DMS)
    # The DM's model; an old non-Claude name from the page falls back to the default.
    model = pick_model("dm", request.model)
    depth = request.depth.to_domain()
    agent = _agent_for(request.session_id, model, depth, request.book, request.campaign)
    # Set per turn, not per session, so focus follows the DM as they click around.
    agent.focus = request.focus

    try:
        result: DMResponse = await agent.process_message(
            user_input=request.message,
            use_canon=True,
        )
    except Exception as exc:  # noqa: BLE001 - surfaced to the lab, not swallowed
        logger.exception("lab chat failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    _save_memory(agent, request.session_id, request.book, request.campaign)

    return {
        "message": result.message,
        "sources": result.sources,
        "usage": result.usage,
        "cost": result.cost,
        "retrieval": result.retrieval,
        "subgraph": _with_provenance(result.subgraph),
        # Explicit allowlist: anything added to `DMResponse` must be added here too.
        "generations": result.generations,
        # Shown, never only logged: a failed citation or roll check, and the DM's rolls.
        "checks": result.checks,
        "tool_results": result.tool_results,
        "model": model,
    }


@router.post("/generate")
async def generate(http: Request, request: GenerateRequest) -> dict:
    """A quest, NPC or monster, with canon and invention kept apart."""
    dm_only(http, request.campaign or "", _ASSISTANT_IS_THE_DMS)
    model = request.model or settings.model_helper
    depth = request.depth.to_domain()

    # A fresh agent every time: generation has no conversation to leak in.
    agent = DMAgent(
        model=model,
        depth=depth,
        canon=CampaignRetriever(
            limit=depth.passages,
            passage_width=depth.passage_width,
            book=request.book,
            campaign=request.campaign,
        ),
    )
    retrieval = agent._retrieve_canon(request.subject)

    try:
        result = await generator.generate(
            chat_client(),
            kind=request.kind,
            subject=request.subject,
            retrieval=retrieval,
            depth=depth,
            model=model,
            previous=request.previous,
            note=request.note,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("lab generate failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    # Same placement as the chat card: `place_it` refines `suggest_anchor`, which
    # is often wrong (it files a journey where the party arrives).
    anchor, chapters = canon_context.suggest_anchor(retrieval)
    anchor = await _placed(chat_client(), request.subject,
                           str(result.as_dict().get("body") or ""),
                           retrieval, model) or anchor
    return result.as_dict() | {
        "model": model,
        "anchor": anchor,
        "relevant_chapters": list(chapters),
    }


class FindElementsRequest(BaseModel):
    """A draft the DM wants the cast of."""

    body: str
    subject: str
    #: What the material is, for containment checks; empty refuses nothing.
    kind: str = ""
    book: str = "cos"
    campaign: str | None = None
    model: str | None = None
    depth: Depth = Field(default_factory=Depth)


@router.post("/find-elements")
async def find_elements(http: Request, request: FindElementsRequest) -> dict:
    """Ask a draft what things it contains, on demand.

    Reruns `annotate` over the body as edited, for when the write-time pass found
    nothing (common when a scene uses existing people). Writes nothing: results
    feed the card's review.
    """
    dm_only(http, request.campaign or "", _ASSISTANT_IS_THE_DMS)
    model = request.model or settings.model_helper
    depth = request.depth.to_domain()
    if not request.body.strip():
        return {"elements": [], "edges": [], "dropped": {}}

    agent = DMAgent(
        model=model,
        depth=depth,
        canon=CampaignRetriever(
            limit=depth.passages,
            passage_width=depth.passage_width,
            book=request.book,
            campaign=request.campaign,
        ),
    )
    retrieval = agent._retrieve_canon(request.subject)
    elements, edges, dropped, error = await generator.annotate(
        chat_client(),
        body=request.body,
        retrieval=retrieval,
        depth=depth,
        model=model,
        subject=request.subject,
        kind=request.kind,
    )
    if error:
        raise HTTPException(status_code=502, detail=f"could not read the cast: {error}")
    return {
        "elements": [dict(e) for e in elements],
        "edges": [dict(x) for x in edges],
        # Kinds the graph won't mint are counted, never silently dropped.
        "dropped": dropped,
    }


@router.post("/reset")
def reset(http: Request, session_id: str = "lab") -> dict:
    """Drop a session's history. The knobs are per-request, so nothing else.

    DM only (campaign-less `dm_only`): otherwise any token could erase any
    guessed session's stored memory.
    """
    dm_only(http, "", "resetting a lab session is your DM's to do")
    _SESSIONS.pop(session_id, None)
    # Forget the stored copy too, or the next question restores it.
    from backend.campaign import memory
    from backend.core.database import neo4j_session

    try:
        with neo4j_session() as session:
            session.execute_write(
                lambda tx: memory.forget(tx, session_id=session_id))
    except Exception:  # noqa: BLE001
        logger.exception("could not forget session memory for %s", session_id)
    return {"ok": True, "session_id": session_id}


#: Which nodes are canon and which the book doesn't name. Read here because the
#: subgraph's builders can't know it, and a default of "named" would be wrong.
_PROVENANCE = """
MATCH (e:Entity) WHERE e.id IN $ids
RETURN collect(CASE WHEN e.plane = 'canon' THEN e.id END) AS canon,
       collect(CASE WHEN e.named_by_book = false THEN e.id END) AS unnamed
"""


def _with_provenance(subgraph: dict | None) -> dict | None:
    """Mark the subgraph's nodes the book does not name.

    Only canon nodes get `named_by_book`; campaign nodes (the DM's inventions)
    get no field, and the frontend badges only an explicit `false`. A canon id
    the graph can't find is left unmarked.
    """
    if not subgraph or not subgraph.get("nodes"):
        return subgraph
    from backend.core.database import read_only_session

    ids = [n["id"] for n in subgraph["nodes"] if n.get("id")]
    try:
        with read_only_session() as session:
            row = session.run(_PROVENANCE, {"ids": ids}).single()
            canon = {i for i in (row["canon"] or []) if i}
            unnamed = {i for i in (row["unnamed"] or []) if i}
    except Exception:  # noqa: BLE001 -- a panel decoration is not worth a 500
        logger.exception("could not read provenance for the subgraph")
        return subgraph
    for node in subgraph["nodes"]:
        if node.get("id") in canon:
            node["named_by_book"] = node["id"] not in unnamed
    return subgraph


def _agent_for(
    session_id: str,
    model: str,
    depth: canon_context.Depth,
    book: str = "cos",
    campaign: str | None = None,
) -> DMAgent:
    """The session's agent, rebuilt when a knob it was built with has changed.

    Model and depth are fixed at construction. Conversation and subgraph carry
    across (the subgraph is the memory), so switching model keeps the thread.
    """
    existing = _SESSIONS.get(session_id)
    # A book or campaign change is a world change: no carrying entities across.
    same_book = existing is not None and (
        existing.canon.book == book and existing.canon.campaign == campaign
    )
    if existing is not None and same_book and existing.model == model and existing.depth == depth:
        # A read is a use, for LRU.
        _SESSIONS.move_to_end(session_id)
        return existing

    rebuilt = DMAgent(
        model=model,
        depth=depth,
        canon=CampaignRetriever(
            limit=depth.passages,
            passage_width=depth.passage_width,
            book=book,
            campaign=campaign,
        ),
    )
    # A new book/campaign starts a new thread, to stop cross-book bleed.
    if existing is not None and same_book:
        rebuilt.conversation = existing.conversation
        rebuilt.subgraph = existing.subgraph
    elif existing is None:
        # Unknown session (restart, deploy, eviction): restore stored memory. Only
        # here, never over a live agent's newer subgraph.
        _restore_memory(rebuilt, session_id, book, campaign)
    return _remember(session_id, rebuilt)


def _save_memory(agent: DMAgent, session_id: str, book: str,
                 campaign: str | None) -> None:
    """Write what the turn left the conversation knowing.

    After the answer; a memory-store failure is logged, never a 500.
    """
    from datetime import UTC, datetime

    from backend.campaign import memory
    from backend.core.database import neo4j_session

    try:
        with neo4j_session() as session:
            session.execute_write(lambda tx: memory.save(
                tx, session_id=session_id, book=book, campaign=campaign,
                snapshot=agent.subgraph.snapshot(),
                updated_at=datetime.now(UTC).isoformat(),
            ))
    except Exception:  # noqa: BLE001 -- an answer already given is not worth a 500
        logger.exception("could not save session memory for %s", session_id)


def _restore_memory(agent: DMAgent, session_id: str, book: str,
                    campaign: str | None) -> None:
    """Give a fresh agent whatever the last process knew, if anything.

    Never fails a question: a store failure is logged and the session starts fresh.
    """
    from backend.agents.subgraph import Subgraph
    from backend.campaign import memory
    from backend.core.database import read_only_session

    try:
        with read_only_session() as session:
            payload = session.execute_read(
                lambda tx: memory.load(
                    tx, session_id=session_id, book=book, campaign=campaign)
            )
    except Exception:  # noqa: BLE001 -- a restored thread is not worth a 500
        logger.exception("could not restore session memory for %s", session_id)
        return
    if payload:
        agent.subgraph = Subgraph.restore(payload)
        logger.info("restored session %s: %d nodes", session_id,
                    len(agent.subgraph.nodes))
