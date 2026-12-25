"""Everything a tool may use while running a task."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from workmate.core.events import AgentEvent

from .control import ApprovalBroker, TaskControl
from .folders import default_output_folder

if TYPE_CHECKING:
    from workmate.llm import LLMClient
    from workmate.storage.database import Database

    from .memory import MemoryStore
    from .permissions import PermissionManager


@dataclass
class ToolContext:
    llm: "LLMClient"
    db: "Database"
    control: TaskControl
    approvals: ApprovalBroker
    permissions: "PermissionManager"
    memory: "MemoryStore"
    emit: Callable[[AgentEvent], None]
    task_id: int = 0
    output_folder: Path = field(default_factory=default_output_folder)
    session_read: list[Path] = field(default_factory=list)
    session_write: list[Path] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    shared: dict[str, Any] = field(default_factory=dict)      # long-lived handles (browser, ...)

    def audit(self, text: str, category: str = "audit") -> None:
        a = self.db.add_activity(text[:500], category)
        e = AgentEvent.activity(text[:500], category)
        e.data["logged"] = a           # already stored: the interface must not store it again
        self.emit(e)

    def status(self, text: str) -> None:
        """Update the robot's speech bubble / status line without changing state."""
        from workmate.core.states import AgentState
        self.emit(AgentEvent.state_change(AgentState.WORKING, text))

    def add_output(self, path: str) -> None:
        if path not in self.outputs:
            self.outputs.append(path)
            from workmate.core import events as ev
            self.emit(AgentEvent(ev.OUTPUT, text=path, data={"task_id": self.task_id, "path": path}))
        try:
            self.db.touch_folder(str(Path(path).parent))
        except Exception:
            pass

    def begin_task(self, task_id: int) -> None:
        self.task_id = task_id
        self.session_read = []
        self.session_write = []
        self.outputs = []
