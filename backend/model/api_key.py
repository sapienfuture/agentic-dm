"""The API-key backend: Anthropic's Messages API, with the system prompt cached."""

from __future__ import annotations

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
    UnknownTool,
    call_handler,
)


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
        if response.stop_reason != "tool_use" or not used:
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
            if block.name not in offered:
                raise UnknownTool(block.name)
            out = await call_handler(offered[block.name], dict(block.input))
            calls.append(ToolCall(block.name, dict(block.input), out))
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
        messages.append({"role": "user", "content": results})

    raise TooManyTurns(f"no final answer after {request.max_turns} turns")
