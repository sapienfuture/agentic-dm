"""The text call: one request shape, one result shape, whichever backend answers.

Callers name a job (`dm` or `helper`), which picks the model from settings, and
may pass provider-neutral tools. The backend runs the tool loop itself, so no
caller knows any provider's message shape.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from backend.core.pricing import Usage

Job = Literal["dm", "helper"]
Handler = Callable[[dict], "str | Awaitable[str]"]

#: Most model turns one call may take, tool round trips included.
MAX_TURNS = 8


class ModelError(RuntimeError):
    """The backend could not produce an answer (not signed in, refused, API error)."""


class TooManyTurns(ModelError):
    """The model kept calling tools past the turn bound.

    Carries what the turns it did take cost, so a caller that answers anyway can
    still report the whole spend.
    """

    def __init__(
        self, message: str, usage: Usage | None = None, calls: tuple = ()
    ) -> None:
        super().__init__(message)
        self.usage = usage or Usage()
        #: The `ToolCall`s the turns did make, so a caller can answer from them.
        self.calls: tuple = tuple(calls)


class UnknownTool(ModelError):
    """The model asked for a tool that was not offered."""


@dataclass(frozen=True)
class Tool:
    """A tool the model may call: name, description, JSON schema, and the code behind it."""

    name: str
    description: str
    schema: dict
    handler: Handler


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict
    result: str


@dataclass(frozen=True)
class TextResult:
    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    usage: Usage = field(default_factory=Usage)


@dataclass(frozen=True)
class Request:
    """What a backend receives. `messages` are `{"role": "user"|"assistant", "content": str}`."""

    model: str
    system: str
    messages: Sequence[dict]
    tools: tuple[Tool, ...] = ()
    max_tokens: int = 1024
    temperature: float | None = None
    max_turns: int = MAX_TURNS


async def call_handler(tool: Tool, arguments: dict) -> str:
    """Run a tool's handler (sync or async); its result is always text."""
    out = tool.handler(arguments)
    if inspect.isawaitable(out):
        out = await out
    return out if isinstance(out, str) else str(out)
