"""A table's own material, laid over what canon retrieved. Canon never reads it.

`CanonRetriever` reads one book and nothing else. This wraps one: it hands canon the
campaign's names as data (`ExtraNames`), then labels what came back, brings along what
the DM chained beside it, and adds the campaign's roster, facts and open prose.
Concatenated, never blended: canon keeps its order and campaign passages follow, each
labelled with why it is here. With no campaign, nothing here runs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from backend.campaign.chain import adjacent_homebrew
from backend.campaign.model import campaign_prefix, is_campaign_id
from backend.canon.retrieval import (
    NO_EXTRA,
    PATH_FOCUS,
    PATH_GRAPH,
    CanonRetriever,
    ExtraNames,
    Passage,
    Retrieval,
)
from backend.core.database import neo4j_session

#: The campaign's own names, in the row shape `ExtraNames.aliases` documents.
CAMPAIGN_ALIASES = """
MATCH (a:Alias)-[:ALIAS_OF]->(e:Entity)
WHERE e.id STARTS WITH $prefix
RETURN DISTINCT a.name AS name, a.normalized AS normalized, e.id AS entity_id,
       e.name AS entity_name, labels(e) AS labels, e.status AS node_status
"""

#: Every entity this campaign holds, so a focus neighbourhood may include them.
CAMPAIGN_ENTITY_IDS = """
MATCH (e:Entity) WHERE e.campaign = $campaign
RETURN e.id AS id
"""

#: What the DM chained around a retrieved canon section. Relevance here is positional,
#: not lexical, so it is a walk, not a search; `chain.adjacent_homebrew` owns the rule.
CHAIN_AROUND = """
MATCH (a:Section)-[r:NEXT {campaign:$campaign}]->(b:Section)
RETURN a.id AS source, b.id AS target
"""

#: The prose a campaign entity is described in, via the mention triangle. Separate
#: from canon's `MENTIONS`, which is canon-only and needs a `:Chapter`.
CAMPAIGN_MENTIONS = """
MATCH (e:Entity)<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(s:Section)
MATCH (:Campaign {slug:$campaign})-[:HAS_SECTION]->(s)
WHERE e.id IN $ids
RETURN DISTINCT s.id AS section_id, s.heading AS section, s.text AS text
"""

#: What the DM's own record says about an entity they made. Not a passage: scene prose
#: often never names the element, so kind, role and invention travel as facts.
CAMPAIGN_ENTITY_FACTS = """
MATCH (e:Entity {plane:'campaign', campaign:$campaign})
WHERE e.id IN $ids
OPTIONAL MATCH (e)<-[:REFERS_TO]-(:Mention)-[:IN_SECTION]->(s:Section)
RETURN e.id AS id, e.name AS name, e.kind AS kind, e.role AS role,
       e.invented AS invented, e.cluster AS cluster,
       collect(DISTINCT s.heading) AS described_in
"""

#: Everything this table has made, named or not, so the model knows what exists
#: before offering to invent it. Compact: a campaign holds tens of these.
CAMPAIGN_ROSTER = """
MATCH (e:Entity {plane:'campaign', campaign:$campaign})
OPTIONAL MATCH (own:Section {expands:e.id})
RETURN e.id AS id, e.name AS name, e.kind AS kind, e.role AS role,
       own IS NOT NULL AS written
ORDER BY e.kind, e.name
"""

#: The prose of whatever is open, carried as its own block rather than a passage.
FOCUS_PROSE = """
MATCH (n) WHERE n.id = $focus
OPTIONAL MATCH (own:Section {expands: n.id})
WITH CASE WHEN n:Section THEN n ELSE own END AS sec, n
WHERE sec IS NOT NULL
RETURN sec.id AS section_id, sec.heading AS heading, sec.text AS text,
       sec.plane AS plane
"""

#: Sections this campaign has cut. Still retrieved ("what was in the bit I skipped"),
#: but marked so nothing reads as in play that is not.
CAMPAIGN_SKIPPED = """
MATCH (:Campaign {slug:$campaign})-[:SKIPPED]->(s:Section)
RETURN s.id AS id
"""

#: One campaign section, read when it rides along beside a canon one.
CAMPAIGN_SECTION = """
MATCH (s:Section {id:$id, plane:'campaign'})
RETURN s.id AS section_id, s.heading AS section, s.text AS text
"""


class CampaignRetriever:
    """Canon for a question, plus this table's own material when it has a campaign.

    `campaign` empty or None means the book alone: canon's result, untouched.
    Read-only, deterministic, like the `CanonRetriever` it wraps.
    """

    def __init__(
        self,
        campaign: str | None = None,
        *,
        canon: CanonRetriever | None = None,
        **canon_args,
    ) -> None:
        """`canon` to wrap one already built; otherwise `canon_args` build it."""
        self.campaign = campaign
        self.canon = canon or CanonRetriever(**canon_args)

    @property
    def book(self) -> str:
        return self.canon.book

    @property
    def title(self) -> str:
        return self.canon.title

    def retrieve(
        self,
        question: str,
        *,
        limit: int | None = None,
        carry: Sequence[str] = (),
        focus: str = "",
    ) -> Retrieval:
        if not self.campaign:
            return self.canon.retrieve(question, limit=limit, carry=carry, focus=focus)
        found = self.canon.retrieve(
            question, limit=limit, carry=carry, focus=focus, extra=self._extra()
        )
        return self._overlay(found, focus)

    def names_in(self, text: str) -> list[tuple[str, str, tuple[str, ...]]]:
        """Every entity a piece of prose names, the campaign's own included."""
        return self.canon.names_in(text, self._extra() if self.campaign else NO_EXTRA)

    def _extra(self) -> ExtraNames:
        """This campaign's names and entities, handed to canon as plain data."""
        with neo4j_session() as session:
            aliases = self._rows(
                session, CAMPAIGN_ALIASES, {"prefix": campaign_prefix(self.campaign)}
            )
            ids = self._rows(session, CAMPAIGN_ENTITY_IDS)
        return ExtraNames(
            aliases=tuple(aliases), entity_ids=frozenset(row["id"] for row in ids)
        )

    def _overlay(self, found: Retrieval, focus: str) -> Retrieval:
        """Label what came back, and bring along what the DM chained beside it."""
        with neo4j_session() as session:
            links = frozenset(
                (row["source"], row["target"])
                for row in self._rows(session, CHAIN_AROUND)
            )
            skipped = {row["id"] for row in self._rows(session, CAMPAIGN_SKIPPED)}

        by_id = {p.section_id: p for p in found.passages}
        labelled: list[Passage] = []
        # A campaign entity the question named brings its own prose, before any ride-along.
        named: list[Passage] = []
        # Every anchor, canon or campaign: a canon entity can appear in a campaign scene.
        anchor_ids = [a.entity_id for a in found.anchors]
        campaign_ids = [a for a in anchor_ids if is_campaign_id(a)]
        if anchor_ids:
            with neo4j_session() as session:
                for row in self._rows(session, CAMPAIGN_MENTIONS, {"ids": anchor_ids}):
                    if row["section_id"] not in by_id:
                        named.append(
                            Passage(
                                section_id=row["section_id"],
                                chapter=self.campaign or "",
                                chapter_index=0,
                                section=row["section"] or "",
                                section_index=0,
                                text=row["text"] or "",
                                occurrences=1,
                                entity_ids=(),
                                origin="campaign",
                                chain_status="in-chain",
                                # Whole-set: rows do not say which anchor produced them, so
                                # `focus` only when every anchor came from the focus.
                                path=(
                                    PATH_FOCUS
                                    if found.anchors
                                    and all(a.path == PATH_FOCUS for a in found.anchors)
                                    else PATH_GRAPH
                                ),
                            )
                        )
                        by_id[row["section_id"]] = named[-1]
        riders: list[Passage] = []
        cut = 0
        for passage in found.passages:
            status = "skipped" if passage.section_id in skipped else "in-chain"
            labelled.append(
                replace(
                    passage,
                    origin="campaign" if is_campaign_id(passage.section_id) else "canon",
                    chain_status=status,
                )
            )
            before, after, dropped = adjacent_homebrew(links, passage.section_id)
            cut += dropped
            for section_id in before + after:
                if section_id in by_id or any(r.section_id == section_id for r in riders):
                    # Already retrieved on its own merits; keep the scored copy.
                    continue
                rider = self._campaign_passage(section_id)
                if rider is not None:
                    riders.append(replace(rider, rode_with=passage.section_id))

        with neo4j_session() as session:
            roster = self._rows(session, CAMPAIGN_ROSTER)
            open_now = (
                self._rows(session, FOCUS_PROSE, {"focus": focus}) if focus else []
            )

        facts: list[dict] = []
        if campaign_ids:
            with neo4j_session() as session:
                facts = self._rows(session, CAMPAIGN_ENTITY_FACTS, {"ids": campaign_ids})

        # Which list leads is separate from how each is ordered; nothing blends.
        # When the question named a CAMPAIGN entity, the DM's own write-up leads;
        # otherwise (e.g. Strahd) the book leads.
        leading = named if campaign_ids else []
        following = [] if campaign_ids else named
        return replace(
            found,
            passages=tuple(leading + labelled + following + riders),
            campaign_roster=tuple(roster),
            focus_prose=open_now[0] if open_now else None,
            campaign_entities=tuple(facts),
            dropped=found.dropped + cut,
        )

    def _campaign_passage(self, section_id: str) -> Passage | None:
        """One campaign section, as a passage. None when it has vanished."""
        with neo4j_session() as session:
            rows = self._rows(session, CAMPAIGN_SECTION, {"id": section_id})
        if not rows:
            return None
        row = rows[0]
        return Passage(
            section_id=row["section_id"],
            chapter=self.campaign or "",
            chapter_index=0,
            section=row["section"] or "",
            section_index=0,
            text=row["text"] or "",
            occurrences=0,
            entity_ids=(),
            origin="campaign",
            chain_status="in-chain",
        )

    def _rows(self, session, query: str, params: dict | None = None) -> list[dict]:
        merged = {"campaign": self.campaign, **(params or {})}
        return [dict(record) for record in session.run(query, merged)]
