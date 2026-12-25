"""Agent states shared by the engine and the character interface.

The engine only ever reports one of these states; the interface decides how
to show it (animation, speech bubble, status chips).  Keeping the vocabulary
here lets the AI engine stay independent of any UI code.
"""
from __future__ import annotations

from enum import Enum


class AgentState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    PLANNING = "planning"
    WORKING = "working"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    ERROR = "error"
    PAUSED = "paused"

    @property
    def label(self) -> str:
        return STATE_LABELS[self]

    @property
    def is_busy(self) -> bool:
        return self in (AgentState.THINKING, AgentState.PLANNING, AgentState.WORKING,
                        AgentState.WAITING_APPROVAL, AgentState.PAUSED)


STATE_LABELS = {
    AgentState.IDLE: "Ready",
    AgentState.LISTENING: "Listening",
    AgentState.THINKING: "Thinking",
    AgentState.PLANNING: "Planning",
    AgentState.WORKING: "Working",
    AgentState.WAITING_APPROVAL: "Waiting for approval",
    AgentState.COMPLETED: "Completed",
    AgentState.ERROR: "Error",
    AgentState.PAUSED: "Paused",
}

DEFAULT_MESSAGES = {
    AgentState.IDLE: "",
    AgentState.LISTENING: "I'm listening...",
    AgentState.THINKING: "Understanding your request...",
    AgentState.PLANNING: "Planning the steps...",
    AgentState.WORKING: "Working on it...",
    AgentState.WAITING_APPROVAL: "I need your approval to continue.",
    AgentState.COMPLETED: "Task completed!",
    AgentState.ERROR: "Something went wrong. What should I do?",
    AgentState.PAUSED: "Paused. Resume whenever you're ready.",
}

# status-chip colours used across the interface
STATE_COLOURS = {
    AgentState.IDLE: "#34D399",
    AgentState.LISTENING: "#1EC8FF",
    AgentState.THINKING: "#7DD3FC",
    AgentState.PLANNING: "#A78BFA",
    AgentState.WORKING: "#1EC8FF",
    AgentState.WAITING_APPROVAL: "#FFB547",
    AgentState.COMPLETED: "#34D399",
    AgentState.ERROR: "#FF5C6C",
    AgentState.PAUSED: "#8DA9C4",
}
