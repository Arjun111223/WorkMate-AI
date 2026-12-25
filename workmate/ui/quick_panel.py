"""Compact interaction panel shown when the robot is clicked."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QProgressBar, QPushButton, QVBoxLayout, QWidget)

from workmate.core.states import AgentState
from workmate.paths import ICON_FILE

from .widgets import ChatInput, ChatView, StatusChip, fmt_time, icon_button

if TYPE_CHECKING:
    from .controller import AppController

PANEL_W, PANEL_H = 370, 540


class QuickPanel(QWidget):
    def __init__(self, ctl: "AppController"):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.ctl = ctl
        self.setWindowTitle("WorkMate")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(PANEL_W + 24, PANEL_H + 24)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        frame = QFrame()
        frame.setObjectName("Panel")
        shadow = QGraphicsDropShadowEffect(frame)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 150))
        frame.setGraphicsEffect(shadow)
        outer.addWidget(frame)

        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(10)

        # header ------------------------------------------------------------
        head = QHBoxLayout()
        avatar = QLabel()
        avatar.setPixmap(QPixmap(str(ICON_FILE)).scaled(30, 30, Qt.AspectRatioMode.KeepAspectRatio,
                                                         Qt.TransformationMode.SmoothTransformation))
        title = QLabel("WorkMate")
        title.setObjectName("SectionTitle")
        self.chip = StatusChip()
        head.addWidget(avatar)
        head.addWidget(title)
        head.addSpacing(4)
        head.addWidget(self.chip)
        head.addStretch(1)
        expand = icon_button("expand", "Open full dashboard")
        expand.clicked.connect(lambda: ctl.open_dashboard())
        close = icon_button("close", "Close panel (Esc)")
        close.clicked.connect(self.hide)
        head.addWidget(expand)
        head.addWidget(close)
        lay.addLayout(head)

        # task status -------------------------------------------------------
        status = QFrame()
        status.setObjectName("Card")
        sl = QVBoxLayout(status)
        sl.setContentsMargins(12, 9, 12, 10)
        sl.setSpacing(6)
        self.status_text = QLabel("Ready when you are.")
        self.status_text.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        sl.addWidget(self.status_text)
        sl.addWidget(self.progress)
        lay.addWidget(status)

        # chat ----------------------------------------------------------------
        self.chat = ChatView(bubble_width=250)
        lay.addWidget(self.chat, 1)

        # recent activity -----------------------------------------------------
        act_title = QLabel("Recent activity")
        act_title.setObjectName("Muted")
        lay.addWidget(act_title)
        self.activity = QLabel()
        self.activity.setObjectName("Note")
        self.activity.setWordWrap(True)
        self.activity.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.activity)

        # input + controls --------------------------------------------------
        self.input = ChatInput()
        lay.addWidget(self.input)
        controls = QHBoxLayout()
        self.stop_btn = QPushButton("■  Stop")
        self.stop_btn.setObjectName("Danger")
        self.stop_btn.setToolTip("Stop everything immediately")
        self.pause_btn = QPushButton("Pause")
        dash = QPushButton("Dashboard")
        dash.setObjectName("Primary")
        controls.addWidget(self.stop_btn)
        controls.addWidget(self.pause_btn)
        controls.addStretch(1)
        controls.addWidget(dash)
        lay.addLayout(controls)

        self.stop_btn.clicked.connect(lambda: ctl.stop("Stop button"))
        self.pause_btn.clicked.connect(self._toggle_pause)
        dash.clicked.connect(lambda: ctl.open_dashboard())
        self.input.submitted.connect(ctl.send)
        self.input.typing.connect(ctl.set_composing)
        self.input.mic_toggled.connect(ctl.set_voice)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.hide)

        ctl.state_changed.connect(self._on_state)
        ctl.message_added.connect(lambda m: self.chat.add_message(m.role, m.text, m.ts))
        ctl.activity_added.connect(lambda _a: self._refresh_activity())
        ctl.voice_changed.connect(self.input.set_mic)
        for m in ctl.db.recent_messages(30):
            self.chat.add_message(m.role, m.text, m.ts, scroll=False)
        self._refresh_activity()
        self._on_state(ctl.state, ctl.status_text)

    # ------------------------------------------------------------------
    def _toggle_pause(self) -> None:
        if self.ctl.state == AgentState.PAUSED:
            self.ctl.resume()
        else:
            self.ctl.pause()

    def _on_state(self, state: AgentState, text: str) -> None:
        self.chip.set_state(state)
        self.status_text.setText(text or ("Ready when you are." if state == AgentState.IDLE else state.label))
        busy = state in (AgentState.THINKING, AgentState.PLANNING, AgentState.WORKING)
        self.progress.setVisible(busy)
        self.chat.set_typing(state == AgentState.THINKING)
        self.pause_btn.setText("Resume" if state == AgentState.PAUSED else "Pause")

    def _refresh_activity(self) -> None:
        items = self.ctl.db.recent_activity(3)
        if not items:
            self.activity.setText("Nothing yet.")
            return
        self.activity.setText("\n".join(f"{fmt_time(a.ts)}  ·  {a.text}" for a in items))

    # ------------------------------------------------------------------
    def show_near(self, anchor: QRect) -> None:
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        w, h = self.width(), self.height()
        x = anchor.left() + int(anchor.width() * 0.12) - w
        if x < area.left():
            x = anchor.right() - int(anchor.width() * 0.12)
        x = max(area.left(), min(x, area.right() - w))
        y = max(area.top(), min(anchor.bottom() - h, area.bottom() - h))
        self.move(QPoint(x, y))
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.edit.setFocus()
        self.chat.scroll_to_bottom()
