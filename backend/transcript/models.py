"""Data models for transcript processing."""

from enum import Enum

from pydantic import BaseModel, Field


class SpeakerRole(str, Enum):
    """Role of a speaker in the session."""

    DM = "dm"  # Dungeon Master
    PLAYER = "player"  # Player
    UNKNOWN = "unknown"  # Unknown role


class Speaker(BaseModel):
    """A speaker in the transcript."""

    name: str
    role: SpeakerRole = SpeakerRole.UNKNOWN
    character_name: str | None = None  # Character they're playing
    aliases: list[str] = Field(default_factory=list)  # Other names they might use

    def matches(self, name: str) -> bool:
        """Check if a name matches this speaker."""
        name_lower = name.lower().strip()
        if self.name.lower() == name_lower:
            return True
        if self.character_name and self.character_name.lower() == name_lower:
            return True
        return any(alias.lower() == name_lower for alias in self.aliases)


class TranscriptSegment(BaseModel):
    """A single segment/turn in the transcript."""

    index: int  # Position in transcript
    speaker: str | None = None  # Speaker name/identifier
    speaker_role: SpeakerRole = SpeakerRole.UNKNOWN
    text: str
    timestamp: str | None = None  # Original timestamp if present
    character_name: str | None = None  # Character being played

    # Extraction results (populated during processing)


class ParsedTranscript(BaseModel):
    """A fully parsed transcript."""

    segments: list[TranscriptSegment] = Field(default_factory=list)
    speakers: list[Speaker] = Field(default_factory=list)
    raw_text: str = ""
    source_format: str = "unknown"  # plain, json, discord, vtt, etc.
    metadata: dict = Field(default_factory=dict)

    @property
    def segment_count(self) -> int:
        return len(self.segments)

    @property
    def speaker_count(self) -> int:
        return len(self.speakers)

    @property
    def full_text(self) -> str:
        """Get all text concatenated."""
        return "\n".join(seg.text for seg in self.segments)

    def get_segments_by_speaker(self, speaker_name: str) -> list[TranscriptSegment]:
        """Get all segments from a specific speaker."""
        return [s for s in self.segments if s.speaker == speaker_name]

    def get_dm_segments(self) -> list[TranscriptSegment]:
        """Get all DM segments."""
        return [s for s in self.segments if s.speaker_role == SpeakerRole.DM]
