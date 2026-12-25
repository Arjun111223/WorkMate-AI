"""Qt adapter for the AI agent.

The agent runs on its own worker thread and reports through AgentEvents.
Events are queued and delivered on the Qt thread by a short timer, so no
widget is ever touched from the worker.
"""
from __future__ import annotations

import logging
import queue

from PySide6.QtCore import QTimer

from workmate.agent.core import AgentCore
from workmate.core import events as ev
from workmate.core.events import AgentEvent
from workmate.core.states import AgentState
from workmate.llm import LLMClient, LLMConfig

from .base import AgentEngine

log = logging.getLogger(__name__)

HISTORY_TURNS = 8


class AIEngine(AgentEngine):
    name = "WorkMate agent"

    def __init__(self, db, llm: LLMClient | None = None, output_folder=None, parent=None):
        super().__init__(parent)
        self.db = db
        cfg = LLMConfig(base_url=db.get_pref("sys.ai_base_url") or LLMConfig().base_url,
                        model=db.get_pref("sys.ai_model") or "")
        self.llm = llm or LLMClient(cfg)
        self._events: queue.Queue = queue.Queue()
        self.core = AgentCore(db, self.llm, self._events.put, output_folder=output_folder)
        self._pump = QTimer(self)
        self._pump.setInterval(30)
        self._pump.timeout.connect(self._deliver)
        self._pump.start()
        self._queued = 0

    # ------------------------------------------------------------ status
    @property
    def connected(self) -> bool:            # type: ignore[override]
        return self.llm.available

    @property
    def busy(self) -> bool:
        return self.core.busy or self._state.is_busy

    def model_name(self) -> str:
        """Never blocks: the model is chosen on the worker thread at first use."""
        return self.llm._model or "chosen automatically on first request"

    # ------------------------------------------------------------ delivery
    def _deliver(self) -> None:
        for _ in range(200):
            try:
                e: AgentEvent = self._events.get_nowait()
            except queue.Empty:
                return
            if e.kind == ev.STATE and e.state is not None:
                self._state = e.state
            try:
                self.event.emit(e)
            except Exception:
                log.exception("event handler failed for %s", e.kind)

    def flush(self) -> None:
        """Deliver everything queued so far (used by tests)."""
        self._deliver()

    # ------------------------------------------------------------- API
    def submit(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if self._state == AgentState.PAUSED:
            self._emit_message("I'm paused. Resume me first, or press Stop to cancel.")
            return
        if self.core.busy:
            self._emit_message("I'm still working on the previous request — I'll start this one right after.")
        msgs = self.db.recent_messages(HISTORY_TURNS * 2 + 1)
        if msgs and msgs[-1].role == "user" and msgs[-1].text.strip() == text:
            msgs = msgs[:-1]
        history = [{"role": m.role, "content": m.text[:2000]} for m in msgs[-HISTORY_TURNS * 2:]]
        self._emit_state(AgentState.THINKING, "Understanding your request...")
        self.core.submit(text, history)

    def stop(self, reason: str = "user") -> None:
        was_busy = self.busy
        self.core.cancel()
        self._emit_activity(f"Stop requested ({reason}); "
                            + ("work cancelled" if was_busy else "nothing was running"), "security")
        if not was_busy:
            self._emit_state(AgentState.IDLE, "")

    def pause(self) -> None:
        self.core.pause()
        self._emit_activity("Paused by user", "task")

    def resume(self) -> None:
        self.core.resume()
        self._emit_activity("Resumed by user", "task")

    def resolve_approval(self, req_id: int, decision: str) -> None:
        self.core.resolve_approval(req_id, decision)

    def shutdown(self) -> None:
        self._pump.stop()
        self.core.shutdown()
