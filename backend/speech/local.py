"""The local engine: WhisperLiveKit on this computer (MLX on Apple Silicon).

whisperlivekit is the optional `speech` dependency group and is imported only inside functions,
so CI on Linux and a checkout without the extra never load it. Audio goes to the model
in memory; nothing is written to disk.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Any

from backend.core.config import settings
from backend.speech.engine import Clip, Line


@lru_cache(maxsize=2)
def _load(model: str) -> Any:
    from whisperlivekit import TranscriptionEngine

    return TranscriptionEngine(model_size=model, diarization=True, pcm_input=True, lan="auto")


def _speaker(raw: Any) -> str:
    """WhisperLiveKit numbers speakers from 1; -1 and None mean not yet known."""
    try:
        number = int(raw)
    except (TypeError, ValueError):
        return "Speaker ?"
    return f"Speaker {number}" if number > 0 else "Speaker ?"


class LocalEngine:
    def __init__(self) -> None:
        self.model = settings.speech_local_model

    async def _run(self, chunks: AsyncIterator[bytes]) -> AsyncIterator[Line]:
        import asyncio

        from whisperlivekit import AudioProcessor

        processor = AudioProcessor(transcription_engine=_load(self.model), pcm_input=True)
        results = await processor.create_tasks()

        async def feed() -> None:
            async for chunk in chunks:
                await processor.process_audio(chunk)
            await processor.process_audio(b"")

        feeder = asyncio.create_task(feed())
        seen = 0
        try:
            async for front in results:
                lines = [seg for seg in front.lines if seg.text]
                for seg in lines[seen:]:
                    yield Line(
                        text=seg.text.strip(),
                        speaker=_speaker(seg.speaker),
                        start=float(seg.start or 0.0),
                        end=float(seg.end or 0.0),
                    )
                seen = max(seen, len(lines))
            await feeder
        finally:
            feeder.cancel()
            await processor.cleanup()

    def stream(self, chunks: AsyncIterator[bytes]) -> AsyncIterator[Line]:
        return self._run(chunks)

    async def transcribe_clip(self, audio: bytes, *, mime: str) -> Clip:
        """Text for a whole recording. `audio` is 16 kHz mono 16-bit PCM or a WAV file."""
        pcm = audio[44:] if mime in ("audio/wav", "audio/x-wav") and audio[:4] == b"RIFF" else audio

        async def once() -> AsyncIterator[bytes]:
            step = 16000 * 2  # one second
            for i in range(0, len(pcm), step):
                yield pcm[i : i + step]

        lines = [line.text async for line in self._run(once())]
        return Clip(text=" ".join(lines).strip())
