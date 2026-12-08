"""The stand-in Claude for tests and CI: scripted replies, recorded requests, free."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from backend.core.pricing import Usage
from backend.model.text import Request, TextResult, ToolCall, UnknownTool, call_handler


@dataclass(frozen=True)
class Reply:
    text: str
    #: `(tool name, arguments)` pairs the stand-in "calls" before answering.
    calls: tuple[tuple[str, dict], ...] = ()


requests: list[Request] = []
_queue: deque[Reply] = deque()


def reset() -> None:
    requests.clear()
    _queue.clear()


def script(*replies: Reply | str) -> None:
    """Queue replies, used in order; when the queue is empty the answer is "ok"."""
    for reply in replies:
        _queue.append(reply if isinstance(reply, Reply) else Reply(reply))


async def run(request: Request) -> TextResult:
    requests.append(request)
    reply = _queue.popleft() if _queue else Reply("ok")
    offered = {tool.name: tool for tool in request.tools}
    done = []
    for name, arguments in reply.calls:
        if name not in offered:
            raise UnknownTool(name)
        done.append(ToolCall(name, arguments, await call_handler(offered[name], arguments)))
    prompt = len(request.system) + sum(len(str(m.get("content", ""))) for m in request.messages)
    return TextResult(
        text=reply.text,
        tool_calls=tuple(done),
        usage=Usage(input_tokens=prompt // 4, output_tokens=len(reply.text) // 4),
    )
