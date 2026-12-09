"""What a speech engine is: two calls and two result shapes, nothing provider-specific."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Clip:
    """One transcribed recording (push-to-talk)."""

    text: str


@dataclass(frozen=True)
class Line:
    """One finished stretch of speech from a live stream."""

    text: str
    #: A label such as "Speaker 1". Names come later (piece 4), never from the engine.
    speaker: str
    start: float
    end: float


class SpeechEngine(Protocol):
    def warm(self) -> None:
        """Get ready for the first clip (load the model); a no-op when there is none."""
        ...

    async def transcribe_clip(self, audio: bytes, *, mime: str) -> Clip:
        """Text for one whole recording. The audio is never written to disk here."""
        ...

    def stream(self, chunks: AsyncIterator[bytes]) -> AsyncIterator[Line]:
        """Lines as they settle, from raw 16 kHz mono 16-bit PCM chunks."""
        ...
