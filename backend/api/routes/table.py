"""The table's own API: who sits at it, what it played, and what it can see.

Separate from `homebrew.py` (the drafting flow): this is the table's own record,
read by players too. The audience is derived from the seat (`roles.role_of`),
never taken from the request; `preview` is the one flag, and it only narrows a
DM to the player view, never raises anyone.
"""

from __future__ import annotations

import mimetypes
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from backend import player
from backend.api import auth
from backend.api.routes.homebrew import dm_only, guard, may_touch
from backend.campaign import (
    access,
    assets,
    characters,
    identity,
    inventory,
    maps,
    roles,
    scheduling,
    sessions,
    setup,
)
from backend.core.config import settings
from backend.core.database import neo4j_session, read_only_session
from backend.system import get_system, sheet

#: GET routes use `read_only_session`, which exposes only `run`, so no write is
#: reachable from them.

router = APIRouter()


def now_iso() -> str:
    """Server-stamped creation time; a client's clock is not evidence."""
    return datetime.now(UTC).isoformat()

#: Image allowlist, checked against the declared type and used for the on-disk
#: extension, so the store can't become a file host for malware.
IMAGE_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

#: 20MB: well past a map scan; anything larger is a mistake or an attack.
MAX_UPLOAD = 20 * 1024 * 1024


def _reader(http: Request) -> str:
    return auth.reader_of(http)


def _for_player(http: Request, campaign: str, preview: bool = False) -> bool:
    """Which view this request gets.

    Defaults to the player view (no seat, unknown token, lost role), so a
    seating bug can't become a spoiler.
    """
    if preview:
        return True
    with read_only_session() as session:
        return not access.is_dm_chair(session, slug=campaign, reader=_reader(http))


# ------------------------------------------------------------ what they know


@router.get("/ask")
def ask_what_we_know(http: Request, campaign: str, q: str) -> dict:
    """Search what this table has been told, and quote it back.

    No model in the loop: `player/retrieval.py` returns only revealed rows,
    quoted exactly. Don't point `DMAgent` here: its DM prompt and write tools
    would reach a player. A player assistant needs its own tool-less agent.
    """
    from backend.player.retrieval import PlayerRetriever

    if not q.strip():
        return {"question": q, "anchors": [], "passages": [], "why": ""}

    # A DM gets the same narrow answer: this asks what the table was told.
    found = PlayerRetriever(campaign=campaign, book=_book_of(campaign),
                            limit=8).retrieve(q.strip())
    return {
        "question": found.question,
        "anchors": [{"entity_id": a.entity_id, "name": a.name,
                     "labels": list(a.labels)} for a in found.anchors],
        "passages": [{"section_id": p.section_id, "heading": p.section,
                      "text": p.text, "origin": p.origin}
                     for p in found.passages],
        "why": found.miss_reason,
    }


def _book_of(campaign: str) -> str:
    """The first book this table draws on, for the retriever's one-book rule."""
    with read_only_session() as session:
        row = session.run(
            "MATCH (:Campaign {slug:$slug})-[:DRAWS_ON]->(b:Book) "
            "RETURN b.slug AS slug ORDER BY b.slug LIMIT 1",
            {"slug": campaign}).single()
    return row["slug"] if row else ""


class RevealRequest2(BaseModel):
    campaign: str
    target: str
    at_session: str = ""
    as_name: str = ""


@router.get("/revealed")
def read_revealed(http: Request, campaign: str) -> dict:
    """Everything this table has been shown.

    DM only: the audit shows TRUE names beside aliases. Players see the same
    facts through /log and /cast, which honour the alias.
    """
    dm_only(http, campaign,
            "the reveal audit is your DM's. What your table has been shown "
            "is on the log and on the entity and scene pages.")
    with read_only_session() as session:
        return {"revealed": player.revealed(session, slug=campaign)}


@router.get("/cast")
def list_cast(http: Request, campaign: str) -> dict:
    """Everyone the table has met, for the Cast room.

    No `guard` or `dm_only`: every row is a grant the DM already made.
    `cast_for` takes the reader without scoping by it yet, so a future
    per-player rule changes `reader.py`, not call sites.
    """
    with read_only_session() as session:
        return {"cast": player.cast_for(session, slug=campaign, reader=_reader(http))}


@router.get("/log")
def read_log(http: Request, campaign: str) -> dict:
    """The adventure so far, newest night first.

    Open to everyone seated (every row is a grant), but not to strangers:
    `roles.tables_for` checks membership, since slugs are enumerable.
    """
    reader = _reader(http)
    with read_only_session() as session:
        if reader and campaign not in roles.tables_for(session, reader=reader):
            raise HTTPException(
                status_code=403,
                detail=f"{campaign!r} is not a table you sit at",
            )
        return {"log": player.log(session, slug=campaign)}


@router.post("/reveal")
def reveal_to_table(http: Request, request: RevealRequest2) -> dict:
    """Hand something to the table, optionally under another name."""
    guard(http, request.campaign)
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: player.reveal(
                tx, slug=request.campaign, target=request.target,
                at_session=request.at_session, as_name=request.as_name))
    except ValueError as bad:
        raise HTTPException(status_code=404, detail=str(bad)) from bad


@router.delete("/reveal")
def conceal_from_table(http: Request, campaign: str, target: str) -> dict:
    """Take it back off the table.

    It removes the grant; it can't undo a reading, and no screen should imply so.
    """
    guard(http, campaign)
    with neo4j_session() as session:
        return {"concealed": session.execute_write(lambda tx: player.conceal(
            tx, slug=campaign, target=target))}


# ---------------------------------------------------------------- setup


class TableRequest(BaseModel):
    campaign: str
    name: str = ""
    book: str = ""
    premise: str = ""
    #: Only read when a table is made; the system is chosen once.
    system: str = ""


@router.get("/books")
def list_books() -> dict:
    """Every book the graph holds, for the picker."""
    with read_only_session() as session:
        return {"books": setup.books(session)}


@router.get("/settings")
def read_settings(http: Request, campaign: str) -> dict:
    """The table's record, shaped for the chair that asked.

    Players get only slug, name and books. The premise is a Section that may
    name the villain, so it reaches players only by being revealed; `owner` is
    the DM's login identity.
    """
    with read_only_session() as session:
        try:
            found = setup.settings(session, slug=campaign)
        except ValueError as bad:
            raise HTTPException(status_code=404, detail=str(bad)) from bad
        if access.is_dm_chair(session, slug=campaign,
                              reader=_reader(http)):
            return found
    return {"slug": found["slug"], "name": found["name"],
            "books": found["books"], "system": found["system"]}


@router.post("/create")
def create_table(http: Request, request: TableRequest) -> dict:
    """Make a table.

    `guard` claims it for whoever made it (`ownership.claim` on first write).
    """
    from backend.campaign.model import Campaign
    from backend.campaign.store import create

    slug = request.campaign.strip()
    if not slug:
        raise HTTPException(status_code=400, detail="a table needs a slug")
    try:
        campaign = Campaign(slug=slug, name=request.name.strip() or slug,
                            books=tuple(b for b in [request.book] if b),
                            **({"system": request.system} if request.system else {}))
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad
    owner = guard(http, slug)
    with neo4j_session() as session:
        session.execute_write(lambda tx: create(
            tx, campaign, owner=owner or _reader(http)))
        return setup.settings(session, slug=slug)


@router.post("/settings")
def write_settings(http: Request, request: TableRequest) -> dict:
    """Rename it, add a book, or say what it is. Any subset, one call."""
    guard(http, request.campaign)
    try:
        with neo4j_session() as session:
            if request.name:
                session.execute_write(lambda tx: setup.rename(
                    tx, slug=request.campaign, name=request.name))
            if request.book:
                session.execute_write(lambda tx: setup.draw_on(
                    tx, slug=request.campaign, book=request.book))
            if request.premise:
                session.execute_write(lambda tx: setup.write_premise(
                    tx, slug=request.campaign, text=request.premise))
                # Scanned like any section, so its names connect to the graph.
                session.execute_write(lambda tx: _rescan(
                    tx, request.campaign, setup.premise_id(request.campaign)))
            return setup.settings(session, slug=request.campaign)
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


@router.delete("/settings/book")
def drop_book(http: Request, campaign: str, book: str) -> dict:
    """Stop playing from a book. Removes an edge, never prose."""
    guard(http, campaign)
    with neo4j_session() as session:
        return {"dropped": session.execute_write(lambda tx: setup.stop_drawing(
            tx, slug=campaign, book=book))}


def _rescan(tx, slug: str, section_id: str) -> dict:
    from backend.campaign import homebrew

    return homebrew.rescan(tx, slug=slug, section_id=section_id)


# ---------------------------------------------------------------- seats


class SeatRequest(BaseModel):
    campaign: str
    reader: str
    role: str


def _seat_name(reader: str) -> str:
    """The name to put on a chair, for anyone who is not the DM.

    The email's local part (whole string if no `@`), shaped server-side so
    addresses never reach other players. Mirrors `atTable` in `party/page.tsx`.
    """
    return reader.split("@", 1)[0]


@router.get("/seats")
def list_seats(http: Request, campaign: str) -> dict:
    """Everyone with a chair.

    The DM gets exact reader strings (to unseat); others get `_seat_name`.
    """
    with read_only_session() as session:
        as_dm = access.is_dm_chair(
            session, slug=campaign, reader=_reader(http))
        seats = roles.seated(session, slug=campaign)
    if as_dm:
        return {"seats": seats}
    return {"seats": [
        {"reader": _seat_name(s["reader"]), "role": s["role"]}
        for s in seats]}


@router.get("/me")
def whoami(http: Request, campaign: str) -> dict:
    """The chair this request sits in, so the UI knows what to offer."""
    reader = _reader(http)
    with read_only_session() as session:
        role = roles.role_of(session, slug=campaign, reader=reader)
    return {"reader": reader, "role": role, "identified": bool(reader)}


@router.post("/seat")
def take_seat(http: Request, request: SeatRequest) -> dict:
    guard(http, request.campaign)
    try:
        with neo4j_session() as session:
            role = session.execute_write(lambda tx: roles.seat(
                tx, slug=request.campaign, reader=request.reader,
                role=request.role))
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad
    if not role:
        raise HTTPException(
            status_code=404, detail=f"no table {request.campaign!r}")
    return {"reader": request.reader, "role": role}


@router.delete("/seat")
def leave_seat(http: Request, campaign: str, reader: str) -> dict:
    guard(http, campaign)
    with neo4j_session() as session:
        return {"removed": session.execute_write(
            lambda tx: roles.unseat(tx, slug=campaign, reader=reader))}


class InviteRequest(BaseModel):
    #: `min_length=1` is a safety check: `dm_only` treats an empty campaign as
    #: campaign-less, so an empty slug must be refused at the schema.
    campaign: str = Field(min_length=1)


@router.post("/invite")
def make_invite(http: Request, request: InviteRequest) -> dict:
    """Offer somebody a chair. DM only -- seating is the DM's call."""
    dm_only(http, request.campaign, "only the DM of this table can invite people to it")
    with neo4j_session() as session:
        code = identity.mint_invite(
            session, slug=request.campaign, inviter=auth.reader_of(http) or "your DM"
        )
    return {"code": code, "url": f"/invite/{code}"}


# ------------------------------------------------------------- sessions


class OpenSessionRequest(BaseModel):
    campaign: str
    title: str = ""
    held_on: str = ""
    number: int | None = None


class SceneRequest(BaseModel):
    campaign: str
    session: str
    section: str
    rank: int = 0


@router.get("/sessions")
def list_sessions(http: Request, campaign: str) -> dict:
    """Every session, newest first, with DM prep signals hidden from players.

    `planned`/`covered`/`status` would spoil what's coming. `title` is a known
    mild leak: players see it, so a DM shouldn't title a session after its twist.
    """
    with read_only_session() as session:
        as_dm = access.is_dm_chair(
            session, slug=campaign, reader=_reader(http))
        rows = sessions.sessions(session, slug=campaign)
    if as_dm:
        return {"sessions": rows}
    return {"sessions": [
        {"id": r["id"], "number": r["number"], "title": r["title"],
         "held_on": r["held_on"], "open": r["open"]}
        for r in rows]}


@router.post("/session")
def open_session(http: Request, request: OpenSessionRequest) -> dict:
    guard(http, request.campaign)
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: sessions.open_session(
                tx, slug=request.campaign, title=request.title,
                held_on=request.held_on or now_iso(), number=request.number))
    except ValueError as bad:
        raise HTTPException(status_code=404, detail=str(bad)) from bad


class CloseSessionRequest(BaseModel):
    campaign: str = Field(min_length=1)
    session: str = Field(min_length=1)


@router.post("/session/close")
def close_session(http: Request, request: CloseSessionRequest) -> dict:
    """End the night. The DM's call, like opening it.

    Asserted by the DM, never inferred from timestamps (see
    `sessions.close_session`).
    """
    guard(http, request.campaign)
    with neo4j_session() as session:
        n = session.execute_write(lambda tx: sessions.close_session(
            tx, slug=request.campaign, session=request.session))
    return {"closed": n}


@router.post("/session/plan")
def plan_scene(http: Request, request: SceneRequest) -> dict:
    guard(http, request.campaign)
    with neo4j_session() as session:
        return {"planned": session.execute_write(lambda tx: sessions.plan(
            tx, slug=request.campaign, session=request.session,
            section=request.section, rank=request.rank))}


@router.delete("/session/plan")
def unplan_scene(http: Request, campaign: str, session_id: str,
                 section: str) -> dict:
    guard(http, campaign)
    with neo4j_session() as session:
        return {"removed": session.execute_write(lambda tx: sessions.unplan(
            tx, slug=campaign, session=session_id, section=section))}


@router.post("/session/cover")
def cover_scene(http: Request, request: SceneRequest) -> dict:
    """What the table actually reached, a different claim from what was planned.

    See `sessions.py` on why these are two edges.
    """
    guard(http, request.campaign)
    with neo4j_session() as session:
        return {"covered": session.execute_write(lambda tx: sessions.cover(
            tx, slug=request.campaign, session=request.session,
            section=request.section))}


@router.get("/session/diff")
def session_diff(http: Request, campaign: str, session_id: str) -> dict:
    """Planned against covered, computed on read and stored nowhere.

    THE DM'S, BECAUSE `PLANNED` IS. What a DM MEANT to run tonight is next
    session's plot in list form -- `sessions.py` says so where the edge is
    defined, and a screen that showed it to the table would hand over the
    running order of everything they have not reached.
    """
    dm_only(http, campaign,
            "what your DM planned for tonight is theirs to know.")
    with read_only_session() as session:
        return sessions.diff(session, slug=campaign, session=session_id)


class TranscriptRequest(BaseModel):
    campaign: str
    session: str
    content: str
    #: `json`, `discord`, `timestamped`, `plain`, or unset to let the parser guess.
    format_hint: str = ""


@router.post("/session/transcript")
def store_transcript(http: Request, request: TranscriptRequest) -> dict:
    """Store what was actually said, and link it to names the graph knows.

    Writes sections and mentions only, never entities or relationships: a
    recording may not assert (see `campaign/transcripts.py`).
    """
    guard(http, request.campaign)
    from backend.campaign import transcripts
    from backend.transcript.parser import TranscriptParser

    parsed = TranscriptParser().parse(
        request.content, request.format_hint or None, None)
    said = [
        transcripts.Said(speaker=segment.speaker or "",
                         text=segment.text or "",
                         role=getattr(segment.speaker_role, "value", "") or "")
        for segment in parsed.segments
        if (segment.text or "").strip()
    ]
    if not said:
        raise HTTPException(
            status_code=400,
            detail="nothing was said in that file -- the parser found no turns")

    with read_only_session() as session:
        row = session.run(
            "MATCH (s:Session {id:$id, campaign:$slug}) RETURN s.number AS n",
            {"id": request.session, "slug": request.campaign}).single()
    if row is None:
        raise HTTPException(
            status_code=404, detail=f"no session {request.session!r}")

    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: transcripts.record(
                tx, slug=request.campaign, session=request.session,
                number=row["n"], said=said))
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


@router.get("/session/touched")
def transcript_touched(http: Request, campaign: str, session_id: str) -> dict:
    """Planned scenes the recording appears to have reached.

    Evidence, not a verdict: `COVERED` stays the DM's claim. DM only: it names
    the planned scenes and their cast.
    """
    dm_only(http, campaign,
            "what your DM planned for tonight is theirs to know.")
    from backend.campaign import transcripts

    with read_only_session() as session:
        return {"touched": transcripts.touched(
            session, slug=campaign, session=session_id)}


# --------------------------------------------------------------- lookup

#: Entities a table may reach: the books it draws on (`DRAWS_ON`), plus what it
#: wrote. Scoped by book so one adventure's search never offers another's cast.
#: Prefix matches rank above contained ones.
SEARCH = """
MATCH (c:Campaign {slug:$slug})
OPTIONAL MATCH (c)-[:DRAWS_ON]->(b:Book)
WITH collect(b.slug + ':') AS prefixes
MATCH (e:Entity)
WHERE toLower(e.name) CONTAINS toLower($q)
  AND (e.campaign = $slug
       OR any(p IN prefixes WHERE e.id STARTS WITH p)
       // THE RULES ARE IN SCOPE FOR EVERYBODY, whatever this table plays.
       // Without this the DM was the only person who could not find
       // `Fireball`: a player reaches it through the public branch, and a DM
       // reached it through `DRAWS_ON` alone.
       OR EXISTS {
         MATCH (b:Book)
         WHERE b.reference = true AND e.id STARTS WITH b.slug + ':'
       })
  AND ($label = '' OR $label IN labels(e))
RETURN e.id AS entity_id, e.name AS name, e.plane AS plane,
       [l IN labels(e) WHERE l <> 'Entity'] AS labels,
       coalesce(e.named_by_book, true) AS named_by_book
ORDER BY CASE WHEN toLower(e.name) STARTS WITH toLower($q) THEN 0 ELSE 1 END,
         size(e.name), e.name
LIMIT $limit
"""


#: The same search, narrowed to what this table has been shown. A search box
#: leaks existence, so it is anchored on the reveal and returns the table's name.
SEARCH_PLAYER = """
MATCH (c:Campaign {slug:$slug}), (e:Entity)
WHERE ((c)-[:REVEALED]->(e) OR """ + player.public_clause("e") + """)
  AND ($label = '' OR $label IN labels(e))
WITH c, e, [(c)-[g:REVEALED]->(e) | g][0] AS g
WHERE toLower(coalesce(g.as_name, e.name)) CONTAINS toLower($q)
RETURN e.id AS entity_id,
       CASE WHEN coalesce(g.as_name, '') <> '' THEN g.as_name ELSE e.name END
         AS name,
       e.plane AS plane,
       [l IN labels(e) WHERE l <> 'Entity'] AS labels,
       coalesce(e.named_by_book, true) AS named_by_book
ORDER BY name
LIMIT $limit
"""


@router.get("/search")
def search_entities(http: Request, campaign: str, q: str, label: str = "",
                    limit: int = 20) -> dict:
    """Find something to pin, to portray, or to open.

    Row cap the caller can't lift past 50.
    """
    if not q.strip():
        return {"found": []}
    with read_only_session() as session:
        as_dm = access.is_dm_chair(
            session, slug=campaign, reader=_reader(http))
        rows = session.run(SEARCH if as_dm else SEARCH_PLAYER, {
            "slug": campaign, "q": q.strip(), "label": label,
            "limit": max(1, min(int(limit), 50)),
        })
        return {"found": [dict(r) for r in rows]}


# ----------------------------------------------------------------- maps


class MapRequest(BaseModel):
    campaign: str
    name: str
    place: str
    asset: str


class PinRequest(BaseModel):
    campaign: str
    map: str
    entity: str
    x: float
    y: float
    note: str = ""


class RevealRequest(BaseModel):
    campaign: str
    map: str
    entity: str
    revealed: bool = True
    as_name: str = ""
    at_session: str = ""


#: The atlas, narrowed to revealed places (map lists leak place names). Places
#: print under the table's alias; `m.name` is the DM's own label and stays raw.
MAPS_PLAYER = """
MATCH (c:Campaign {slug:$slug})-[g:REVEALED]->(place:Entity)<-[:MAP_OF]-(m:Map)
WHERE m.campaign = $slug
OPTIONAL MATCH (m)-[:IMAGE]->(a:Asset)
RETURN m.id AS id, m.name AS name, place.id AS place_id,
       CASE WHEN coalesce(g.as_name, '') <> '' THEN g.as_name
            ELSE place.name END AS place,
       a.id AS asset_id, a.origin AS origin
ORDER BY m.name
"""


@router.get("/maps")
def list_maps(http: Request, campaign: str) -> dict:
    with read_only_session() as session:
        if access.is_dm_chair(session, slug=campaign,
                              reader=_reader(http)):
            return {"maps": maps.maps_of(session, slug=campaign)}
        return {"maps": [dict(r) for r in session.run(
            MAPS_PLAYER, {"slug": campaign})]}


@router.post("/map")
def create_map(http: Request, request: MapRequest) -> dict:
    guard(http, request.campaign)
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: maps.create(
                tx, slug=request.campaign, name=request.name,
                place=request.place, asset=request.asset,
                created_at=now_iso()))
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


@router.get("/map/pins")
def read_pins(http: Request, campaign: str, map_id: str,
              preview: bool = False) -> dict:
    """What this reader may see on this map.

    The choke point for map visibility: the audience comes from the seat, never
    the client, and hidden pins are never selected (not fetched then filtered).
    """
    for_player = _for_player(http, campaign, preview)
    with read_only_session() as session:
        pins = maps.pins(session, slug=campaign, map_ref=map_id,
                         for_player=for_player)
    return {"pins": pins, "as_player": for_player}


@router.post("/map/pin")
def pin_entity(http: Request, request: PinRequest) -> dict:
    guard(http, request.campaign)
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: maps.pin(
                tx, slug=request.campaign, map_ref=request.map,
                entity=request.entity, x=request.x, y=request.y,
                note=request.note))
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


@router.delete("/map/pin")
def unpin_entity(http: Request, campaign: str, map_id: str,
                 entity: str) -> dict:
    guard(http, campaign)
    with neo4j_session() as session:
        return {"removed": session.execute_write(lambda tx: maps.unpin(
            tx, slug=campaign, map_ref=map_id, entity=entity))}


@router.post("/map/reveal")
def reveal_pin(http: Request, request: RevealRequest) -> dict:
    """Turn a pin face-up, optionally under the name the table knows it by."""
    guard(http, request.campaign)
    try:
        with neo4j_session() as session:
            return {"revealed": session.execute_write(lambda tx: maps.reveal(
                tx, slug=request.campaign, map_ref=request.map,
                entity=request.entity, revealed=request.revealed,
                as_name=request.as_name, at_session=request.at_session))}
    except ValueError as bad:
        raise HTTPException(status_code=404, detail=str(bad)) from bad


# ----------------------------------------------------------- scheduling


class SittingRequest(BaseModel):
    campaign: str
    on: str = ""
    note: str = ""
    sitting: str = ""
    #: `yes`, `no` or `maybe`. No answerer field: that comes from the seat.
    answer: str = ""
    session: str = ""


@router.get("/sittings")
def read_sittings(http: Request, campaign: str) -> dict:
    """Every proposed evening: counts for everyone, names for the DM.

    Names are PII (login emails), so players get counts plus `mine`.
    """
    reader = _reader(http)
    with read_only_session() as session:
        as_dm = access.is_dm_chair(
            session, slug=campaign, reader=reader)
        rows = scheduling.sittings(session, slug=campaign)
    shaped = []
    for row in rows:
        mine = next((a for a in ("yes", "no", "maybe")
                     if reader and reader in row[a]), "")
        one = {
            "id": row["id"], "on": row["on"], "note": row["note"],
            "yes": len(row["yes"]), "no": len(row["no"]),
            "maybe": len(row["maybe"]),
            "seated": row["seated"], "unanswered": row["unanswered"],
            "mine": mine,
        }
        if as_dm:
            # Not `who`: `Sittings.tsx` already uses that for the viewer.
            one["who_said"] = {"yes": row["yes"], "no": row["no"],
                                "maybe": row["maybe"]}
        shaped.append(one)
    return {"sittings": shaped}


@router.post("/sitting")
def propose_sitting(http: Request, request: SittingRequest) -> dict:
    guard(http, request.campaign)
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: scheduling.propose(
                tx, slug=request.campaign, on=request.on, note=request.note))
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


@router.delete("/sitting")
def withdraw_sitting(http: Request, campaign: str, sitting: str) -> dict:
    guard(http, campaign)
    with neo4j_session() as session:
        return {"withdrawn": session.execute_write(
            lambda tx: scheduling.withdraw(tx, slug=campaign, sitting=sitting))}


@router.post("/sitting/answer")
def answer_sitting(http: Request, request: SittingRequest) -> dict:
    """Say whether you can make it.

    The answerer comes from the seat, never the body. No `guard`: answering is
    what players do; the write is limited to one property on the reader's edge.
    """
    reader = _reader(http)
    if not reader:
        raise HTTPException(
            status_code=401,
            detail="an answer needs somebody to have given it, and this "
                   "deployment has not identified you")
    try:
        with neo4j_session() as session:
            return {"answer": session.execute_write(lambda tx: scheduling.answer(
                tx, slug=request.campaign, sitting=request.sitting,
                reader=reader, says=request.answer))}
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


@router.post("/sitting/held")
def hold_session_on(http: Request, request: SittingRequest) -> dict:
    """Record that this session was the one played on that evening."""
    guard(http, request.campaign)
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: scheduling.hold_on(
                tx, slug=request.campaign, session=request.session,
                sitting=request.sitting))
    except ValueError as bad:
        raise HTTPException(status_code=404, detail=str(bad)) from bad


# ------------------------------------------------------------ inventory


class GiveRequest(BaseModel):
    campaign: str
    item: str
    holder: str
    at_session: str = ""
    note: str = ""


@router.get("/inventory")
def read_inventory(http: Request, campaign: str, holder: str = "") -> dict:
    """What this table is carrying, or what one holder is.

    The party is just a holder (`hb:<slug>:the-party`). Players see only the
    party's items; the full ledger names NPC holders.
    """
    with read_only_session() as session:
        as_dm = access.is_dm_chair(
            session, slug=campaign, reader=_reader(http))
        if not as_dm:
            return {"held": inventory.party_ledger(session, slug=campaign)}
        if holder:
            return {"held": inventory.held_by(session, slug=campaign,
                                              holder=holder)}
        return {"held": inventory.ledger(session, slug=campaign)}


@router.get("/inventory/provenance")
def read_provenance(http: Request, campaign: str, item: str) -> dict:
    """Every hand this item has passed through.

    Players are gated on both ends: only items the table has a claim on (held,
    once held, or revealed), and only holders it may be told about. Argued in
    `PROVENANCE_PLAYER`.
    """
    with read_only_session() as session:
        as_dm = access.is_dm_chair(
            session, slug=campaign, reader=_reader(http))
        if as_dm:
            return {"held_by": inventory.provenance(session, slug=campaign,
                                                    item=item)}
        return {"held_by": inventory.provenance_player(
            session, slug=campaign, item=item)}


def _may_move(http: Request, campaign: str, item: str, holder: str) -> None:
    """The owner may move anything; a seated player only the table's own items,
    between the table's own hands.

    A second door beside `guard`, not a weakening. Both ends are checked: the
    source (party or a PC here) and the destination (`inventory.OPEN` matches
    holders by id across campaigns, so an unchecked one could give the party's
    sword to a canon NPC). Skips `guard`'s auto-claim on purpose.
    """
    reader = _reader(http)
    with read_only_session() as session:
        role = roles.role_of(session, slug=campaign, reader=reader)
        ours = (inventory.party_holds(session, slug=campaign, item=item)
                or inventory.pc_holds(session, slug=campaign, item=item))
        lands_here = inventory.of_this_table(session, slug=campaign,
                                             holder=holder)
    if role in (roles.PLAYER, roles.DM) and ours and lands_here:
        return
    guard(http, campaign)


@router.post("/inventory/give")
def give_item(http: Request, request: GiveRequest) -> dict:
    """Hand an item over, closing whoever had it.

    The response is a channel too: players get the aliased row (`OPEN_PLAYER`),
    as `read_inventory` does; the DM sees true names.
    """
    _may_move(http, request.campaign, request.item, request.holder)
    with read_only_session() as session:
        as_dm = access.is_dm_chair(
            session, slug=request.campaign, reader=_reader(http))
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: inventory.give(
                tx, slug=request.campaign, item=request.item,
                holder=request.holder, at_session=request.at_session,
                note=request.note, for_player=not as_dm))
    except ValueError as bad:
        raise HTTPException(status_code=404, detail=str(bad)) from bad


@router.post("/inventory/drop")
def drop_item(http: Request, request: GiveRequest) -> dict:
    """Put it down. The holding closes, never deleted, so history stays true.

    `holder` (whose hands it leaves) is checked like a destination.
    """
    _may_move(http, request.campaign, request.item, request.holder)
    with neo4j_session() as session:
        return {"dropped": session.execute_write(lambda tx: inventory.drop(
            tx, slug=request.campaign, item=request.item,
            holder=request.holder, at_session=request.at_session))}


# ------------------------------------------------------------ characters


class CharacterRequest(BaseModel):
    campaign: str
    name: str = ""
    hp_max: int = 0
    #: The seat the character hangs under; empty means the caller's own. Naming
    #: another seat is DM only. Not called `reader`: who acts comes from the gate.
    player: str = ""
    pc: str = ""


def _at_this_table(http: Request, campaign: str) -> str:
    """Whether this reader belongs at this table (`roles.tables_for`).

    No seat gets 403; the open deployment's unidentified reader passes.
    """
    reader = _reader(http)
    if not reader:
        return ""
    with read_only_session() as session:
        mine = roles.tables_for(session, reader=reader)
    if campaign not in mine:
        raise HTTPException(status_code=403,
                            detail="you have no seat at this table")
    return reader


def _may_mint(http: Request, campaign: str, seat_for: str) -> str:
    """Own seat, freely; another seat's is the DM's move alone (spec §6).

    Minting your own needs no ownership claim. Naming another seat falls through
    to `dm_only`, a real check on the caller's chair; hence it is listed in
    `OWNERSHIP_CHECKS`, not `PLAYER_WRITES`.
    """
    reader = _reader(http)
    if seat_for and seat_for != reader:
        dm_only(http, campaign,
               why="only the DM may make a character for another seat")
    elif not reader and auth.gated():
        raise HTTPException(
            status_code=401,
            detail="a character needs a seat, and this deployment has not "
                   "identified you; name one in `player`")
    return reader


def _shaped(row: dict, *, reader: str, as_dm: bool) -> dict:
    """One character's wire shape.

    `mine`/`by_me` are computed against the exact reader, since non-DMs only
    receive display names. The DM keeps exact reader strings (seat admin).
    """
    shaped = dict(row)
    # No `bool(reader)` guard: on the open deployment reader, seat and stamp
    # are all "" and that person's own character must match. A gated deployment
    # never has an empty reader here.
    shaped["mine"] = row["player"] == reader
    if "by" in shaped:
        shaped["by_me"] = shaped["by"] == reader
        if not as_dm:
            shaped["by"] = _seat_name(shaped["by"] or "")
    if not as_dm:
        shaped["player"] = _seat_name(row["player"])
    return shaped


@router.post("/character")
def create_character(http: Request, request: CharacterRequest) -> dict:
    """Mint a character and its vitals under a seat; a seat's first is active.

    Own seat, or the DM for another (`_may_mint`).
    """
    reader = _may_mint(http, request.campaign, request.player)
    seat_for = request.player or reader

    def mint(tx):
        if not seat_for:
            roles.seat_local_player(tx, slug=request.campaign)
        return characters.create(
            tx, slug=request.campaign, player=seat_for,
            name=request.name.strip(), hp_max=request.hp_max,
            by=reader, at=now_iso())

    try:
        with neo4j_session() as session:
            return session.execute_write(mint)
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


@router.get("/characters")
def list_characters(http: Request, campaign: str) -> dict:
    """Every character, by seat; any seat may read (the party knows its HP)."""
    reader = _at_this_table(http, campaign)
    with read_only_session() as session:
        as_dm = access.is_dm_chair(
            session, slug=campaign, reader=reader)
        rows = characters.roster(session, slug=campaign)
    return {"characters": [
        _shaped(r, reader=reader, as_dm=as_dm) for r in rows]}


@router.get("/character")
def read_character(http: Request, campaign: str, pc: str) -> dict:
    """One character with vitals and attribution.

    `by_me` is computed server-side, where the exact reader still exists.
    """
    reader = _at_this_table(http, campaign)
    with read_only_session() as session:
        as_dm = access.is_dm_chair(
            session, slug=campaign, reader=reader)
        row = characters.one(session, slug=campaign, pc=pc)
    if row is None:
        raise HTTPException(status_code=404,
                            detail=f"no character {pc!r} at this table")
    return _shaped(row, reader=reader, as_dm=as_dm)


@router.post("/character/active")
def choose_active_character(http: Request, request: CharacterRequest) -> dict:
    """Choose which of THIS reader's characters is active.

    Own seat only, DM included: enforced by `characters.set_active`'s MATCH
    (no match raises, returned as 403). On the open deployment the reader is
    "" so the seat comes from `request.player`, as `_may_mint` does; a gated
    deployment never reaches that path.
    """
    reader = _reader(http)
    if not reader:
        if auth.gated():
            raise HTTPException(
                status_code=401,
                detail="choosing needs somebody to be choosing, and this "
                       "deployment has not identified you")
        # Open deployment: the request names the seat (see above).
        reader = request.player
        if not reader:
            raise HTTPException(
                status_code=401,
                detail="choosing needs a seat, and this deployment has "
                       "not identified you; name one in `player`")
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: characters.set_active(
                tx, slug=request.campaign, reader=reader, pc=request.pc))
    except ValueError as bad:
        raise HTTPException(status_code=403, detail=str(bad)) from bad


class VitalsRequest(BaseModel):
    """A sheet write: the fields go as they are and the campaign's system checks them.

    Extra keys are the fields; `why` is an optional reason (a roll id, a turn id,
    "manual") the change log keeps.
    """

    model_config = ConfigDict(extra="allow")

    campaign: str
    pc: str
    why: str | None = Field(default=None, max_length=200)


def _may_write_vitals(http: Request, campaign: str, pc: str) -> str:
    """The character's OWN player, or the campaign's DM. Nobody else, ever.

    A role check (the PC's own player via `characters.player_of`, or the DM
    via `player.audience`), with no ownership claim. Deliberately separate from
    `_may_mint`: `/character/active` refuses the DM, this admits them.
    404 before 403, so a prober can't confirm a guessed name exists.
    """
    reader = _reader(http)
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=reader) == player.DM
        owner = characters.player_of(session, slug=campaign, pc=pc)
    if owner is None:
        raise HTTPException(
            status_code=404, detail=f"no character {pc!r} at this table")
    if not as_dm and reader != owner:
        raise HTTPException(
            status_code=403,
            detail="only this character's own player or the DM may write "
                   "its vitals")
    return reader


@router.post("/character/state")
def write_character_state(http: Request, request: VitalsRequest) -> dict:
    """Write vitals, stamping who and when.

    Own player or the DM (the DM marks damage), checked by `_may_write_vitals`.
    Every write stamps `by`/`at`, shown when the last writer wasn't the reader.
    """
    reader = _may_write_vitals(http, request.campaign, request.pc)
    # A null means "leave it alone", as it did when the body was a fixed model.
    fields = {k: v for k, v in (request.model_extra or {}).items() if v is not None}
    with read_only_session() as session:
        known = {f.name for f in characters.sheet_fields(session, slug=request.campaign)}
    unknown = sorted(set(fields) - known)
    if unknown:
        # A 422 like any malformed body, so a typo is never dropped while the rest lands.
        raise HTTPException(status_code=422, detail=f"not sheet fields: {unknown}")
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: characters.write_state(
                tx, slug=request.campaign, pc=request.pc, fields=fields,
                by=reader, at=now_iso(), why=request.why))
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


@router.get("/character/log")
def read_character_log(http: Request, campaign: str, pc: str) -> dict:
    """A character's sheet changes, newest first; whoever may read the character may read this."""
    reader = _at_this_table(http, campaign)
    with read_only_session() as session:
        as_dm = access.is_dm_chair(session, slug=campaign, reader=reader)
        if characters.one(session, slug=campaign, pc=pc) is None:
            raise HTTPException(status_code=404,
                                detail=f"no character {pc!r} at this table")
        changes = characters.change_log(session, slug=campaign, pc=pc)
    for change in changes:
        change["by_me"] = change["by"] == reader
        if not as_dm:
            change["by"] = _seat_name(change["by"] or "")
    return {"changes": changes}


@router.get("/system")
def read_system(http: Request, campaign: str) -> dict:
    """The campaign's game system: what its sheet holds and which conditions it has."""
    _at_this_table(http, campaign)
    with read_only_session() as session:
        system = get_system(characters.system_of(session, slug=campaign))
    return {"key": system.KEY, "name": system.NAME,
            "fields": [sheet.describe(f) for f in system.SHEET_FIELDS],
            "conditions": list(system.CONDITIONS)}


# --------------------------------------------------------------- images


class ImagineRequest(BaseModel):
    campaign: str
    entity_id: str
    note: str = ""


class KeepRequest(BaseModel):
    campaign: str
    entity_id: str
    prompt: str
    generator: str
    #: The bytes, base64, coming back from a draft the DM looked at.
    image: str
    primary: bool = True


@router.post("/portrait/draft")
async def imagine_portrait(http: Request, request: ImagineRequest) -> dict:
    """Ask for a picture. STORES NOTHING.

    The card is the gate (as in `homebrew.py`): bytes go back to the browser,
    and nothing reaches the graph or disk until the DM presses keep. Drafts
    are not server state.
    """
    may_touch(http, request.campaign)
    import base64

    from backend.campaign import imagining
    from backend.campaign import reader as shaping
    from backend.model.media import generate_image

    with read_only_session() as session:
        row = session.run(
            """
            MATCH (e:Entity {id:$id})
            OPTIONAL MATCH (e)<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(s:Section)
            WHERE s.plane = 'canon' OR s.campaign = $campaign
            RETURN e.name AS name, e.role AS role, labels(e) AS labels,
                   collect({text: s.text, offsets: m.offsets})[0..3] AS said
            """,
            {"id": request.entity_id, "campaign": request.campaign}).single()
    if row is None:
        raise HTTPException(
            status_code=404, detail=f"no entity {request.entity_id!r}")

    # Quoted by the same code that quotes to a reader, so prompt and profile agree.
    says: list[str] = []
    for where in (row["said"] or []):
        if where.get("text") and where.get("offsets"):
            says += shaping.sentences_at(where["text"], where["offsets"], 1)

    prompt = imagining.prompt_for(
        name=row["name"] or request.entity_id,
        labels=[label for label in (row["labels"] or []) if label != "Entity"],
        role=row["role"] or "", says=says, note=request.note)

    generator = settings.openai_image_model
    try:
        payload = await generate_image(
            prompt, model=generator, size="1024x1024")
    except Exception as failed:  # noqa: BLE001 -- the provider's message is
        # the useful half; don't swallow it.
        raise HTTPException(status_code=502, detail=str(failed)) from failed

    image = getattr(payload, "b64_json", None)
    if not image:
        raise HTTPException(
            status_code=502,
            detail="the image model returned no bytes to look at")
    base64.b64decode(image, validate=True)
    return {"prompt": prompt, "generator": generator, "image": image}


@router.post("/portrait/keep")
def keep_portrait(http: Request, request: KeepRequest) -> dict:
    """Store the draft the DM chose, stamped as imagined.

    The route can't name the origin: `store_generated` only stamps `generated`
    and refuses an asset without its generator.
    """
    guard(http, request.campaign)
    import base64
    import binascii

    if not request.generator:
        raise HTTPException(
            status_code=400,
            detail="a generated picture must say what generated it")
    try:
        payload = base64.b64decode(request.image, validate=True)
    except (binascii.Error, ValueError) as bad:
        raise HTTPException(status_code=400, detail="not an image") from bad
    if not payload:
        raise HTTPException(status_code=400, detail="an empty file is not a picture")
    if len(payload) > MAX_UPLOAD:
        raise HTTPException(
            status_code=413,
            detail=f"{len(payload)} bytes is past the {MAX_UPLOAD} limit")

    sha = assets.digest(payload)
    path = assets.path_for(Path(settings.asset_dir), sha, ".png")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(payload)

    with neo4j_session() as session:
        stored = session.execute_write(lambda tx: assets.store_generated(
            tx, sha256=sha, media_type="image/png", campaign=request.campaign,
            generator=request.generator, prompt=request.prompt,
            created_at=now_iso()))
        session.execute_write(lambda tx: assets.portray(
            tx, entity=request.entity_id, asset=stored["id"],
            campaign=request.campaign, primary=request.primary))
    return stored


class PortrayRequest(BaseModel):
    campaign: str
    entity: str
    asset: str
    primary: bool = True


@router.post("/asset/upload")
async def upload_asset(http: Request, campaign: str,
                       file: UploadFile) -> dict:
    """Store a picture a person chose.

    The route can't name the origin: `store_upload` only stamps `uploaded`, so
    no client can claim `book` (as `plane:'canon'` is the seed loader's alone).
    """
    guard(http, campaign)
    suffix = IMAGE_TYPES.get(file.content_type or "")
    if suffix is None:
        raise HTTPException(
            status_code=415,
            detail=f"{file.content_type!r} is not an image this store keeps: "
                   f"{sorted(IMAGE_TYPES)}")
    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="an empty file is not a picture")
    if len(payload) > MAX_UPLOAD:
        raise HTTPException(
            status_code=413,
            detail=f"{len(payload)} bytes is past the {MAX_UPLOAD} limit")

    sha = assets.digest(payload)
    path = assets.path_for(Path(settings.asset_dir), sha, suffix)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Content-addressed: the same picture is one file.
    if not path.exists():
        path.write_bytes(payload)

    with neo4j_session() as session:
        return session.execute_write(lambda tx: assets.store_upload(
            tx, sha256=sha, media_type=file.content_type, campaign=campaign,
            uploaded_by=_reader(http), created_at=now_iso()))


@router.get("/asset/{asset_id}")
def read_asset(asset_id: str) -> FileResponse:
    """Serve the bytes.

    The path comes from the graph's stored hash, never the request, so an id
    carrying `../` reaches nothing.
    """
    with read_only_session() as session:
        row = session.run(
            "MATCH (a:Asset {id:$id}) RETURN a.sha256 AS sha, "
            "a.media_type AS media_type", {"id": asset_id}).single()
    if row is None or not row["sha"]:
        raise HTTPException(status_code=404, detail=f"no asset {asset_id!r}")
    suffix = IMAGE_TYPES.get(row["media_type"] or "", "")
    path = assets.path_for(Path(settings.asset_dir), row["sha"], suffix)
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"{asset_id!r} is in the graph but its bytes are gone")
    return FileResponse(
        path,
        media_type=row["media_type"] or mimetypes.guess_type(path.name)[0],
        # A content-addressed URL can never mean different bytes later.
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/portraits")
def read_portraits(http: Request, entity_id: str, campaign: str) -> dict:
    """Every picture of this entity that this reader may know exists.

    Captions come from `assets.CAPTION`. Gated by `may_see`: asset ids unlock
    `/asset/{id}` and a portrait's existence is itself a leak, so a hidden
    entity returns the same empty list as an undrawn one.
    """
    with read_only_session() as session:
        if not access.may_read(session, slug=campaign, reader=_reader(http),
                               target=entity_id):
            return {"portraits": []}
        found = assets.portraits(session, entity=entity_id, campaign=campaign)
    return {"portraits": [
        {**p, "caption": assets.CAPTION.get(p["origin"], p["origin"])}
        for p in found]}


@router.post("/portray")
def portray_entity(http: Request, request: PortrayRequest) -> dict:
    guard(http, request.campaign)
    with neo4j_session() as session:
        return {"portrayed": session.execute_write(lambda tx: assets.portray(
            tx, entity=request.entity, asset=request.asset,
            campaign=request.campaign, primary=request.primary))}
