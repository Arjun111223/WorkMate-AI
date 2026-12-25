"""Events emitted by an agent engine and consumed by the interface.

The engine never touches widgets; everything the user sees is driven by
these events.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .states import AgentState

STATE = "state"          # engine changed state (text = status line)
MESSAGE = "message"      # assistant chat message (text)
ACTIVITY = "activity"    # entry for the activity / audit log (text, data["category"])
PLAN = "plan"            # data: {"task_id", "goal", "steps": [{"id", "description", "tool"}]}
STEP = "step"            # data: {"task_id", "index", "status", "detail"}
APPROVAL = "approval"    # data: {"id", "title", "detail", "options": [[value, label], ...]}
APPROVAL_CLOSED = "approval_closed"   # data: {"id"}
OUTPUT = "output"        # data: {"task_id", "path"}
TASK = "task"            # data: {"task_id", "status", "summary", "outputs"}
SPEAK = "speak"          # text to read aloud (short)


@dataclass
class AgentEvent:
    kind: str
    text: str = ""
    state: AgentState | None = None
    data: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)

    @classmethod
    def state_change(cls, state: AgentState, text: str = "") -> "AgentEvent":
        return cls(STATE, text=text, state=state)

    @classmethod
    def message(cls, text: str) -> "AgentEvent":
        return cls(MESSAGE, text=text)

    @classmethod
    def activity(cls, text: str, category: str = "task") -> "AgentEvent":
        return cls(ACTIVITY, text=text, data={"category": category})

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "text": self.text, "state": self.state.value if self.state else None,
                "data": self.data, "ts": self.ts}
