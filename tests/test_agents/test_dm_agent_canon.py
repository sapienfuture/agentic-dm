"""That the canon block actually reaches the model.

Rendering is tested next door; this tests the WIRING, which is the part that
silently does nothing when it is wrong. The pipeline beside this one has been
inserting a list of source names for months and looked, from the outside,
exactly like grounding.

Both the graph and the model are fakes: the model is the front door's stand-in
(`backend.model.fake`), or the API-key backend driven with recorded message
shapes. What is asserted is what the agent would send.
"""

from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest

from backend.agents.dm_agent import DMAgent
from backend.canon.ontology import Ontology
from backend.canon.retrieval import PATH_GRAPH, PATH_TEXT, Passage, Retrieval
from backend.core.config import settings
from backend.model import fake


@contextmanager
def _no_session():
    """A read-only session that reaches no database."""
    yield None

#: Only the rendered block says this; the SYSTEM_PROMPT's guidance says "CANON"
#: on its own, so a bare substring check would pass on the prompt alone.
BLOCK_MARK = "CANON \u2014"


class FakeRetriever:
    #: `campaign` is part of what a retriever IS -- the agent reads it to
    #: decide whether to offer the read-my-material tool at all. A double
    #: missing it is an incomplete double, not a reason for the agent to
    #: defend itself with `getattr`.
    def __init__(self, result=None, boom=False, campaign=None):
        self.result = result
        self.boom = boom
        self.campaign = campaign
        self.book = "cos"
        self.asked = []

    def retrieve(self, question, **kw):
        self.asked.append(question)
        if self.boom:
            raise RuntimeError("neo4j is down")
        return self.result


@pytest.fixture(autouse=True)
def _the_model_answers(monkeypatch):
    """The stand-in Claude answers every call with the same words."""
    fake.answer_by_default("an answer")


def a_retrieval(text="Ismark sits by himself at a corner table.") -> Retrieval:
    return Retrieval(
        question="q",
        passages=(
            Passage(
                section_id="cos:the-village-of-barovia#5",
                chapter="the-village-of-barovia",
                chapter_index=4,
                section="E2. Blood of the Vine Tavern",
                section_index=5,
                text=text,
                occurrences=2,
                entity_ids=("cos:ismark-kolyanovich",),
            ),
        ),
        path=PATH_GRAPH,
    )


@pytest.fixture
def agent(monkeypatch):
    """A DMAgent whose model is the stand-in."""
    return DMAgent(canon=FakeRetriever(a_retrieval()))


@pytest.mark.asyncio
class TestTheModelComesThroughTheFrontDoor:
    """The model is an outside service, so it comes in through one door
    (`backend.model.front`), which tests switch to the stand-in. Building an
    agent must not need a key: CI has none, and a test that stubs the model
    should never have to reach past it."""

    async def test_an_agent_builds_without_a_key(self, monkeypatch):
        monkeypatch.setattr(settings, "openai_api_key", "")
        monkeypatch.setattr(settings, "anthropic_api_key", "")
        built = DMAgent(canon=FakeRetriever(a_retrieval()))
        assert built.model == settings.model_dm

    async def test_the_front_door_is_the_one_called(self, monkeypatch):
        monkeypatch.setattr(settings, "openai_api_key", "")
        built = DMAgent(canon=FakeRetriever(a_retrieval()))
        response = await built.process_message("Who is Ismark?")
        assert response.message == "an answer"
        assert fake.requests, "the front door was never asked"
        assert fake.requests[-1].model == settings.model_dm


def system_text(agent) -> str:
    """The system prompt of the agent's last model call."""
    return fake.requests[-1].system


@pytest.mark.asyncio
class TestTheBlockReachesTheModel:
    async def test_the_passage_text_is_in_the_messages_sent(self, agent):
        await agent.process_message("Who is Ismark?")
        assert "Ismark sits by himself at a corner table." in system_text(agent)

    async def test_the_question_is_what_canon_was_asked(self, agent):
        await agent.process_message("Who is Ismark?")
        assert agent.canon.asked == ["Who is Ismark?"]

    async def test_canon_is_read_before_the_conversation(self, agent):
        """The model should read the book's words before the question, not
        after its own previous answers."""
        await agent.process_message("Who is Ismark?")
        # The system prompt is read before any turn; the block is there and the
        # conversation carries only the question.
        assert BLOCK_MARK in system_text(agent)
        sent = fake.requests[-1].messages
        assert [m["role"] for m in sent] == ["user"]
        assert all(BLOCK_MARK not in m["content"] for m in sent)

    async def test_the_citation_comes_back_as_a_source(self, agent):
        response = await agent.process_message("Who is Ismark?")
        assert response.sources[0]["source"] == "cos:the-village-of-barovia#5"
        assert response.sources[0]["type"] == "canon"

    async def test_use_canon_false_sends_no_block_and_asks_nothing(self, agent):
        await agent.process_message("Who is Ismark?", use_canon=False)
        assert BLOCK_MARK not in system_text(agent)
        assert agent.canon.asked == []

    async def test_a_slash_command_never_reaches_canon(self, agent):
        """`/roll 1d20` is not a question about the book."""
        await agent.process_message("/roll 1d20")
        assert agent.canon.asked == []


@pytest.mark.asyncio
class TestWhenTheGraphIsUnreachable:
    async def test_a_dead_neo4j_degrades_rather_than_crashing_mid_session(
        self, monkeypatch
    ):
        agent = DMAgent(canon=FakeRetriever(boom=True))
        response = await agent.process_message("Who is Ismark?")
        assert response.message == "an answer"

    async def test_and_the_model_is_still_told_the_canon_covers_nothing(
        self, monkeypatch
    ):
        """The block must be present and EMPTY, not absent.

        Absent, the model has no canon instruction at all and answers the
        published adventure from its own memory -- which is the failure the
        whole path exists to prevent, appearing only when the database is down
        and only in production.
        """
        agent = DMAgent(canon=FakeRetriever(boom=True))
        await agent.process_message("Who is Ismark?")
        assert BLOCK_MARK in system_text(agent)
        assert "nothing retrieved" in system_text(agent)


@pytest.mark.asyncio
class TestTheReportSaysWhichPathFoundWhat:
    """A result that anchored on a name also carries text passages, because
    `TEXT_SLOTS` reserves room for them. Reporting only the question-level
    `path` showed the lab "by name" over passages Lucene had found -- the same
    mislabelling already fixed in `canon_context.sources` and in the evaluation
    harness, which had credited a resolved name for answers a keyword match
    earned."""

    @staticmethod
    def _mixed() -> Retrieval:
        def passage(section_id: str, path: str) -> Passage:
            return Passage(
                section_id=section_id,
                chapter="the-village-of-barovia",
                chapter_index=4,
                section="S",
                section_index=5,
                text="prose",
                occurrences=1,
                entity_ids=(),
                path=path,
            )

        return Retrieval(
            question="q",
            passages=(
                passage("cos:x#1", PATH_GRAPH),
                passage("cos:x#2", PATH_GRAPH),
                passage("cos:x#3", PATH_TEXT),
            ),
            path=PATH_GRAPH,
        )

    async def _report(self, monkeypatch, retrieval: Retrieval) -> dict:
        built = DMAgent(canon=FakeRetriever(retrieval))
        result = await built.process_message("q", use_canon=True)
        return result.retrieval

    async def test_a_mixed_result_counts_each_path(self, monkeypatch):
        report = await self._report(monkeypatch, self._mixed())
        assert report["passages_by_path"] == {PATH_GRAPH: 2, PATH_TEXT: 1}

    async def test_the_question_level_path_is_still_reported(self, monkeypatch):
        """Both are wanted: how the QUESTION resolved, and what found each
        passage. They are different facts and the panel shows both."""
        report = await self._report(monkeypatch, self._mixed())
        assert report["path"] == PATH_GRAPH

    async def test_the_counts_add_up_to_the_passages_sent(self, monkeypatch):
        report = await self._report(monkeypatch, self._mixed())
        assert sum(report["passages_by_path"].values()) == report["passages"]

    async def test_a_wholly_text_result_credits_no_graph_passage(self, monkeypatch):
        text_only = replace(
            self._mixed(),
            passages=tuple(
                replace(p, path=PATH_TEXT) for p in self._mixed().passages
            ),
            path=PATH_TEXT,
        )
        report = await self._report(monkeypatch, text_only)
        assert report["passages_by_path"] == {PATH_GRAPH: 0, PATH_TEXT: 3}


def _call(name, arguments, call_id="c1"):
    """One tool call, shaped as the Messages API returns it."""
    return SimpleNamespace(type="tool_use", id=call_id, name=name, input=arguments)


class ScriptedMessages:
    """A recorded Messages API: each scripted response in turn, recording what it was sent."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    async def create(self, **kw):
        # A snapshot: the backend keeps appending to the list it sent.
        self.calls.append({**kw, "messages": list(kw["messages"])})
        content, tool_calls = self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]
        blocks = [SimpleNamespace(type="text", text=content)] if content else []
        return SimpleNamespace(
            stop_reason="tool_use" if tool_calls else "end_turn",
            content=blocks + list(tool_calls or []),
            usage=SimpleNamespace(input_tokens=100, output_tokens=10),
        )


@pytest.mark.asyncio
class TestTheToolLoop:
    """A turn may reach into the graph before answering. What it finds goes
    into the subgraph; the transcript of finding it does not.

    Driven through the front door on the API-key backend with recorded shapes:
    the loop is the backend's now, and this is the DM's contract with it."""

    async def _agent(self, monkeypatch, completions):
        monkeypatch.setattr(settings, "model_auth", "api_key")
        monkeypatch.setattr(
            "backend.model.api_key.client", lambda: SimpleNamespace(messages=completions)
        )
        return DMAgent(canon=FakeRetriever(a_retrieval()))

    async def test_a_turn_with_no_tool_calls_is_one_call(self, monkeypatch):
        """The common case must not have become more expensive."""
        completions = ScriptedMessages(("an answer", None))
        agent = await self._agent(monkeypatch, completions)
        await agent.process_message("q", use_canon=True)
        assert len(completions.calls) == 1

    async def test_a_tool_call_is_run_and_the_model_asked_again(self, monkeypatch):
        completions = ScriptedMessages(
            (None, [_call("resolve", {"name": "Rictavio"})]),
            ("an answer", None),
        )
        agent = await self._agent(monkeypatch, completions)
        result = await agent.process_message("q", use_canon=True)
        assert result.message == "an answer"
        assert len(completions.calls) == 2

    async def test_usage_accumulates_across_the_rounds(self, monkeypatch):
        """Reporting only the final call would tell somebody a turn cost a
        fraction of what it did."""
        completions = ScriptedMessages(
            (None, [_call("resolve", {"name": "Rictavio"})]),
            ("an answer", None),
        )
        agent = await self._agent(monkeypatch, completions)
        result = await agent.process_message("q", use_canon=True)
        assert result.usage["input"] == 200
        assert result.usage["output"] == 20

    async def test_the_tool_transcript_never_enters_the_conversation(self, monkeypatch):
        """THE WHOLE POINT. Forty edges fetched on turn three must not be
        re-sent on turn four, or forty."""
        completions = ScriptedMessages(
            (None, [_call("expand", {"entity_id": "cos:rictavio"})]),
            ("an answer", None),
        )
        agent = await self._agent(monkeypatch, completions)
        await agent.process_message("q", use_canon=True)
        context = agent.conversation.get_context()
        roles = [m["role"] for m in context]
        assert "tool" not in roles
        assert all(isinstance(m["content"], str) for m in context)

    async def test_a_failing_tool_is_reported_back_rather_than_raised(self, monkeypatch):
        """A malformed argument is something the model can correct next round.
        Raising would fail the whole turn over a recoverable mistake."""
        completions = ScriptedMessages(
            (None, [_call("no_such_tool", {}), _call("expand", {}, call_id="c2")]),
            ("an answer", None),
        )
        agent = await self._agent(monkeypatch, completions)
        result = await agent.process_message("q", use_canon=True)
        assert result.message == "an answer"
        unknown, failing = completions.calls[-1]["messages"][-1]["content"]
        assert unknown["is_error"] and "no_such_tool" in unknown["content"]
        assert "error" in failing["content"]

    async def test_a_model_that_never_stops_asking_is_answered_anyway(self, monkeypatch):
        """Bounded: a model still asking after three rounds is not converging,
        and a DM mid-session gets a degraded answer rather than a hang."""
        completions = ScriptedMessages(
            (None, [_call("resolve", {"name": "Rictavio"})]),
        )
        agent = await self._agent(monkeypatch, completions)
        await agent.process_message("q", use_canon=True)
        assert len(completions.calls) == 4  # three rounds, then one without tools

    async def test_the_final_call_offers_no_tools(self, monkeypatch):
        """Otherwise it would ask again and the cap would not be a cap."""
        completions = ScriptedMessages(
            (None, [_call("resolve", {"name": "Rictavio"})]),
        )
        agent = await self._agent(monkeypatch, completions)
        await agent.process_message("q", use_canon=True)
        assert "tools" not in completions.calls[-1]

    async def test_the_final_call_still_sees_what_the_rounds_found(self, monkeypatch):
        """Answering "from what it has" means the last call is shown the results."""
        completions = ScriptedMessages(
            (None, [_call("resolve", {"name": "Rictavio"})]),
        )
        agent = await self._agent(monkeypatch, completions)
        await agent.process_message("q", use_canon=True)
        last_system = completions.calls[-1]["system"][0]["text"]
        assert 'resolve({"name": "Rictavio"})' in last_system


@pytest.mark.asyncio
class TestTheGraphVocabularyReachesTheModel:
    """Before this, nothing told the model what kinds of thing the graph holds.
    It read the schema off whatever instances a result happened to contain --
    `Strahd von Zarovich (LORE/MONSTER/NPC)` and one arrow -- from a sample it
    did not choose.

    Wiring again, not rendering: `test_canon/test_ontology.py` checks what the
    block says.
    """

    @staticmethod
    def _speaking(monkeypatch, found: Ontology) -> None:
        """Make the vocabulary deterministic and hit no database."""
        monkeypatch.setattr(
            "backend.agents.dm_agent.read_only_session", _no_session
        )
        monkeypatch.setattr(
            "backend.agents.dm_agent.ontology.read", lambda session, **kw: found
        )

    async def test_the_vocabulary_is_in_the_messages_sent(self, agent, monkeypatch):
        self._speaking(monkeypatch, Ontology(entity_types=("NPC",), guessed=("SERVES",)))
        await agent.process_message("Who is Ismark?")
        assert "Entity types: NPC" in system_text(agent)
        assert "SERVES" in system_text(agent)

    async def test_it_comes_before_the_canon_block(self, agent, monkeypatch):
        """Static contract first, then the evidence. A vocabulary read after
        the passages is a vocabulary read after the model has already decided
        what the passages mean."""
        self._speaking(monkeypatch, Ontology(entity_types=("NPC",)))
        await agent.process_message("Who is Ismark?")
        sent = system_text(agent)
        assert sent.index("Entity types:") < sent.index(BLOCK_MARK)

    async def test_it_is_sent_even_when_canon_is_off(self, agent, monkeypatch):
        """The tools are offered on every call, so the vocabulary describing
        them belongs on every call. A question that retrieved nothing is
        exactly when the model goes looking through them."""
        self._speaking(monkeypatch, Ontology(entity_types=("NPC",)))
        await agent.process_message("Who is Ismark?", use_canon=False)
        assert "Entity types: NPC" in system_text(agent)

    async def test_an_unreadable_graph_omits_it_rather_than_failing_the_turn(
        self, agent, monkeypatch
    ):
        """Empty here, unlike the canon block, which must be present and say it
        covers nothing. Silence returns the model to reading the schema off
        instances -- degraded, but not misleading. An invented vocabulary would
        be misleading."""

        def boom(*_args, **_kw):
            raise RuntimeError("neo4j is down")

        monkeypatch.setattr("backend.agents.dm_agent.read_only_session", boom)
        response = await agent.process_message("Who is Ismark?")
        assert response.message == "an answer"
        assert "Entity types:" not in system_text(agent)

    async def test_an_empty_graph_sends_no_block_at_all(self, agent, monkeypatch):
        self._speaking(monkeypatch, Ontology())
        await agent.process_message("Who is Ismark?")
        assert "Entity types:" not in system_text(agent)
        # ...and the canon block is still where it was, rather than shifted by
        # an empty string inserted ahead of it.
        assert BLOCK_MARK in system_text(agent)


@pytest.mark.asyncio
class TestTheSentenceLayerIsForTheReaderOnly:
    """`CO_OCCURS_WITH` records that the book named two entities in one
    sentence, and `cooccurrence` is emphatic that inferring a relationship from
    that is a judgment this project has failed to automate four separate ways.

    So it travels to the PANEL and never into the prompt. 5,490 untyped "named
    together" pairs offered to a model as relationships would outnumber the 957
    typed ones six to one, and the model has no way to treat them differently
    from the typed ones it is also given.
    """

    TOGETHER = [{"source": "Alenka", "target": "Vistani", "sentences": 1}]

    @staticmethod
    def _speaking(agent, monkeypatch, rows) -> None:
        monkeypatch.setattr(
            type(agent), "_named_together", lambda self, view: rows
        )

    async def test_it_reaches_the_reader(self, agent, monkeypatch):
        self._speaking(agent, monkeypatch, self.TOGETHER)
        response = await agent.process_message("Who is Ismark?")
        assert response.subgraph["together"] == self.TOGETHER

    async def test_it_does_NOT_reach_the_model(self, agent, monkeypatch):
        self._speaking(agent, monkeypatch, self.TOGETHER)
        await agent.process_message("Who is Ismark?")
        sent = system_text(agent)
        # Neither endpoint is in the fixture's passage or the vocabulary, so
        # either name appearing means the layer leaked.
        assert "Alenka" not in sent
        assert "Vistani" not in sent

    async def test_a_graph_that_cannot_be_read_still_answers(self, agent, monkeypatch):
        def boom(*_args, **_kw):
            raise RuntimeError("neo4j is down")

        monkeypatch.setattr("backend.agents.dm_agent.read_only_session", boom)
        response = await agent.process_message("Who is Ismark?")
        assert response.message == "an answer"
        assert response.subgraph["together"] == []


class TestTheRandomTableCommandsAreRetired:
    """`generate npc` must not steal the turn from the grounded path.

    THE TRAP THIS CLOSES. `_check_tool_commands` ran before retrieval, and two
    of its prefixes returned NPCs and encounters built by `random.choice` over
    hardcoded lists -- no model, no canon, no provenance split. So in one chat
    box "generate npc" got random tables and "make me an NPC for the tavern"
    got a grounded card with citations, the phrasing chose the engine, and the
    answer never said which had written it.
    """

    def _agent(self):
        from backend.agents.dm_agent import DMAgent

        return DMAgent.__new__(DMAgent)

    @pytest.mark.parametrize(
        "typed",
        [
            "generate npc",
            "create npc merchant",
            "/npc",
            "generate encounter",
            "create encounter",
            "/encounter",
        ],
    )
    def test_a_generation_phrase_no_longer_short_circuits(self, typed):
        from backend.agents.dm_agent import DMAgent

        assert DMAgent._check_tool_commands(self._agent(), typed) is None

    def test_the_dice_command_still_works(self):
        """Retiring the generators must not take the dice roller with them: it
        invents nothing and claims nothing about the book."""
        from backend.agents.dm_agent import DMAgent
        found = DMAgent._check_tool_commands(self._agent(), "/roll 1d20")
        assert found is not None and found["type"] == "dice"

    def test_the_dice_command_rolls_through_the_one_roller(self):
        from backend.agents.dm_agent import DMAgent
        from backend.system.dice import Roll

        found = DMAgent._check_tool_commands(self._agent(), "/roll 2d6+3")
        assert isinstance(found["result"], Roll)
        assert found["result"].expression == "2d6+3"

    def test_roll_4d6_drop_lowest_still_means_keep_the_best_three(self):
        from backend.agents.dm_agent import DMAgent

        found = DMAgent._check_tool_commands(self._agent(), "roll 4d6 drop lowest")
        assert sum(d.kept for d in found["result"].dice) == 3
        assert len(found["result"].dice) == 4

    def test_a_bad_dice_command_says_so_instead_of_rolling_zero(self):
        from backend.agents.dm_agent import DMAgent

        found = DMAgent._check_tool_commands(self._agent(), "/roll banana")
        assert found["type"] == "dice_error" and "banana" in found["result"]

    def test_the_agent_offers_no_random_table_generator(self):
        """`agent.generate_npc()` returned random tables while
        `generator.generate(kind='npc')` returned a grounded card. One name,
        two engines, is the same trap one level in."""
        from backend.agents.dm_agent import DMAgent

        assert not hasattr(DMAgent, "generate_npc")
        assert not hasattr(DMAgent, "generate_encounter")


class TestOnlyContainerKindsAreAnnotated:
    """A quest or a scene CONTAINS things; an NPC or a monster IS one.

    The second call is spent where there is something to declare. Annotating a
    monster would pay a model call to be told the monster is the monster.
    """

    def test_quest_and_scene_cluster(self):
        from backend.agents.dm_agent import CLUSTER_KINDS

        # An encounter contains its opposition the way a scene contains its
        # cast, so it is annotated too. An npc or a monster IS one thing.
        assert CLUSTER_KINDS == {"quest", "scene", "encounter"}

    def test_npc_and_monster_do_not(self):
        from backend.agents.dm_agent import CLUSTER_KINDS

        assert not CLUSTER_KINDS & {"npc", "monster"}

    def test_every_cluster_kind_is_a_real_kind(self):
        """A typo here would silently switch a kind off rather than error."""
        from backend.agents.dm_agent import CLUSTER_KINDS
        from backend.agents.generator import KINDS

        assert CLUSTER_KINDS <= set(KINDS)


class TestTheToolStillCarriesNoMaterial:
    """Clusters must not leak into the tool loop.

    The acknowledgement is what stops a model writing invention into an answer
    with none of the provenance envelope around it. Adding elements gave that
    envelope more to hold, and more to leak.
    """

    def test_the_acknowledgement_names_nothing_it_generated(self):
        from backend.agents import homebrew_tool

        request, error = homebrew_tool.validate(
            {"kind": "scene", "subject": "a sea battle"},
            held_ids=frozenset(),
            seen_sections=frozenset(),
        )
        assert error == ""
        payload = request.acknowledgement
        for leaked in ("body", "title", "elements", "edges"):
            assert leaked not in payload

    def test_the_model_is_still_told_not_to_write_it(self):
        from backend.agents import homebrew_tool

        request, _ = homebrew_tool.validate(
            {"kind": "quest", "subject": "x"},
            held_ids=frozenset(),
            seen_sections=frozenset(),
        )
        assert "Do not write it out yourself" in request.acknowledgement["instruction"]
