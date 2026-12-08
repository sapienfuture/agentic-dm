"""Images and page vision stay on OpenAI (Claude makes no images); reached only through here."""

from __future__ import annotations

from typing import Any

from backend.core.config import settings


def openai_client(**kwargs: Any) -> Any:
    import openai

    return openai.AsyncOpenAI(api_key=settings.openai_api_key, **kwargs)


def vision_client() -> Any:
    """For page transcription, on `openai_vision_model`."""
    return openai_client()


async def generate_image(prompt: str, *, model: str | None = None, size: str = "1024x1024") -> Any:
    """One picture: the provider's first result, whose `b64_json` is the image."""
    made = await openai_client().images.generate(
        model=model or settings.openai_image_model, prompt=prompt, n=1, size=size
    )
    return made.data[0]
