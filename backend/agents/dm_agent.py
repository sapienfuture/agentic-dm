"""DM Agent for running games and assisting DMs."""

import logging
from dataclasses import replace

from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from backend.agents import canon_context, graph_tools, homebrew_tool
from backend.agents import subgraph as subgraph_module
from backend.agents.conversation import ConversationManager
from backend.agents.prompts import SYSTEM_PROMPT
from backend.agents.subgraph import Subgraph, note_named
from backend.agents.subgraph import seed as seed_subgraph
from backend.agents.tools import DiceResult, DMTools
from backend.canon import ontology
from backend.canon.lookup import CANON_PLANE, TOGETHER
from backend.canon.retrieval import (
    PATH_FUSED,
    PATH_GRAPH,
    PATH_TEXT,
    CanonRetriever,
    Retrieval,
)
from backend.core.config import settings
from backend.core.database import neo4j_session, read_only_session
from backend.core.pricing import Usage, estimate

logger = logging.getLogger(__name__)


#: Graph round-trips a turn may make before answering with what it has; a model
#: still asking after three is not converging.
_TOOL_ROUNDS = 3

#: Not 0: a DM asking twice wants two readings, not the same sentence back.
_TEMPERATURE = 0.5

#: The eval harness alone pins `temperature=0` and a fixed `seed` (see
#: `eval_answers`); seeds are best-effort, so the harness reports residual noise.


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


#: Kinds that contain other things, so worth a second call to declare their contents.
CLUSTER_KINDS = frozenset({"quest", "scene", "encounter"})


class DMAgent:
    """AI Dungeon Master agent."""

    def __init__(
        self,
        campaign_id: str | None = None,
        campaign_context: dict | None = None,
        canon: CanonRetriever | None = None,
        model: str | None = None,
        depth: canon_context.Depth | None = None,
        temperature: float = _TEMPERATURE,
        seed: int | None = None,
        client: AsyncOpenAI | None = None,
    ):
        """Set up the agent; `canon` and `client` are injectable for tests."""
        self.campaign_id = campaign_id
        self.campaign_context = campaign_context

        self.openai = client or AsyncOpenAI(api_key=settings.openai_api_key)
        self.model = model or settings.openai_model
        # Injected, not from settings: only the eval harness pins these, and a global
        # would change sampling for every DM.
        self.temperature = temperature
        self.seed = seed
        self.depth = depth or canon_context.Depth()
        self.tools = DMTools()
        self.canon = canon or CanonRetriever(
            limit=self.depth.passages, passage_width=self.depth.passage_width
        )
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

    def _set_system_prompt(self) -> None:
        """Set the system prompt, optionally enriched with campaign context."""
        prompt = SYSTEM_PROMPT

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

        # What the answer named: a question often names nothing while its answer
        # names the subject.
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
            result = self.tools.roll_dice(expression)
            return {"type": "dice", "result": result}

        # No `generate npc` / `generate encounter` shortcuts: those reached random
        # tables with no canon or provenance. Both phrasings go through the grounded
        # path, where generation yields a card a person approves.

        if input_lower.startswith(("/combat", "start combat")):
            return {"type": "combat_start", "result": None}

        if input_lower.startswith(("/next", "next turn")):
            result = self.tools.next_turn()
            return {"type": "combat_next", "result": result}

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
            dice: DiceResult = result
            message = f"**Rolled {dice.expression}:** {dice.rolls}"
            if dice.modifier != 0:
                sign = "+" if dice.modifier > 0 else "-"
                message += f" {sign} {abs(dice.modifier)}"
            message += f" = **{dice.total}**"
            if dice.critical:
                message += " (Critical!)" if dice.total > 10 else " (Critical Fail!)"

            return DMResponse(
                message=message,
                tool_results=[{"type": "dice", "result": dice.model_dump()}],
            )

        elif tool_type == "combat_next":
            if result:
                current = result["current"]
                message = f"**Round {result['round']}** - {current['name']}'s turn"
                message += f" ({current['hp']}/{current['max_hp']} HP)"
            else:
                message = "No combat active. Use /combat to start."

            return DMResponse(
                message=message,
                tool_results=[{"type": "combat", "result": result}] if result else [],
            )

        return DMResponse(message="Command processed.")

    def _names_in(self, text: str) -> list[tuple[str, str, tuple[str, ...]]]:
        """Every canon entity a piece of prose names, as `(id, name, labels)`.

        Uses the retriever's own matcher so answers and questions agree on what is a
        name. Degrades to nothing if the graph is unreachable.
        """
        from backend.canon.aliases import normalize
        from backend.canon.lookup import type_labels
        from backend.canon.retrieval import (
            ALL_ALIASES,
            BY_ALIAS,
            anchorable_forms,
            find_names,
        )

        try:
            with self.canon._session() as session:
                forms = anchorable_forms(self.canon._rows(session, ALL_ALIASES))
                found: list[tuple[str, str, tuple[str, ...]]] = []
                for surface in find_names(text, forms):
                    for row in self.canon._rows(
                        session, BY_ALIAS, {"normalized": normalize(surface)}
                    ):
                        found.append(
                            (row["id"], row["name"], tuple(type_labels(row["labels"])))
                        )
                return found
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
        """Generate a response with the LLM, grounded in `retrieval` when given."""
        context = self.conversation.get_context(include_system=True)

        # The canon block carries the passages themselves, inserted after the system
        # prompt so the model reads the book before the conversation.
        canon_sources: list[dict] = []
        retrieval_report: dict | None = None

        # The vocabulary comes first and unconditionally: it describes the tools,
        # offered on every call, and an empty retrieval is when they get used.
        blocks = [self._ontology()]
        if retrieval is not None:
            shown = canon_context.apply(retrieval, self.depth)
            blocks.append(
                canon_context.render(shown, max_edges=self.depth.max_edges)
            )
            # After the canon block: book first, then what the conversation is about.
            blocks.append(self.subgraph.render(self.depth.include_proposed))
        for offset, block in enumerate(b for b in blocks if b):
            context.insert(1 + offset, {"role": "system", "content": block})

        if retrieval is not None:
            canon_sources = canon_context.sources(shown)
            # Reported off the unfiltered retrieval so withheld edges show as withheld.
            retrieval_report = {
                # How the question resolved, not which path produced each passage.
                "path": retrieval.path,
                # Which path put each passage there; a name-anchored result also
                # carries text passages (`TEXT_SLOTS`).
                "passages_by_path": {
                    PATH_GRAPH: sum(
                        1 for p in shown.passages if p.path == PATH_GRAPH
                    ),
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


        # Generate response, letting the model reach into the graph first.
        response, usage = await self._answer_with_tools(self._trim(context))
        # A model that spent its last round on a tool call may return no content;
        # `None` would fail `DMResponse` validation.
        message = response.choices[0].message.content or ""
        cost = estimate(self.model, usage)

        # After the answer: generation is a second model call whose cost belongs to
        # the card.
        cards = await self._run_requested_generations(retrieval)

        # Canon citations first: they are the ones a DM can open the book to.
        return DMResponse(
            message=message,
            generations=cards,
            sources=canon_sources,
            usage={"input": usage.input_tokens, "output": usage.output_tokens,
                   "total": usage.total},
            cost=cost.as_dict(),
            retrieval=retrieval_report,
            subgraph=self._subgraph_view(),
        )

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
                    self.openai,
                    kind=request.kind,
                    subject=request.subject,
                    retrieval=own,
                    depth=self.depth,
                    model=self.model,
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
                        self.openai,
                        body=drafted.body,
                        retrieval=own,
                        depth=self.depth,
                        model=self.model,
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
                    self.openai,
                    subject=request.subject,
                    body=str(card.get("body") or ""),
                    shown=canon_context.sources(own),
                    model=self.model,
                )
                suggested = placed or suggested
            card["anchor"] = request.insert_after or suggested
            #: Chapters the scene is about, so a picker can lead with them.
            card["relevant_chapters"] = list(chapters)
            card["carried"] = list(names)
            cards.append(card)
        return cards

    @property
    def _sampling(self) -> dict:
        """Temperature, and a seed only when set (`seed=None` is not "omitted" everywhere)."""
        options: dict = {"temperature": self.temperature}
        if self.seed is not None:
            options["seed"] = self.seed
        return options

    async def _answer_with_tools(self, messages: list[dict]):
        """Call the model, run any graph tools it asks for, call it again.

        The tool transcript is local and discarded; only the subgraph survives the
        turn, so fetched edges are not re-sent forever. Bounded by `_TOOL_ROUNDS`,
        then answers from what it has. Usage accumulates across rounds.
        """
        total = Usage()
        for _ in range(_TOOL_ROUNDS):
            response = await self.openai.chat.completions.create(
                model=self.model,
                messages=messages,
                max_tokens=1000,
                tools=[
                    *graph_tools.SCHEMA,
                    homebrew_tool.SCHEMA,
                    # Campaign tools only where there is a campaign.
                    *(
                        [
                            homebrew_tool.READ_SCHEMA,
                            homebrew_tool.REVISE_SCHEMA,
                            homebrew_tool.ARRANGE_SCHEMA,
                        ]
                        if self.canon.campaign
                        else []
                    ),
                ],
                **self._sampling,
            )
            total = total + Usage.from_response(response)
            choice = response.choices[0].message
            calls = getattr(choice, "tool_calls", None)
            if not calls:
                return response, total

            messages.append(
                {"role": "assistant", "content": choice.content or "",
                 "tool_calls": [
                     {"id": c.id, "type": "function",
                      "function": {"name": c.function.name,
                                   "arguments": c.function.arguments}}
                     for c in calls
                 ]}
            )
            for tool_call in calls:
                messages.append(self._run_tool(tool_call))

        # Rounds exhausted: ask once more with no tools.
        response = await self.openai.chat.completions.create(
            model=self.model, messages=messages, max_tokens=1000, **self._sampling,
        )
        return response, total + Usage.from_response(response)

    def _run_tool(self, tool_call) -> dict:
        """One tool call, and its result as a message.

        Failures go back to the model to correct, never raised and never an empty
        result (which would read as "the graph holds nothing").
        """
        import json

        name = tool_call.function.name
        try:
            arguments = json.loads(tool_call.function.arguments or "{}")
            if name == homebrew_tool.SCHEMA["function"]["name"]:
                # Recorded, not run: generation is a paid second call, done after
                # the loop so the reader gets a card.
                request, error = homebrew_tool.validate(
                    arguments,
                    held_ids=frozenset(self.subgraph.nodes),
                    seen_sections=frozenset(self._seen_sections),
                )
                if error:
                    payload = {"error": error}
                else:
                    self._requested_generations.append(request)
                    payload = request.acknowledgement
                return {
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": json.dumps(payload, default=str),
                }
            if name == homebrew_tool.ARRANGE_SCHEMA["function"]["name"]:
                # Run, not queued: a move is reversible, so no review card.
                payload = self._arrange(arguments)
                return {
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": json.dumps(payload, default=str),
                }

            if name == homebrew_tool.REVISE_SCHEMA["function"]["name"]:
                # Resolved against the graph, defaulting to what is open. A name the
                # DM did not say does not override what they are pointing at.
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
                    payload = {
                        "error": "nothing here by that name, and nothing open to rewrite"
                    }
                else:
                    # A stub is expanded (first prose), not revised.
                    self._requested_generations.append(
                        homebrew_tool.Request(
                            kind=target["kind"] or "scene",
                            subject=target["name"],
                            note=str(arguments.get("note") or ""),
                            revises=target["section_id"] or "",
                            expands=(
                                "" if target["section_id"] else target["entity_id"]
                            ),
                        )
                    )
                    payload = {
                        "recorded": f"a rewrite of {target['name']!r} is being drafted",
                        "for_review": True,
                    }
                return {
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": json.dumps(payload, default=str),
                }

            if name == homebrew_tool.READ_SCHEMA["function"]["name"]:
                # Run and answered here: reads back the DM's own approved words.
                with read_only_session() as session:
                    payload = homebrew_tool.read(
                        session, self.canon.campaign or "",
                        str(arguments.get("name") or ""),
                    )
                return {
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": json.dumps(payload, default=str),
                }
            # Scoped to the session's book, so a tool cannot reach into another.
            result = graph_tools.call(name, arguments, book=self.canon.book)
            self._fold_tool_result(name, result)
            payload = result.as_dict
        except Exception as exc:  # noqa: BLE001 - handed back for a retry
            logger.warning("graph tool %s failed", name, exc_info=True)
            payload = {"error": f"{type(exc).__name__}: {exc}"}

        return {
            "role": "tool",
            "tool_call_id": tool_call.id,
            "content": json.dumps(payload, default=str),
        }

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
        keep = 1  # the current question
        return system + rest[-keep:] if keep < len(rest) else system + rest


    def roll_dice(self, expression: str) -> DiceResult:
        """Roll dice in standard notation, like "2d6+3"."""
        return self.tools.roll_dice(expression)

    def get_conversation_history(self) -> list[dict]:
        """Get conversation history."""
        return self.conversation.export_history()

    def clear_history(self) -> None:
        """Clear conversation history."""
        self.conversation.clear()
