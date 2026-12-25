"""Phase 1 engine: no AI backend and no computer access.

It answers a few built-in questions about itself and states clearly that it
cannot carry out other requests yet.  It never claims to have performed work,
and it has no way to touch files, applications or the network.
"""
from __future__ import annotations

import logging
import re

from PySide6.QtCore import QTimer

from workmate.core.states import AgentState

from .base import AgentEngine

log = logging.getLogger(__name__)

HELP_TEXT = (
    "Here's what I can do right now:\n"
    "• Chat with you here and keep a history of your requests\n"
    "• Show what I'm doing through my animations and status bubble\n"
    "• Store your preferences and the folders you authorise\n"
    "• Stop instantly with the Stop button or the emergency hotkey\n\n"
    "Still to come: understanding and planning requests with an AI model, "
    "document automation (PDF, Excel, Word), and permission-controlled "
    "computer control."
)

STATUS_TEXT = (
    "Status:\n"
    "• Desktop interface: running\n"
    "• AI reasoning engine: not connected yet\n"
    "• Computer control: disabled (no automation tools are installed)\n"
    "• Document automation: not installed yet"
)

UNSUPPORTED_TEXT = (
    "I've saved this request to your history, but I can't carry it out yet: "
    "my AI reasoning engine isn't connected. Nothing on your computer has "
    "been opened or changed."
)

_GREETING = re.compile(r"^\s*(hi|hello|hey|good (morning|afternoon|evening))\b", re.I)
_HELP = re.compile(r"\b(help|what can you do|capabilities|features)\b", re.I)
_STATUS = re.compile(r"\b(status|are you (online|connected|ready))\b", re.I)
_THANKS = re.compile(r"\b(thanks|thank you|cheers)\b", re.I)


def reply_for(text: str) -> str:
    """Pure function so the behaviour is easy to test."""
    if _HELP.search(text):
        return HELP_TEXT
    if _STATUS.search(text):
        return STATUS_TEXT
    if _GREETING.search(text):
        return "Hello! I'm WorkMate, your desktop coworker. Type \"help\" to see what I can do so far."
    if _THANKS.search(text):
        return "You're welcome!"
    return UNSUPPORTED_TEXT


class OfflineEngine(AgentEngine):
    name = "offline"
    connected = False

    THINK_MS = 900

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pending: str | None = None
        self._paused_from: AgentState | None = None
        self._remaining: int | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._finish)

    def submit(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if self._state == AgentState.PAUSED:
            self._emit_message("I'm paused. Resume me first, or press Stop to cancel.")
            return
        self._pending = text
        self._emit_activity(f"Request received: {text[:80]}", "chat")
        self._emit_state(AgentState.THINKING, "Understanding your request...")
        self._timer.start(self.THINK_MS)

    def _finish(self) -> None:
        text, self._pending = self._pending, None
        if text is None:
            return
        reply = reply_for(text)
        self._emit_message(reply)
        if reply is UNSUPPORTED_TEXT:
            self._emit_activity("Request not executed: AI engine not connected", "chat")
        self._emit_state(AgentState.IDLE, "")

    def stop(self, reason: str = "user") -> None:
        was_busy = self._pending is not None or self._state.is_busy
        self._timer.stop()
        self._pending = None
        self._paused_from = None
        self._emit_activity(f"Stop requested ({reason}); "
                            + ("work cancelled" if was_busy else "nothing was running"), "security")
        self._emit_state(AgentState.IDLE, "Stopped." if was_busy else "")

    def pause(self) -> None:
        if self._state == AgentState.PAUSED:
            return
        self._paused_from = self._state
        if self._timer.isActive():
            self._remaining = self._timer.remainingTime()
            self._timer.stop()
        else:
            self._remaining = None
        self._emit_activity("Paused by user", "task")
        self._emit_state(AgentState.PAUSED, "Paused.")

    def resume(self) -> None:
        if self._state != AgentState.PAUSED:
            return
        prev = self._paused_from or AgentState.IDLE
        self._paused_from = None
        self._emit_activity("Resumed by user", "task")
        if self._pending is not None:
            self._emit_state(prev if prev.is_busy else AgentState.THINKING, "Resuming...")
            self._timer.start(max(self._remaining or 0, 100))
        else:
            self._emit_state(AgentState.IDLE, "")
