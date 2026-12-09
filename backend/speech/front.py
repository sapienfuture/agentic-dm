"""The one entry point: `get_engine` picks the engine `settings.speech_engine` names."""

from __future__ import annotations

from backend.core.config import settings
from backend.speech.engine import SpeechEngine


def get_engine() -> SpeechEngine:
    """The engine in settings; the cloud is not an option yet (it needs Seth's OK)."""
    if settings.speech_engine == "local":
        from backend.speech.local import LocalEngine

        return LocalEngine()
    from backend.speech.fake import FakeEngine

    return FakeEngine()
