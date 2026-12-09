"""The model front door: one call shape, three backends, no network.

The api_key and subscription backends are driven with recorded message shapes
(plain objects shaped like the SDKs' replies); nothing here reaches a provider.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from backend.core import pricing
from backend.core.config import settings
from backend.model import api_key, chat, fake, front, subscription
from backend.model import text as model


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _fake_backend(monkeypatch):
    monkeypatch.setattr(settings, "model_auth", "fake")
    fake.reset()


def _roll_tool(seen):
    def handler(args):
        seen.append(args)
        return "rolled 17"

    return model.Tool(
        name="roll",
        description="Roll dice.",
        schema={"type": "object", "properties": {"dice": {"type": "string"}}},
        handler=handler,
    )


class TestSettings:
    def test_subscription_is_the_default_and_names_come_from_settings(self):
        fresh = type(settings)(_env_file=None)
        assert fresh.model_auth == "subscription"
        assert fresh.model_dm == "claude-sonnet-5-5"
        assert fresh.model_helper == "claude-haiku-5-5"

    def test_the_claude_models_are_priced(self):
        for name in ("claude-sonnet-5-5", "claude-haiku-5-5"):
            cost = pricing.estimate(name, pricing.Usage(1000, 1000))
            assert not cost.unpriced and cost.usd > 0


class TestFake:
    def test_it_answers_with_the_scripted_text_and_records_the_request(self):
        fake.script("The door is locked.")
        result = run(front.complete("helper", messages=[{"role": "user", "content": "hi"}]))
        assert result.text == "The door is locked."
        assert fake.requests[-1].model == settings.model_helper

    def test_the_dm_job_uses_the_dm_model(self):
        run(front.complete("dm", messages=[{"role": "user", "content": "hi"}]))
        assert fake.requests[-1].model == settings.model_dm

    def test_it_runs_scripted_tool_calls_through_the_handlers(self):
        seen = []
        fake.script(fake.Reply("done", calls=(("roll", {"dice": "1d20"}),)))
        result = run(front.complete(
            "dm", messages=[{"role": "user", "content": "hit"}], tools=[_roll_tool(seen)]))
        assert seen == [{"dice": "1d20"}]
        assert [(c.name, c.result) for c in result.tool_calls] == [("roll", "rolled 17")]

    def test_a_call_to_an_unoffered_tool_is_refused(self):
        fake.script(fake.Reply("x", calls=(("shell", {}),)))
        with pytest.raises(model.UnknownTool):
            run(front.complete("dm", messages=[{"role": "user", "content": "x"}]))


class TestChatShim:
    def test_it_answers_in_the_shape_existing_call_sites_read(self):
        fake.script("hello")
        client = chat.chat_client()
        out = run(client.chat.completions.create(
            model="claude-haiku-5-5", messages=[{"role": "user", "content": "hi"}]))
        assert out.choices[0].message.content == "hello"
        assert out.usage.prompt_tokens >= 0 and out.usage.completion_tokens >= 0

    def test_a_json_request_is_asked_for_in_the_system_prompt(self):
        fake.script("{}")
        run(chat.chat_client().chat.completions.create(
            model="claude-haiku-5-5",
            messages=[{"role": "user", "content": "hi"}],
            response_format={"type": "json_object"}))
        assert "JSON" in fake.requests[-1].system

    def test_system_messages_move_to_the_system_prompt(self):
        run(chat.chat_client().chat.completions.create(
            model="claude-haiku-5-5",
            messages=[{"role": "system", "content": "Be brief."},
                      {"role": "user", "content": "hi"}]))
        request = fake.requests[-1]
        assert "Be brief." in request.system
        assert all(m["role"] != "system" for m in request.messages)


def _block(**kw):
    return SimpleNamespace(**kw)


class _Messages:
    """A recorded Messages API conversation: one tool_use turn, then the answer."""

    def __init__(self):
        self.requests = []

    async def create(self, **kw):
        self.requests.append(kw)
        usage = SimpleNamespace(input_tokens=100, output_tokens=20,
                                cache_creation_input_tokens=0, cache_read_input_tokens=50)
        if len(self.requests) == 1:
            return SimpleNamespace(
                stop_reason="tool_use", usage=usage,
                content=[_block(type="text", text="Rolling."),
                         _block(type="tool_use", id="tu_1", name="roll",
                                input={"dice": "1d20"})])
        return SimpleNamespace(stop_reason="end_turn", usage=usage,
                               content=[_block(type="text", text="You hit.")])


class TestApiKeyBackend:
    def _go(self, **kw):
        messages = _Messages()
        client = SimpleNamespace(messages=messages)
        seen = []
        request = model.Request(
            model="claude-sonnet-5-5", system="You are the DM.",
            messages=[{"role": "user", "content": "I swing."}],
            tools=(_roll_tool(seen),), max_tokens=500, temperature=None, max_turns=4, **kw)
        return run(api_key.run(request, client=client)), messages, seen

    def test_it_runs_the_tool_loop_and_returns_text_calls_and_usage(self):
        result, messages, seen = self._go()
        assert result.text == "You hit."
        assert seen == [{"dice": "1d20"}]
        assert result.tool_calls[0].result == "rolled 17"
        assert result.usage.input_tokens == 2 * 150 and result.usage.output_tokens == 40

    def test_the_system_prompt_is_cached_and_tools_use_the_input_schema_key(self):
        _, messages, _ = self._go()
        first = messages.requests[0]
        assert first["system"][0]["cache_control"] == {"type": "ephemeral"}
        assert first["tools"][0]["input_schema"]["type"] == "object"
        assert "temperature" not in first

    def test_the_tool_result_goes_back_as_a_user_turn(self):
        _, messages, _ = self._go()
        back = messages.requests[1]["messages"][-1]
        assert back["role"] == "user"
        assert back["content"][0]["type"] == "tool_result"
        assert back["content"][0]["tool_use_id"] == "tu_1"

    def test_a_model_that_never_stops_calling_tools_is_cut_off(self):
        class Loop:
            async def create(self, **kw):
                return SimpleNamespace(
                    stop_reason="tool_use",
                    usage=SimpleNamespace(input_tokens=1, output_tokens=1),
                    content=[_block(type="tool_use", id="t", name="roll", input={})])

        request = model.Request(
            model="m", system="", messages=[{"role": "user", "content": "x"}],
            tools=(_roll_tool([]),), max_tokens=10, temperature=None, max_turns=3)
        with pytest.raises(model.TooManyTurns):
            run(api_key.run(request, client=SimpleNamespace(messages=Loop())))


class TestSubscriptionBackend:
    def _options(self, tools):
        request = model.Request(
            model="claude-sonnet-5-5", system="You are the DM.",
            messages=[{"role": "user", "content": "I swing."}],
            tools=tuple(tools), max_tokens=500, temperature=None, max_turns=5)
        return subscription.build_options(request, subscription.Recorder())

    def test_it_offers_exactly_the_passed_tools_and_no_builtin(self):
        options = self._options([_roll_tool([])])
        assert options.tools == []
        assert options.allowed_tools == ["mcp__dm__roll"]
        assert set(options.mcp_servers) == {"dm"}
        assert options.max_turns == 5
        assert options.setting_sources == []

    def test_with_no_tools_nothing_is_offered(self):
        options = self._options([])
        assert options.tools == [] and options.allowed_tools == []
        assert options.mcp_servers == {}

    def test_every_builtin_is_also_named_in_the_deny_list(self):
        options = self._options([])
        for name in ("Bash", "Read", "Write", "Edit", "WebFetch", "WebSearch", "Task"):
            assert name in options.disallowed_tools

    def test_it_reads_text_and_usage_from_the_recorded_stream(self):
        from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

        async def stream(**_):
            yield AssistantMessage(content=[TextBlock(text="You hit.")], model="m")
            yield ResultMessage(
                subtype="success", duration_ms=1, duration_api_ms=1, is_error=False,
                num_turns=1, session_id="s", result="You hit.",
                usage={"input_tokens": 90, "output_tokens": 7,
                       "cache_read_input_tokens": 10})

        request = model.Request(
            model="m", system="s", messages=[{"role": "user", "content": "x"}],
            tools=(), max_tokens=10, temperature=None, max_turns=2)
        result = run(subscription.run(request, query_fn=stream))
        assert result.text == "You hit."
        assert result.usage.input_tokens == 100 and result.usage.output_tokens == 7

    def test_a_tool_handler_runs_and_is_recorded(self):
        seen = []
        recorder = subscription.Recorder()
        wrapped = subscription.wrap(_roll_tool(seen), recorder)
        out = run(wrapped.handler({"dice": "1d6"}))
        assert out["content"][0]["text"] == "rolled 17"
        assert recorder.calls[0].name == "roll"

    def test_an_error_result_is_raised_not_returned_as_text(self):
        from claude_agent_sdk import ResultMessage

        async def stream(**_):
            yield ResultMessage(
                subtype="error_during_execution", duration_ms=1, duration_api_ms=1,
                is_error=True, num_turns=1, session_id="s", errors=["not signed in"])

        request = model.Request(
            model="m", system="", messages=[{"role": "user", "content": "x"}],
            tools=(), max_tokens=10, temperature=None, max_turns=2)
        with pytest.raises(model.ModelError):
            run(subscription.run(request, query_fn=stream))


    def test_the_sdks_turn_limit_error_becomes_too_many_turns(self):
        """SDK 0.2.x raises ResultError after the error_max_turns result; the calls
        made so far and the usage must survive into TooManyTurns, not a 502."""
        from claude_agent_sdk import ResultError

        async def stream(**_):
            for message in ():  # an async generator that yields nothing, then fails
                yield message
            raise ResultError(
                "Claude Code returned an error result: Reached maximum number of turns (3)",
                data={"subtype": "error_max_turns", "is_error": True,
                      "errors": ["Reached maximum number of turns (3)"],
                      "usage": {"input_tokens": 30, "output_tokens": 3}},
                exit_code=1)

        request = model.Request(
            model="m", system="", messages=[{"role": "user", "content": "x"}],
            tools=(_roll_tool([]),), max_tokens=10, temperature=None, max_turns=3)
        with pytest.raises(model.TooManyTurns) as cut:
            run(subscription.run(request, query_fn=stream))
        assert cut.value.usage.input_tokens == 30 and cut.value.usage.output_tokens == 3

    def test_any_other_sdk_result_error_is_still_a_model_error(self):
        from claude_agent_sdk import ResultError

        async def stream(**_):
            for message in ():  # an async generator that yields nothing, then fails
                yield message
            raise ResultError("api error", data={"subtype": "success", "is_error": True,
                                                 "terminal_reason": "api_error"})

        request = model.Request(
            model="m", system="", messages=[{"role": "user", "content": "x"}],
            tools=(), max_tokens=10, temperature=None, max_turns=3)
        with pytest.raises(model.ModelError) as err:
            run(subscription.run(request, query_fn=stream))
        assert not isinstance(err.value, model.TooManyTurns)


class TestNonClaudeModelNames:
    """Old web state may still send an OpenAI model name; play must not break on it."""

    def test_the_chat_adapter_swaps_a_non_claude_name_for_the_helper_model(self):
        run(chat.chat_client().chat.completions.create(
            model="gpt-4o-mini", messages=[{"role": "user", "content": "hi"}]))
        assert fake.requests[-1].model == settings.model_helper

    def test_complete_swaps_it_too_and_keeps_a_claude_name(self):
        run(front.complete("dm", messages=[{"role": "user", "content": "hi"}], model="gpt-4o"))
        assert fake.requests[-1].model == settings.model_dm
        run(front.complete("helper", messages=[{"role": "user", "content": "hi"}],
                           model="claude-sonnet-5-5"))
        assert fake.requests[-1].model == "claude-sonnet-5-5"
