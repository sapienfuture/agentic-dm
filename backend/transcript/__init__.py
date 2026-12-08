"""Reading a session transcript into the shape the graph can take.

Format detection only (Discord, Whisper, plain text). `campaign/transcripts.py`
records what was said and scans it with the book's matcher; it asserts nothing.
"""

from backend.transcript.models import ParsedTranscript, Speaker, TranscriptSegment
from backend.transcript.parser import TranscriptParser

__all__ = [
    "ParsedTranscript",
    "Speaker",
    "TranscriptSegment",
    "TranscriptParser",
]
