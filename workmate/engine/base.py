"""Engine interface.

An engine receives user requests and reports progress exclusively through
AgentEvent objects.  It must never touch widgets: the interface subscribes to
``event`` and renders whatever the engine reports.  This keeps the AI brain
(added in later phases, possibly in a separate FastAPI process) independent
from the character interface.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from workmate.core.events import AgentEvent
from workmate.core.states import AgentState


class AgentEngine(QObject):
    event = Signal(object)          # AgentEvent

    name = "base"
    connected = False               # True once a real reasoning backend is attached

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._state = AgentState.IDLE

    @property
    def state(self) -> AgentState:
        return self._state

    @property
    def busy(self) -> bool:
        return self._state.is_busy

    def _emit_state(self, state: AgentState, text: str = "") -> None:
        self._state = state
        self.event.emit(AgentEvent.state_change(state, text))

    def _emit_message(self, text: str) -> None:
        self.event.emit(AgentEvent.message(text))

    def _emit_activity(self, text: str, category: str = "task") -> None:
        self.event.emit(AgentEvent.activity(text, category))

    # --- API used by the interface ---------------------------------------
    def submit(self, text: str) -> None:
        raise NotImplementedError

    def stop(self, reason: str = "user") -> None:
        raise NotImplementedError

    def pause(self) -> None:
        raise NotImplementedError

    def resume(self) -> None:
        raise NotImplementedError

    def shutdown(self) -> None:
        """Release resources before the application exits."""
