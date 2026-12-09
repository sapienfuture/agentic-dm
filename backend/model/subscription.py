"""The subscription backend: the Claude Agent SDK, signed in with the user's own plan.

Claude Code's built-in tools (shell, files, web, and the rest) are all switched
off: the only tools the model can reach are the ones the caller passed, served
from an in-process tool server.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from backend.core.pricing import Usage
from backend.model.text import (
    ModelError,
    Request,
    TextResult,
    Tool,
    ToolCall,
    TooManyTurns,
    call_handler,
)

logger = logging.getLogger(__name__)

SERVER = "dm"

#: Named even though `tools=[]` already removes them, so a change in the SDK's
#: default can't quietly bring one back.
BUILTIN_TOOLS = [
    "Bash", "BashOutput", "KillShell", "Read", "Write", "Edit", "MultiEdit", "NotebookEdit",
    "Glob", "Grep", "WebFetch", "WebSearch", "Task", "Agent", "TodoWrite", "ExitPlanMode",
    "Skill", "SlashCommand", "ToolSearch",
]


_warned_sampling = False


def _warn_sampling() -> None:
    """The SDK takes no temperature or token cap; say so once rather than pretend."""
    global _warned_sampling
    _warned_sampling = True
    logger.warning("the subscription backend ignores temperature and max_tokens")


@dataclass
class Recorder:
    calls: list[ToolCall] = field(default_factory=list)


def wrap(tool: Tool, recorder: Recorder) -> Any:
    from claude_agent_sdk import tool as sdk_tool

    async def handler(arguments: dict) -> dict:
        out = await call_handler(tool, dict(arguments))
        recorder.calls.append(ToolCall(tool.name, dict(arguments), out))
        return {"content": [{"type": "text", "text": out}]}

    return sdk_tool(tool.name, tool.description, tool.schema)(handler)


def prompt_for(request: Request) -> str:
    """The query takes one prompt, so earlier turns are laid out as a transcript."""
    messages = list(request.messages)
    if len(messages) == 1:
        return str(messages[0].get("content", ""))
    return "\n\n".join(f"{m['role'].upper()}: {m.get('content', '')}" for m in messages)


def build_options(request: Request, recorder: Recorder) -> Any:
    from claude_agent_sdk import ClaudeAgentOptions, create_sdk_mcp_server

    if request.temperature is not None and not _warned_sampling:
        _warn_sampling()

    servers = {}
    if request.tools:
        servers[SERVER] = create_sdk_mcp_server(
            name=SERVER, tools=[wrap(tool, recorder) for tool in request.tools]
        )
    return ClaudeAgentOptions(
        model=request.model,
        system_prompt=request.system,
        tools=[],
        allowed_tools=[f"mcp__{SERVER}__{tool.name}" for tool in request.tools],
        disallowed_tools=list(BUILTIN_TOOLS),
        mcp_servers=servers,
        strict_mcp_config=True,
        max_turns=request.max_turns,
        # Nothing from the machine's own Claude Code settings, memory or skills.
        setting_sources=[],
    )


def _usage(raw: dict | None) -> Usage:
    raw = raw or {}

    def n(name: str) -> int:
        return int(raw.get(name) or 0)

    return Usage(
        input_tokens=n("input_tokens") + n("cache_creation_input_tokens")
        + n("cache_read_input_tokens"),
        output_tokens=n("output_tokens"),
    )


def _too_many_turns(request: Request, usage: dict | None, recorder: Recorder) -> TooManyTurns:
    return TooManyTurns(
        f"no final answer after {request.max_turns} turns",
        _usage(usage),
        tuple(recorder.calls),
    )


async def run(request: Request, query_fn: Callable[..., Any] | None = None) -> TextResult:
    from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock
    from claude_agent_sdk import query as sdk_query

    recorder = Recorder()
    options = build_options(request, recorder)
    text = ""
    final: ResultMessage | None = None
    try:
        async for message in (query_fn or sdk_query)(
            prompt=prompt_for(request), options=options
        ):
            if isinstance(message, AssistantMessage):
                said = "".join(b.text for b in message.content if isinstance(b, TextBlock))
                if said:
                    text = said
            elif isinstance(message, ResultMessage):
                final = message
    except ModelError:
        raise
    except Exception as exc:  # noqa: BLE001 - CLI missing, not signed in, process died
        # The SDK yields the error_max_turns result and then raises ResultError for
        # the CLI's non-zero exit; a turn limit is the caller's fallback, not a 502.
        if getattr(exc, "subtype", None) == "error_max_turns" or (
            final is not None and final.subtype == "error_max_turns"
        ):
            raw = final.usage if final is not None else getattr(exc, "data", {}).get("usage")
            raise _too_many_turns(request, raw, recorder) from exc
        raise ModelError(f"the Claude Agent SDK failed: {exc}") from exc

    if final is None:
        raise ModelError("the Claude Agent SDK ended without a result")
    if final.subtype == "error_max_turns":
        raise _too_many_turns(request, final.usage, recorder)
    if final.is_error:
        raise ModelError("; ".join(final.errors or []) or final.subtype)
    return TextResult(
        text=final.result or text,
        tool_calls=tuple(recorder.calls),
        usage=_usage(final.usage),
    )
