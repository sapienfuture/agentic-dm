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
    #: What the turn reports it cost; estimated from the prompt's length when None.
    usage: Usage | None = None


requests: list[Request] = []
_queue: deque[Reply] = deque()
_DEFAULT = Reply("ok")
_default = _DEFAULT


def reset() -> None:
    global _default
    requests.clear()
    _queue.clear()
    _default = _DEFAULT


def answer_by_default(reply: Reply | str) -> None:
    """The reply given whenever the queue is empty (until `reset`)."""
    global _default
    _default = reply if isinstance(reply, Reply) else Reply(reply)


def script(*replies: Reply | str) -> None:
    """Queue replies, used in order; when the queue is empty the default answers ("ok")."""
    for reply in replies:
        _queue.append(reply if isinstance(reply, Reply) else Reply(reply))


async def run(request: Request) -> TextResult:
    requests.append(request)
    reply = _queue.popleft() if _queue else _default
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
        usage=reply.usage
        or Usage(input_tokens=prompt // 4, output_tokens=len(reply.text) // 4),
    )
