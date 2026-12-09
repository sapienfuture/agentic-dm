"""DM Agent for running games and assisting DMs."""

import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from functools import partial
from typing import Protocol

from pydantic import BaseModel, Field

from backend.agents import (
    canon_context,
    checks,
    graph_tools,
    homebrew_tool,
    roll_tool,
    rules_tool,
    ruling_tool,
)
from backend.agents import subgraph as subgraph_module
from backend.agents.conversation import ConversationManager
from backend.agents.prompts import SYSTEM_PROMPT
from backend.agents.subgraph import Subgraph, note_named
from backend.agents.subgraph import seed as seed_subgraph
from backend.agents.tools import DMTools
from backend.campaign.overlay import CampaignRetriever
from backend.campaign.setup import system_of
from backend.canon import ontology
from backend.canon.lookup import CANON_PLANE, TOGETHER
from backend.canon.retrieval import (
    PATH_FUSED,
    PATH_GRAPH,
    PATH_TEXT,
    Retrieval,
)
from backend.core.config import settings
from backend.core.database import neo4j_session, read_only_session
from backend.core.pricing import estimate
from backend.model.chat import chat_client
from backend.model.front import complete, pick_model
from backend.model.text import TextResult, Tool, TooManyTurns
from backend.system import DEFAULT_SYSTEM, get_system
from backend.system.dice import Roll, roll

logger = logging.getLogger(__name__)


#: Model turns a reply may take; a model still asking after three is not converging.
_TOOL_ROUNDS = 3

_OUT_OF_ROUNDS = (
    "You have used every tool round for this turn. Answer now, from what you have; "
    "the results your tools returned this turn are below."
)

_RESULT_CHARS = 2000


class CanonView(Protocol):
    """All the DM agent may use of its retriever, so it cannot reach further."""

    @property
    def book(self) -> str: ...

    @property
    def campaign(self) -> str | None: ...

    def retrieve(
        self, question: str, *, limit: int | None = None,
        carry: Sequence[str] = (), focus: str = "",
    ) -> Retrieval: ...

    def names_in(self, text: str) -> list[tuple[str, str, tuple[str, ...]]]: ...


#: Not 0: a DM asking twice wants two readings, not the same sentence back. The
#: eval harness alone pins `temperature=0` (see `eval_answers`).
_TEMPERATURE = 0.5


class DMResponse(BaseModel):
    """Response from the DM Agent."""

    message: str
    tool_results: list[dict] = Field(default_factory=list)
    sources: list[dict] = Field(default_factory=list)
    #: Tokens used and estimated cost, attached to the answer. Absent on a tool
    #: command, which never reaches a model.
    usage: dict | None = None
    cost: dict | None = None
    #: What retrieval did, shown beside the answer so thin answers trace to thin context.
    retrieval: dict | None = None
    #: What the conversation holds after this turn; sent every turn so "unchanged"
    #: is never confused with "not sent".
    subgraph: dict | None = None
    #: Draft cards requested this turn. Never folded into `message`: invention must
    #: not reach the reader as prose. Nothing here is written to the graph until approved.
    generations: list[dict] = Field(default_factory=list)
    #: Post-turn check failures (`checks.py`): shown, never hidden or silently fixed.
    checks: list[dict] = Field(default_factory=list)
    #: The only quotes a screen may draw as the book (`checks.verified_quotes`).
    quotes: list[dict] = Field(default_factory=list)
    #: The calls it made with no book behind them (`ruling_tool`): drawn invented.
    rulings: list[dict] = Field(default_factory=list)


#: Kinds that contain other things, so worth a second call to declare their contents.
CLUSTER_KINDS = frozenset({"quest", "scene", "encounter"})


class DMAgent:
    """AI Dungeon Master agent."""

    def __init__(
        self,
        campaign_id: str | None = None,
        campaign_context: dict | None = None,
        canon: CanonView | None = None,
        model: str | None = None,
        depth: canon_context.Depth | None = None,
        temperature: float = _TEMPERATURE,
        system: str | None = None,
        rule_books: Callable[[str], rules_tool.RuleBook] | None = None,
        tools: Sequence[Tool] = (),
        briefing: Callable[[], str] | None = None,
        memory_turns: int = 0,
    ):
        """Set up the agent; `canon` and `rule_books` are injectable for tests.

        `system` is the game system's key; when None it is the campaign's own (a
        campaign that names none, or no campaign, is the default system). `tools` add
        to (or replace, by name) the DM's own; solo play uses `briefing` and `memory_turns`.
        """
        self.campaign_id = campaign_id
        self.campaign_context = campaign_context

        #: Homebrew cards and anchor placement are helper jobs, not the DM's voice.
        self.helper = chat_client()
        self.model = pick_model("dm", model)
        # Injected, not from settings: only the eval harness pins it, and a global
        # would change sampling for every DM.
        self.temperature = temperature
        self.depth = depth or canon_context.Depth()
        self.tools = DMTools()
        self.canon: CanonView = canon or CampaignRetriever(
            campaign=None, limit=self.depth.passages, passage_width=self.depth.passage_width
        )
        self.system_key = system or self._campaign_system()
        try:
            self.system = get_system(self.system_key)
        except ValueError:
            logger.warning("unknown game system %r; using %s", self.system_key, DEFAULT_SYSTEM)
            self.system_key = DEFAULT_SYSTEM
            self.system = get_system(DEFAULT_SYSTEM)
        # Built once, so the lookup keeps its retrievers across turns.
        self._lookup_rule = rules_tool.lookup_rule(
            self.system_key, **({"retriever_for": rule_books} if rule_books else {})
        )
        self._roll = roll_tool.roll_tool()
        self._ruling = ruling_tool.ruling_tool()
        self._extra_tools = tuple(tools)
        self._briefing = briefing
        self._memory_turns = memory_turns
        self.conversation = ConversationManager()
        #: What this conversation is holding; how a follow-up knows who "him" is.
        self.subgraph = Subgraph()
        #: Validated generation asks from this turn only, so a card already shown
        #: is never re-generated on the next question.
        self._requested_generations: list = []
        #: What the DM has open (section or entity id). A prior, not a filter:
        #: whatever the question resolves still ranks ahead. Set per turn by the caller.
        self.focus = ""
        #: What the DM typed this turn, to check tool arguments against.
        self._last_message = ""
        #: Section ids shown to the model this session; a generation's anchor must
        #: be one of them.
        self._seen_sections: set[str] = set()

        self._set_system_prompt()

    def _campaign_system(self) -> str:
        """The campaign's game system; the default when there is none or it can't be read."""
        if not self.canon.campaign:
            return DEFAULT_SYSTEM
        try:
            with read_only_session() as session:
                return system_of(session, self.canon.campaign)
        except Exception:  # noqa: BLE001 - a DM that can't read the table still plays
            logger.warning("could not read the campaign's game system", exc_info=True)
            return DEFAULT_SYSTEM

    def _set_system_prompt(self) -> None:
        """Set the system prompt: shared rules, the system's block, the campaign's context."""
        prompt = f"{SYSTEM_PROMPT}\n\n{self.system.DM_PROMPT}"

        if self.campaign_context:
            context_parts = []
            field_labels = {
                "name": "Campaign",
                "setting": "Setting",
                "world_description": "World",
                "theme": "Theme",
                "rule_system": "Rule System",
                "level_range": "Level Range",
                "house_rules": "House Rules",
                "allowed_sources": "Allowed Sources",
                "premise": "Premise",
                "current_story_arc": "Current Story Arc",
                "dm_notes": "DM Notes",
            }
            for key, label in field_labels.items():
                value = self.campaign_context.get(key)
                if value:
                    context_parts.append(f"- **{label}:** {value}")

            if context_parts:
                prompt += "\n\n**Active Campaign Context:**\n" + "\n".join(context_parts)

        self.conversation.set_system_prompt(prompt)

    async def process_message(
        self,
        user_input: str,
        use_canon: bool = True,
    ) -> DMResponse:
        """Process a user message, grounding it in canon when `use_canon`."""
        # Everything touched this turn is pinned against eviction, and the last
        # answer's unused name-drops expire (see `Subgraph.begin_turn`).
        self.subgraph.begin_turn()

        self.conversation.add_user_message(user_input)

        tool_result = self._check_tool_commands(user_input)
        if tool_result:
            response = await self._generate_tool_response(user_input, tool_result)
            self.conversation.add_assistant_message(response.message)
            return response

        # Canon is retrieved unconditionally: it costs no API call, and a heuristic
        # for "about the book" would fail on exactly the questions needing grounding.
        self._requested_generations = []

        self._last_message = user_input
        retrieval = self._retrieve_canon(user_input) if use_canon else None
        if retrieval is not None:
            seed_subgraph(self.subgraph, retrieval)
            self.subgraph.evict(self.depth.subgraph_budget)
            # Accumulates across the session: a model may anchor to an earlier read.
            self._seen_sections.update(p.section_id for p in retrieval.passages)

        response = await self._generate_response(user_input, retrieval)

        # What the answer named: a question often names nothing; its answer does.
        note_named(self.subgraph, response.message, self._names_in)
        self.subgraph.evict(self.depth.subgraph_budget)

        self.conversation.add_assistant_message(
            response.message,
            metadata={"sources": response.sources},
        )

        return response

    def _check_tool_commands(self, user_input: str) -> dict | None:
        """Return a tool result if the input is a tool command, else None."""
        input_lower = user_input.lower().strip()

        if input_lower.startswith(("roll ", "/roll ", "/r ")):
            expression = user_input.split(" ", 1)[1] if " " in user_input else "1d20"
            try:
                return {"type": "dice", "result": roll(roll_tool.keep_notation(expression))}
            except ValueError as bad:
                return {"type": "dice_error", "result": str(bad)}

        # No `generate npc` / `generate encounter` shortcuts: those reached random
        # tables with no canon or provenance. Both phrasings go through the grounded
        # path, where generation yields a card a person approves.

        return None

    async def _generate_tool_response(
        self,
        user_input: str,
        tool_result: dict,
    ) -> DMResponse:
        """Format a tool command's result as a response."""
        tool_type = tool_result["type"]
        result = tool_result["result"]

        if tool_type == "dice":
            dice: Roll = result
            message = f"**Rolled {dice.describe()}**"
            if dice.critical:
                message += " (Critical!)" if dice.total > 10 else " (Critical Fail!)"

            return DMResponse(
                message=message,
                tool_results=[{"type": "dice", "result": roll_tool.payload(dice)}],
            )

        elif tool_type == "dice_error":
            return DMResponse(message=result)

        return DMResponse(message="Command processed.")

    def _names_in(self, text: str) -> list[tuple[str, str, tuple[str, ...]]]:
        """Every entity prose names, by the retriever's own matcher; nothing if unreachable."""
        try:
            return self.canon.names_in(text)
        except Exception:  # noqa: BLE001 - a thinner memory beats a crash
            logger.warning("could not read names out of the answer", exc_info=True)
            return []

    def _ontology(self) -> str:
        """The graph's vocabulary, or nothing at all if it cannot be read.

        Empty is safe here (unlike `_retrieve_canon`): silence leaves the model
        degraded but not misled; an invented vocabulary would mislead.
        """
        try:
            with read_only_session() as session:
                return ontology.read(session).render()
        except Exception:  # noqa: BLE001 - a vocabulary must not fail a turn
            logger.warning("could not read the graph vocabulary", exc_info=True)
            return ""

    def _named_together(self, view: dict) -> list[dict]:
        """Which held entities the book names in one sentence.

        For the reader's view only, never `Subgraph.render()` which the model reads
        (see `lookup.TOGETHER`). Degrades to nothing on failure.
        """
        ids = [node["id"] for node in view["nodes"]]
        if len(ids) < 2:
            return []
        try:
            with read_only_session() as session:
                return [
                    dict(record)
                    for record in session.run(
                        TOGETHER, {"ids": ids, "plane": CANON_PLANE}
                    )
                ]
        except Exception:  # noqa: BLE001 - a panel layer must not fail a turn
            logger.warning("could not read what was named together", exc_info=True)
            return []

    def _subgraph_view(self) -> dict:
        """The working set as a reader sees it, with the sentence layer on top."""
        view = self.subgraph.as_dict()
        view["together"] = self._named_together(view)
        return view

    def _retrieve_canon(self, user_input: str) -> Retrieval:
        """Canon for this question. An EMPTY retrieval if the graph is unreachable.

        Empty, not None: an empty retrieval renders as "the canon covers nothing",
        while no block at all lets the model answer from memory of the published
        adventure, silently, exactly when the database is down.
        """
        try:
            # The conversation's subjects, used only if the question resolves
            # nothing itself, so the subgraph reaches retrieval and not just the prompt.
            carry = [held.id for held in self.subgraph.subjects()]
            return self.canon.retrieve(user_input, carry=carry, focus=self.focus)
        except Exception:  # noqa: BLE001 - degraded answer beats a crash mid-session
            logger.warning("canon retrieval failed; answering without it", exc_info=True)
            return Retrieval(question=user_input)

    async def _generate_response(
        self,
        user_input: str,
        retrieval=None,
    ) -> DMResponse:
        """Generate a response with the model, grounded in `retrieval` when given."""
        shown = canon_context.apply(retrieval, self.depth) if retrieval is not None else None
        retrieval_report = (
            self._retrieval_report(retrieval, shown) if retrieval is not None else None
        )
        canon_sources = canon_context.sources(shown) if shown is not None else []

        conversation = [
            m for m in self._trim(self.conversation.get_context(include_system=True))
            if m["role"] != "system"
        ]
        result = await self._answer_with_tools(partial(self._system_text, shown), conversation)
        message = result.text or ""
        cost = estimate(self.model, result.usage)
        usage = result.usage

        findings = checks.run(
            message,
            result.tool_calls,
            player_said=user_input,
            shown={p.section_id for p in shown.passages} if shown is not None else (),
        )

        # After the answer: generation is a second model call whose cost belongs to
        # the card.
        cards = await self._run_requested_generations(retrieval)

        # Canon citations first: they are the ones a DM can open the book to.
        return DMResponse(
            message=message,
            tool_results=[
                {"type": "dice", "result": made}
                for made in roll_tool.rolls_made(result.tool_calls)
            ],
            generations=cards,
            sources=canon_sources,
            usage={"input": usage.input_tokens, "output": usage.output_tokens,
                   "total": usage.total},
            cost=cost.as_dict(),
            retrieval=retrieval_report,
            subgraph=self._subgraph_view(),
            checks=[finding.as_dict() for finding in findings],
            quotes=checks.verified_quotes(message, rules_tool.sections_returned(result.tool_calls)),
            rulings=ruling_tool.rulings_made(result.tool_calls),
        )

    def _system_text(self, shown) -> str:
        """The system prompt for one call, read fresh so it carries the subgraph as it is now.

        The vocabulary comes first and unconditionally: it describes the tools, offered
        on every call, and an empty retrieval is when they get used. The canon block
        follows the prompt so the model reads the book before the conversation, then
        what the conversation is about.
        """
        blocks = [m["content"] for m in self.conversation.get_context(include_system=True)
                  if m["role"] == "system"]
        blocks.append(self._ontology())
        if self._briefing is not None:
            blocks.append(self._briefing())
        if shown is not None:
            blocks.append(canon_context.render(shown, max_edges=self.depth.max_edges))
            blocks.append(self.subgraph.render(self.depth.include_proposed))
        return "\n\n".join(b for b in blocks if b)

    def _retrieval_report(self, retrieval: Retrieval, shown) -> dict:
        """What retrieval did, off the unfiltered retrieval so withheld edges show as withheld."""
        return {
            # How the question resolved, not which path produced each passage.
            "path": retrieval.path,
            # Which path put each passage there; a name-anchored result also
            # carries text passages (`TEXT_SLOTS`).
            "passages_by_path": {
                PATH_GRAPH: sum(1 for p in shown.passages if p.path == PATH_GRAPH),
                PATH_TEXT: sum(1 for p in shown.passages if p.path == PATH_TEXT),
                **{
                    PATH_FUSED: n
                    for n in [sum(1 for p in shown.passages if p.path == PATH_FUSED)]
                    if n
                },
            },
            "anchors": [f"{a.surface} → {a.name}" for a in retrieval.anchors],
            "passages": len(shown.passages),
            "dropped": retrieval.dropped,
            "accepted_edges": len(retrieval.accepted),
            "proposed_edges": len(retrieval.proposed),
            "proposed_withheld": not self.depth.include_proposed,
            "loose": retrieval.loose,
            "carried": retrieval.carried,
            "terms": list(retrieval.terms),
            "miss_reason": retrieval.miss_reason,
        }

    async def _run_requested_generations(self, retrieval) -> list[dict]:
        """Draft each card the model asked for. Never raises into the turn.

        A failed generation becomes a card carrying its error: a malformed result is
        evidence about the prompt.
        """
        # One ask, one draft: when a request targets something existing, drop the
        # speculative new ones beside it.
        targeted = [
            r for r in self._requested_generations if r.revises or r.expands
        ]
        if targeted and len(targeted) != len(self._requested_generations):
            dropped = len(self._requested_generations) - len(targeted)
            logger.info("dropped %d speculative generation(s) beside a rewrite", dropped)
            self._requested_generations = targeted
        # Aimed at two existing things: the one the DM named wins.
        if len(self._requested_generations) > 1:
            named = [
                r
                for r in self._requested_generations
                if homebrew_tool.named_by_the_dm(r.subject, self._last_message)
            ]
            if named:
                self._requested_generations = named[:1]

        if not self._requested_generations:
            return []

        from backend.agents import generator

        cards = []
        for request in self._requested_generations:
            names = tuple(
                self.subgraph.nodes[entity_id].name
                for entity_id in request.context_entity_ids
                if entity_id in self.subgraph.nodes
            )
            context = generator.GenerationContext(entities=names, note=request.note)
            try:
                # Its own retrieval on its own subject, with the chat's focus; the
                # conversation is additional context on top.
                own = (
                    self.canon.retrieve(request.subject, focus=self.focus)
                    if self.canon
                    else retrieval
                )
                # A rewrite carries the text it replaces, or there is no "this".
                previous = ""
                if request.revises:
                    with read_only_session() as session:
                        row = session.run(
                            "MATCH (s:Section {id:$id}) RETURN s.text AS text",
                            {"id": request.revises},
                        ).single()
                        previous = (dict(row)["text"] if row else "") or ""
                drafted = await generator.generate(
                    self.helper,
                    kind=request.kind,
                    subject=request.subject,
                    retrieval=own,
                    depth=self.depth,
                    model=settings.model_helper,
                    context=context,
                    previous=previous,
                    note=request.note if request.revises else "",
                )
                if request.revises:
                    drafted = replace(drafted, revises=request.revises)
                if request.expands:
                    drafted = replace(drafted, expands=request.expands)
                # Only containers are annotated. Two calls, not one, on measurement
                # (see `measure_manifest`): annotating finished prose broke far fewer
                # type-table rules than inventing and classifying at once.
                if request.kind in CLUSTER_KINDS and not drafted.error:
                    elements, edges, dropped, annotate_error = await generator.annotate(
                        self.helper,
                        body=drafted.body,
                        retrieval=own,
                        depth=self.depth,
                        model=settings.model_helper,
                        subject=drafted.title or request.subject,
                        kind=request.kind,
                    )
                    if not annotate_error:
                        drafted = replace(
                            drafted, elements=elements, edges=edges,
                            manifest_dropped=dropped,
                        )
                    else:
                        # A failed annotation loses the manifest, never the prose.
                        logger.warning("cluster annotation failed: %s", annotate_error)
                card = drafted.as_dict()
            except Exception as exc:  # noqa: BLE001 - a bad card must not lose the answer
                logger.warning("homebrew generation failed", exc_info=True)
                card = {"kind": request.kind, "subject": request.subject,
                        "error": f"{type(exc).__name__}: {exc}"}
            # Where it fits: the deterministic suggestion first.
            suggested, chapters = canon_context.suggest_anchor(own)
            # Then a model call over the same shortlist (which beat, not which section
            # names the subject most); any failure falls back to the deterministic
            # answer. Read off `card`, not `drafted`, which is unbound when generation raised.
            if not request.insert_after and not card.get("error"):
                placed = await canon_context.place_it(
                    self.helper,
                    subject=request.subject,
                    body=str(card.get("body") or ""),
                    shown=canon_context.sources(own),
                    model=settings.model_helper,
                )
                suggested = placed or suggested
            card["anchor"] = request.insert_after or suggested
            #: Chapters the scene is about, so a picker can lead with them.
            card["relevant_chapters"] = list(chapters)
            card["carried"] = list(names)
            cards.append(card)
        return cards

    def _offered(self) -> list[Tool]:
        """The DM's tools this turn, each guarded so a failure goes back to the model."""
        def tool(spec: dict, handler: Callable[[dict], object]) -> Tool:
            return Tool(**spec, handler=self._guarded(spec["name"], handler))

        offered = [tool(spec, partial(self._graph, spec["name"])) for spec in graph_tools.SCHEMA]
        offered.append(tool(homebrew_tool.SCHEMA, self._generate_homebrew))
        # Campaign tools only where there is a campaign.
        if self.canon.campaign:
            offered += [
                tool(homebrew_tool.READ_SCHEMA, self._read_material),
                tool(homebrew_tool.REVISE_SCHEMA, self._revise_material),
                tool(homebrew_tool.ARRANGE_SCHEMA, self._arrange),
            ]
        for built in (self._lookup_rule, self._roll, self._ruling):
            offered.append(replace(built, handler=self._guarded(built.name, built.handler)))
        extra = {t.name: replace(t, handler=self._guarded(t.name, t.handler))
                 for t in self._extra_tools}
        return [extra.pop(t.name, t) for t in offered] + list(extra.values())

    @staticmethod
    def _guarded(name: str, handler: Callable[[dict], object]) -> Callable[[dict], str]:
        """A handler whose failure is handed back as an error to correct, never raised.

        Never an empty result either, which would read as "the graph holds nothing".
        """
        def run(arguments: dict) -> str:
            try:
                payload = handler(arguments)
            except Exception as exc:  # noqa: BLE001 - handed back for a retry
                logger.warning("DM tool %s failed", name, exc_info=True)
                payload = {"error": f"{type(exc).__name__}: {exc}"}
            return payload if isinstance(payload, str) else json.dumps(payload, default=str)

        return run

    async def _answer_with_tools(
        self, system: Callable[[], str], messages: list[dict]
    ) -> TextResult:
        """One DM reply through the front door; the backend runs the tool loop.

        The tool transcript is the backend's and is discarded; what the tools found
        survives the turn only in the subgraph, so fetched edges are not re-sent
        forever. Bounded by `_TOOL_ROUNDS`, then one call with no tools answers from
        what the rounds found. Usage covers every call.
        """
        try:
            return await complete(
                "dm", system=system(), messages=messages, tools=self._offered(),
                max_tokens=1000, temperature=self.temperature, model=self.model,
                max_turns=_TOOL_ROUNDS,
            )
        except TooManyTurns as cut:
            logger.warning("the DM ran out of tool rounds; answering without tools")
            found = "\n".join(
                f"- {call.name}({json.dumps(call.arguments, default=str)}): "
                f"{call.result[:_RESULT_CHARS]}"
                for call in cut.calls
            )
            final = await complete(
                "dm", system=f"{system()}\n\n{_OUT_OF_ROUNDS}\n{found}", messages=messages,
                max_tokens=1000, temperature=self.temperature, model=self.model,
            )
            return replace(
                final, tool_calls=(*cut.calls, *final.tool_calls), usage=cut.usage + final.usage
            )

    def _graph(self, name: str, arguments: dict) -> dict:
        """A graph tool, scoped to the session's book so a call cannot reach into another."""
        result = graph_tools.call(name, arguments, book=self.canon.book)
        self._fold_tool_result(name, result)
        return result.as_dict

    def _generate_homebrew(self, arguments: dict) -> dict:
        """Recorded, not run: generation is a paid second call, done after the reply so
        the reader gets a card."""
        request, error = homebrew_tool.validate(
            arguments,
            held_ids=frozenset(self.subgraph.nodes),
            seen_sections=frozenset(self._seen_sections),
        )
        if error:
            return {"error": error}
        self._requested_generations.append(request)
        return request.acknowledgement

    def _revise_material(self, arguments: dict) -> dict:
        """Resolved against the graph, defaulting to what is open. A name the DM did not
        say does not override what they are pointing at."""
        asked = str(arguments.get("name") or "")
        if (
            asked
            and self.focus
            and not homebrew_tool.named_by_the_dm(asked, self._last_message)
        ):
            logger.info("ignoring %r: the DM did not name it", asked)
            asked = ""
        with read_only_session() as session:
            target = homebrew_tool.resolve_revision(
                session,
                campaign=self.canon.campaign or "",
                name=asked,
                focus=self.focus,
            )
        if target is None:
            return {"error": "nothing here by that name, and nothing open to rewrite"}
        # A stub is expanded (first prose), not revised.
        self._requested_generations.append(
            homebrew_tool.Request(
                kind=target["kind"] or "scene",
                subject=target["name"],
                note=str(arguments.get("note") or ""),
                revises=target["section_id"] or "",
                expands="" if target["section_id"] else target["entity_id"],
            )
        )
        return {
            "recorded": f"a rewrite of {target['name']!r} is being drafted",
            "for_review": True,
        }

    def _read_material(self, arguments: dict) -> dict:
        """Run and answered here: reads back the DM's own approved words."""
        with read_only_session() as session:
            return homebrew_tool.read(
                session, self.canon.campaign or "", str(arguments.get("name") or ""),
            )

    def _arrange(self, arguments: dict) -> dict:
        """Move something in the running order: containment, sequence, or both.

        The ontology refuses before anything moves, and the refusal is returned as
        a sentence the model can relay.
        """
        from backend.campaign import ontology, store
        from backend.campaign.chain import move_plan, walk

        slug = self.canon.campaign or ""
        with read_only_session() as session:
            what = (
                homebrew_tool.section_by_name(session, slug, arguments["what"])
                if arguments.get("what")
                else {"id": self.focus, "heading": "what you are reading"}
            )
            if not what or not what.get("id"):
                return {"error": "nothing here by that name, and nothing open"}
            if not what["id"].startswith("hb:"):
                return {
                    "error": (
                        f"{what['heading']!r} is the book's own. Only the "
                        "table's material can be moved."
                    )
                }
            inside = (
                homebrew_tool.section_by_name(session, slug, arguments["inside"])
                if arguments.get("inside")
                else None
            )
            if arguments.get("inside") and inside is None:
                return {"error": f"nothing here called {arguments['inside']!r}"}
            after = (
                homebrew_tool.section_by_name(session, slug, arguments["after"])
                if arguments.get("after")
                else None
            )
            if arguments.get("after") and after is None:
                return {"error": f"nothing here called {arguments['after']!r}"}
            mover = session.run(
                "MATCH (s:Section {id:$id}) RETURN s.kind AS kind, s.depth AS depth",
                {"id": what["id"]},
            ).single()

        done = []
        with neo4j_session() as session:
            if "inside" in arguments:
                if inside is not None:
                    refusal = ontology.refuse(
                        ontology.level_of(inside["kind"] or "", inside["depth"]),
                        ontology.level_of(
                            dict(mover)["kind"] or "", dict(mover)["depth"]
                        ),
                    )
                    if refusal:
                        return {"refused": refusal}
                session.execute_write(
                    lambda tx: store.set_parent(
                        tx, slug, what["id"], inside["id"] if inside else ""
                    )
                )
                done.append(
                    f"now inside {inside['heading']!r}" if inside else "now at the top level"
                )

            if after is not None:
                def reorder(tx):
                    links, start = store.read_chain(tx, slug)
                    order = frozenset(walk(links, start, bound=len(links) + 2).order)
                    plan = move_plan(links, start, what["id"], after["id"])
                    return store.apply_rewire(tx, slug, plan, order)

                session.execute_write(reorder)
                done.append(f"now after {after['heading']!r}")

        if not done:
            return {"error": "say where it should go: inside something, or after something"}
        return {"moved": what["heading"], "how": done}

    def _fold_tool_result(self, name: str, result) -> None:
        """Put what a tool found into the subgraph, marked as EXPANDED.

        Weaker than `seeded`; `touch_node` keeps the stronger mark.
        """
        for row in result.rows:
            if name == "resolve":
                self.subgraph.touch_node(
                    row["entity_id"], row["name"], row.get("labels", ()),
                    how=subgraph_module.EXPANDED,
                )
            elif name == "expand":
                source, target = row.get("entity"), row.get("other")
                if row.get("direction") == "in":
                    source, target = target, source
                self.subgraph.touch_edge(
                    source, row.get("relationship", "?"), target,
                    row.get("status", "proposed"), how=subgraph_module.EXPANDED,
                )
            elif name == "passages":
                self.subgraph.touch_passage(row["section_id"])

    def _trim(self, context: list[dict]) -> list[dict]:
        """The system messages plus the current question: the transcript is not the memory.

        Continuity comes from the subgraph and the campaign plane, so a long campaign
        grows the graph, not the context. Accepted cost: conversational repair ("no,
        the other one") is lost. System messages are never trimmed.
        """
        system = [m for m in context if m["role"] == "system"]
        rest = [m for m in context if m["role"] != "system"]
        keep = 1 + 2 * self._memory_turns  # the current question, and any exchanges kept
        return system + rest[-keep:] if keep < len(rest) else system + rest


    def get_conversation_history(self) -> list[dict]:
        """Get conversation history."""
        return self.conversation.export_history()

    def clear_history(self) -> None:
        """Clear conversation history."""
        self.conversation.clear()
