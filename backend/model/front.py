"""The one entry point: `complete` picks the backend `settings.model_auth` names."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from backend.core.config import settings
from backend.model import api_key, fake, subscription
from backend.model.text import MAX_TURNS, Job, ModelError, Request, TextResult, Tool


def pick_model(job: Job) -> str:
    return settings.model_dm if job == "dm" else settings.model_helper


async def complete(
    job: Job,
    *,
    messages: Sequence[dict],
    system: str = "",
    tools: Sequence[Tool] = (),
    max_tokens: int = 1024,
    temperature: float | None = None,
    model: str | None = None,
    max_turns: int = MAX_TURNS,
) -> TextResult:
    """One text call on the backend `settings.model_auth` names.

    A seed cannot be honored by every backend, so none is taken; tests that need
    repeatability use the fake backend.
    """
    request = Request(
        model=model or pick_model(job),
        system=system,
        messages=list(messages),
        tools=tuple(tools),
        max_tokens=max_tokens,
        temperature=temperature,
        max_turns=max_turns,
    )
    auth: Any = settings.model_auth
    if auth == "fake":
        return await fake.run(request)
    if auth == "api_key":
        return await api_key.run(request)
    if auth == "subscription":
        return await subscription.run(request)
    raise ModelError(f"unknown model_auth {auth!r}")
