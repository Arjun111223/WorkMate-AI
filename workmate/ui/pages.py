"""Dashboard pages."""
from __future__ import annotations

import os
import threading
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QDir, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog,
                               QFileSystemModel, QGridLayout, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSplitter,
                               QTableWidget, QTableWidgetItem, QTreeView, QVBoxLayout, QWidget)

from workmate.core.settings import SIZE_PRESETS
from workmate.core.states import STATE_COLOURS, AgentState
from workmate.paths import CUTOUT_FILE, DATA_DIR, ROOT

from .theme import CYAN, DANGER, MUTED, SUCCESS, WARNING
from .widgets import ChatInput, ChatView, StatusChip, card, fmt_time, label

if TYPE_CHECKING:
    from .controller import AppController

SAMPLES = ROOT / "samples" / "vendor_quotations"


class Page(QScrollArea):
    """Scrollable page with a title and subtitle."""

    def __init__(self, ctl: "AppController", title: str, subtitle: str, scroll: bool = True):
        super().__init__()
        self.ctl = ctl
        self.setWidgetResizable(True)
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(32, 26, 32, 26)
        self.body.setSpacing(16)
        self.body.addWidget(label(title, "PageTitle"))
        sub = label(subtitle, "PageSubtitle", wrap=True)
        self.body.addWidget(sub)
        self.setWidget(body)
        if not scroll:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def refresh(self) -> None:
        pass


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setShowGrid(False)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def _status_row(text: str, ok: bool | None, detail: str) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 2, 0, 2)
    colour = SUCCESS if ok else (WARNING if ok is None else MUTED)
    dot = QLabel("●")
    dot.setStyleSheet(f"color: {colour};")
    name = QLabel(text)
    d = QLabel(detail)
    d.setObjectName("Muted")
    d.setWordWrap(True)
    lay.addWidget(dot)
    lay.addWidget(name)
    lay.addStretch(1)
    lay.addWidget(d)
    return w


def _clear_layout(lay) -> None:
    while lay.count():
        item = lay.takeAt(0)
        if item.widget():
            item.widget().deleteLater()


def open_path(path: str) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def _file_row(path: str) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 1, 0, 1)
    exists = os.path.exists(path)
    name = QLabel(os.path.basename(path) + ("" if exists else "  (missing)"))
    name.setToolTip(path)
    folder = QLabel(os.path.dirname(path))
    folder.setObjectName("Note")
    folder.setToolTip(path)
    folder.setMinimumWidth(40)
    folder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # never widens the page
    lay.addWidget(name)
    lay.addWidget(folder, 1)
    b = QPushButton("Open")
    b.setEnabled(exists)
    b.clicked.connect(lambda: open_path(path))
    f = QPushButton("Show folder")
    f.clicked.connect(lambda: open_path(os.path.dirname(path)))
    lay.addWidget(b)
    lay.addWidget(f)
    return w


STEP_MARK = {"pending": ("○", MUTED), "running": ("◐", CYAN), "retrying": ("↻", WARNING),
             "done": ("✓", SUCCESS), "failed": ("✕", DANGER), "denied": ("⊘", WARNING)}


# ============================================================================ 1
class OverviewPage(Page):
    def __init__(self, ctl):
        super().__init__(ctl, "Overview", "Your AI coworker at a glance.")
        hero, hl = card()
        row = QHBoxLayout()
        pic = QLabel()
        pix = QPixmap(str(CUTOUT_FILE))
        if not pix.isNull():
            pic.setPixmap(pix.scaledToHeight(170, Qt.TransformationMode.SmoothTransformation))
        row.addWidget(pic)
        row.addSpacing(18)
        col = QVBoxLayout()
        self.greeting = label("", "PageTitle")
        self.chip = StatusChip()
        self.status = label("", wrap=True)
        col.addWidget(self.greeting)
        col.addWidget(self.chip, 0, Qt.AlignmentFlag.AlignLeft)
        col.addWidget(self.status)
        col.addWidget(label("Click me on the desktop to chat, drag me anywhere, or right-click for options.",
                            "Muted", wrap=True))
        btns = QHBoxLayout()
        b1 = QPushButton("Open chat")
        b1.setObjectName("Primary")
        b1.clicked.connect(lambda: ctl.open_dashboard("chat"))
        b2 = QPushButton("Workflows")
        b2.clicked.connect(lambda: ctl.open_dashboard("workflow"))
        b3 = QPushButton("Permissions")
        b3.clicked.connect(lambda: ctl.open_dashboard("security"))
        for b in (b1, b2, b3):
            btns.addWidget(b)
        btns.addStretch(1)
        col.addLayout(btns)
        col.addStretch(1)
        row.addLayout(col, 1)
        hl.addLayout(row)
        self.body.addWidget(hero)

        stats = QHBoxLayout()
        self.stat_labels = {}
        for key, title in (("requests", "Requests"), ("completed", "Tasks completed"),
                           ("folders", "Authorised folders"), ("memories", "Memories")):
            c, cl = card()
            v = label("0", "StatValue")
            cl.addWidget(v)
            cl.addWidget(label(title, "Muted"))
            self.stat_labels[key] = v
            stats.addWidget(c)
        self.body.addLayout(stats)

        files, fl = card()
        fl.addWidget(label("Recently generated files", "SectionTitle"))
        self.files = QVBoxLayout()
        fl.addLayout(self.files)
        self.body.addWidget(files)

        sys_card, self.sys_lay = card()
        self.sys_lay.addWidget(label("System status", "SectionTitle"))
        self.sys_rows = QVBoxLayout()
        self.sys_lay.addLayout(self.sys_rows)
        self.body.addWidget(sys_card)
        self.body.addStretch(1)
        ctl.state_changed.connect(self._on_state)
        ctl.task_finished.connect(lambda _d: self.isVisible() and self.refresh())

    def _on_state(self, state, text):
        self.chip.set_state(state)
        self.status.setText(text or ("Ready when you are." if state == AgentState.IDLE else state.label))

    def refresh(self):
        h = time.localtime().tm_hour
        part = "morning" if h < 12 else "afternoon" if h < 18 else "evening"
        self.greeting.setText(f"Good {part}!")
        self._on_state(self.ctl.state, self.ctl.status_text)
        for k, v in self.ctl.db.counts().items():
            if k in self.stat_labels:
                self.stat_labels[k].setText(str(v))
        _clear_layout(self.files)
        outs = []
        for t in self.ctl.db.recent_tasks(20):
            for o in t.outputs:
                if o not in outs:
                    outs.append(o)
        if not outs:
            self.files.addWidget(label("Nothing yet. Files WorkMate creates will be listed here.", "Note"))
        for o in outs[:6]:
            self.files.addWidget(_file_row(o))

        _clear_layout(self.sys_rows)
        ctl = self.ctl
        eng = ctl.engine
        llm = getattr(eng, "llm", None)
        rows = [
            ("Desktop companion", True, "Running"),
            ("Character rig", True, f"{len(ctl.rig.parts)} animated parts from your original design"),
            ("AI reasoning engine", bool(eng.connected), ctl.engine_description),
            ("Computer control", ctl.computer_control_enabled or None,
             "Allowed (within folder and app permissions)" if ctl.computer_control_enabled
             else "Off — apps, mouse, keyboard and browser are blocked until you allow it"),
            ("Document automation", llm is not None, "PDF, Word, Excel, CSV reading and report creation"
             if llm is not None else "Not available"),
            ("Voice input", bool(llm and llm.available), "Microphone button in chat (transcribed by the AI service)"),
            ("Spoken replies", ctl.db.get_pref("sys.speak", "0") == "1" or None,
             "On" if ctl.db.get_pref("sys.speak", "0") == "1" else "Off (Settings)"),
            ("Local API", ctl.server is not None and ctl.server.running or None,
             "http://127.0.0.1:8765" if ctl.server is not None and ctl.server.running else "Off (Settings)"),
            ("Emergency stop hotkey", ctl.hotkey_ok if ctl.settings.emergency_hotkey else None,
             ctl.hotkey_text),
        ]
        for r in rows:
            self.sys_rows.addWidget(_status_row(*r))


# ============================================================================ 2
class ChatPage(Page):
    def __init__(self, ctl):
        super().__init__(ctl, "AI Chat", "Talk to WorkMate. Your conversation is saved locally.", scroll=False)
        self.chat = ChatView(bubble_width=560)
        self.body.addWidget(self.chat, 1)
        self.input = ChatInput("Ask anything, or give me a task… e.g. \"compare the quotations in Downloads\"")
        self.body.addWidget(self.input)
        row = QHBoxLayout()
        self.note = label(f"Engine: {ctl.engine_description}", "Note")
        row.addWidget(self.note)
        row.addStretch(1)
        stop = QPushButton("■  Stop")
        stop.setObjectName("Danger")
        stop.clicked.connect(lambda: ctl.stop("Stop button"))
        clear = QPushButton("Clear conversation")
        clear.clicked.connect(self._clear)
        row.addWidget(clear)
        row.addWidget(stop)
        self.body.addLayout(row)

        self.input.submitted.connect(ctl.send)
        self.input.typing.connect(ctl.set_composing)
        self.input.mic_toggled.connect(ctl.set_voice)
        ctl.voice_changed.connect(self.input.set_mic)
        ctl.message_added.connect(lambda m: self.chat.add_message(m.role, m.text, m.ts))
        ctl.state_changed.connect(lambda s, _t: self.chat.set_typing(s == AgentState.THINKING))
        for m in ctl.db.recent_messages(100):
            self.chat.add_message(m.role, m.text, m.ts, scroll=False)

    def _clear(self):
        if QMessageBox.question(self, "Clear conversation",
                                "Delete the saved conversation? This cannot be undone.") \
                == QMessageBox.StandardButton.Yes:
            self.ctl.clear_conversation()
            self.chat.clear()

    def refresh(self):
        self.note.setText(f"Engine: {self.ctl.engine_description}")
        self.chat.scroll_to_bottom()
        self.input.edit.setFocus()


# ============================================================================ 3
class TasksPage(Page):
    def __init__(self, ctl):
        super().__init__(ctl, "Current Tasks", "What WorkMate is doing right now. You can pause or stop at any time.")
        c, cl = card()
        top = QHBoxLayout()
        self.chip = StatusChip()
        top.addWidget(self.chip)
        top.addStretch(1)
        self.pause = QPushButton("Pause")
        self.stop = QPushButton("■  Stop")
        self.stop.setObjectName("Danger")
        top.addWidget(self.pause)
        top.addWidget(self.stop)
        cl.addLayout(top)
        self.status = label("", wrap=True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        cl.addWidget(self.status)
        cl.addWidget(self.progress)
        self.body.addWidget(c)

        appr, al = card()
        al.addWidget(label("Pending approvals", "SectionTitle"))
        self.approvals = QVBoxLayout()
        al.addLayout(self.approvals)
        self.body.addWidget(appr)

        steps, sl = card()
        self.goal = label("Execution plan", "SectionTitle", wrap=True)
        sl.addWidget(self.goal)
        self.steps = QListWidget()
        self.steps.setMinimumHeight(200)
        self.steps.setWordWrap(True)
        sl.addWidget(self.steps)
        sl.addWidget(label("Each step is planned, checked against your permissions, executed and verified. "
                           "Steps that would delete, overwrite, send, submit or buy always wait for you.",
                           "Note", wrap=True))
        self.body.addWidget(steps)

        outs, ol = card()
        ol.addWidget(label("Files produced by this task", "SectionTitle"))
        self.outputs = QVBoxLayout()
        ol.addLayout(self.outputs)
        self.body.addWidget(outs)

        live, ll = card()
        ll.addWidget(label("Live activity", "SectionTitle"))
        self.activity = QListWidget()
        self.activity.setMinimumHeight(150)
        ll.addWidget(self.activity)
        self.body.addWidget(live)
        self.body.addStretch(1)

        self.pause.clicked.connect(lambda: ctl.resume() if ctl.state == AgentState.PAUSED else ctl.pause())
        self.stop.clicked.connect(lambda: ctl.stop("Stop button"))
        ctl.state_changed.connect(self._on_state)
        ctl.plan_changed.connect(lambda _p: self._render_plan())
        ctl.step_changed.connect(lambda _s: self._render_plan())
        ctl.output_added.connect(lambda _p: self._render_outputs())
        ctl.task_finished.connect(lambda _d: self._render_plan())
        ctl.approvals_changed.connect(self._render_approvals)
        ctl.activity_added.connect(self._add_activity)

    def _on_state(self, state, text):
        self.chip.set_state(state)
        self.status.setText(text or ("No task running." if state == AgentState.IDLE else state.label))
        self.progress.setVisible(state in (AgentState.THINKING, AgentState.PLANNING, AgentState.WORKING))
        self.pause.setText("Resume" if state == AgentState.PAUSED else "Pause")
        self.pause.setEnabled(self.ctl.engine.busy or state == AgentState.PAUSED)

    def _render_plan(self):
        plan = self.ctl.plan
        self.steps.clear()
        if not plan:
            self.goal.setText("Execution plan")
            it = QListWidgetItem("No task has been planned in this session yet.")
            it.setForeground(Qt.GlobalColor.gray)
            self.steps.addItem(it)
        else:
            status = plan.get("status", "running")
            self.goal.setText(f"Plan: {plan.get('goal') or 'current task'}"
                              + ("" if status == "running" else f"  —  {status}"))
            for i, s in enumerate(plan["steps"], 1):
                mark, colour = STEP_MARK.get(s.get("status", "pending"), ("○", MUTED))
                text = f"{mark}  {i}. {s.get('description', '')}"
                if s.get("tool"):
                    text += f"   [{s['tool']}]"
                if s.get("detail") and s.get("status") != "running":
                    text += f"\n      {s['detail']}"
                it = QListWidgetItem(text)
                from PySide6.QtGui import QColor
                it.setForeground(QColor(colour if s.get("status") != "pending" else MUTED))
                self.steps.addItem(it)
        self._render_outputs()

    def _render_outputs(self):
        _clear_layout(self.outputs)
        outs = (self.ctl.plan or {}).get("outputs") or []
        if not outs:
            self.outputs.addWidget(label("None yet.", "Note"))
        for o in outs:
            self.outputs.addWidget(_file_row(o))

    def _render_approvals(self):
        _clear_layout(self.approvals)
        if not self.ctl.approvals:
            self.approvals.addWidget(label("No approvals pending. Sensitive actions always wait for your decision "
                                           "here and next to the robot.", "Muted", wrap=True))
            return
        for rid, data in list(self.ctl.approvals.items()):
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 4, 0, 4)
            lay.addWidget(label(f"<b>{data.get('title', 'Approval')}</b>", wrap=True))
            from .approval import wrappable
            d = QLabel(wrappable(data.get("detail", "")))
            d.setWordWrap(True)
            d.setTextFormat(Qt.TextFormat.PlainText)
            lay.addWidget(d)
            row = QHBoxLayout()
            row.addStretch(1)
            for value, text in data.get("options", []):
                b = QPushButton(text)
                b.setObjectName("Primary" if value == "once" else "Danger" if value == "deny" else "")
                b.clicked.connect(lambda _c=False, r=rid, v=value: self.ctl.resolve_approval(r, v))
                row.addWidget(b)
            lay.addLayout(row)
            self.approvals.addWidget(w)

    def _add_activity(self, a):
        self.activity.addItem(f"{fmt_time(a.ts)}   {a.text}")
        while self.activity.count() > 200:
            self.activity.takeItem(0)
        self.activity.scrollToBottom()

    def refresh(self):
        self._on_state(self.ctl.state, self.ctl.status_text)
        self._render_plan()
        self._render_approvals()
        self.activity.clear()
        for a in reversed([a for a in self.ctl.db.recent_activity(60) if a.ts >= self.ctl.session_start]):
            self.activity.addItem(f"{fmt_time(a.ts)}   {a.text}")
        self.activity.scrollToBottom()


# ============================================================================ 4
class HistoryPage(Page):
    def __init__(self, ctl):
        super().__init__(ctl, "Task History", "Every task WorkMate has run, and a full activity log.")
        t, tl = card()
        tl.addWidget(label("Tasks", "SectionTitle"))
        self.tasks = _table(["Started", "Request", "Status", "Files"])
        self.tasks.setMinimumHeight(220)
        hh = self.tasks.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        tl.addWidget(self.tasks)
        self.detail = label("Select a task to see its summary.", "Muted", wrap=True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tl.addWidget(self.detail)
        self.files = QVBoxLayout()
        tl.addLayout(self.files)
        self.body.addWidget(t)

        row = QHBoxLayout()
        self.filter = QComboBox()
        self.filter.addItems(["All", "task", "audit", "security", "chat", "system"])
        refresh = QPushButton("Refresh")
        clear = QPushButton("Clear activity log")
        row.addWidget(label("Activity log — show:"))
        row.addWidget(self.filter)
        row.addStretch(1)
        row.addWidget(refresh)
        row.addWidget(clear)
        self.body.addLayout(row)
        self.table = _table(["Time", "Category", "Event"])
        self.table.setMinimumHeight(320)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.body.addWidget(self.table, 1)
        self.body.addWidget(label("Security entries (stops, approvals, permission changes) are kept when the log "
                                  "is cleared. 'audit' lists every tool WorkMate ran.", "Note", wrap=True))
        self.filter.currentIndexChanged.connect(lambda _i: self.refresh())
        refresh.clicked.connect(self.refresh)
        clear.clicked.connect(self._clear)
        self.tasks.currentCellChanged.connect(lambda r, *_: self._show_task(r))
        self._task_rows = []

    def _clear(self):
        if QMessageBox.question(self, "Clear activity log", "Clear the activity log (security log is kept)?") \
                == QMessageBox.StandardButton.Yes:
            self.ctl.db.clear_activity(keep_security=True)
            self.refresh()

    def _show_task(self, row):
        _clear_layout(self.files)
        if not (0 <= row < len(self._task_rows)):
            return
        t = self._task_rows[row]
        steps = "\n".join(f"  {i}. {s.get('description', '')}" for i, s in enumerate(t.plan, 1))
        dur = f" in {t.finished - t.started:.0f}s" if t.finished else ""
        self.detail.setText(f"{t.request}\n\nStatus: {t.status}{dur}"
                            + (f"\nGoal: {t.goal}" if t.goal else "")
                            + (f"\nPlan:\n{steps}" if steps else "")
                            + (f"\n\n{t.summary}" if t.summary else ""))
        for o in t.outputs:
            self.files.addWidget(_file_row(o))

    def refresh(self):
        self._task_rows = [t for t in self.ctl.db.recent_tasks(200) if t.status != "chat"]
        colours = {"completed": SUCCESS, "partial": WARNING, "failed": DANGER, "denied": WARNING,
                   "cancelled": MUTED, "running": CYAN}
        from PySide6.QtGui import QColor
        self.tasks.setRowCount(len(self._task_rows))
        for r, t in enumerate(self._task_rows):
            self.tasks.setItem(r, 0, QTableWidgetItem(fmt_time(t.started, with_date=True)))
            self.tasks.setItem(r, 1, QTableWidgetItem(t.request))
            si = QTableWidgetItem(t.status)
            si.setForeground(QColor(colours.get(t.status, MUTED)))
            self.tasks.setItem(r, 2, si)
            self.tasks.setItem(r, 3, QTableWidgetItem(str(len(t.outputs))))
        cat = self.filter.currentText()
        items = self.ctl.db.recent_activity(500, None if cat == "All" else cat)
        self.table.setRowCount(len(items))
        for r, a in enumerate(items):
            self.table.setItem(r, 0, QTableWidgetItem(fmt_time(a.ts, with_date=True)))
            ci = QTableWidgetItem(a.category)
            if a.category == "security":
                ci.setForeground(Qt.GlobalColor.yellow)
            self.table.setItem(r, 1, ci)
            self.table.setItem(r, 2, QTableWidgetItem(a.text))


# ============================================================================ 5
WORKFLOWS = [
    ("Vendor quotation comparison",
     "Find quotation PDFs, extract vendor, price, specifications, delivery time, warranty and payment terms, then "
     "build an Excel comparison and a Word summary.",
     "Compare the vendor quotation PDFs in {folder}: extract vendor name, total price, specifications, delivery "
     "time, warranty and payment terms. Create an Excel comparison and a Word summary report in my output folder. "
     "Report any file that could not be processed."),
    ("Summarise PDFs in a folder", "Read every PDF in a folder and write a Word report with a short summary of each.",
     "Summarise every PDF in {folder} (3-5 bullet points each) and save the summaries as a Word report in my output "
     "folder."),
    ("Organise folder by file type", "Sort files into sub-folders by type. You see the full list of moves and "
     "approve it first.",
     "Organise the files in {folder} into sub-folders by file type."),
    ("Word report from documents", "Combine information from several documents into a structured Word report.",
     "Read the documents in {folder} and write a structured Word report about their contents in my output folder."),
    ("Pending-task extractor", "Find open action items in project documents and produce an Excel task list.",
     "Find all pending tasks and action items (with owner and due date where stated) in the documents in {folder} "
     "and create an Excel task list in my output folder."),
    ("Clean a spreadsheet", "Remove empty rows and duplicates from an Excel/CSV file and save a cleaned copy.",
     "Clean the spreadsheet {file}: remove empty rows and duplicate rows, trim spaces, and save a cleaned copy in my "
     "output folder."),
]


class WorkflowsPage(Page):
    def __init__(self, ctl):
        super().__init__(ctl, "Workflow Automation",
                         "Ready-made multi-step workflows. Each one runs through the same planning, permission "
                         "checks and approvals as a chat request.")
        grid = QGridLayout()
        grid.setSpacing(14)
        for i, (name, desc, template) in enumerate(WORKFLOWS):
            c, cl = card()
            cl.addWidget(label(name, "SectionTitle"))
            cl.addWidget(label(desc, "Muted", wrap=True))
            row = QHBoxLayout()
            row.addStretch(1)
            if i == 0:
                demo = QPushButton("Try with sample files")
                demo.setToolTip(f"Uses the sample quotations in {SAMPLES}")
                demo.clicked.connect(lambda _c=False, t=template: self._run(t, str(SAMPLES)))
                row.addWidget(demo)
            run = QPushButton("Run…")
            run.setObjectName("Primary")
            run.clicked.connect(lambda _c=False, t=template: self._run(t))
            row.addWidget(run)
            cl.addStretch(1)
            cl.addLayout(row)
            grid.addWidget(c, i // 2, i % 2)
        self.body.addLayout(grid)

        s, sl = card()
        sl.addWidget(label("Suggested from your history", "SectionTitle"))
        self.suggest = QVBoxLayout()
        sl.addLayout(self.suggest)
        self.body.addWidget(s)
        self.body.addStretch(1)

    def _run(self, template: str, folder: str | None = None):
        if self.ctl.engine.busy:
            QMessageBox.information(self, "WorkMate is busy", "Wait for the current task to finish, or stop it.")
            return
        if "{file}" in template:
            path, _ = QFileDialog.getOpenFileName(self, "Choose a spreadsheet", "",
                                                  "Spreadsheets (*.xlsx *.xls *.csv)")
            if not path:
                return
            text = template.format(file=os.path.normpath(path))
        else:
            if folder is None:
                folder = QFileDialog.getExistingDirectory(self, "Choose the folder to work on")
                if not folder:
                    return
                if not os.path.isdir(folder):
                    return
            text = template.format(folder=os.path.normpath(folder))
        if folder == str(SAMPLES) and not SAMPLES.exists():
            import sys
            sys.path.insert(0, str(ROOT / "tools"))
            from make_samples import make_samples
            make_samples(SAMPLES)
        self.ctl.send(text)
        self.ctl.open_dashboard("tasks")

    def refresh(self):
        _clear_layout(self.suggest)
        rep = self.ctl.db.repeated_requests(5)
        if not rep:
            self.suggest.addWidget(label("When you repeat a request, it shows up here so you can run it again with "
                                         "one click.", "Note", wrap=True))
        for text, n in rep:
            w = QWidget()
            lay = QHBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(label(f"{text}  (×{n})", wrap=True), 1)
            b = QPushButton("Run again")
            b.clicked.connect(lambda _c=False, t=text: (self.ctl.send(t), self.ctl.open_dashboard("tasks")))
            lay.addWidget(b)
            self.suggest.addWidget(w)


# ============================================================================ 6
class FilesPage(Page):
    def __init__(self, ctl):
        super().__init__(ctl, "File Manager",
                         "Folders you have authorised, plus the files WorkMate has created.", scroll=False)
        split = QSplitter()
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 8, 0)
        ll.addWidget(label("Folders", "SectionTitle"))
        self.folders = QListWidget()
        ll.addWidget(self.folders, 1)
        add = QPushButton("Authorise a folder…")
        add.setObjectName("Primary")
        add.clicked.connect(self._add)
        ll.addWidget(add)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        top = QHBoxLayout()
        self.path_label = label("Select a folder", "Muted")
        open_btn = QPushButton("Open in Explorer")
        open_btn.clicked.connect(self._open)
        top.addWidget(self.path_label, 1)
        top.addWidget(open_btn)
        rl.addLayout(top)
        self.model = QFileSystemModel(self)
        self.model.setReadOnly(True)
        self.model.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot)
        self.tree = QTreeView()
        self.tree.setModel(self.model)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.doubleClicked.connect(lambda idx: open_path(self.model.filePath(idx)))
        self.tree.hide()
        self.empty = label("No folder selected. Authorise a folder to browse it here (read-only).", "Note",
                           wrap=True)
        rl.addWidget(self.tree, 1)
        rl.addWidget(self.empty)
        split.addWidget(right)
        split.setSizes([280, 640])
        self.body.addWidget(split, 1)
        self.folders.currentItemChanged.connect(self._select)

    def _add(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a folder to authorise")
        if path:
            self.ctl.grant_folder(os.path.normpath(path), read=True, write=False)
            self.refresh()

    def _select(self, item, _prev=None):
        if item is None:
            self.tree.hide()
            self.empty.show()
            self.path_label.setText("Select a folder")
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        if not os.path.isdir(path):
            self.tree.hide()
            self.empty.setText(f"Folder not found yet: {path}")
            self.empty.show()
            return
        self.path_label.setText(path)
        self.tree.setRootIndex(self.model.setRootPath(path))
        self.tree.show()
        self.empty.hide()

    def _open(self):
        item = self.folders.currentItem()
        if item is not None:
            open_path(item.data(Qt.ItemDataRole.UserRole))

    def refresh(self):
        current = self.folders.currentItem().data(Qt.ItemDataRole.UserRole) if self.folders.currentItem() else None
        self.folders.clear()
        entries = [(str(self.ctl.output_folder()), "WorkMate output folder")]
        entries += [(fp.path, "read & write" if fp.can_write else "read only")
                    for fp in self.ctl.db.folder_permissions()]
        seen = set()
        for path, access in entries:
            if path in seen:
                continue
            seen.add(path)
            name = os.path.basename(path.rstrip("/\\")) or path
            it = QListWidgetItem(f"{name}\n{access}")
            it.setData(Qt.ItemDataRole.UserRole, path)
            it.setToolTip(path)
            self.folders.addItem(it)
            if path == current:
                self.folders.setCurrentItem(it)
        if self.folders.currentItem() is None and self.folders.count():
            self.folders.setCurrentRow(0)
        elif not self.folders.count():
            self._select(None)


# ============================================================================ 7
class MemoryPage(Page):
    def __init__(self, ctl):
        super().__init__(ctl, "Memory & Preferences",
                         "Things WorkMate remembers about how you like to work. Stored only on this computer.")
        c, cl = card()
        top = QHBoxLayout()
        top.addWidget(label("Preferences", "SectionTitle"))
        top.addStretch(1)
        add = QPushButton("Add")
        edit = QPushButton("Edit")
        rem = QPushButton("Remove")
        for b in (add, edit, rem):
            top.addWidget(b)
        cl.addLayout(top)
        self.table = _table(["Preference", "Value"])
        self.table.setMinimumHeight(170)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        cl.addWidget(self.table)
        cl.addWidget(label("Examples: preferred report format = Word, summary length = one page. You can also say "
                           "“remember that I prefer…” in chat.", "Note", wrap=True))
        self.body.addWidget(c)

        m, ml = card()
        top2 = QHBoxLayout()
        top2.addWidget(label("Memories", "SectionTitle"))
        top2.addStretch(1)
        forget = QPushButton("Forget selected")
        top2.addWidget(forget)
        ml.addLayout(top2)
        self.mem = _table(["Saved", "Kind", "Memory"])
        self.mem.setMinimumHeight(200)
        self.mem.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.mem.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        ml.addWidget(self.mem)
        ml.addWidget(label("WorkMate searches these to understand context (e.g. which vendors or folders you used "
                           "before). Memories never count as permission: sensitive actions always ask again.",
                           "Note", wrap=True))
        self.body.addWidget(m)

        f, fl = card()
        fl.addWidget(label("Frequently used folders", "SectionTitle"))
        self.freq = QListWidget()
        self.freq.setMinimumHeight(110)
        fl.addWidget(self.freq)
        self.body.addWidget(f)
        self.body.addStretch(1)
        add.clicked.connect(self._add)
        edit.clicked.connect(self._edit)
        rem.clicked.connect(self._remove)
        forget.clicked.connect(self._forget)
        self._mem_ids = []

    def _add(self):
        key, ok = QInputDialog.getText(self, "Add preference", "Preference name:")
        if ok and key.strip() and not key.strip().startswith("sys."):
            value, ok = QInputDialog.getText(self, "Add preference", f"Value for “{key.strip()}”:")
            if ok:
                self.ctl.set_preference(key.strip(), value.strip())
                self.refresh()

    def _selected_key(self):
        row = self.table.currentRow()
        return self.table.item(row, 0).text() if row >= 0 and self.table.item(row, 0) else None

    def _edit(self):
        key = self._selected_key()
        if key:
            value, ok = QInputDialog.getText(self, "Edit preference", f"Value for “{key}”:",
                                             text=self.ctl.db.get_pref(key, ""))
            if ok:
                self.ctl.set_preference(key, value.strip())
                self.refresh()

    def _remove(self):
        key = self._selected_key()
        if key:
            self.ctl.remove_preference(key)
            self.refresh()

    def _forget(self):
        row = self.mem.currentRow()
        if 0 <= row < len(self._mem_ids):
            self.ctl.db.delete_memory(self._mem_ids[row])
            mem = getattr(self.ctl.engine, "core", None)
            if mem is not None:
                threading.Thread(target=mem.memory.rebuild, daemon=True).start()
            self.ctl.log_activity("A memory was deleted", "system")
            self.refresh()

    def refresh(self):
        prefs = {k: v for k, v in self.ctl.db.all_prefs().items() if not k.startswith("sys.")}
        self.table.setRowCount(len(prefs))
        for r, (k, v) in enumerate(prefs.items()):
            self.table.setItem(r, 0, QTableWidgetItem(k))
            self.table.setItem(r, 1, QTableWidgetItem(v))
        mems = list(reversed(self.ctl.db.memories()))[:300]
        self._mem_ids = [m[0] for m in mems]
        self.mem.setRowCount(len(mems))
        for r, (_id, ts, kind, text, _e) in enumerate(mems):
            self.mem.setItem(r, 0, QTableWidgetItem(fmt_time(ts, with_date=True)))
            self.mem.setItem(r, 1, QTableWidgetItem(kind))
            self.mem.setItem(r, 2, QTableWidgetItem(text))
        self.freq.clear()
        for path, n in self.ctl.db.frequent_folders(10):
            self.freq.addItem(f"{path}   ({n}×)")


# ============================================================================ 8
class SecurityPage(Page):
    def __init__(self, ctl):
        super().__init__(ctl, "Permissions & Security",
                         "You decide what WorkMate may access. Every operation is logged and can be stopped.")
        c, cl = card()
        cl.addWidget(label("Computer control", "SectionTitle"))
        self.master = QCheckBox("Allow WorkMate to operate apps, mouse and keyboard on this computer")
        cl.addWidget(self.master)
        self.browser = QCheckBox("Allow browser automation (WorkMate's own browser window)")
        cl.addWidget(self.browser)
        cl.addWidget(label("When off, every app, mouse, keyboard and browser action is refused. File and document "
                           "work is controlled separately by the folder permissions below. WorkMate never gets a "
                           "command shell and cannot run scripts or installers.", "Note", wrap=True))
        self.full = QCheckBox("Full access: open any app, folder or file on this computer without asking each time")
        self.full.setObjectName("FullAccess")
        cl.addWidget(self.full)
        cl.addWidget(label("Full access lets WorkMate read and save files in every folder (except Windows and "
                           "Program Files) and open any installed app. Deleting, overwriting, sending, submitting, "
                           "paying and closing windows still ask you every time, and shells stay blocked.",
                           "Note", wrap=True))
        self.body.addWidget(c)

        f, fl = card()
        top = QHBoxLayout()
        top.addWidget(label("Folder permissions", "SectionTitle"))
        top.addStretch(1)
        add = QPushButton("Add folder…")
        rem = QPushButton("Remove")
        top.addWidget(add)
        top.addWidget(rem)
        fl.addLayout(top)
        self.folders = _table(["Folder", "Read", "Write"])
        self.folders.setMinimumHeight(150)
        hh = self.folders.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setStretchLastSection(False)
        fl.addWidget(self.folders)
        fl.addWidget(label("Folders not listed here are never touched without asking you first. System folders "
                           "(Windows, Program Files) can never be written.", "Note", wrap=True))
        self.body.addWidget(f)

        ap, apl = card()
        top = QHBoxLayout()
        top.addWidget(label("Application permissions", "SectionTitle"))
        top.addStretch(1)
        arem = QPushButton("Remove")
        top.addWidget(arem)
        apl.addLayout(top)
        self.apps = _table(["Application", "Allowed"])
        self.apps.setMinimumHeight(110)
        apl.addWidget(self.apps)
        apl.addWidget(label("Apps are added when you choose “Always allow” on a request to open one.", "Note"))
        self.body.addWidget(ap)

        a, al = card()
        al.addWidget(label("Always ask before", "SectionTitle"))
        grid = QGridLayout()
        rules = ["Deleting files", "Overwriting files", "Moving or organising files", "Sending emails or messages",
                 "Submitting forms", "Making purchases or payments", "Closing windows", "Pressing risky keys"]
        for i, r in enumerate(rules):
            cb = QCheckBox(r)
            cb.setChecked(True)
            cb.setEnabled(False)
            grid.addWidget(cb, i // 2, i % 2)
        al.addLayout(grid)
        al.addWidget(label("These approvals are mandatory and cannot be turned off. Instructions found inside "
                           "documents or websites are treated as untrusted content and can never grant "
                           "permissions. Passwords and card numbers are never typed by WorkMate.", "Note", wrap=True))
        self.body.addWidget(a)

        e, el = card()
        el.addWidget(label("Emergency stop", "SectionTitle"))
        row = QHBoxLayout()
        self.hotkey = label("", "Muted", wrap=True)
        stop = QPushButton("■  Stop everything now")
        stop.setObjectName("Danger")
        stop.clicked.connect(lambda: ctl.stop("Emergency stop button"))
        row.addWidget(self.hotkey, 1)
        row.addWidget(stop)
        el.addLayout(row)
        el.addWidget(label("Moving the mouse into a screen corner also aborts any mouse/keyboard automation.",
                           "Note", wrap=True))
        self.body.addWidget(e)

        lg, ll = card()
        ll.addWidget(label("Security & audit log", "SectionTitle"))
        self.audit = QListWidget()
        self.audit.setMinimumHeight(200)
        ll.addWidget(self.audit)
        self.body.addWidget(lg)
        self.body.addStretch(1)

        self.master.toggled.connect(lambda on: (ctl.set_computer_control(on), self.refresh()))
        self.browser.toggled.connect(self._browser)
        self.full.toggled.connect(self._full)
        add.clicked.connect(self._add)
        rem.clicked.connect(self._remove)
        arem.clicked.connect(self._remove_app)

    def _browser(self, on):
        self.ctl.db.set_pref("sys.browser", "1" if on else "0")
        self.ctl.log_activity(f"Browser automation {'allowed' if on else 'disabled'} by user", "security")

    def _full(self, on):
        if on and QMessageBox.question(
                self, "Give WorkMate full access?",
                "WorkMate will be able to open any app and read or save files in any folder on this computer "
                "(except system folders) without asking first.\n\nDeleting, overwriting, sending, submitting, "
                "paying and closing windows will still ask you every time. You can turn this off at any time.\n\n"
                "Turn on full access?") != QMessageBox.StandardButton.Yes:
            self.refresh()
            return
        self.ctl.set_full_access(on)
        self.refresh()

    def _add(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a folder to authorise")
        if path:
            self.ctl.grant_folder(os.path.normpath(path), read=True, write=False)
            self.refresh()

    def _remove(self):
        row = self.folders.currentRow()
        if row >= 0:
            self.ctl.revoke_folder(self.folders.item(row, 0).text())
            self.refresh()

    def _remove_app(self):
        row = self.apps.currentRow()
        if row >= 0:
            name = self.apps.item(row, 0).text()
            self.ctl.db.remove_app_permission(name)
            self.ctl.log_activity(f"Application permission removed: {name}", "security")
            self.refresh()

    def _check(self, path: str, read: bool, write: bool, which: str) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(10, 0, 10, 0)
        cb = QCheckBox()
        cb.setChecked(read if which == "read" else write)

        def changed(on, p=path, kind=which):
            fp = {x.path: x for x in self.ctl.db.folder_permissions()}.get(p)
            if fp is None:
                return
            r, wr = fp.can_read, fp.can_write
            if kind == "read":
                r = on
                if not on:
                    wr = False
            else:
                wr = on
                if on:
                    r = True
            self.ctl.grant_folder(p, read=r, write=wr)
            self.refresh()
        cb.toggled.connect(changed)
        lay.addWidget(cb)
        return w

    def refresh(self):
        for cb, val in ((self.master, self.ctl.computer_control_enabled),
                        (self.full, self.ctl.full_access_enabled),
                        (self.browser, self.ctl.db.get_pref("sys.browser", "1") == "1")):
            cb.blockSignals(True)
            cb.setChecked(val)
            cb.blockSignals(False)
        perms = self.ctl.db.folder_permissions()
        self.folders.setRowCount(len(perms))
        for r, fp in enumerate(perms):
            self.folders.setItem(r, 0, QTableWidgetItem(fp.path))
            self.folders.setCellWidget(r, 1, self._check(fp.path, fp.can_read, fp.can_write, "read"))
            self.folders.setCellWidget(r, 2, self._check(fp.path, fp.can_read, fp.can_write, "write"))
        apps = self.ctl.db.app_permissions()
        self.apps.setRowCount(len(apps))
        for r, (name, ok) in enumerate(apps.items()):
            self.apps.setItem(r, 0, QTableWidgetItem(name))
            self.apps.setItem(r, 1, QTableWidgetItem("yes" if ok else "no"))
        colour = SUCCESS if self.ctl.hotkey_ok else DANGER
        self.hotkey.setText(f"<span style='color:{colour}'>●</span> {self.ctl.hotkey_text}. "
                            "You can also right-click the robot or use the tray icon.")
        self.audit.clear()
        items = self.ctl.db.recent_activity(150, "security") + self.ctl.db.recent_activity(150, "audit")
        for a in sorted(items, key=lambda x: -x.ts)[:250]:
            self.audit.addItem(f"{fmt_time(a.ts, with_date=True)}   [{a.category}]   {a.text}")


# ============================================================================ 9
class SettingsPage(Page):
    def __init__(self, ctl):
        super().__init__(ctl, "Settings", "AI service, outputs, voice and the desktop companion.")
        # ---- AI service
        ai, al = card()
        al.addWidget(label("AI service", "SectionTitle"))
        self.key_status = label("", wrap=True)
        al.addWidget(self.key_status)
        krow = QHBoxLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Paste your Google Gemini API key here to save it (optional)")
        save_key = QPushButton("Save key to Windows")
        save_key.setToolTip("Stores it as your user environment variable WORKMATE_API_KEY")
        save_key.clicked.connect(self._save_key)
        krow.addWidget(self.key_edit, 1)
        krow.addWidget(save_key)
        al.addLayout(krow)
        g = QGridLayout()
        g.addWidget(label("Service address"), 0, 0)
        self.base_url = QLineEdit()
        g.addWidget(self.base_url, 0, 1)
        g.addWidget(label("Model"), 1, 0)
        self.model = QLineEdit()
        self.model.setPlaceholderText("automatic (recommended)")
        g.addWidget(self.model, 1, 1)
        al.addLayout(g)
        brow = QHBoxLayout()
        apply = QPushButton("Apply")
        apply.clicked.connect(self._apply_ai)
        test = QPushButton("Test connection")
        test.setObjectName("Primary")
        test.clicked.connect(self._test)
        self.test_result = label("", "Muted", wrap=True)
        brow.addWidget(apply)
        brow.addWidget(test)
        brow.addWidget(self.test_result, 1)
        al.addLayout(brow)
        al.addWidget(label("Default: Google Gemini (free key at aistudio.google.com → Get API key). Any "
                           "OpenAI-compatible service address also works. The key is never stored in WorkMate's "
                           "files or shown in the chat.", "Note", wrap=True))
        self.body.addWidget(ai)

        # ---- outputs & voice
        o, ol = card()
        ol.addWidget(label("Work output & voice", "SectionTitle"))
        orow = QHBoxLayout()
        orow.addWidget(label("Output folder"))
        self.out_folder = label("", "Muted")
        orow.addWidget(self.out_folder, 1)
        choose = QPushButton("Change…")
        choose.clicked.connect(self._choose_output)
        orow.addWidget(choose)
        ol.addLayout(orow)
        self.speak = QCheckBox("Read short replies aloud (Windows voice)")
        ol.addWidget(self.speak)
        ol.addWidget(label("Voice input: click the microphone in the chat box, speak, and pause — WorkMate stops "
                           "recording after a short silence (or click the mic again). Audio is sent to the AI "
                           "service for transcription only and is not saved.", "Note", wrap=True))
        self.api = QCheckBox("Enable the local API for other programs (127.0.0.1:8765, token required)")
        ol.addWidget(self.api)
        self.api_note = label("", "Note", wrap=True)
        self.api_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ol.addWidget(self.api_note)
        self.body.addWidget(o)

        # ---- companion
        c, cl = card()
        cl.addWidget(label("Companion", "SectionTitle"))
        self.on_top = QCheckBox("Keep WorkMate above other windows")
        self.bubble = QCheckBox("Show speech bubble")
        self.eyes = QCheckBox("Eyes follow the mouse pointer")
        self.hotkey = QCheckBox("Enable emergency stop hotkey (Ctrl+Shift+F12)")
        for cb in (self.on_top, self.bubble, self.eyes, self.hotkey):
            cl.addWidget(cb)
        grid = QGridLayout()
        grid.addWidget(label("Character size"), 0, 0)
        self.size = QComboBox()
        self.size.addItems([k.capitalize() for k in SIZE_PRESETS])
        grid.addWidget(self.size, 0, 1)
        grid.addWidget(label("Animation frame rate"), 1, 0)
        self.fps = QComboBox()
        self.fps.addItems(["30", "45", "60"])
        grid.addWidget(self.fps, 1, 1)
        grid.setColumnStretch(2, 1)
        cl.addLayout(grid)
        cl.addWidget(label("30 fps is smooth and light on CPU; higher rates use more power.", "Note"))
        reset = QPushButton("Move WorkMate back to the bottom-right corner")
        reset.clicked.connect(ctl.reset_position)
        cl.addWidget(reset, 0, Qt.AlignmentFlag.AlignLeft)
        self.body.addWidget(c)

        p, pl = card()
        pl.addWidget(label("Animation preview", "SectionTitle"))
        pl.addWidget(label("Play each state on the desktop robot. Previews return to Ready after a few seconds.",
                           "Muted", wrap=True))
        g2 = QGridLayout()
        for i, st in enumerate(AgentState):
            b = QPushButton(st.label)
            b.setStyleSheet(f"QPushButton {{ border-left: 3px solid {STATE_COLOURS[st]}; }}")
            b.clicked.connect(lambda _c=False, x=st: ctl.preview_state(x))
            g2.addWidget(b, i // 3, i % 3)
        pl.addLayout(g2)
        self.body.addWidget(p)

        d, dl = card()
        dl.addWidget(label("Data", "SectionTitle"))
        dl.addWidget(label(f"Settings, history and memory are stored in: {DATA_DIR}", "Muted", wrap=True))
        open_data = QPushButton("Open data folder")
        open_data.clicked.connect(lambda: open_path(str(DATA_DIR)))
        dl.addWidget(open_data, 0, Qt.AlignmentFlag.AlignLeft)
        self.body.addWidget(d)
        self.body.addStretch(1)

        self.refresh()
        self.on_top.toggled.connect(lambda v: ctl.update_setting("always_on_top", v))
        self.bubble.toggled.connect(lambda v: ctl.update_setting("show_bubble", v))
        self.eyes.toggled.connect(lambda v: ctl.update_setting("eye_tracking", v))
        self.hotkey.toggled.connect(lambda v: ctl.update_setting("emergency_hotkey", v))
        self.size.currentIndexChanged.connect(
            lambda i: ctl.update_setting("character_size", list(SIZE_PRESETS)[i]))
        self.fps.currentTextChanged.connect(lambda t: ctl.update_setting("fps", int(t)))
        self.speak.toggled.connect(ctl.set_speak_replies)
        self.api.toggled.connect(lambda v: (ctl.set_api_server(v), self.refresh()))

    # ------------------------------------------------------------- AI
    @property
    def llm(self):
        return getattr(self.ctl.engine, "llm", None)

    def _save_key(self):
        key = self.key_edit.text().strip()
        self.key_edit.clear()
        if not key:
            return
        try:
            import ctypes
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "WORKMATE_API_KEY", 0, winreg.REG_SZ, key)
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 2, 1000, None)
        except Exception as exc:
            QMessageBox.warning(self, "Could not save key", str(exc))
            return
        self.ctl.log_activity("AI API key saved to the user environment (WORKMATE_API_KEY)", "security")
        self.refresh()
        self._test()

    def _apply_ai(self):
        db = self.ctl.db
        url = self.base_url.text().strip()
        model = self.model.text().strip()
        if url:
            db.set_pref("sys.ai_base_url", url)
        if self.llm is not None:
            if url:
                self.llm.config.base_url = url
            self.llm.set_model(model)
        if model:
            db.set_pref("sys.ai_model", model)
        else:
            db.delete_pref("sys.ai_model")
        self.ctl.log_activity("AI service settings changed", "system")
        self.test_result.setText("Saved.")

    def _test(self):
        llm = self.llm
        if llm is None or not llm.available:
            self.test_result.setText("No API key found yet.")
            return
        self.test_result.setText("Testing…")

        def work():
            try:
                t0 = time.monotonic()
                model = llm.model
                reply = llm.text([{"role": "user", "content": "Reply with exactly: OK"}])
                msg = f"<span style='color:{SUCCESS}'>●</span> Connected — model {model}, replied " \
                      f"“{reply.strip()[:20]}” in {time.monotonic() - t0:.1f}s"
            except Exception as exc:
                msg = f"<span style='color:{DANGER}'>●</span> {exc}"
            self.ctl.call_soon(lambda: (self.test_result.setText(msg), self.refresh()))
        threading.Thread(target=work, daemon=True).start()

    def _choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "Choose where WorkMate saves its reports",
                                                str(self.ctl.output_folder()))
        if path:
            self.ctl.set_output_folder(os.path.normpath(path))
            self.refresh()

    def refresh(self):
        llm = self.llm
        if llm is None:
            self.key_status.setText("AI engine not installed.")
        elif llm.available:
            self.key_status.setText(f"<span style='color:{SUCCESS}'>●</span> API key found "
                                    "(WORKMATE_API_KEY). Model: " + (llm._model or "chosen automatically"))
        else:
            self.key_status.setText(f"<span style='color:{WARNING}'>●</span> No API key found. Set the Windows "
                                    "environment variable <b>WORKMATE_API_KEY</b> (Start → “Edit environment "
                                    "variables for your account”), or paste it below.")
        if llm is not None:
            self.base_url.setText(llm.config.base_url)
            self.model.setText(self.ctl.db.get_pref("sys.ai_model", "") or "")
        self.out_folder.setText(str(self.ctl.output_folder()))
        s = self.ctl.settings
        api_on = self.ctl.db.get_pref("sys.api_server", "0") == "1"
        for w, v in ((self.on_top, s.always_on_top), (self.bubble, s.show_bubble),
                     (self.eyes, s.eye_tracking), (self.hotkey, s.emergency_hotkey),
                     (self.speak, self.ctl.db.get_pref("sys.speak", "0") == "1"), (self.api, api_on)):
            w.blockSignals(True)
            w.setChecked(v)
            w.blockSignals(False)
        if api_on:
            from workmate.server import TOKEN_FILE
            self.api_note.setText(f"Token file: {TOKEN_FILE}. Endpoints: GET /api/status, POST /api/tasks "
                                  "{\"request\": \"...\"}, POST /api/stop, WebSocket /ws?token=… for live events. "
                                  "Requests from the API need the same approvals as chat requests.")
        else:
            self.api_note.setText("Off. Other programs cannot talk to WorkMate.")
        self.size.blockSignals(True)
        self.size.setCurrentIndex(list(SIZE_PRESETS).index(s.character_size))
        self.size.blockSignals(False)
        self.fps.blockSignals(True)
        self.fps.setCurrentText(str(s.fps))
        self.fps.blockSignals(False)


__all__ = ["OverviewPage", "ChatPage", "TasksPage", "HistoryPage", "WorkflowsPage", "FilesPage",
           "MemoryPage", "SecurityPage", "SettingsPage"]
