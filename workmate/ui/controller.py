"""Application controller: connects the engine, the character and the windows.

The engine reports AgentEvents; the controller turns them into animation
states, speech bubbles, chat messages and log entries.  The UI never calls
the engine directly, and the engine never touches the UI.
"""
from __future__ import annotations

import logging
import queue
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from workmate import APP_NAME
from workmate.character import Animator, MascotRig
from workmate.core import events as ev
from workmate.core.settings import Settings
from workmate.core.states import DEFAULT_MESSAGES, STATE_COLOURS, AgentState
from workmate.engine import AgentEngine
from workmate.paths import ICON_FILE
from workmate.storage.database import Database

from .companion import CompanionWindow
from .hotkey import EmergencyHotkey

log = logging.getLogger(__name__)

COMPLETED_HOLD_MS = 4500
PREVIEW_HOLD_MS = 6000
LISTEN_TIMEOUT_MS = 8000


class AppController(QObject):
    state_changed = Signal(object, str)      # AgentState, status text
    message_added = Signal(object)           # storage.database.Message
    activity_added = Signal(object)          # storage.database.Activity
    voice_changed = Signal(bool)
    plan_changed = Signal(object)            # dict: task_id, goal, steps
    step_changed = Signal(object)            # dict: task_id, index, status, detail
    approvals_changed = Signal()
    output_added = Signal(str)
    task_finished = Signal(object)           # dict: task_id, status, summary, outputs

    def __init__(self, app: QApplication, settings: Settings, db: Database, rig: MascotRig,
                 engine: AgentEngine):
        super().__init__()
        self.app = app
        self.settings = settings
        self.db = db
        self.rig = rig
        self.engine = engine
        self.session_start = time.time()
        self.state = AgentState.IDLE
        self.status_text = ""
        self._composing = False
        self._voice = False
        self._preview = False
        self._reply_shown = 0.0
        self._dashboard = None
        self._panel = None
        self.plan: dict | None = None             # current/last plan with live step statuses
        self.approvals: dict[int, dict] = {}      # pending approval requests
        self._popups: dict[int, object] = {}
        self.session_outputs: list[str] = []
        self._calls: queue.Queue = queue.Queue()  # functions to run on the Qt thread
        self._pump = QTimer(self)
        self._pump.setInterval(50)
        self._pump.timeout.connect(self._run_calls)
        self._pump.start()
        self._speaker = None
        self._recorder = None
        self._voice_cancel = False
        self._voice_reply = False                 # the current request was spoken: answer out loud
        self.server = None

        self.animator = Animator()
        self.companion = CompanionWindow(rig, self.animator, settings.scale, settings.fps,
                                         settings.always_on_top)
        self.companion.show_bubble = settings.show_bubble
        self.companion.eye_tracking = settings.eye_tracking
        self.companion.clicked.connect(self.robot_clicked)          # click: talk to WorkMate
        self.companion.double_clicked.connect(self.toggle_panel)    # double-click: chat panel
        self.companion.context_menu_requested.connect(self._show_context_menu)
        self.companion.moved.connect(self._remember_position)

        self._revert = QTimer(self)
        self._revert.setSingleShot(True)
        self._revert.timeout.connect(self._revert_to_idle)
        self._listen_timeout = QTimer(self)
        self._listen_timeout.setSingleShot(True)
        self._listen_timeout.timeout.connect(self._listening_timed_out)

        engine.event.connect(self._on_engine_event)
        self.hotkey = EmergencyHotkey(app, lambda: self.stop("Emergency hotkey"))
        self._build_tray()

    # ------------------------------------------------------------------ start
    def start(self) -> None:
        if self.settings.emergency_hotkey:
            self.hotkey.register()
        pos = self.settings.position
        if pos:
            self.companion.move(QPoint(*pos))
        else:
            self.companion.place_default()
        self.companion.show()
        self.companion.keep_on_screen()
        self.log_activity("WorkMate started", "system")
        if self.db.get_pref("sys.api_server", "0") == "1":
            self.set_api_server(True, log=False)
        QTimer.singleShot(700, lambda: self.companion.bubble.say("Hi! Click me when you need a hand.", 5.0))

    def shutdown(self) -> None:
        self.hotkey.unregister()
        if self._recorder is not None:
            self._recorder.stop()
        if self._speaker is not None:
            self._speaker.close()
        if self.server is not None:
            self.server.stop()
        self.engine.shutdown()
        self.log_activity("WorkMate closed", "system")
        self.settings.save()
        self.tray.hide()

    # ------------------------------------------------------------- properties
    @property
    def hotkey_ok(self) -> bool:
        return self.hotkey.registered

    @property
    def hotkey_text(self) -> str:
        if not self.settings.emergency_hotkey:
            return f"Emergency hotkey disabled in Settings ({self.hotkey.text})"
        if self.hotkey.registered:
            return f"Press {self.hotkey.text} anywhere to stop immediately"
        return f"Hotkey unavailable: {self.hotkey.error or 'not registered'}"

    @property
    def engine_description(self) -> str:
        if self.engine.connected:
            model = self.engine.model_name() if hasattr(self.engine, "model_name") else ""
            return f"{self.engine.name} — AI connected" + (f" ({model})" if model else "")
        if hasattr(self.engine, "llm"):
            return "AI not connected: set the WORKMATE_API_KEY environment variable (see Settings)"
        return "offline — AI reasoning engine not connected"


    @property
    def computer_control_enabled(self) -> bool:
        return self.full_access_enabled or self.db.get_pref("sys.computer_control", "0") == "1"

    @property
    def full_access_enabled(self) -> bool:
        return self.db.get_pref("sys.full_access", "0") == "1"

    # ------------------------------------------------------------------ state
    def set_state(self, state: AgentState, text: str = "", bubble_duration: float | None = None) -> None:
        self._revert.stop()
        prev = self.state
        self.state = state
        self.status_text = text or DEFAULT_MESSAGES.get(state, "")
        self.animator.set_state(state)
        bubble = text or DEFAULT_MESSAGES.get(state, "")
        if bubble:
            if bubble_duration is None:
                bubble_duration = None if state in (AgentState.WAITING_APPROVAL, AgentState.ERROR,
                                                    AgentState.PAUSED) else 4.0
            self.companion.bubble.say(bubble, bubble_duration, QColor(STATE_COLOURS[state]))
        elif state == AgentState.IDLE and time.monotonic() - self._reply_shown > 1.0:
            self.companion.bubble.hide()     # (a reply that was just shown stays visible)
        if state == AgentState.COMPLETED:
            self._revert.start(COMPLETED_HOLD_MS)
        if prev != state:
            log.debug("State %s -> %s", prev.value, state.value)
        self.state_changed.emit(state, self.status_text)

    def _revert_to_idle(self) -> None:
        self._preview = False
        if self._composing and not self.engine.busy:
            self.set_state(AgentState.LISTENING, "")
        else:
            self.set_state(AgentState.IDLE, "")

    def preview_state(self, state: AgentState) -> None:
        """Show an animation state without any engine activity."""
        if self.engine.busy:
            self.companion.bubble.say("I'm busy right now — preview later.", 3.0)
            return
        self._preview = True
        msg = DEFAULT_MESSAGES.get(state) or "Ready."
        self.set_state(state, f"Preview: {msg}", bubble_duration=PREVIEW_HOLD_MS / 1000)
        self._revert.start(PREVIEW_HOLD_MS)

    # ------------------------------------------------------------- engine I/O
    def _on_engine_event(self, e: ev.AgentEvent) -> None:
        if e.kind == ev.STATE and e.state is not None:
            self._preview = False
            if e.state == AgentState.IDLE and self._composing:
                self.set_state(AgentState.LISTENING, "")
            else:
                self.set_state(e.state, e.text)
        elif e.kind == ev.MESSAGE:
            msg = self.db.add_message("assistant", e.text)
            self.message_added.emit(msg)
            if self.state in (AgentState.IDLE, AgentState.THINKING, AgentState.LISTENING):
                first = e.text.strip().splitlines()[0]
                short = first if len(first) <= 90 else first[:87].rstrip() + "…"
                self.companion.bubble.say(short, 6.0, QColor(STATE_COLOURS[AgentState.IDLE]))
                self._reply_shown = time.monotonic()
        elif e.kind == ev.ACTIVITY:
            if e.data.get("logged") is not None:
                self.activity_added.emit(e.data["logged"])
            else:
                self.log_activity(e.text, e.data.get("category", "task"))
        elif e.kind == ev.PLAN:
            self.plan = {"task_id": e.data.get("task_id"), "goal": e.data.get("goal", ""),
                         "steps": [dict(s, status="pending", detail="") for s in e.data.get("steps", [])],
                         "outputs": [], "status": "running"}
            self.plan_changed.emit(self.plan)
        elif e.kind == ev.STEP:
            if self.plan and 0 <= e.data.get("index", -1) < len(self.plan["steps"]):
                st = self.plan["steps"][e.data["index"]]
                st["status"], st["detail"] = e.data.get("status", ""), e.data.get("detail", "")
            self.step_changed.emit(e.data)
        elif e.kind == ev.APPROVAL:
            self._show_approval(e.data)
        elif e.kind == ev.APPROVAL_CLOSED:
            self._close_approval(int(e.data.get("id", 0)))
        elif e.kind == ev.OUTPUT:
            path = e.data.get("path") or e.text
            if path not in self.session_outputs:
                self.session_outputs.append(path)
            if self.plan is not None and path not in self.plan["outputs"]:
                self.plan["outputs"].append(path)
            self.output_added.emit(path)
        elif e.kind == ev.TASK:
            if self.plan is not None and self.plan.get("task_id") == e.data.get("task_id"):
                self.plan["status"] = e.data.get("status")
            self.task_finished.emit(e.data)
        elif e.kind == ev.SPEAK:
            if self.db.get_pref("sys.speak", "0") == "1" or self._voice_reply:
                self.speaker.say(e.text)
            self._voice_reply = False
        if self.server is not None:
            self.server.hub.publish(e)

    # ------------------------------------------------------------- approvals
    def _show_approval(self, data: dict) -> None:
        from .approval import ApprovalPopup
        rid = int(data["id"])
        self.approvals[rid] = data
        popup = ApprovalPopup(data, self.resolve_approval)
        self._popups[rid] = popup
        if not self.companion.isVisible():
            self.tray.showMessage("WorkMate needs your approval", data.get("detail", "")[:200],
                                  QSystemTrayIcon.MessageIcon.Warning, 6000)
            self.show_companion()
        popup.show_near(self.companion.frameGeometry())
        self.approvals_changed.emit()

    def _close_approval(self, rid: int) -> None:
        self.approvals.pop(rid, None)
        popup = self._popups.pop(rid, None)
        if popup is not None:
            try:
                popup.close()
            except RuntimeError:
                pass                      # already deleted
        self.approvals_changed.emit()

    def resolve_approval(self, rid: int, decision: str) -> None:
        if rid not in self.approvals:
            return
        label = {"once": "approved once", "always": "always allowed", "deny": "denied"}.get(decision, decision)
        self.log_activity(f"You {label}: {self.approvals[rid].get('detail', '')[:160]}", "security")
        resolve = getattr(self.engine, "resolve_approval", None)
        if resolve is not None:
            resolve(rid, decision)
        self._close_approval(rid)

    # ------------------------------------------------------ cross-thread calls
    def call_soon(self, fn) -> None:
        """Run fn on the Qt thread (safe to call from any thread)."""
        self._calls.put(fn)

    def _run_calls(self) -> None:
        for _ in range(50):
            try:
                fn = self._calls.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                log.exception("deferred call failed")
        if self.server is not None:
            while True:
                try:
                    cmd, arg = self.server.commands.get_nowait()
                except queue.Empty:
                    break
                if cmd == "submit":
                    self.log_activity(f"Request received from local API: {arg[:80]}", "security")
                    self.send(arg)
                elif cmd == "stop":
                    self.stop("Local API")

    # ------------------------------------------------------ speech & API server
    @property
    def speaker(self):
        if self._speaker is None:
            from workmate.voice import Speaker
            self._speaker = Speaker()
        return self._speaker

    def set_speak_replies(self, on: bool) -> None:
        self.db.set_pref("sys.speak", "1" if on else "0")
        if on:
            _ = self.speaker
        if not on and self._speaker is not None:
            self._speaker.stop()
        self.log_activity(f"Spoken replies {'on' if on else 'off'}", "system")

    def api_status(self) -> dict:
        return {"state": self.state.value, "status": self.status_text, "busy": self.engine.busy,
                "ai_connected": self.engine.connected, "pending_approvals": len(self.approvals),
                "current_task": self.plan}

    def set_api_server(self, on: bool, log: bool = True) -> None:
        self.db.set_pref("sys.api_server", "1" if on else "0")
        if on:
            if self.server is None:
                from workmate.server import LocalServer
                # status is read from the API thread: hand it a snapshot updated on the Qt thread
                self._api_snapshot = self.api_status()
                self.state_changed.connect(lambda *_: setattr(self, "_api_snapshot", self.api_status()))
                self.server = LocalServer(lambda: dict(self._api_snapshot))
            self.server.start()
        elif self.server is not None:
            self.server.stop()
            self.server = None
        if log:
            self.log_activity(f"Local API server {'started on 127.0.0.1:8765' if on else 'stopped'}", "security")

    def set_output_folder(self, path: str) -> None:
        self.db.set_pref("sys.output_folder", path)
        self.log_activity(f"Output folder set to {path}", "system")

    def output_folder(self) -> Path:
        from workmate.agent.folders import default_output_folder
        p = self.db.get_pref("sys.output_folder")
        return Path(p) if p else default_output_folder()

    def send(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        self._composing = False
        self._listen_timeout.stop()
        msg = self.db.add_message("user", text)
        self.message_added.emit(msg)
        self.engine.submit(text)

    def stop(self, reason: str = "user") -> None:
        log.info("Stop requested: %s", reason)
        prev = self.state
        self._preview = False
        self._revert.stop()
        self._voice_cancel = True
        self._voice_reply = False
        self.set_voice(False)
        if self._speaker is not None:
            self._speaker.stop()
        self.engine.stop(reason)
        for rid in list(self.approvals):
            self._close_approval(rid)
        if prev != AgentState.IDLE or self.state != AgentState.IDLE:
            self.set_state(AgentState.IDLE, "Stopped.", bubble_duration=2.5)

    def pause(self) -> None:
        if self.engine.busy:
            self.engine.pause()
        else:
            self.companion.bubble.say("Nothing is running to pause.", 3.0)

    def resume(self) -> None:
        self.engine.resume()

    # ------------------------------------------------------------ robot click
    def robot_clicked(self) -> None:
        """Single click on the robot: start listening (or finish, if already listening)."""
        if self._recorder is not None and self._recorder.active:
            self.set_voice(False)                       # done talking: transcribe now
            return
        if self.approvals:
            rid = next(iter(self.approvals))
            popup = self._popups.get(rid)
            if popup is not None:
                popup.show_near(self.companion.frameGeometry())
            self.companion.bubble.say("I'm waiting for your decision.", 3.0)
            return
        if self.engine.busy:
            if self.state == AgentState.PAUSED:
                self.companion.bubble.say("I'm paused. Right-click me to resume or stop.", 4.0)
            else:
                self.companion.bubble.say("I'm on it! Right-click me to pause or stop, double-click to chat.", 4.0)
            return
        if self._speaker is not None:
            self._speaker.stop()                        # interrupting a spoken answer
        self.set_voice(True)

    # ----------------------------------------------------- listening behaviour
    def set_composing(self, on: bool) -> None:
        """The user is typing in a chat box: the robot listens."""
        self._composing = on
        if on:
            self._listen_timeout.start(LISTEN_TIMEOUT_MS)
            if self.state in (AgentState.IDLE, AgentState.COMPLETED) or (self._preview and not self.engine.busy):
                self._preview = False
                self.set_state(AgentState.LISTENING, "")
        else:
            self._listen_timeout.stop()
            if self.state == AgentState.LISTENING and not self._voice:
                self.set_state(AgentState.IDLE, "")

    def _listening_timed_out(self) -> None:
        self._composing = False
        if self.state == AgentState.LISTENING and not self._voice:
            self.set_state(AgentState.IDLE, "")

    def set_voice(self, on: bool) -> None:
        if on == self._voice:
            return
        self._voice = on
        self.voice_changed.emit(on)
        if on:
            if self.engine.busy:
                self._voice = False
                self.voice_changed.emit(False)
                self.companion.bubble.say("I'm busy — stop me first or wait until I'm done.", 3.0)
                return
            llm = getattr(self.engine, "llm", None)
            if llm is None or not llm.available:
                self._voice = False
                self.voice_changed.emit(False)
                self.set_state(AgentState.IDLE, "Voice input needs the AI service: set WORKMATE_API_KEY first.",
                               bubble_duration=5.0)
                return
            from workmate.voice import VoiceRecorder
            self._voice_cancel = False
            if self._recorder is None:
                self._recorder = VoiceRecorder()
            self.set_state(AgentState.LISTENING, "I'm listening… (click me again when you're done)", bubble_duration=None)
            self._recorder.start(lambda wav, err: self._voice_recorded(wav, err, llm))
        else:
            if self._recorder is not None and self._recorder.active:
                self._recorder.stop()          # finishing early: the recording is still transcribed
            elif self.state == AgentState.LISTENING:
                self.set_state(AgentState.IDLE, "")

    def _voice_recorded(self, wav, err: str, llm) -> None:
        """Runs on the recorder thread."""
        if wav is None:
            self.call_soon(lambda: self._voice_done("", err))
            return
        self.call_soon(lambda: self.set_state(AgentState.THINKING, "Transcribing what you said..."))
        try:
            text = llm.transcribe(wav).strip()
            self.call_soon(lambda: self._voice_done(text, "" if text else "I couldn't make out any words"))
        except Exception as exc:
            msg = str(exc)
            self.call_soon(lambda: self._voice_done("", f"transcription failed ({msg})"))

    def _voice_done(self, text: str, err: str) -> None:
        self._voice = False
        self.voice_changed.emit(False)
        if self._voice_cancel:
            return                                   # cancelled by Stop: nothing is sent
        if err:
            self.set_state(AgentState.IDLE, f"Sorry — {err}.", bubble_duration=5.0)
            self.log_activity(f"Voice input failed: {err}", "chat")
            return
        self.log_activity("Voice request transcribed", "chat")
        self._voice_reply = True
        self.companion.bubble.say(f"“{text[:80]}”", 3.0)
        self.send(text)

    # ----------------------------------------------------------- persistence
    def log_activity(self, text: str, category: str = "system") -> None:
        a = self.db.add_activity(text, category)
        self.activity_added.emit(a)

    def clear_conversation(self) -> None:
        self.db.clear_messages()
        self.log_activity("Conversation cleared", "chat")

    def set_preference(self, key: str, value: str) -> None:
        self.db.set_pref(key, value)
        self.log_activity(f"Preference saved: {key}", "system")

    def remove_preference(self, key: str) -> None:
        self.db.delete_pref(key)
        self.log_activity(f"Preference removed: {key}", "system")

    def grant_folder(self, path: str, read: bool = True, write: bool = False) -> None:
        self.db.set_folder_permission(path, read, write)
        access = "read & write" if write else ("read" if read else "no access")
        self.log_activity(f"Folder permission set: {path} ({access})", "security")

    def revoke_folder(self, path: str) -> None:
        self.db.remove_folder_permission(path)
        self.log_activity(f"Folder permission removed: {path}", "security")

    def set_computer_control(self, on: bool) -> None:
        self.db.set_pref("sys.computer_control", "1" if on else "0")
        if not on and self.full_access_enabled:
            self.db.set_pref("sys.full_access", "0")
            self.log_activity("Full computer access removed by user", "security")
        self.log_activity(f"Computer control {'allowed' if on else 'disabled'} by user", "security")

    def set_full_access(self, on: bool) -> None:
        self.db.set_pref("sys.full_access", "1" if on else "0")
        if on:
            self.db.set_pref("sys.computer_control", "1")
        self.log_activity(f"Full computer access {'given' if on else 'removed'} by user", "security")

    def update_setting(self, name: str, value) -> None:
        setattr(self.settings, name, value)
        self.settings.save()
        c = self.companion
        if name == "always_on_top":
            c.set_always_on_top(bool(value))
            self.act_on_top.setChecked(bool(value))
        elif name == "show_bubble":
            c.show_bubble = bool(value)
        elif name == "eye_tracking":
            c.eye_tracking = bool(value)
        elif name == "character_size":
            c.set_scale(self.settings.scale)
            self._remember_position(c.pos())
        elif name == "fps":
            c.set_fps(int(value))
        elif name == "emergency_hotkey":
            if value:
                self.hotkey.register()
            else:
                self.hotkey.unregister()
            self.log_activity(f"Emergency hotkey {'enabled' if value else 'disabled'}", "security")

    def reset_position(self) -> None:
        self.companion.place_default()
        self._remember_position(self.companion.pos())
        self.show_companion()

    def _remember_position(self, pos: QPoint) -> None:
        self.settings.position = [pos.x(), pos.y()]
        self.settings.save()

    # ---------------------------------------------------------------- windows
    @property
    def panel(self):
        if self._panel is None:
            from .quick_panel import QuickPanel
            self._panel = QuickPanel(self)
        return self._panel

    def toggle_panel(self) -> None:
        p = self.panel
        if p.isVisible():
            p.hide()
        else:
            p.show_near(self.companion.frameGeometry())

    def open_dashboard(self, page: str | None = None) -> None:
        if self._dashboard is None:
            from .dashboard import Dashboard
            self._dashboard = Dashboard(self)
        if self._panel is not None:
            self._panel.hide()
        self._dashboard.show_page(page)

    def show_companion(self) -> None:
        self.companion.show()
        self.companion.raise_()
        self.act_show.setText("Hide WorkMate")

    def toggle_companion(self) -> None:
        if self.companion.isVisible():
            self.companion.hide()
            if self._panel is not None:
                self._panel.hide()
            self.act_show.setText("Show WorkMate")
        else:
            self.show_companion()

    # ------------------------------------------------------------ menus/tray
    def _populate_menu(self, m: QMenu) -> QMenu:
        m.addAction("Talk to WorkMate (click)", self.robot_clicked)
        m.addAction("Chat with WorkMate (double-click)", self.toggle_panel)
        m.addAction("Open dashboard", lambda: self.open_dashboard())
        m.addSeparator()
        m.addAction("■  Emergency stop", lambda: self.stop("Menu"))
        pause = m.addAction("Resume" if self.state == AgentState.PAUSED else "Pause",
                            lambda: self.resume() if self.state == AgentState.PAUSED else self.pause())
        pause.setEnabled(self.engine.busy)
        m.addSeparator()
        m.addAction(self.act_on_top)
        m.addAction(self.act_show)
        m.addSeparator()
        m.addAction("Quit WorkMate", self.quit)
        return m

    def _show_context_menu(self, pos: QPoint) -> None:
        self._ctx_menu = self._populate_menu(QMenu())
        self._ctx_menu.popup(pos)

    def _build_tray(self) -> None:
        self.act_on_top = QAction("Always on top", self, checkable=True)
        self.act_on_top.setChecked(self.settings.always_on_top)
        self.act_on_top.toggled.connect(
            lambda v: v != self.settings.always_on_top and self.update_setting("always_on_top", v))
        self.act_show = QAction("Hide WorkMate", self)
        self.act_show.triggered.connect(self.toggle_companion)
        self.tray = QSystemTrayIcon(QIcon(str(ICON_FILE)), self)
        self.tray.setToolTip(APP_NAME)
        self._tray_menu = QMenu()
        self._tray_menu.aboutToShow.connect(self._refresh_tray_menu)
        self.tray.setContextMenu(self._tray_menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _refresh_tray_menu(self) -> None:
        self._tray_menu.clear()          # only deletes actions the menu owns (not the shared ones)
        self._populate_menu(self._tray_menu)

    def _tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if not self.companion.isVisible():
                self.show_companion()
            else:
                self.toggle_panel()

    def quit(self) -> None:
        self.app.quit()
