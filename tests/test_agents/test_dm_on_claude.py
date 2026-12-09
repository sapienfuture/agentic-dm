"""The DM on Claude: one front door, provider-neutral tools, checks on every reply.

Each real backend is driven with recorded message shapes (plain objects shaped
like the SDKs' replies). Nothing here reaches a provider or a database.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agents import graph_tools
from backend.agents.dm_agent import DMAgent
from backend.agents.prompts import SYSTEM_PROMPT
from backend.canon.retrieval import PATH_GRAPH, PATH_TEXT, Passage, Retrieval
from backend.core.config import settings
from backend.model import fake
from backend.system import get_system, system_keys

ROOT = Path(__file__).resolve().parents[2]
GRAPPLED = "srd52:rules-glossary/grappled"
GRAPPLED_TEXT = "While Grappled, your Speed is 0 and can't increase."


def a_passage(section_id, text, path=PATH_GRAPH):
    return Passage(
        section_id=section_id, chapter="c", chapter_index=0, section="Heading",
        section_index=0, text=text, occurrences=1, entity_ids=(), path=path,
    )


class CanonView:
    """A double with exactly the members the DM may use of its retriever."""

    def __init__(self, campaign=None):
        self.book = "cos"
        self.campaign = campaign

    def retrieve(self, question, **_):
        return Retrieval(
            question=question,
            passages=(a_passage("cos:village#5", "Ismark sits alone."),),
            path=PATH_GRAPH,
        )

    def names_in(self, text):
        return []


def rule_books(book):
    class One:
        def retrieve(self, question, **_):
            if book != "srd52":
                return Retrieval(question=question)
            return Retrieval(
                question=question,
                passages=(a_passage(GRAPPLED, GRAPPLED_TEXT, PATH_TEXT),),
                path=PATH_TEXT,
            )

    return One()


@pytest.fixture(autouse=True)
def _quiet_graph(monkeypatch):
    """The vocabulary and the panel layer read no database."""
    def boom(*_a, **_k):
        raise RuntimeError("no database in this test")

    monkeypatch.setattr("backend.agents.dm_agent.read_only_session", boom)


def an_agent(**kw):
    kw.setdefault("canon", CanonView())
    kw.setdefault("rule_books", rule_books)
    return DMAgent(**kw)


def expected_tools(campaign: bool) -> set[str]:
    names = {"resolve", "expand", "passages", "generate_homebrew", "lookup_rule", "roll",
             "make_ruling"}
    campaign_only = {"read_my_material", "revise_my_material", "arrange_running_order"}
    return names | (campaign_only if campaign else set())


# --- the API-key backend, recorded shapes -------------------------------------------


def _block(**kw):
    return SimpleNamespace(**kw)


def _usage():
    return SimpleNamespace(input_tokens=100, output_tokens=10,
                           cache_creation_input_tokens=0, cache_read_input_tokens=0)


class RecordedMessages:
    """Asks for a rule, then a roll, then answers from what came back.

    The final text is written from the tool results the request carries, the way
    the real model reads them, so a correct reply passes the checks.
    """

    def __init__(self, invent_roll=False):
        self.requests = []
        self.invent_roll = invent_roll

    async def create(self, **kw):
        # A snapshot: the backend keeps appending to the list it sent.
        self.requests.append({**kw, "messages": list(kw["messages"])})
        n = len(self.requests)
        if n == 1:
            return SimpleNamespace(stop_reason="tool_use", usage=_usage(), content=[
                _block(type="tool_use", id="t1", name="lookup_rule",
                       input={"question": "What does grappled do?"})])
        if n == 2:
            return SimpleNamespace(stop_reason="tool_use", usage=_usage(), content=[
                _block(type="tool_use", id="t2", name="roll",
                       input={"expression": "1d20+3", "reason": "escape"})])
        results = {
            block["tool_use_id"]: json.loads(block["content"])
            for turn in kw["messages"] if turn["role"] == "user"
            and isinstance(turn["content"], list)
            for block in turn["content"]
        }
        rolled = results["t2"]
        total = rolled["total"] + (1 if self.invent_roll else 0)
        text = (
            f'"While Grappled, your Speed is 0" [{GRAPPLED}]. '
            f"You strain against the hold: [{rolled['expression']} = {total}]."
        )
        return SimpleNamespace(stop_reason="end_turn", usage=_usage(),
                               content=[_block(type="text", text=text)])


@pytest.mark.asyncio
class TestTheToolLoopOnTheApiKeyBackend:
    async def _turn(self, monkeypatch, recorded, **kw):
        monkeypatch.setattr(settings, "model_auth", "api_key")
        monkeypatch.setattr(
            "backend.model.api_key.client", lambda: SimpleNamespace(messages=recorded)
        )
        agent = an_agent(**kw)
        return agent, await agent.process_message("I try to break the grapple.")

    async def test_a_rule_and_a_roll_go_through_the_front_door(self, monkeypatch):
        recorded = RecordedMessages()
        _, response = await self._turn(monkeypatch, recorded)
        assert len(recorded.requests) == 3
        assert GRAPPLED in response.message
        assert response.checks == []
        assert response.usage == {"input": 300, "output": 30, "total": 330}

    async def test_a_checked_quote_comes_back_as_the_books_own_words(self, monkeypatch):
        """The screen may draw only this as the book: a quote the lookup's text holds."""
        _, response = await self._turn(monkeypatch, RecordedMessages())
        assert [q["cite"] for q in response.quotes] == [[GRAPPLED]]
        assert response.quotes[0]["slice"] == "While Grappled, your Speed is 0"

    async def test_a_turn_with_no_ruling_has_none(self, monkeypatch):
        _, response = await self._turn(monkeypatch, RecordedMessages())
        assert response.rulings == []

    async def test_the_dm_model_and_system_prompt_are_sent(self, monkeypatch):
        recorded = RecordedMessages()
        await self._turn(monkeypatch, recorded)
        first = recorded.requests[0]
        assert first["model"] == settings.model_dm
        assert "Ismark sits alone." in first["system"][0]["text"]
        assert [m["role"] for m in first["messages"]] == ["user"]

    async def test_exactly_the_dms_tools_are_offered(self, monkeypatch):
        recorded = RecordedMessages()
        await self._turn(monkeypatch, recorded)
        offered = {tool["name"] for tool in recorded.requests[0]["tools"]}
        assert offered == expected_tools(campaign=False)

    async def test_an_invented_roll_is_flagged_on_the_turn(self, monkeypatch):
        recorded = RecordedMessages(invent_roll=True)
        _, response = await self._turn(monkeypatch, recorded)
        assert [c["check"] for c in response.checks] == ["roll"]
        # Reported, never fixed: the reply still says what the model wrote.
        assert "1d20+3 =" in response.message

    async def test_the_tool_results_are_folded_not_kept_in_the_conversation(
        self, monkeypatch
    ):
        agent, _ = await self._turn(monkeypatch, RecordedMessages())
        roles = [m["role"] for m in agent.conversation.get_context()]
        assert set(roles) <= {"system", "user", "assistant"}


# --- the subscription backend, recorded shapes --------------------------------------


@pytest.fixture
def sdk(monkeypatch):
    """A recorded Agent SDK: the tool server keeps its tools so a stream can call them."""
    import claude_agent_sdk

    seen = SimpleNamespace(prompts=[], options=[], script=[])

    def server(name, tools=None, **_):
        return {"type": "sdk", "name": name, "tools": list(tools or [])}

    async def query(*, prompt, options):
        from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

        seen.prompts.append(prompt)
        seen.options.append(options)
        step = seen.script.pop(0)
        tools = {t.name: t for t in options.mcp_servers.get("dm", {}).get("tools", [])}
        results = {}
        for name, arguments in step["calls"]:
            out = await tools[name].handler(arguments)
            results[name] = out["content"][0]["text"]
        text = step["say"](results)
        yield AssistantMessage(content=[TextBlock(text=text)], model="m")
        yield ResultMessage(
            subtype="success", duration_ms=1, duration_api_ms=1, is_error=False,
            num_turns=1, session_id="s", result=text,
            usage={"input_tokens": 50, "output_tokens": 5})

    monkeypatch.setattr(claude_agent_sdk, "create_sdk_mcp_server", server)
    monkeypatch.setattr(claude_agent_sdk, "query", query)
    monkeypatch.setattr(settings, "model_auth", "subscription")
    return seen


@pytest.mark.asyncio
class TestTheSubscriptionBackend:
    async def test_it_offers_exactly_the_dms_tools_and_nothing_built_in(self, sdk):
        sdk.script.append({"calls": [], "say": lambda r: "The gate creaks."})
        await an_agent(canon=CanonView(campaign="pytest-camp"), system="dnd5e") \
            .process_message("I open the gate.")
        options = sdk.options[0]
        assert options.tools == []
        assert set(options.allowed_tools) == {
            f"mcp__dm__{name}" for name in expected_tools(campaign=True)
        }
        assert "Bash" in options.disallowed_tools

    async def test_a_rule_and_a_roll_are_checked_on_this_backend_too(self, sdk):
        def say(results):
            rolled = json.loads(results["roll"])
            return (f'"your Speed is 0" [{GRAPPLED}] and [{rolled["expression"]} = '
                    f'{rolled["total"]}]')

        sdk.script.append({
            "calls": [("lookup_rule", {"question": "grappled"}),
                      ("roll", {"expression": "1d20+3"})],
            "say": say,
        })
        response = await an_agent().process_message("I try to break the grapple.")
        assert response.checks == []

    async def test_what_a_tool_found_survives_into_the_next_turn(
        self, sdk, monkeypatch
    ):
        """The transcript is not the memory (`DMAgent._trim`); the subgraph is. A
        tool result from turn one must reach turn two's system prompt, and turn
        two's prompt must be the player's words alone, not a re-sent transcript."""
        monkeypatch.setitem(graph_tools.TOOLS, "resolve", lambda **_: graph_tools.Result(
            ({"entity_id": "cos:rictavio", "name": "Rictavio", "labels": ["NPC"]},)
        ))
        sdk.script.append({"calls": [("resolve", {"name": "Rictavio"})],
                           "say": lambda r: "A bard arrives."})
        sdk.script.append({"calls": [], "say": lambda r: "He tunes his lute."})
        agent = an_agent()
        await agent.process_message("Who is the bard?")
        await agent.process_message("What does he do next?")
        assert "Rictavio" not in sdk.options[0].system_prompt
        assert "Rictavio" in sdk.options[1].system_prompt
        assert sdk.prompts[1] == "What does he do next?"

    async def test_a_model_that_runs_out_of_turns_is_answered_without_tools(
        self, sdk, monkeypatch
    ):
        from claude_agent_sdk import ResultMessage

        async def out_of_turns(*, prompt, options):
            sdk.options.append(options)
            if options.allowed_tools:
                yield ResultMessage(
                    subtype="error_max_turns", duration_ms=1, duration_api_ms=1,
                    is_error=True, num_turns=3, session_id="s")
                return
            yield ResultMessage(
                subtype="success", duration_ms=1, duration_api_ms=1, is_error=False,
                num_turns=1, session_id="s", result="With what I have: no.")

        import claude_agent_sdk

        monkeypatch.setattr(claude_agent_sdk, "query", out_of_turns)
        response = await an_agent().process_message("q")
        assert response.message == "With what I have: no."
        assert sdk.options[-1].allowed_tools == []

    @pytest.mark.parametrize("result_first", [True, False])
    async def test_the_sdks_turn_limit_error_is_answered_without_tools(
        self, sdk, monkeypatch, result_first
    ):
        """The real SDK (0.2.x) yields the error_max_turns result and then raises
        ResultError, or raises it alone; either way the player still gets a reply."""
        from claude_agent_sdk import ResultError, ResultMessage

        frame = {"type": "result", "subtype": "error_max_turns", "is_error": True,
                 "num_turns": 3, "terminal_reason": "max_turns",
                 "errors": ["Reached maximum number of turns (3)"],
                 "usage": {"input_tokens": 40, "output_tokens": 4}}

        async def out_of_turns(*, prompt, options):
            sdk.options.append(options)
            if options.allowed_tools:
                tools = {t.name: t for t in options.mcp_servers["dm"]["tools"]}
                await tools["roll"].handler({"expression": "1d20+3"})
                if result_first:
                    yield ResultMessage(
                        subtype="error_max_turns", duration_ms=1, duration_api_ms=1,
                        is_error=True, num_turns=3, session_id="s",
                        usage=frame["usage"], errors=frame["errors"])
                raise ResultError(
                    "Claude Code returned an error result: Reached maximum number of "
                    "turns (3)", data=frame, exit_code=1)
            yield ResultMessage(
                subtype="success", duration_ms=1, duration_api_ms=1, is_error=False,
                num_turns=1, session_id="s", result="With what I have: you break free.")

        import claude_agent_sdk

        monkeypatch.setattr(claude_agent_sdk, "query", out_of_turns)
        response = await an_agent().process_message("I try to break the grapple.")
        assert response.message == "With what I have: you break free."
        assert sdk.options[-1].allowed_tools == []
        assert "roll(" in sdk.options[-1].system_prompt


# --- the prompt, per system ------------------------------------------------------------


class TestThePromptIsPerSystem:
    def test_the_shared_prompt_names_no_game_system(self):
        for word in ("5e", "D&D", "Dungeons", "13th Age", "PHB", "DMG", "icon"):
            assert word not in SYSTEM_PROMPT, word

    def test_the_shared_prompt_carries_the_rules_and_dice_contract(self):
        assert "lookup_rule" in SYSTEM_PROMPT
        assert "That rule isn't in your books" in SYSTEM_PROMPT
        assert "roll" in SYSTEM_PROMPT
        assert "[1d20+5 = 17]" not in SYSTEM_PROMPT

    def test_every_system_owns_a_short_dm_block(self):
        for key in system_keys():
            block = get_system(key).DM_PROMPT
            assert block.strip() and len(block) < 2000

    def test_13th_age_names_its_own_pillars(self):
        block = get_system("13th-age-2e").DM_PROMPT
        for word in ("icon", "background", "One Unique Thing"):
            assert word in block

    def test_the_agent_sends_its_campaigns_system_block(self):
        import asyncio

        asyncio.run(an_agent(system="13th-age-2e").process_message("hello"))
        assert get_system("13th-age-2e").DM_PROMPT in fake.requests[-1].system
        assert get_system("dnd5e").DM_PROMPT not in fake.requests[-1].system

    def test_an_unknown_stored_system_falls_back_rather_than_failing(self):
        assert an_agent(system="no-such-system").system_key == "dnd5e"

    def test_no_system_means_dnd5e(self):
        import asyncio

        asyncio.run(an_agent().process_message("hello"))
        assert get_system("dnd5e").DM_PROMPT in fake.requests[-1].system


# --- the narrow view of the retriever ---------------------------------------------------


class TestTheRetrieverViewIsNarrow:
    def test_the_view_has_exactly_what_the_dm_uses(self):
        from backend.agents.dm_agent import CanonView as View

        members = {n for n in vars(View) if not n.startswith("_")}
        assert members == {"book", "campaign", "retrieve", "names_in"}

    def test_the_agent_reaches_no_further_into_its_retriever(self):
        tree = ast.parse((ROOT / "backend/agents/dm_agent.py").read_text())
        used = {
            node.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Attribute)
            and node.value.attr == "canon"
            and isinstance(node.value.value, ast.Name)
            and node.value.value.id == "self"
        }
        assert used <= {"book", "campaign", "retrieve", "names_in"}

    def test_the_double_here_is_only_that_view(self):
        members = {n for n in dir(CanonView()) if not n.startswith("_")}
        assert members == {"book", "campaign", "retrieve", "names_in"}


class TestNoProviderShapeIsLeft:
    def test_the_dm_agent_holds_no_provider_client(self):
        source = (ROOT / "backend/agents/dm_agent.py").read_text()
        for gone in ("openai", "chat.completions", "openai_model", "tool_call_id"):
            assert gone not in source, gone
