"""An adapter that lets call sites written for a chat-completions client use Claude.

`ChatClient().chat.completions.create(...)` takes the arguments those sites already
pass and answers in the shape they already read, but the answer comes from the
model front door. Retired one call site at a time as they move to `complete`.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from backend.model.front import complete

_JSON = "Reply with a single JSON object and nothing else."


class _Completions:
    async def create(
        self,
        *,
        model: str,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_format: dict | None = None,
        seed: int | None = None,  # noqa: ARG002 - not every backend can honor a seed
        **_: Any,
    ) -> SimpleNamespace:
        system = [m["content"] for m in messages if m["role"] == "system"]
        if response_format and response_format.get("type") == "json_object":
            system.append(_JSON)
        turns = [m for m in messages if m["role"] != "system"]
        result = await complete(
            "helper",
            messages=turns,
            system="\n\n".join(system),
            temperature=temperature,
            max_tokens=max_tokens or 1024,
            model=model,
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(
                message=SimpleNamespace(content=result.text, tool_calls=None),
                finish_reason="stop",
            )],
            usage=SimpleNamespace(
                prompt_tokens=result.usage.input_tokens,
                completion_tokens=result.usage.output_tokens,
            ),
        )


class ChatClient:
    def __init__(self) -> None:
        self.chat = SimpleNamespace(completions=_Completions())


def chat_client() -> ChatClient:
    return ChatClient()
