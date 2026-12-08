"""The table's own API: who sits at it, what it played, and what it can see.

WHY A SECOND ROUTER RATHER THAN MORE OF `homebrew.py`. That module is one
thing -- approving a generation into the graph -- and it is already 1200 lines
of it. Seats, sessions, maps and pictures are a different thing: they are the
table's own record, not the drafting flow, and every one of them is read by
people the drafting flow never serves.

THE AUDIENCE IS DERIVED FROM THE SEAT, NEVER TAKEN FROM THE REQUEST. A client
does not get to say "show me the DM view"; it says who it is, `roles.role_of`
says what chair that is, and the route picks the query. A boolean in the body
would mean the guarantee held only as long as every client stayed honest, and
the whole point of a player view is that it survives a dishonest one.

`preview` IS THE ONE FLAG, AND IT ONLY EVER NARROWS. A DM asking what the table
sees is a real need -- it is how you check before you share a screen -- so the
flag can drop a DM to the player view and can never raise anybody to the DM's.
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
from backend.api.routes.homebrew import dm_only, guard
from backend.campaign import (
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

#: A `ReadOnlySession` exposes `run` and nothing else -- deliberately, because
#: `execute_write` on a read-mode session bypasses the access mode Neo4j would
#: otherwise enforce. Every campaign read function takes something with `.run`,
#: so the wrapper IS the transaction here, and a write cannot be reached from
#: any of the GET routes below even by accident.

router = APIRouter()


def now_iso() -> str:
    """THE SERVER STAMPS THE TIME, not the client. `held_on` is a date a DM
    types and may be any evening they like; `created_at` is a record of when
    the row was written, and a client's clock is not evidence of that."""
    return datetime.now(UTC).isoformat()

#: Uploading arbitrary bytes and serving them back is how a site becomes a
#: file host for somebody else's malware. An allowlist of image types, checked
#: against the declared type AND used to pick the extension on disk, keeps the
#: store to what a portrait or a map can actually be.
IMAGE_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

#: 20MB. A book map scan is a few megabytes; anything past this is a mistake or
#: an attack, and either way the answer is the same.
MAX_UPLOAD = 20 * 1024 * 1024


def _reader(http: Request) -> str:
    return auth.reader_of(http)


def _for_player(http: Request, campaign: str, preview: bool = False) -> bool:
    """Which view this request gets.

    THE DEFAULT IS THE PLAYER'S. A reader with no seat, an unknown token, a
    role the graph has forgotten -- every one of those falls to the narrow
    view. Defaulting the other way would mean a bug in seating is a spoiler.
    """
    if preview:
        return True
    reader = _reader(http)
    if not reader:
        # THE OPEN DEPLOYMENT. `ACCESS_TOKENS` unset means nobody is
        # identified; there is one person at the machine and they are running
        # the game. Locking them out of their own map would be the rule's only
        # effect -- the same ruling `roles.role_of` documents.
        return False
    with read_only_session() as session:
        role = roles.role_of(session, slug=campaign, reader=reader)
    return role != roles.DM


# ------------------------------------------------------------ what they know


@router.get("/ask")
def ask_what_we_know(http: Request, campaign: str, q: str) -> dict:
    """Search what this table has been told, and quote it back.

    SEEDED, AND WITH NO MODEL IN THE LOOP AT ALL. `player/retrieval.py` can
    only return revealed rows, so this is the safe half of a player-facing
    assistant: the passages they have actually been shown, quoted exactly,
    with nothing generated between the graph and the reader.

    THE GENERATIVE HALF IS NOT HERE, and not by oversight. `DMAgent` carries a
    DM's system prompt and `DMTools` -- graph writes and homebrew writes
    included -- so pointing it at this retriever would seed the context
    correctly and still hand a player a tool that writes to the campaign. That
    needs a purpose-built agent with no tools and its own prompt, and half of
    it is worse than none.

    IT IS USEFUL WITHOUT ONE. "What do we know about the burgomaster" answered
    out of the passages the table has been shown is the players' shared memory,
    which is the thing six people actually lose between sessions.
    """
    from backend.player.retrieval import PlayerRetriever

    if not q.strip():
        return {"question": q, "anchors": [], "passages": [], "why": ""}

    # THE DM GETS THE SAME NARROW ANSWER HERE, deliberately: this endpoint is
    # "what has the table been told", and a DM asking it is asking exactly
    # that. Their own instrument is the lab.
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

    THE DM'S AUDIT OF THEIR OWN GAME, and the reason grants are positive: a
    list of what the players know is readable in one screen, while a list of
    what they do NOT know is the whole graph minus a set nobody can hold in
    their head.

    DM ONLY, because the audit's whole job is showing the TRUE name beside
    the alias -- `coalesce(t.name, t.heading)` next to `as_name`. A player's
    view of the same facts is /log and /cast, which honour the alias.
    """
    dm_only(http, campaign,
            "the reveal audit is your DM's. What your table has been shown "
            "is on the log and on the entity and scene pages.")
    with read_only_session() as session:
        return {"revealed": player.revealed(session, slug=campaign)}


@router.get("/cast")
def list_cast(http: Request, campaign: str) -> dict:
    """Everyone the table has met, for the Cast room.

    NO `guard` AND NO `dm_only`: this is the player's own room, and every row
    in it is a grant the DM already made. `ReaderGate` decides whether the
    caller is anybody at all; the query decides what anybody may see.

    `cast_for` TAKES THE READER AND DOES NOT SCOPE BY IT. The cast is the same
    for every seat -- it is a projection of `REVEALED`, which is a fact about
    the table rather than about one player -- so the argument is there for a
    later per-player rule to become a change in `reader.py` rather than a
    change at every call site. `read_revealed` and `read_log` sit on the same
    ruling for the same reason.
    """
    with read_only_session() as session:
        return {"cast": player.cast_for(session, slug=campaign, reader=_reader(http))}


@router.get("/log")
def read_log(http: Request, campaign: str) -> dict:
    """The adventure so far, newest night first.

    OPEN TO EVERYONE AT THE TABLE, and every row is safe by construction: it
    reports grants, and a grant IS the permission -- there is nothing in here
    a SEATED reader could see that they were not already allowed to see.

    BUT THIS USED TO TAKE NO `Request`, which answered a different question
    than the one above: whether a STRANGER to the table -- any valid token,
    any campaign slug -- could read it too. It could; slugs are enumerable
    the same way `read_settings` makes them. `roles.tables_for` is the
    membership check `/campaigns` already asks of every table at once, asked
    here of the one table this route names.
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

    IT CANNOT UNDO A READING, and no screen should imply otherwise. Concealing
    removes the grant; the players still remember. That is not a defect to fix
    -- it is the whole argument for the default being deny.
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


@router.get("/books")
def list_books() -> dict:
    """Every book the graph holds, for the picker."""
    with read_only_session() as session:
        return {"books": setup.books(session)}


@router.get("/settings")
def read_settings(http: Request, campaign: str) -> dict:
    """The table's record, shaped for the chair that asked.

    THE PREMISE IS PROSE, AND PROSE GOES THROUGH THE GRANT DOOR. It is stored
    as a Section (`hb:<slug>:the-premise`), mention-scanned like any other,
    and routinely names the villain -- so it reaches a player the way any
    section does: by being REVEALED, never by riding along on settings.
    `owner` is the DM's login identity (an email on account deployments) and
    is nobody else's to read.
    """
    with read_only_session() as session:
        try:
            found = setup.settings(session, slug=campaign)
        except ValueError as bad:
            raise HTTPException(status_code=404, detail=str(bad)) from bad
        if player.audience(session, slug=campaign,
                           reader=_reader(http)) == player.DM:
            return found
    return {"slug": found["slug"], "name": found["name"],
            "books": found["books"]}


@router.post("/create")
def create_table(http: Request, request: TableRequest) -> dict:
    """Make a table.

    THE FIRST THING A PERSON DOES WITH THIS PRODUCT HAD NO BUTTON. `store.create`
    has existed all along with exactly one caller -- a script -- while the home
    page said the lab could do it, which was not true of the lab either.

    `guard` CLAIMS IT FOR WHOEVER MADE IT, which is the ordinary path through
    `ownership.claim`: a campaign with no owner is taken by the first identified
    reader to write to it, and creating it is that write.
    """
    from backend.campaign.model import Campaign
    from backend.campaign.store import create

    slug = request.campaign.strip()
    if not slug:
        raise HTTPException(status_code=400, detail="a table needs a slug")
    owner = guard(http, slug)
    with neo4j_session() as session:
        session.execute_write(lambda tx: create(
            tx, Campaign(slug=slug, name=request.name.strip() or slug,
                         books=tuple(b for b in [request.book] if b)),
            owner=owner or _reader(http)))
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
                # SCANNED LIKE ANY OTHER SECTION, which is the reason it is
                # one: a premise naming Bildrath connects the table to
                # Bildrath through machinery that already exists.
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

    THE LOCAL PART, AND THE WHOLE STRING WHEN THERE IS NO `@` -- the same
    ruling `atTable` in `party/page.tsx` makes, moved to where the payload is
    shaped so the address never leaves the server. A roster needs to tell six
    people apart; the domain is contact information they did not publish to
    each other by sitting down. Two players sharing a local part collide into
    one label, which the client-side twin already accepted.
    """
    return reader.split("@", 1)[0]


@router.get("/seats")
def list_seats(http: Request, campaign: str) -> dict:
    """Everyone with a chair. The DM gets exact reader strings (unseating
    needs them); everyone else gets a display name -- see `_seat_name`."""
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=_reader(http)) == player.DM
        seats = roles.seated(session, slug=campaign)
    if as_dm:
        return {"seats": seats}
    return {"seats": [
        {"reader": _seat_name(s["reader"]), "role": s["role"]}
        for s in seats]}


@router.get("/me")
def whoami(http: Request, campaign: str) -> dict:
    """The chair this request is sitting in, which the UI needs before it can
    decide what to even offer."""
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
    #: `min_length=1`, AND IT IS NOT COSMETIC. `{"campaign": ""}` used to 500:
    #: `dm_only` RETURNS EARLY ON A FALSY CAMPAIGN -- so an empty slug skips
    #: authorisation entirely -- and then `mint_invite` found no `:Campaign` to
    #: MATCH and raised a bare `ValueError` out of the handler. Harmless on
    #: this route, since there is nothing to authorise against and nothing gets
    #: minted; a landmine on the next one, where the early return would be a
    #: silent way past the DM check rather than a 500. Refused at the schema so
    #: neither half is ever reached.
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
    """Every session, newest first -- with the DM's prep signals kept back
    from the seats that would read them as spoilers.

    `planned`/`covered`/`status` ARE THE DM'S DASHBOARD: `planned > covered`
    says "there is more tonight" before it happens. `title` STAYS, as a
    documented mild leak -- the player Tonight room renders it for every
    night the table sat through, and a played night's title is table-facing
    copy. A DM who titles an UNPLAYED session after its twist is naming the
    twist on a player surface, and that is theirs to mind.
    """
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=_reader(http)) == player.DM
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

    A FACT ASSERTED, NEVER INFERRED -- see `sessions.close_session` for the
    full ruling. Tonight's "we are playing now" has to come from a DM tapping
    this, not from a guess at a timestamp: the guess is wrong every time a
    session runs long or a DM forgets to start one, and a wrong answer here
    strands players in a room that says the table is live when everyone has
    gone home.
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
    """What the table actually reached, which is a different claim from what
    was meant -- see `sessions.py` on why these are two edges."""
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
    #: `json`, `discord`, `timestamped`, `plain` -- or unset, and the parser
    #: works it out. Kept because a caller who KNOWS should not have to hope.
    format_hint: str = ""


@router.post("/session/transcript")
def store_transcript(http: Request, request: TranscriptRequest) -> dict:
    """Store what was actually said, and link it to names the graph knows.

    IT WRITES SECTIONS AND MENTIONS, AND NOTHING ELSE. No entity is minted and
    no relationship is written -- see `campaign/transcripts.py` for why a
    recording is the one document in this system that may not assert.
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

    EVIDENCE, NOT A VERDICT. `COVERED` is a DM's claim about their own evening;
    deriving it from name overlap would be a model deciding what happened at a
    table it was not at. So this comes back as a list to press.

    THE DM'S, LIKE THE DIFF: it names the planned scenes and the cast in them.
    """
    dm_only(http, campaign,
            "what your DM planned for tonight is theirs to know.")
    from backend.campaign import transcripts

    with read_only_session() as session:
        return {"touched": transcripts.touched(
            session, slug=campaign, session=session_id)}


# --------------------------------------------------------------- lookup

#: Entities a table may reach: the books it draws on, plus what it wrote.
#:
#: SCOPED BY BOOK, BECAUSE A NAME BELONGS TO THE ADVENTURE THAT SAYS IT. The
#: mention scan once read every book's entities against one book's prose and
#: produced 332 cross-book mentions; a search that offered a DM running one
#: adventure the cast of another would be the same mistake with a person in the
#: loop instead of a script. `DRAWS_ON` is already the record of which books a
#: table set out with.
#:
#: PREFIX MATCHES RANK ABOVE CONTAINED ONES. Somebody typing "bar" wants
#: Barovia before they want "Blood of the Vine Tavern", and a search that makes
#: a DM read the whole list mid-session is a search they stop using.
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


#: The same search, narrowed to what this table has been shown.
#:
#: A SEARCH BOX IS THE EASIEST LEAK IN ANY PRODUCT. Every screen can be gated
#: and the box still answers "does an entity called Strahd exist" with a yes.
#: So the player's query is anchored on the reveal, like every other player
#: query here, and it returns the name the table knows rather than the true one.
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

    A ROW CAP THE CALLER CANNOT LIFT PAST 50. This is the shape every read the
    model can reach already has, and it is worth keeping on a read a person
    reaches too: a search box that can ask for the whole graph is a search box
    that will, on the evening the graph is largest.
    """
    if not q.strip():
        return {"found": []}
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=_reader(http)) == player.DM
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


#: The atlas, narrowed to places the table has been told about.
#:
#: LISTING MAPS IS LISTING PLACE NAMES. Every pin on every map can be hidden
#: and the sidebar still tells a player that Castle Ravenloft exists, which is
#: the same leak the search box was.
#: THE PLACE PRINTS UNDER THE NAME THE TABLE LEARNED IT BY -- the same
#: coalesce CAST_PLAYER makes on `g.as_name`. `m.name` is DM-typed free prose
#: (channel 12, NARROWS) and stays raw: the DM names their own maps for their
#: table.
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
        if player.audience(session, slug=campaign,
                           reader=_reader(http)) == player.DM:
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

    THE ONE CHOKE POINT for the map's half of visibility. The route decides the
    audience from the seat and hands `maps.pins` a boolean it computed; the
    client never gets to assert it. Note the shape: the hidden pins are not
    fetched and filtered, they are never selected -- a filter applied after a
    read is one refactor away from being dropped.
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
    #: `yes`, `no` or `maybe`. Note what is NOT here: who is answering.
    answer: str = ""
    session: str = ""


@router.get("/sittings")
def read_sittings(http: Request, campaign: str) -> dict:
    """Every proposed evening: counts for everyone, names for the DM.

    THE COUNTS ARE THE PRODUCT; THE NAMES ARE PII. `p.reader` is a login
    email for account-seated players, and the old payload shipped every
    answerer's address to every browser at the table -- while `Sittings.tsx`
    only ever rendered lengths. `mine` rides along so a player's buttons can
    show their own answer without the payload naming anybody else's, and
    silence still comes back as its own number.
    """
    reader = _reader(http)
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=reader) == player.DM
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
            # `who_said`, not `who` -- `Sittings.tsx` already has a `who:
            # Whoami` prop for the viewer's own identity, and this is the
            # roster of everyone else's answers. Nothing reads this field
            # yet, but the name collision would be a trap for whoever does.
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

    THE ANSWERER COMES FROM THE SEAT, NOT THE BODY. There is no `reader` field
    to fill in, for the same reason the map takes no `asDM` flag: a field a
    client fills in is a field a client can fill in wrongly, and "somebody
    marked me unavailable" is a bug that looks exactly like a scheduling
    disagreement.

    NO `guard` HERE, DELIBERATELY, and it is the one write on this router that
    does not take one -- answering is what a PLAYER is for, and requiring
    ownership would mean only the DM could ever reply. What stops a player
    writing anything else is that this route can only ever set one property on
    one edge, keyed to the reader the gate identified.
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

    THE PARTY IS JUST A HOLDER. `hb:<slug>:the-party` is an entity like any
    other, so there is no separate party-inventory route and no second shape
    for a caller to get wrong.

    A PLAYER SEES THE PARTY'S POCKETS AND NOBODY ELSE'S. The full ledger names
    every holder, so reading it would tell a player that somebody called Strahd
    is carrying a tome. An NPC's inventory is the DM's material, and "party
    inventory" already says whose this is.
    """
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=_reader(http)) == player.DM
        if not as_dm:
            return {"held": inventory.party_ledger(session, slug=campaign)}
        if holder:
            return {"held": inventory.held_by(session, slug=campaign,
                                              holder=holder)}
        return {"held": inventory.ledger(session, slug=campaign)}


@router.get("/inventory/provenance")
def read_provenance(http: Request, campaign: str, item: str) -> dict:
    """Every hand this item has passed through. The reason time is a property
    rather than a second graph.

    GATED, AND UNTIL RECENTLY IT WAS NOT. This route took no `Request` at
    all, so it could not even ask who was calling -- every reader, seated
    player included, got the unfiltered history back, NPCs and all.

    A PLAYER IS GATED ON BOTH ENDS, NOT JUST ON THE HOLDERS. The first fix
    filtered the hands and let any `$item` through, which meant a seated
    player naming an id from `SEARCH_PLAYER` could learn that a revealed NPC
    had been carrying something the party has never seen. `provenance_player`
    now answers at all only for an item this table has a claim on -- one the
    party holds or once held, or one that has been revealed -- and then names
    only the holders the table may be told about. Both gates live in
    `PROVENANCE_PLAYER`, whose comment is the place they are argued.
    """
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=_reader(http)) == player.DM
        if as_dm:
            return {"held_by": inventory.provenance(session, slug=campaign,
                                                    item=item)}
        return {"held_by": inventory.provenance_player(
            session, slug=campaign, item=item)}


def _may_move(http: Request, campaign: str, item: str, holder: str) -> None:
    """The owner may move anything; a seated player may move the table's own,
    and only between the table's own hands.

    NOT A WEAKENING OF `guard`, A SECOND DOOR BESIDE IT. `guard` still decides
    everything else on this router, and the only thing this admits is a person
    with a chair at this table moving something the table already shares.

    BOTH ENDS ARE CHECKED, because only one of them was and the ledger is
    one-way. The source is spec 6's own predicate -- the party, or a PC of this
    campaign -- and `pc_holds` is what makes returning an item to the pile, or
    passing it to another player, work at all: taking it closed the party's
    holding, so `party_holds` alone answered "no" to the second half of every
    move it had just allowed the first half of. The destination is the SAME
    predicate applied to where the thing lands, because `inventory.OPEN`
    matches a holder by `id` with no campaign and no plane: unbounded, that
    door hands the party's sword to `cos:strahd-von-zarovich` and no route in
    this API takes it back.

    THIS FAST PATH SKIPS `guard`, AND THEREFORE SKIPS AUTO-CLAIM. `guard` takes
    an unowned campaign for whoever first writes to it; a player moving an item
    at an unclaimed table comes through here instead and does NOT become its
    owner. That is intended -- picking up a dagger is not a claim on somebody
    else's game -- and it is the one behaviour of `guard` this door deliberately
    does not reproduce.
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

    THE RESPONSE ITSELF IS A CHANNEL. `_may_move` admits a seated player
    moving the party's own item, and this route hands its `inventory.give`
    row straight back as the 200 body -- so a true name printed there would
    be the same leak `PARTY_LEDGER` closed on the read side, reopened on the
    write side. `as_dm` picks `OPEN` or `OPEN_PLAYER` the same way
    `read_inventory` picks `ledger` or `party_ledger`; the DM's own call is
    untouched, because an alias is something the DM chose to show the table,
    never something hidden from the DM.
    """
    _may_move(http, request.campaign, request.item, request.holder)
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=request.campaign, reader=_reader(http)) == player.DM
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
    """Put it down. The holding CLOSES; it is not deleted -- that the party
    carried the Sunsword for six sessions stays true.

    `holder` IS WHOSE HANDS IT LEAVES, and it goes through the same predicate a
    destination does: a player may close a holding of the party's or of a PC of
    this table, and nobody else's."""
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
    #: The seat the character hangs under; empty means the caller's own.
    #: Naming somebody else's seat is the DM's move alone -- and the field is
    #: NOT called `reader`, because the ownership sweep forbids these routes
    #: reading a reader off the body, which is exactly right: WHO is acting
    #: comes from the gate; whose SEAT gets the character is the DM's input.
    player: str = ""
    pc: str = ""


def _at_this_table(http: Request, campaign: str) -> str:
    """Membership, the predicate `roles.tables_for` already answers: does this
    reader belong at THIS table -- by ownership or by either chair.

    A reader with no seat gets nothing (spec §4). The unidentified reader of
    an open deployment is let through, the same ruling `_for_player` makes:
    with `ACCESS_TOKENS` unset there is one person at the machine and it is
    their table.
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

    A THIRD DOOR BESIDE `guard` AND `_may_move`, not a route that skipped
    them: minting your own character needs no ownership claim on the table
    at all, so the fast path here is a plain identity comparison against the
    reader the gate identified. Naming somebody ELSE's seat in `player`
    falls through to `dm_only` -- the same second-door shape `_may_move`
    uses beside `guard` -- so a non-DM caller doing that is refused by a REAL
    check on the caller's chair, not by the route trusting its own body.
    Requiring ownership here instead would mean only the DM could ever have
    a character, which is why this earns a place in `OWNERSHIP_CHECKS`
    beside `guard` rather than being folded into `PLAYER_WRITES`: this
    route's write is not narrowed to a single property on an edge keyed to
    the reader, it names an arbitrary seat, so the write sweep's usual
    exemption is the wrong tool and a real authority check is the right one.
    """
    reader = _reader(http)
    if seat_for and seat_for != reader:
        dm_only(http, campaign,
               why="only the DM may make a character for another seat")
    elif not reader:
        raise HTTPException(
            status_code=401,
            detail="a character needs a seat, and this deployment has not "
                   "identified you; name one in `player`")
    return reader


def _shaped(row: dict, *, reader: str, as_dm: bool) -> dict:
    """One character's wire shape.

    `mine` AND `by_me` ARE COMPUTED HERE, AGAINST THE EXACT READER, because
    the names handed out are display-shaped for a non-DM (`_seat_name`, the
    /seats ruling) and a local part cannot be compared to an email on the
    client. The DM keeps exact reader strings for the reason /seats gives:
    administering seats needs them.
    """
    shaped = dict(row)
    # AN EMPTY READER MATCHING AN EMPTY SEAT OR STAMP IS THE OPEN DEPLOYMENT
    # SEEING ITS OWN CHARACTER. `reader` is `""` there for every request (see
    # `/character/active`'s docstring), and a character minted with no seat
    # named gets `player == ""` (`_may_mint`'s `seat_for = request.player or
    # reader`), an unstamped write stamps `by` with that same `""` -- so the
    # single local person's own character, and their own damage, compared
    # `"" == ""` under a `bool(reader) and` guard on EITHER field. That
    # guard short-circuited to False before the comparison ever ran, so
    # `mine` was always False and `by_me` always False for that person: the
    # Character room's mint door never closed and their own edit read as
    # somebody else's. Both guards are gone for the same reason. On a GATED
    # deployment `reader` is never `""` (`ReaderGate` refuses an
    # unidentified caller before any route runs), so this branch is
    # unreached there and an empty `player`/`by` -- data from before this
    # design existed, say -- still correctly reads as not-me.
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
    """Mint a character and its vitals under a seat; the seat's first is
    born active.

    OWN SEAT, OR THE DM (spec §6), enforced by `_may_mint`. A player creates
    for themselves; only the DM may name another seat in `player`.
    """
    reader = _may_mint(http, request.campaign, request.player)
    seat_for = request.player or reader
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: characters.create(
                tx, slug=request.campaign, player=seat_for,
                name=request.name.strip(), hp_max=request.hp_max,
                by=reader, at=now_iso()))
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


@router.get("/characters")
def list_characters(http: Request, campaign: str) -> dict:
    """Every character at the table, grouped under its seat -- any seat may
    read it: the party knows each other's hit points."""
    reader = _at_this_table(http, campaign)
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=reader) == player.DM
        rows = characters.roster(session, slug=campaign)
    return {"characters": [
        _shaped(r, reader=reader, as_dm=as_dm) for r in rows]}


@router.get("/character")
def read_character(http: Request, campaign: str, pc: str) -> dict:
    """One character with vitals and attribution. The room renders `by`/`at`
    whenever the last writer was not the reader looking -- `by_me` is that
    comparison, made server-side where the exact reader still exists."""
    reader = _at_this_table(http, campaign)
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=reader) == player.DM
        row = characters.one(session, slug=campaign, pc=pc)
    if row is None:
        raise HTTPException(status_code=404,
                            detail=f"no character {pc!r} at this table")
    return _shaped(row, reader=reader, as_dm=as_dm)


@router.post("/character/active")
def choose_active_character(http: Request, request: CharacterRequest) -> dict:
    """Choose which of THIS reader's characters is active.

    OWN SEAT ONLY, DELIBERATELY -- which character a person is currently
    playing is not the DM's call, even though their hit points are (spec
    §6). The refusal lives in `characters.set_active`'s MATCH: a pc the
    reader does not play matches nothing, so nothing is cleared and the
    ValueError comes back as the 403.

    THE OPEN DEPLOYMENT NAMES ITS OWN SEAT, THE SAME WAY MINTING DOES.
    `auth.gated()` false means `ACCESS_TOKENS` is unset and no account
    exists -- there is one person at the machine, running their own game
    (the same ruling `_at_this_table` and `_may_mint` make), and `reader`
    is `""` for every request there because `ReaderGate` never stamps a
    `scope["reader"]` at all when the deployment is open. Refusing them for
    being unidentified would mean that person could mint two characters
    (`_may_mint` already lets them, by naming a seat in `player`) and never
    switch between them -- the spec's §5 switcher, permanently unreachable
    on the one deployment shape this codebase is built to run on a laptop
    with. So on the open deployment the seat comes from `request.player`,
    the same field `_may_mint` reads to name a seat when nobody is
    identified.

    THIS DOES NOT WEAKEN THE GATED CASE. `ReaderGate` refuses an
    unauthenticated request under `/api` before any route runs whenever
    `auth.gated()` is true, so `reader` is never `""` here on a gated
    deployment -- `request.player` is never consulted, and own-seat-only
    (DM included) is exactly what `characters.set_active`'s MATCH already
    enforced.
    """
    reader = _reader(http)
    if not reader:
        if auth.gated():
            raise HTTPException(
                status_code=401,
                detail="choosing needs somebody to be choosing, and this "
                       "deployment has not identified you")
        # THE OPEN DEPLOYMENT: nobody is identified, so the seat is
        # whichever one this request names -- see above.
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
    #: FORBID, NOT THE DEFAULT `ignore`. `characters.WRITABLE`'s own docstring
    #: says a key outside the writable set is "refused, not ignored -- silently
    #: dropping a typo'd field would make 'my heal didn't land' a bug that
    #: looks like a rules disagreement." A plain `BaseModel` drops unknown keys
    #: before `_clean` ever sees them, which is exactly that silent drop: a
    #: `hp_curent` typo alongside a real field returned 200 with the typo
    #: discarded and the real field applied. `extra="forbid"` refuses the
    #: whole request instead, so the typo is a 422 the sender can see rather
    #: than a heal that quietly did not land.
    model_config = ConfigDict(extra="forbid")

    campaign: str
    pc: str
    hp_current: int | None = None
    hp_max: int | None = None
    temp: int | None = None
    hit_dice_left: int | None = None
    saves_ok: int | None = None
    saves_fail: int | None = None
    conditions: list[str] | None = None
    notes: str | None = None


def _may_write_vitals(http: Request, campaign: str, pc: str) -> str:
    """The character's OWN player, or the campaign's DM. Nobody else, ever.

    A FIFTH DOOR, AND DELIBERATELY NOT SHAPED LIKE `_may_mint`'s. `_may_mint`
    asks "is this table yours" -- a plain identity check that falls through
    to `dm_only`, which is an OWNERSHIP question about the campaign.
    `write_character_state`'s one departure from reader-scoped writes is a
    different question entirely: "are you this CHARACTER's own player, or
    this table's OWNER" -- a role check against `pc`'s owner
    (`characters.player_of`) and this table's audience (`player.audience`,
    which under the no-co-DM ruling answers `DM` for the campaign owner and
    for nobody a mere seat could ever produce), with no ownership CLAIM
    involved at all. Folding both questions into one
    helper would blur `/character/active`'s refusal of the DM together with
    this route's admission of the DM -- exactly the asymmetry spec §4/§6
    insist stays apart. So this helper shares no code with `_may_mint`: it
    checks its own two facts and raises its own two refusals.

    404 BEFORE 403, on purpose: an unknown `pc` is not a permissions
    question yet, and answering 403 for it would tell a prober that a name
    they guessed exists at this table under somebody else's seat.
    """
    reader = _reader(http)
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=reader) == player.DM
        owner = characters.player_of(session, slug=campaign, pc=pc)
    if not owner:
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

    OWN PLAYER, OR THE DM -- the one departure from reader-scoped writes,
    because "take twelve damage" is a thing the DM says and marks (spec §4).
    The obligation that buys it: every write stamps `by`/`at`, and the room
    shows them whenever the last writer was not the reader looking. Nobody
    else, ever: another seated player and a seatless reader are both refused
    by `_may_write_vitals`.
    """
    reader = _may_write_vitals(http, request.campaign, request.pc)
    fields = request.model_dump(exclude_none=True, exclude={"campaign", "pc"})
    try:
        with neo4j_session() as session:
            return session.execute_write(lambda tx: characters.write_state(
                tx, slug=request.campaign, pc=request.pc, fields=fields,
                by=reader, at=now_iso()))
    except ValueError as bad:
        raise HTTPException(status_code=400, detail=str(bad)) from bad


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

    THE CARD IS THE GATE, the rule `homebrew.py` opens with. A model proposes,
    a person looks, one step applies -- so a draft is bytes handed back to the
    browser, and nothing reaches the graph or the disk until the DM presses
    keep. A route that stored first would fill the asset store with pictures
    nobody chose, each one stamped `generated` and each one findable.

    AND THE DRAFT IS NOT SERVER STATE, for the reason the generation flow gives:
    a server-side draft dies on restart, and a store flow that depends on a
    session surviving is a store flow that loses work.
    """
    guard(http, request.campaign)
    import base64

    from openai import AsyncOpenAI

    from backend.campaign import imagining
    from backend.campaign import reader as shaping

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

    # THE BOOK'S OWN SENTENCES, quoted by the same code that quotes them to a
    # reader. A second extractor here would drift from what the profile shows,
    # and the prompt would stop matching the evidence beside it.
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
        made = await AsyncOpenAI(api_key=settings.openai_api_key).images.generate(
            model=generator, prompt=prompt, n=1, size="1024x1024")
    except Exception as failed:  # noqa: BLE001 -- the provider's message is
        # the useful half; swallowing it costs an afternoon, which is the
        # ruling `post` in the frontend client already makes.
        raise HTTPException(status_code=502, detail=str(failed)) from failed

    payload = made.data[0]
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

    THE ROUTE CANNOT NAME THE ORIGIN, exactly as the upload route cannot. It
    calls `store_generated`, which can only ever stamp `generated` and refuses
    an asset that will not say what produced it.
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

    THE ROUTE CANNOT NAME THE ORIGIN. It calls `store_upload`, which can only
    ever stamp `uploaded` -- there is no parameter here to get wrong and no
    request field a client could set to `book`. That is the same rule that
    makes `plane:'canon'` the seed loader's alone.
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
    # CONTENT-ADDRESSED, so the same picture uploaded twice is one file and
    # re-writing it would only ever write identical bytes.
    if not path.exists():
        path.write_bytes(payload)

    with neo4j_session() as session:
        return session.execute_write(lambda tx: assets.store_upload(
            tx, sha256=sha, media_type=file.content_type, campaign=campaign,
            uploaded_by=_reader(http), created_at=now_iso()))


@router.get("/asset/{asset_id}")
def read_asset(asset_id: str) -> FileResponse:
    """Serve the bytes.

    THE PATH IS DERIVED FROM THE STORED HASH, never from the request. The id
    arrives from a URL, so it is looked up and the hash the GRAPH holds picks
    the file -- an id carrying `../` reaches nothing, because it is a lookup
    key and never a path segment.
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

    THE CAPTION TRAVELS WITH THE PICTURE. `assets.CAPTION` lives beside the
    property that decides it so the words a DM reads cannot drift from the
    origin they describe.

    ANSWERED THROUGH `may_see`, because a portrait listing is two leaks in
    one: the asset ids (which unlock `/asset/{id}`, whose 256-bit ids are
    unguessable only while nothing hands them out) and the bare existence of
    a portrait ("someone is imagining this entity"). An entity this reader
    may not see returns the same empty list as an entity nobody has drawn,
    so the route is an oracle for neither.
    """
    with read_only_session() as session:
        if not player.may_see(session, slug=campaign, reader=_reader(http),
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
