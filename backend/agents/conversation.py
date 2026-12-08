"""Conversation history management."""

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class MessageRole(StrEnum):
    """Message role types."""

    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"


class Message(BaseModel):
    """A single message in the conversation."""

    role: MessageRole
    content: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict = Field(default_factory=dict)


class ConversationManager:
    """Manage conversation history with context window limits."""

    def __init__(
        self,
        max_messages: int = 50,
        max_tokens: int = 4000,
        tokens_per_char: float = 0.25,  # Rough estimate
    ):
        """Keep at most `max_messages`, and roughly `max_tokens` of content."""
        self.max_messages = max_messages
        self.max_tokens = max_tokens
        self.tokens_per_char = tokens_per_char
        self.messages: list[Message] = []
        self.system_prompt: str | None = None

    def set_system_prompt(self, prompt: str) -> None:
        """Set the system prompt."""
        self.system_prompt = prompt

    def add_message(
        self,
        role: MessageRole,
        content: str,
        metadata: dict | None = None,
    ) -> Message:
        """Append a message, trim history to the limits, and return the message."""
        message = Message(
            role=role,
            content=content,
            metadata=metadata or {},
        )
        self.messages.append(message)
        self._trim_history()

        return message

    def add_user_message(self, content: str) -> Message:
        """Add a user message."""
        return self.add_message(MessageRole.USER, content)

    def add_assistant_message(
        self,
        content: str,
        metadata: dict | None = None,
    ) -> Message:
        """Add an assistant message; metadata carries sources and the like."""
        return self.add_message(MessageRole.ASSISTANT, content, metadata)

    def get_context(self, include_system: bool = True) -> list[dict]:
        """Return the history as role/content dicts for the LLM."""
        context = []

        if include_system and self.system_prompt:
            context.append({
                "role": "system",
                "content": self.system_prompt,
            })

        for msg in self.messages:
            context.append({
                "role": msg.role.value,
                "content": msg.content,
            })

        return context

    def _trim_history(self) -> None:
        """Trim history to stay within limits."""
        if len(self.messages) > self.max_messages:
            # The first two messages always stay, for context.
            keep_start = 2
            keep_end = self.max_messages - keep_start
            self.messages = self.messages[:keep_start] + self.messages[-keep_end:]

        total_chars = sum(len(m.content) for m in self.messages)
        estimated_tokens = int(total_chars * self.tokens_per_char)

        while estimated_tokens > self.max_tokens and len(self.messages) > 4:
            removed = self.messages.pop(2)
            estimated_tokens -= int(len(removed.content) * self.tokens_per_char)

    def get_summary(self) -> dict:
        """Return message count, estimated tokens and whether a system prompt is set."""
        return {
            "message_count": len(self.messages),
            "estimated_tokens": int(
                sum(len(m.content) for m in self.messages) * self.tokens_per_char
            ),
            "has_system_prompt": self.system_prompt is not None,
        }

    def clear(self) -> None:
        """Clear conversation history."""
        self.messages = []

    def get_last_n_messages(self, n: int) -> list[Message]:
        """Get the last N messages."""
        return self.messages[-n:]

    def search_messages(self, query: str) -> list[Message]:
        """Return messages containing `query`, case-insensitively."""
        query_lower = query.lower()
        return [m for m in self.messages if query_lower in m.content.lower()]

    def export_history(self) -> list[dict]:
        """Export full conversation history as dicts."""
        return [
            {
                "role": m.role.value,
                "content": m.content,
                "timestamp": m.timestamp.isoformat(),
                "metadata": m.metadata,
            }
            for m in self.messages
        ]

    def import_history(self, messages: list[dict]) -> None:
        """Replace the history with exported message dicts."""
        self.messages = []
        for m in messages:
            self.messages.append(Message(
                role=MessageRole(m["role"]),
                content=m["content"],
                timestamp=datetime.fromisoformat(m.get("timestamp", datetime.now(UTC).isoformat())),
                metadata=m.get("metadata", {}),
            ))
