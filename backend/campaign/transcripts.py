"""What was actually said at the table, put where the graph can read it.

A transcript is evidence, not assertion: it becomes campaign-plane `:Section`
nodes plus `:Mention`s of names already known, and never mints an entity or a
relationship. Scanning reuses `homebrew.rescan`. A re-upload replaces, never
appends. Ids are `hb:<slug>:session-<n>-t<i>` so `delete_campaign` sweeps them.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Chars of recording per section: big enough to be a scene (co-occurrence),
#: small enough to quote.
CHUNK_CHARS = 1800


@dataclass(frozen=True)
class Said:
    """One turn at the table. `speaker` is a person, never a character."""

    speaker: str
    text: str
    role: str = ""


def section_id(slug: str, number: int, part: int) -> str:
    return f"hb:{slug}:session-{number}-t{part}"


def chunk(said: list[Said], budget: int = CHUNK_CHARS) -> list[list[Said]]:
    """Pack turns into sections, never splitting one (a split name is never found)."""
    packed: list[list[Said]] = []
    run: list[Said] = []
    size = 0
    for turn in said:
        cost = len(turn.speaker) + len(turn.text) + 2
        if run and size + cost > budget:
            packed.append(run)
            run, size = [], 0
        run.append(turn)
        size += cost
    if run:
        packed.append(run)
    return packed


def render(said: list[Said]) -> str:
    """`Speaker: what they said`, one per line; the speaker is part of the text."""
    return "\n".join(f"{turn.speaker}: {turn.text}".strip() for turn in said)


CLEAR = """
MATCH (:Session {id:$session, campaign:$slug})-[:TRANSCRIBED_AS]->(s:Section)
OPTIONAL MATCH (m:Mention)-[:IN_SECTION]->(s)
DETACH DELETE m, s
RETURN count(s) AS n
"""

WRITE = """
MATCH (c:Campaign {slug:$slug}), (sess:Session {id:$session, campaign:$slug})
CREATE (s:Section {
  id:$id, heading:$heading, text:$text, plane:'campaign', campaign:$slug,
  kind:'transcript', index:$index, spoken_by:$speakers
})
MERGE (c)-[:HAS_SECTION]->(s)
MERGE (sess)-[:TRANSCRIBED_AS]->(s)
RETURN s.id AS id
"""

#: Planned scenes the recording appears to have touched. A suggestion only:
#: it writes no `COVERED` edge, which stays the DM's claim.
TOUCHED = """
MATCH (sess:Session {id:$session, campaign:$slug})-[:PLANNED]->(scene:Section)
MATCH (:Mention)-[:REFERS_TO]->(e:Entity)<-[:REFERS_TO]-(:Mention)-[:IN_SECTION]->(scene)
WITH scene, e
MATCH (t:Mention)-[:REFERS_TO]->(e)
MATCH (t)-[:IN_SECTION]->(said:Section {kind:'transcript', campaign:$slug})
MATCH (sess)-[:TRANSCRIBED_AS]->(said)
WITH scene, collect(DISTINCT e.name) AS names
RETURN scene.id AS section_id, scene.heading AS heading, names,
       size(names) AS shared
ORDER BY shared DESC, scene.id
LIMIT 25
"""


def record(tx, *, slug: str, session: str, number: int,
           said: list[Said], budget: int = CHUNK_CHARS) -> dict:
    """Store what was said and link it to names the graph already knows.

    Returns counts so a DM can tell at a glance whether it was the right file.
    """
    from backend.campaign import homebrew

    cleared = tx.run(CLEAR, {"slug": slug, "session": session}).single()["n"]

    written: list[str] = []
    for index, part in enumerate(chunk(said, budget)):
        row = tx.run(WRITE, {
            "slug": slug, "session": session,
            "id": section_id(slug, number, index),
            "heading": f"Session {number}, part {index + 1}",
            "text": render(part), "index": index,
            "speakers": sorted({turn.speaker for turn in part if turn.speaker}),
        }).single()
        if row is None:
            raise ValueError(
                f"no session {session!r} on table {slug!r} to transcribe")
        written.append(row["id"])

    scanned = 0
    for one in written:
        scanned += homebrew.rescan(tx, slug=slug, section_id=one)["scanned"]

    return {"replaced": cleared, "sections": len(written),
            "mentions": scanned, "turns": len(said)}


def touched(tx, *, slug: str, session: str) -> list[dict]:
    """Planned scenes whose cast the recording names. A prompt, not a record."""
    return [dict(r) for r in tx.run(TOUCHED, {"slug": slug, "session": session})]
