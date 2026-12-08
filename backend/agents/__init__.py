"""The DM agent, its tools (rules lookup, campaign state, combat) and conversation history."""

from backend.agents.conversation import ConversationManager, Message, MessageRole
from backend.agents.dm_agent import DMAgent, DMResponse
from backend.agents.tools import DiceResult, DMTools, EncounterResult, NPCResult

__all__ = [
    # Agent
    "DMAgent",
    "DMResponse",
    # Tools
    "DMTools",
    "DiceResult",
    "EncounterResult",
    "NPCResult",
    # Conversation
    "ConversationManager",
    "Message",
    "MessageRole",
]
