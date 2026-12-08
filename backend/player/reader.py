"""The one place that decides what a player may see.

Default deny, positive grants: a player sees nothing until a DM reveals it, because an
accidental reveal cannot be taken back while an accidental concealment costs one click.
Every player-reachable read comes through here, and no function offers someone else's view.
The filter lives in the query pattern (anchored on `REVEALED`), never applied after a read,
and models are seeded with `visible_ids` rather than told a secret and asked to hide it.
Entity grants ("you know this exists") and section grants ("you have read this") are
separate. Anything from a `:Book {reference: true}` rulebook is public; set true only.
"""

from __future__ import annotations

from backend.campaign import roles

DM = roles.DM
PLAYER = roles.PLAYER

#: Public because it comes from a rulebook. Derived in the query, never passed in:
#: a caller-supplied prefix like `''` would make the whole graph public.
PUBLIC = """
  EXISTS {
    MATCH (b:Book) WHERE b.reference = true AND %s STARTS WITH b.slug + ':'
  }
"""


def public_clause(alias: str) -> str:
    """The rulebook test for one bound variable."""
    return PUBLIC % f"{alias}.id"


GRANT = """
MATCH (c:Campaign {slug:$slug}), (t) WHERE t:Entity OR t:Section
WITH c, t WHERE t.id = $target
MERGE (c)-[g:REVEALED]->(t)
SET g.campaign = $slug, g.at_session = $at_session, g.as_name = $as_name
RETURN t.id AS id, coalesce(g.as_name, '') AS as_name
"""

REVOKE = """
MATCH (:Campaign {slug:$slug})-[g:REVEALED]->(t) WHERE t.id = $target
DELETE g RETURN count(g) AS n
"""

REVEALED = """
MATCH (:Campaign {slug:$slug})-[g:REVEALED]->(t)
RETURN t.id AS id, coalesce(t.name, t.heading) AS name,
       [l IN labels(t) WHERE l <> 'Entity'] AS labels,
       coalesce(g.as_name, '') AS as_name,
       coalesce(g.at_session, '') AS at_session
ORDER BY name
"""

#: One entity, as a player may have it. Every clause is anchored on a grant: the
#: entity, each quote's section, and each connection's far end must be revealed.
ENTITY_PLAYER = """
MATCH (c:Campaign {slug:$slug}), (e:Entity {id:$id})
WHERE (c)-[:REVEALED]->(e) OR """ + public_clause("e") + """
OPTIONAL MATCH (c)-[g:REVEALED]->(e)
OPTIONAL MATCH (e)<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(sec:Section)
WHERE (c)-[:REVEALED]->(sec) OR """ + public_clause("sec") + """
RETURN e.id AS entity_id,
       // THE NAME THE TABLE KNOWS IT BY. Revealing under an alias is how a
       // party actually meets somebody: the coachman for three sessions
       // before Strahd. The true name is not in this payload at all.
       CASE WHEN coalesce(g.as_name, '') <> '' THEN g.as_name ELSE e.name END
         AS name,
       e.kind AS kind, e.plane AS plane, e.role AS role,
       labels(e) AS labels, null AS own_section,
       e.named_by_book AS named_by_book,
       // `invented` IS THE DM'S NOTE TO THEMSELVES. It lists which parts of a
       // character the model supplied -- "his name" -- and a player reading it
       // learns which bits of their world were made up on the spot and which
       // came from the book. That is a fact about the AUTHORSHIP, useful to
       // the person writing and corrosive to the person playing.
       null AS invented,
       collect(DISTINCT {
         section_id: sec.id, heading: sec.heading, plane: sec.plane,
         text: sec.text, offsets: m.offsets
       }) AS named_in,
       [(e)-[r]->(far:Entity)
         WHERE NOT type(r) IN $plumbing
           AND ((c)-[:REVEALED]->(far) OR """ + public_clause("far") + """)
         | {dir: 'out', rel: type(r), status: r.status,
            // THE NAME THE TABLE KNOWS THE FAR END BY -- the same coalesce
            // CAST_PLAYER makes. Without it, a revealed neighbour's dossier
            // printed the aliased entity's true name in its Connections rail.
            other: CASE WHEN coalesce(
                     [(c)-[gf:REVEALED]->(far) | gf.as_name][0], '') <> ''
                   THEN [(c)-[gf:REVEALED]->(far) | gf.as_name][0]
                   ELSE far.name END,
            other_id: far.id,
            other_labels: labels(far), other_plane: far.plane}]
       +
       [(e)<-[r]-(near:Entity)
         WHERE NOT type(r) IN $plumbing
           AND ((c)-[:REVEALED]->(near) OR """ + public_clause("near") + """)
         | {dir: 'in', rel: type(r), status: r.status,
            other: CASE WHEN coalesce(
                     [(c)-[gn:REVEALED]->(near) | gn.as_name][0], '') <> ''
                   THEN [(c)-[gn:REVEALED]->(near) | gn.as_name][0]
                   ELSE near.name END,
            other_id: near.id,
            other_labels: labels(near), other_plane: near.plane}]
       AS connections
"""

#: One section, as a player may have it. Same columns as the DM's query (shared
#: shaping code); only the rows differ: a mention needs its entity revealed, and a
#: connection needs both ends revealed.
SECTION_PLAYER = """
MATCH (c:Campaign {slug:$slug}), (s:Section {id:$id})
WHERE (c)-[:REVEALED]->(s) OR """ + public_clause("s") + """
OPTIONAL MATCH (named:Entity)<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(s)
WHERE (c)-[:REVEALED]->(named) OR """ + public_clause("named") + """
OPTIONAL MATCH (c)-[gn:REVEALED]->(named)
OPTIONAL MATCH (named)-[edge]->(far:Entity)
WHERE ((c)-[:REVEALED]->(far) OR """ + public_clause("far") + """)
  AND (far)<-[:REFERS_TO]-(:Mention)-[:IN_SECTION]->(s)
  AND coalesce(edge.status,'') <> 'rejected'
  AND NOT type(edge) IN $plumbing
OPTIONAL MATCH (c)-[gf:REVEALED]->(far)
RETURN s.id AS section_id, s.heading AS heading, s.text AS text,
       s.plane AS plane, s.kind AS kind,
       null AS describes, null AS chapter,
       s.invented AS invented, s.from_canon AS from_canon,
       s.from_yours AS from_yours, s.from_context AS from_context,
       s.edited AS edited,
       [] AS cites,
       collect(DISTINCT {
         entity_id: named.id,
         name: CASE WHEN coalesce(gn.as_name, '') <> ''
               THEN gn.as_name ELSE named.name END,
         kind: named.kind,
         plane: named.plane,
         // THE PRINTED FORM WINS -- `surface` must match the prose so the
         // reader can underline it, and the prose is conceded under the
         // 2026-09-09 ruling. Only the LAST-RESORT fallback (no recorded
         // surface at all) is aliased: it was never the printed form, just
         // a guess, and the guess must not out the alias.
         surface: coalesce(m.display_name, m.surface,
                           CASE WHEN coalesce(gn.as_name, '') <> ''
                           THEN gn.as_name ELSE named.name END)
       }) AS mentions,
       collect(DISTINCT {
         from: CASE WHEN coalesce(gn.as_name, '') <> ''
               THEN gn.as_name ELSE named.name END,
         from_id: named.id,
         rel: type(edge),
         to: CASE WHEN coalesce(gf.as_name, '') <> ''
             THEN gf.as_name ELSE far.name END,
         to_id: far.id, plane: far.plane, status: edge.status
       }) AS connections
"""

#: Everyone the table has met: a projection of `REVEALED` grants, not a new rule.
#: `name` is the name the table learned (`as_name` wins). Only NAME fields carry that
#: guarantee: `id` may embed the canon slug (ruled 2026-09-09: an alias is a display
#: convenience, not a secret; held by tests/test_api/test_rooms.py), and `blurb`
#: (`e.role`) is DM prose that may name someone. `invented` must stay absent.
#: The portrait rides here to avoid N+1 calls, ordered as `assets.PORTRAITS` orders it.
CAST_PLAYER = """
MATCH (:Campaign {slug:$slug})-[g:REVEALED]->(e:Entity)
OPTIONAL MATCH (e)-[r:PORTRAYED_BY]->(a:Asset)
WHERE r.campaign = $slug OR r.campaign IS NULL
WITH e, g, a, coalesce(r.primary, false) AS primary
ORDER BY primary DESC, a.id
WITH e, g, collect(a.id) AS portraits
RETURN e.id AS id,
       CASE WHEN coalesce(g.as_name, '') <> '' THEN g.as_name ELSE e.name END AS name,
       coalesce(e.kind, '') AS kind,
       coalesce(g.as_name, '') AS as_name,
       coalesce(g.at_session, '') AS at_session,
       coalesce(e.role, '') AS blurb,
       coalesce(head(portraits), '') AS portrait,
       // WHERE THE FIGURE ITSELF CAME FROM, NOT WHERE ITS NAME CAME FROM.
       // `as_name` is a property of the REVEALED edge -- what the DM chose to
       // call this figure at reveal time -- and says nothing about whether
       // the figure is canon or homebrew. `plane` is the field every other
       // provenance line in this product reads for that question (see
       // `ENTITY_PLAYER` above and `EntityProfile.tsx`), so the Cast room
       // reads the same field rather than inventing a second answer to it.
       coalesce(e.plane, '') AS plane
ORDER BY name
"""


def cast_for(tx, *, slug: str, reader: str) -> list[dict]:
    """Everyone this table has met. `reader` is unused today; it keeps a later
    per-player rule a change here rather than at every call site."""
    return [dict(r) for r in tx.run(CAST_PLAYER, {"slug": slug})]


VISIBLE_IDS = """
MATCH (:Campaign {slug:$slug})-[:REVEALED]->(t)
RETURN collect(t.id) AS ids
"""

#: Join edges that assert nothing about the world. Keep identical to the DM query's
#: list so both views agree on what counts as a connection.
PLUMBING = [
    "REFERS_TO", "IN_SECTION", "ALIAS_OF", "CO_OCCURS_WITH", "USES_ALIAS",
    "DESCRIBES", "HAS_SECTION", "HAS_CHAPTER", "NEXT", "REVEALED",
]


def audience(tx, *, slug: str, reader: str) -> str:
    """Which chair this reader is in, defaulting to the narrow one.

    An empty reader is the DM only because `ACCESS_TOKENS` unset is the local
    one-person case. Every other unknown falls to the player view, so a seating
    bug is a closed door rather than a spoiler.
    """
    if not reader:
        return DM
    return DM if roles.role_of(tx, slug=slug, reader=reader) == DM else PLAYER


def reveal(tx, *, slug: str, target: str, at_session: str = "",
           as_name: str = "") -> dict:
    """Hand something to the table, optionally under another name.

    An unstamped reveal takes the current session so the log writes itself; an
    explicit `at_session` wins.
    """
    from backend.campaign import sessions

    row = tx.run(GRANT, {
        "slug": slug, "target": target,
        "at_session": at_session or sessions.current(tx, slug=slug),
        "as_name": as_name}).single()
    if row is None:
        raise ValueError(f"nothing called {target!r} on table {slug!r}")
    return dict(row)


def conceal(tx, *, slug: str, target: str) -> int:
    """Take it back off the table. Removes the grant, not what anyone already saw:
    that is why the default is deny."""
    return tx.run(REVOKE, {"slug": slug, "target": target}).single()["n"]


def revealed(tx, *, slug: str) -> list[dict]:
    """Everything this table has been shown. The DM's audit of their own game."""
    return [dict(r) for r in tx.run(REVEALED, {"slug": slug})]


#: What the table learned, by the night they learned it. Derived from sessions and
#: stamped grants, never stored, and player-safe by construction: it reports only
#: grants. `plane` rides along so the Journal can tell book from table.
LOG = """
MATCH (c:Campaign {slug:$slug})-[g:REVEALED]->(t)
OPTIONAL MATCH (s:Session {id:g.at_session, campaign:$slug})
WITH s, collect({
  id: t.id,
  name: CASE WHEN coalesce(g.as_name, '') <> '' THEN g.as_name
             ELSE coalesce(t.name, t.heading) END,
  kind: CASE WHEN t:Section THEN 'scene' ELSE 'who' END,
  plane: coalesce(t.plane, '')
}) AS learned
RETURN coalesce(s.number, 0) AS number, coalesce(s.title, '') AS title,
       coalesce(s.held_on, '') AS held_on, learned
ORDER BY number DESC
"""


def log(tx, *, slug: str) -> list[dict]:
    """The adventure so far, newest night first. Unstamped reveals are night zero,
    kept rather than dropped."""
    return [dict(r) for r in tx.run(LOG, {"slug": slug})]


def visible_ids(tx, *, slug: str) -> list[str]:
    """What a model may be seeded with when it answers a player.

    Seeded, not filtered: a model told the secret has the secret.
    """
    row = tx.run(VISIBLE_IDS, {"slug": slug}).single()
    return list(row["ids"]) if row else []


MAY_SEE = """
MATCH (c:Campaign {slug:$slug}), (t) WHERE t.id = $target
RETURN ((c)-[:REVEALED]->(t) OR """ + PUBLIC % "t.id" + """) AS ok
"""


def may_see(tx, *, slug: str, reader: str, target: str) -> bool:
    """The single question, asked in one place, of the graph (grant or rulebook)."""
    if audience(tx, slug=slug, reader=reader) == DM:
        return True
    row = tx.run(MAY_SEE, {"slug": slug, "target": target}).single()
    return bool(row and row["ok"])


def entity_for(tx, *, slug: str, reader: str, entity_id: str, dm_query: str,
               dm_params: dict) -> dict | None:
    """One entity, as this reader may have it.

    The player's view is its own query, not the DM's plus a filter: the difference
    is which rows exist, and that belongs in the pattern.
    """
    if audience(tx, slug=slug, reader=reader) == DM:
        row = tx.run(dm_query, dm_params).single()
        return dict(row) if row else None
    row = tx.run(ENTITY_PLAYER, {
        "slug": slug, "id": entity_id, "plumbing": PLUMBING}).single()
    return dict(row) if row else None


def section_for(tx, *, slug: str, reader: str, section_id: str,
                dm_query: str, dm_params: dict) -> dict | None:
    """One section's prose, if this reader has been given it."""
    if audience(tx, slug=slug, reader=reader) == DM:
        row = tx.run(dm_query, dm_params).single()
        return dict(row) if row else None
    row = tx.run(SECTION_PLAYER, {
        "slug": slug, "id": section_id, "plumbing": PLUMBING}).single()
    return dict(row) if row else None
