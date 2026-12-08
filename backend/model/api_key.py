"""The API-key backend: Anthropic's Messages API, with the system prompt cached."""

from __future__ import annotations

import logging
from typing import Any

from backend.core.config import settings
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


def client() -> Any:
    import anthropic

    if not settings.anthropic_api_key:
        raise ModelError("model_auth is api_key but ANTHROPIC_API_KEY is not set")
    return anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)


def _usage(response: Any) -> Usage:
    raw = getattr(response, "usage", None)
    if raw is None:
        return Usage()

    def n(name: str) -> int:
        return int(getattr(raw, name, 0) or 0)

    return Usage(
        input_tokens=n("input_tokens") + n("cache_creation_input_tokens")
        + n("cache_read_input_tokens"),
        output_tokens=n("output_tokens"),
    )


def _tool_defs(tools: tuple[Tool, ...]) -> list[dict]:
    return [
        {"name": t.name, "description": t.description, "input_schema": t.schema}
        for t in tools
    ]


async def run(request: Request, client: Any = None) -> TextResult:
    api = client or globals()["client"]()
    messages: list[dict] = [dict(m) for m in request.messages]
    offered = {tool.name: tool for tool in request.tools}
    calls: list[ToolCall] = []
    usage = Usage()

    for _ in range(request.max_turns):
        args: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "messages": messages,
        }
        if request.system:
            args["system"] = [
                {"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}
            ]
        if request.tools:
            args["tools"] = _tool_defs(request.tools)
        if request.temperature is not None:
            args["temperature"] = request.temperature
        try:
            response = await api.messages.create(**args)
        except Exception as exc:  # noqa: BLE001 - the SDK's many error types become one
            raise ModelError(str(exc)) from exc
        usage = usage + _usage(response)

        used = [b for b in response.content if getattr(b, "type", "") == "tool_use"]
        # With no tools offered there is nothing to run: the text is the answer.
        if response.stop_reason != "tool_use" or not used or not request.tools:
            text = "".join(
                b.text for b in response.content if getattr(b, "type", "") == "text"
            )
            return TextResult(text=text, tool_calls=tuple(calls), usage=usage)

        messages.append({
            "role": "assistant",
            "content": [
                {"type": "text", "text": b.text} if b.type == "text"
                else {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
                for b in response.content
                if b.type in ("text", "tool_use")
            ],
        })
        results = []
        for block in used:
            # As the Agent SDK does: an unknown tool or a failing handler goes back
            # as an error result the model can read and correct, never a crash.
            if block.name not in offered:
                results.append(_error(block.id, f"no such tool {block.name!r}"))
                continue
            try:
                out = await call_handler(offered[block.name], dict(block.input))
            except Exception as exc:  # noqa: BLE001 - handed back for a retry
                results.append(_error(block.id, f"{type(exc).__name__}: {exc}"))
                continue
            calls.append(ToolCall(block.name, dict(block.input), out))
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
        messages.append({"role": "user", "content": results})

    raise TooManyTurns(
        f"no final answer after {request.max_turns} turns", usage, tuple(calls)
    )


def _error(tool_use_id: str, message: str) -> dict:
    logger.warning("tool call failed: %s", message)
    return {"type": "tool_result", "tool_use_id": tool_use_id, "content": message,
            "is_error": True}
