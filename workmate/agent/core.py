"""AgentCore: runs requests on one dedicated worker thread.

A single long-lived thread is used because Windows UI Automation (COM) and
Playwright both require that the objects they create are used from the
thread that created them.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from pathlib import Path
from typing import Callable

from workmate.core import events as ev
from workmate.core.events import AgentEvent
from workmate.core.states import AgentState as S
from workmate.llm import LLMClient, LLMError
from workmate.llm.client import API_KEY_ENV, LLMCancelled

from .context import ToolContext
from .control import ApprovalBroker, ApprovalRequest, Cancelled, TaskControl
from .folders import default_output_folder
from .memory import MemoryStore
from .permissions import PermissionManager

log = logging.getLogger(__name__)

NO_KEY_TEXT = ("My AI brain isn't connected yet: no API key was found.\n"
               "1. Get a free Google Gemini API key at aistudio.google.com → “Get API key”.\n"
               "2. Open my Dashboard → Settings → AI service, paste the key and click “Save key to Windows”.\n"
               f"   (Or create the Windows environment variable {API_KEY_ENV} yourself.)\n"
               "3. Click “Test connection”. No restart needed.\n"
               "Please don't paste the key into this chat.")


def _speak_paths(text: str) -> str:
    """Replace each Windows path with just its last name. Uses the longest prefix that exists, so folder
    names with spaces ("D:\\WORKMATE AI") stay whole."""
    import os
    import re
    out, pos = [], 0
    for m in re.finditer(r"[A-Za-z]:\\", text):
        if m.start() < pos:
            continue
        line_end = text.find("\n", m.start())
        rest = text[m.start(): line_end if line_end != -1 else len(text)][:260]
        end = len(re.match(r"[^\s,;]*", rest).group(0))
        for k in range(len(rest), end, -1):                      # longest existing path, spaces allowed
            if rest[k - 1] not in " .,;:!?)\"'”" and (k == len(rest) or rest[k] in " .,;:!?)\"'”") \
                    and os.path.exists(rest[:k]):
                end = k
                break
        path = rest[:end].rstrip(".")
        name = os.path.basename(path.rstrip("\\")) or "the drive"
        out.append(text[pos:m.start()] + name)
        pos = m.start() + len(path)
    return "".join(out) + text[pos:]


def speech_text(reply: str, limit: int = 450) -> str:
    """What to read aloud: the reply without the file list, paths or markdown, cut at a sentence end."""
    import re
    text = reply.split("\n\nFiles:")[0]
    text = _speak_paths(text)                                         # say "WORKMATE AI", not the whole path
    text = re.sub(r"[`*_#>•]", " ", text)
    text = " ".join(text.split())
    if len(text) > limit:
        cut = max(text.rfind(". ", 0, limit), text.rfind("! ", 0, limit), text.rfind("? ", 0, limit))
        text = text[:cut + 1] if cut > 80 else text[:limit].rsplit(" ", 1)[0] + "…"
    return text


class AgentCore:
    def __init__(self, db, llm: LLMClient, emit: Callable[[AgentEvent], None],
                 output_folder: Callable[[], Path] | None = None, registry=None):
        self.db = db
        self.llm = llm
        self._emit = emit
        self._output_folder = output_folder or default_output_folder
        self.control = TaskControl()
        self.permissions = PermissionManager(db)
        self.memory = MemoryStore(db, llm)
        self.approvals = ApprovalBroker(self._on_approval, self._on_approval_closed, self.control)
        self._registry = registry
        self._queue: queue.Queue = queue.Queue()
        self._busy = threading.Event()
        self._thread = threading.Thread(target=self._worker, name="workmate-agent", daemon=True)
        self._started = False
        self.ctx: ToolContext | None = None

    # ------------------------------------------------------------- public
    def start(self) -> None:
        if not self._started:
            self._started = True
            self._thread.start()

    @property
    def busy(self) -> bool:
        return self._busy.is_set()

    def submit(self, text: str, history: list[dict] | None = None) -> None:
        self.start()
        self._queue.put(("task", text, history or []))

    def cancel(self) -> None:
        self.control.cancel()
        self.approvals.deny_all()
        drained = 0
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item[0] != "task":
                self._queue.put(item)
                break
            drained += 1
        if drained:
            log.info("Dropped %d queued request(s) on stop", drained)

    def pause(self) -> None:
        if self.busy and not self.control.paused:
            self.control.pause()
            self._emit(AgentEvent.state_change(S.PAUSED, "Paused. Resume whenever you're ready."))

    def resume(self) -> None:
        if self.control.paused:
            self.control.resume()
            self._emit(AgentEvent.state_change(S.WORKING, "Resuming..."))

    def resolve_approval(self, req_id: int, decision: str) -> None:
        self.approvals.resolve(req_id, decision)

    def shutdown(self, timeout: float = 5.0) -> None:
        self.cancel()
        if self._started:
            self._queue.put(("shutdown",))
            self._thread.join(timeout)

    # ------------------------------------------------------------ events
    def _on_approval(self, req: ApprovalRequest) -> None:
        self._emit(AgentEvent(ev.APPROVAL, text=req.detail, data={
            "id": req.id, "title": req.title, "detail": req.detail, "options": [list(o) for o in req.options]}))
        self._emit(AgentEvent.state_change(S.WAITING_APPROVAL, "I need your approval to continue."))

    def _on_approval_closed(self, req_id: int) -> None:
        self._emit(AgentEvent(ev.APPROVAL_CLOSED, data={"id": req_id}))
        if not self.control.cancelled:
            self._emit(AgentEvent.state_change(S.WORKING, "Continuing..."))

    # ------------------------------------------------------------ worker
    def _worker(self) -> None:
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:
            pythoncom = None
        from .graph import AgentGraph
        from .tools import build_registry
        registry = self._registry or build_registry()
        self.ctx = ToolContext(llm=self.llm, db=self.db, control=self.control, approvals=self.approvals,
                               permissions=self.permissions, memory=self.memory, emit=self._emit)
        graph = AgentGraph(registry, self.ctx)
        try:
            self.memory.rebuild()
        except Exception as exc:
            log.warning("memory index unavailable: %s", exc)
        while True:
            item = self._queue.get()
            if item[0] == "shutdown":
                break
            _, text, history = item
            self._busy.set()
            try:
                self._run(graph, text, history)
            finally:
                self._busy.clear()
        browser = self.ctx.shared.pop("browser", None)
        if browser is not None:
            browser.close()
        if pythoncom is not None:
            pythoncom.CoUninitialize()

    def _run(self, graph, text: str, history: list[dict]) -> None:
        from .graph import summarize_status
        self.control.reset()
        if not self.llm.available:
            self._emit(AgentEvent.message(NO_KEY_TEXT))
            self._emit(AgentEvent(ev.SPEAK, text="I can't think yet: my AI key isn't set up. The steps are in the chat."))
            self._emit(AgentEvent.activity("Request not run: no AI API key configured", "chat"))
            self._emit(AgentEvent.state_change(S.IDLE, ""))
            return
        task_id = self.db.create_task(text)
        self.ctx.begin_task(task_id)
        self.ctx.output_folder = Path(self._output_folder())
        started = time.monotonic()
        self._emit(AgentEvent.activity(f"Request received: {text[:100]}", "chat"))
        status, summary = "failed", ""
        try:
            result = graph.run(text, history)
            status = result.get("status", "failed")
            summary = result.get("report", "")
            self._emit(AgentEvent.message(summary))
            self._emit(AgentEvent(ev.SPEAK, text=speech_text(summary)))
            if status == "chat":
                self.db.update_task(task_id, status="chat", summary=summary, finished=time.time())
                self._emit(AgentEvent.state_change(S.IDLE, ""))
                return
            st, line = summarize_status(status)
            self._emit(AgentEvent.state_change(st, line))
        except (Cancelled, LLMCancelled):
            status, summary = "cancelled", "Stopped by you before finishing."
            self._emit(AgentEvent.message("Stopped. " + (f"Already created: {', '.join(self.ctx.outputs)}"
                                                         if self.ctx.outputs else "Nothing else was changed.")))
            self._emit(AgentEvent.state_change(S.IDLE, "Stopped."))
        except LLMError as exc:
            status, summary = "failed", f"AI service error: {exc}"
            self._emit(AgentEvent.message(f"I couldn't reach the AI service: {exc}"))
            self._emit(AgentEvent.state_change(S.ERROR, "I couldn't reach the AI service."))
            self._emit(AgentEvent(ev.SPEAK, text="Sorry, I couldn't reach the AI service. Please try again in a moment."))
        except Exception as exc:
            log.exception("Task crashed")
            status, summary = "failed", f"Internal error: {exc}"
            self._emit(AgentEvent.message(f"Something went wrong inside WorkMate: {exc}. Nothing further was done."))
            self._emit(AgentEvent.state_change(S.ERROR, "Something went wrong."))
            self._emit(AgentEvent(ev.SPEAK, text="Sorry, something went wrong, so I stopped."))
        finally:
            self.control.reset()
        self.db.update_task(task_id, status=status, summary=summary, outputs=list(self.ctx.outputs),
                            finished=time.time())
        self._emit(AgentEvent(ev.TASK, data={"task_id": task_id, "status": status, "summary": summary,
                                             "outputs": list(self.ctx.outputs)}))
        self._emit(AgentEvent.activity(f"Task {status} in {time.monotonic() - started:.0f}s: {text[:80]}", "task"))
        if status in ("completed", "partial"):
            try:
                self.memory.add("task", f"Request: {text[:300]} | Outcome: {status} | "
                                f"Outputs: {', '.join(self.ctx.outputs) or 'none'}")
            except Exception as exc:
                log.warning("could not store task memory: %s", exc)
