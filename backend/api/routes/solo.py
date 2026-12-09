"""Solo play: a session, a turn, a tray roll, the log, and the player's say on sheet changes.

DM only, like the Lab chat (`homebrew.dm_only`): the GM reads the whole book. In solo
play the DM is also the player, so accept, reject and undo are theirs too. Errors: 400
for a bad request, 403 off the DM chair, 404 for an unknown session or change, 409 when
a change can't do that now (the detail names what is in the way).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from backend.agents import solo_gm
from backend.agents.sheet_tool import now_iso
from backend.api import auth
from backend.api.routes.homebrew import dm_only
from backend.campaign import battle, characters, solo_changes, solo_log
from backend.core.config import settings
from backend.core.database import neo4j_session, read_only_session
from backend.model.text import ModelError
from backend.speech.front import get_engine
from backend.speech.wav import WavError, pcm_of

logger = logging.getLogger(__name__)

router = APIRouter()

_GM_READS_THE_BOOK = (
    "solo play is the DM's: the GM reads the whole book, so it answers the DM only."
)


class StartRequest(BaseModel):
    campaign: str = Field(min_length=1)
    pc: str = Field(min_length=1)
    #: A new session even when one is open for this character.
    fresh: bool = False


class TurnRequest(BaseModel):
    campaign: str = Field(min_length=1)
    session: str = Field(min_length=1)
    message: str = Field(min_length=1, max_length=4000)


class RollRequest(BaseModel):
    campaign: str = Field(min_length=1)
    session: str = Field(min_length=1)
    expression: str = Field(min_length=1, max_length=100)
    reason: str = Field(default="", max_length=200)


class ChangeRequest(BaseModel):
    campaign: str = Field(min_length=1)
    session: str = Field(min_length=1)
    #: The id of the change's first event.
    change: str = Field(min_length=1)


def _refused(run: Callable[[], dict]) -> dict:
    """Run, turning the campaign layer's refusals into status codes."""
    try:
        return run()
    except LookupError as missing:
        raise HTTPException(status_code=404, detail=str(missing).strip("'\"")) from missing
    except solo_changes.Conflict as conflict:
        raise HTTPException(status_code=409, detail=str(conflict)) from conflict
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


def _log(found: dict) -> dict:
    def read(tx) -> dict:
        return {"session": found,
                "events": solo_log.events(tx, session_id=found["id"]),
                "battle": solo_log.battle(tx, session_id=found["id"]),
                "board": battle.board(tx, session_id=found["id"]),
                "pending": solo_changes.pending(tx, session_id=found["id"])}

    with read_only_session() as session:
        return read(session)


@router.post("/session")
def start(http: Request, request: StartRequest) -> dict:
    """Start or resume the character's session; returns it with its whole log."""
    dm_only(http, request.campaign, _GM_READS_THE_BOOK)

    def run() -> dict:
        with neo4j_session() as session:
            found = session.execute_write(lambda tx: solo_log.start(
                tx, slug=request.campaign, pc=request.pc, at=now_iso(), fresh=request.fresh))
        return _log(found)

    return _refused(run)


@router.get("/log")
def log(http: Request, campaign: str, session: str) -> dict:
    """The session's events in order, the battle and its board if one is on, and what waits
    for an OK."""
    dm_only(http, campaign, _GM_READS_THE_BOOK)
    return _refused(lambda: _log(solo_gm.held(campaign, session)))


@router.post("/turn")
async def turn(http: Request, request: TurnRequest) -> dict:
    """The player's words in; the GM's reply, its checks and the turn's new events out."""
    dm_only(http, request.campaign, _GM_READS_THE_BOOK)
    try:
        return await solo_gm.turn(request.campaign, request.session, request.message)
    except LookupError as missing:
        raise HTTPException(status_code=404, detail=str(missing)) from missing
    except ModelError as failed:
        # The turn is in the log, marked as unanswered.
        logger.exception("solo turn failed")
        raise HTTPException(status_code=502, detail=str(failed)) from failed


@router.post("/roll")
def tray_roll(http: Request, request: RollRequest) -> dict:
    """A dice-tray roll: rolled on the server by the one roller, and logged."""
    dm_only(http, request.campaign, _GM_READS_THE_BOOK)
    return _refused(lambda: {"event": solo_gm.tray_roll(
        request.campaign, request.session, request.expression, request.reason)})


def _decide(http: Request, request: ChangeRequest, fn: Callable, **kw) -> dict:
    dm_only(http, request.campaign, _GM_READS_THE_BOOK)

    def run() -> dict:
        found = solo_gm.held(request.campaign, request.session)
        with neo4j_session() as session:
            event = session.execute_write(lambda tx: fn(
                tx, session_id=found["id"], change_id=request.change, at=now_iso(), **kw))
        with read_only_session() as session:
            sheet = characters.one(session, slug=found["campaign"], pc=found["pc"])
        return {"event": event, "vitals": sheet["vitals"]}

    return _refused(run)


@router.post("/accept")
def accept(http: Request, request: ChangeRequest) -> dict:
    """Write a proposed change (a drop to 0 HP or a death) that waited for the OK."""
    return _decide(http, request, solo_changes.accept)


@router.post("/reject")
def reject(http: Request, request: ChangeRequest) -> dict:
    """Drop a proposed change for good; the sheet stays as it was."""
    return _decide(http, request, solo_changes.reject)


@router.post("/undo")
def undo(http: Request, request: ChangeRequest) -> dict:
    """Write an applied change's earlier values back, once, and log that as a change."""
    return _decide(http, request, solo_changes.undo, by=auth.reader_of(http))


#: Up to 60 s of 16 kHz mono 16-bit audio is 1.92 MB; 2 MB leaves room for the header.
MAX_CLIP_BYTES = 2 * 1024 * 1024


async def _clip_body(http: Request) -> bytes:
    """The request's raw body, refused as soon as it passes the cap (never read whole first)."""
    declared = http.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_CLIP_BYTES:
        raise HTTPException(status_code=413, detail="the clip is over 2 MB (about 60 seconds)")
    body = bytearray()
    async for part in http.stream():
        body += part
        if len(body) > MAX_CLIP_BYTES:
            raise HTTPException(status_code=413, detail="the clip is over 2 MB (about 60 seconds)")
    return bytes(body)


@router.get("/speech")
def speech_engine(http: Request, campaign: str) -> dict:
    """Which speech engine runs; the push-to-talk button shows only for `local`."""
    dm_only(http, campaign, _GM_READS_THE_BOOK)
    return {"engine": settings.speech_engine}


@router.post("/speech/warm")
async def speech_warm(http: Request, campaign: str) -> dict:
    """Load the speech model now, so the first press of the mic does not wait for it."""
    dm_only(http, campaign, _GM_READS_THE_BOOK)
    await asyncio.to_thread(get_engine().warm)
    return {"engine": settings.speech_engine, "ready": True}


@router.post("/speech")
async def speech_clip(http: Request, campaign: str) -> dict:
    """A spoken clip (a raw 16 kHz mono 16-bit WAV body) in; its words out. Never stored."""
    dm_only(http, campaign, _GM_READS_THE_BOOK)
    body = await _clip_body(http)
    try:
        pcm_of(body)  # the format check; the engine gets the whole WAV
    except WavError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad
    clip = await get_engine().transcribe_clip(body, mime="audio/wav")
    return {"text": clip.text}
