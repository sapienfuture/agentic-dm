"""The stand-in engine for tests and CI: canned text, no model, no audio kept."""

from __future__ import annotations

from collections.abc import AsyncIterator

from backend.speech.engine import Clip, Line

DEFAULT_LINES = (
    ("Speaker 1", "What does grappled actually do?"),
    ("Speaker 2", "You can't move until you break free."),
)


class FakeEngine:
    def __init__(
        self,
        clip_text: str = "what does grappled do",
        lines: tuple[tuple[str, str], ...] = DEFAULT_LINES,
    ) -> None:
        self.clip_text = clip_text
        self.lines = lines
        self.warmed = False

    def warm(self) -> None:
        """Nothing to load; records that it was asked, so a test can see it."""
        self.warmed = True

    async def transcribe_clip(self, audio: bytes, *, mime: str) -> Clip:
        return Clip(text=self.clip_text)

    async def stream(self, chunks: AsyncIterator[bytes]) -> AsyncIterator[Line]:
        """One canned line per chunk received, two seconds each, until the lines run out."""
        index = 0
        async for _ in chunks:
            if index >= len(self.lines):
                break
            speaker, text = self.lines[index]
            yield Line(text=text, speaker=speaker, start=index * 2.0, end=index * 2.0 + 1.9)
            index += 1
