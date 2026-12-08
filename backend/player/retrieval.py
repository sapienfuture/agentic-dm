"""Retrieval for somebody who is not the DM.

Seeded, not filtered: unrevealed material never enters the model's context, since
no post-filter undoes having been told. A separate retriever rather than a flag on
`CanonRetriever`, so every query starts at the grant and one missed clause cannot leak.
Deliberately worse at its job (no Lucene fallback, chapter neighbours or anthology
rules): those reach prose by position or score, not permission. Returns the same
`Retrieval` shape so the agent and renderers are unchanged.
"""

from __future__ import annotations

from backend.campaign.access import public_clause
from backend.canon.retrieval import (
    PATH_GRAPH,
    PATH_NONE,
    Anchor,
    CanonRetriever,
    Passage,
    Retrieval,
    find_names,
)

#: Every entity this table may reach: granted, or from a rulebook. A granted alias
#: replaces the forms rather than joining them, so "Strahd" cannot anchor and confirm
#: the coachman is him; without an alias, the book's `ALIAS_OF` spellings count.
GRANTED_ENTITIES = """
MATCH (c:Campaign {slug:$slug}), (e:Entity)
WHERE (c)-[:REVEALED]->(e) OR """ + public_clause("e") + """
WITH c, e, [(c)-[r:REVEALED]->(e) | r][0] AS g
OPTIONAL MATCH (a:Alias)-[:ALIAS_OF]->(e)
WITH e, g, [x IN collect(a.name) WHERE x IS NOT NULL] AS aliases
RETURN e.id AS id,
       CASE WHEN coalesce(g.as_name, '') <> '' THEN g.as_name ELSE e.name END
         AS name,
       CASE WHEN coalesce(g.as_name, '') <> ''
            THEN [g.as_name]
            ELSE [e.name] + aliases END AS forms,
       [l IN labels(e) WHERE l <> 'Entity'] AS labels
ORDER BY name
"""

#: Revealed sections that name one of the anchors. Both the section and the entity
#: must be granted, so neither can be reached through the other.
GRANTED_PASSAGES = """
MATCH (c:Campaign {slug:$slug}), (s:Section)
WHERE (c)-[:REVEALED]->(s) OR """ + public_clause("s") + """
MATCH (e:Entity)<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(s)
WHERE e.id IN $ids
  AND ((c)-[:REVEALED]->(e) OR """ + public_clause("e") + """)
WITH s, collect(DISTINCT e.id) AS entity_ids, sum(m.occurrences) AS hits
RETURN s.id AS section_id, s.heading AS heading, s.text AS text,
       s.plane AS plane, entity_ids, hits
ORDER BY hits DESC, s.id
LIMIT $limit
"""

#: Revealed sections whose prose or heading contains a word of the question: a search
#: of what the table was shown, for questions that name nothing the graph can anchor.
GRANTED_TEXT = """
MATCH (c:Campaign {slug:$slug}), (s:Section)
WHERE (c)-[:REVEALED]->(s) OR """ + public_clause("s") + """
WITH c, s, toLower(coalesce(s.heading, '') + ' ' + coalesce(s.text, '')) AS prose
WITH c, s, size([t IN $terms WHERE prose CONTAINS t]) AS hits,
     EXISTS { (c)-[:REVEALED]->(s) } AS ours
// THE BAR IS HIGHER FOR THE RULEBOOK THAN FOR THIS TABLE'S OWN PROSE.
//
// A table has a handful of granted sections and every one of them is about
// this campaign, so a single word hitting one is a decent guess. The rulebook
// is 889 entries about everything, and there one word is noise: "who is
// Captain Saltmarrow" matched `Bandit Captain` on "captain" and answered a
// question about somebody's campaign with a stat block.
//
// A reference work is looked up by NAME -- which the anchors above already do
// -- so its prose has to earn a hit rather than merely contain a common word.
WHERE hits >= CASE WHEN ours OR size($terms) < 2 THEN 1 ELSE 2 END
RETURN s.id AS section_id, s.heading AS heading, s.text AS text,
       s.plane AS plane, hits
// A TABLE'S OWN MATERIAL OUTRANKS THE RULEBOOK. Both are legitimate answers
// and only one of them is about this campaign.
ORDER BY ours DESC, hits DESC, s.id
LIMIT $limit
"""

#: Words too common to search prose for. Blunt on purpose: a fallback, not a ranker.
STOPWORDS = frozenset({
    "the", "and", "was", "were", "for", "with", "that", "this", "what",
    "who", "how", "why", "did", "does", "are", "you", "your", "our", "their",
    "them", "they", "his", "her", "him", "she", "about", "from", "have",
    "has", "had", "will", "would", "when", "where", "there", "here", "into",
    "out", "off", "any", "all", "can", "could", "should", "been", "being",
})


class PlayerRetriever(CanonRetriever):
    """What a player may be told, and nothing beside it."""

    def __init__(self, *, campaign: str | None = None, **canon_args) -> None:
        """`campaign` names whose grants bound every answer; canon reads books only."""
        super().__init__(**canon_args)
        self.campaign = campaign

    def retrieve(self, question: str, *, limit: int | None = None,
                 carry=(), focus: str = "") -> Retrieval:
        """Answer out of the revealed closure alone.

        `focus` and `carry` are accepted and ignored: neither is checked against a
        grant, so honouring them would be a second door in. Kept for drop-in use.
        """
        want = limit or self.limit
        with self._session() as session:
            granted = [dict(r) for r in session.run(
                GRANTED_ENTITIES, {"slug": self.campaign or ""})]
            # One entity under every form it may be called, as `EntityNames.forms`.
            by_form = {
                form.lower(): g
                for g in granted
                for form in (g["forms"] or [])
                if form
            }
            forms = sorted(
                {form for g in granted for form in (g["forms"] or []) if form},
                key=len, reverse=True,
            )

            named = find_names(question, forms, fold_case=True)
            if not named:
                named = _by_part(question, by_form)
            anchors = tuple(
                Anchor(
                    entity_id=by_form[surface.lower()]["id"],
                    name=by_form[surface.lower()]["name"],
                    labels=tuple(by_form[surface.lower()]["labels"]),
                    rung=None,
                    surface=surface,
                    path=PATH_GRAPH,
                )
                for surface in named
                if surface.lower() in by_form
            )

            rows = []
            if anchors:
                rows = [dict(r) for r in session.run(GRANTED_PASSAGES, {
                    "slug": self.campaign or "",
                    "ids": [a.entity_id for a in anchors],
                    "limit": want,
                })]

            terms = _terms(question)
            if not rows and terms:
                rows = [dict(r) for r in session.run(GRANTED_TEXT, {
                    "slug": self.campaign or "", "terms": terms, "limit": want,
                })]

        passages = tuple(_passage(row) for row in rows)
        return Retrieval(
            question=question,
            anchors=anchors,
            passages=passages,
            # No `proposed`: a guessed edge is DM material, not for players.
            proposed=(),
            path=PATH_GRAPH if passages else PATH_NONE,
            terms=tuple(terms),
            book_title=self.title,
            # Two distinct empty answers: "never heard of that" vs "you know of
            # them but were shown nothing more".
            miss_reason=(
                "" if passages else
                f"you know of {anchors[0].name}, but nothing your table has "
                "been shown says any more than that" if anchors else
                "nothing your table has been told about covers that"
            ),
        )


#: Words that name nobody on their own: a title is not an identity.
TITLES = frozenset({
    "captain", "lord", "lady", "sir", "baron", "burgomaster", "father",
    "mother", "brother", "sister", "master", "doctor", "professor", "king",
    "queen", "prince", "princess", "count", "countess", "the",
})


def _by_part(question: str, by_form: dict) -> list[str]:
    """Anchor on part of a name when the whole one was not typed (people say surnames).

    Safe to be generous only here: every candidate is already revealed, so a loose
    match risks the wrong revealed thing, never an unrevealed one. Longest part wins.
    """
    asked = {
        word for word in
        "".join(c.lower() if c.isalnum() else " " for c in question).split()
        if len(word) > 3 and word not in TITLES
    }
    hits: dict[str, str] = {}
    for form in by_form:
        for part in form.split():
            cleaned = "".join(c for c in part.lower() if c.isalnum())
            if len(cleaned) > 3 and cleaned in asked and cleaned not in TITLES:
                if len(cleaned) > len(hits.get(form, "")):
                    hits[form] = cleaned
    return [by_form[form]["name"] for form in hits
            if by_form[form]["name"].lower() in by_form]


def _terms(question: str) -> list[str]:
    return [
        word for word in
        "".join(c.lower() if c.isalnum() else " " for c in question).split()
        if len(word) > 2 and word not in STOPWORDS
    ]


def _passage(row: dict) -> Passage:
    """A row as the renderer expects it. No chapter: it would tell a player how far
    through the adventure a passage sits."""
    return Passage(
        section_id=row["section_id"],
        chapter="",
        chapter_index=0,
        section=row.get("heading") or "",
        section_index=0,
        text=row.get("text") or "",
        occurrences=int(row.get("hits") or 0),
        entity_ids=tuple(row.get("entity_ids") or ()),
        origin="campaign" if row.get("plane") == "campaign" else "canon",
        path=PATH_GRAPH,
    )
