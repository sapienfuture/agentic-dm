"""The one entry point: `complete` picks the backend `settings.model_auth` names."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from backend.core.config import settings
from backend.model import api_key, fake, subscription
from backend.model.text import MAX_TURNS, Job, ModelError, Request, TextResult, Tool

logger = logging.getLogger(__name__)
_warned: set[str] = set()


def is_claude(name: str | None) -> bool:
    return bool(name) and name.startswith("claude-")


def pick_model(job: Job, asked: str | None = None) -> str:
    """The job's model; an asked-for name that is not Claude's is replaced, logged once.

    Old web state can still send an OpenAI name, and it must not break play.
    """
    default = settings.model_dm if job == "dm" else settings.model_helper
    if not asked or is_claude(asked):
        return asked or default
    if asked not in _warned:
        _warned.add(asked)
        logger.warning("model %r is not a Claude model; using %s", asked, default)
    return default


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
        model=pick_model(job, model),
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
