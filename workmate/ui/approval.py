"""Approval card shown next to the robot whenever WorkMate needs a decision."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from .theme import WARNING

WIDTH = 360


def wrappable(text: str) -> str:
    """Let long paths wrap after each separator instead of being cut off."""
    return text.replace("\\", "\\\u200b").replace("/", "/\u200b")


class ApprovalPopup(QWidget):
    def __init__(self, data: dict, decide: Callable[[int, str], None]):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.req_id = int(data["id"])
        self._decide = decide
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("WorkMate needs your approval")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        frame = QFrame()
        frame.setObjectName("Panel")
        frame.setStyleSheet(f"QFrame#Panel {{ border: 1px solid {WARNING}; }}")
        sh = QGraphicsDropShadowEffect(frame)
        sh.setBlurRadius(24)
        sh.setOffset(0, 4)
        sh.setColor(QColor(0, 0, 0, 160))
        frame.setGraphicsEffect(sh)
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        title = QLabel(f"<span style='color:{WARNING}'>●</span>  {data.get('title') or 'Approval needed'}")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)
        detail = QLabel(wrappable(data.get("detail", "")))
        detail.setWordWrap(True)
        detail.setTextFormat(Qt.TextFormat.PlainText)
        detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail.setFixedWidth(WIDTH - 56)
        lay.addWidget(detail)
        note = QLabel("WorkMate is waiting. Nothing happens until you decide.")
        note.setObjectName("Note")
        lay.addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        self.buttons = {}
        for value, text in data.get("options") or [["once", "Approve"], ["deny", "Deny"]]:
            b = QPushButton(text)
            if value == "once":
                b.setObjectName("Primary")
            elif value == "deny":
                b.setObjectName("Danger")
            b.clicked.connect(lambda _c=False, v=value: self._choose(v))
            row.addWidget(b)
            self.buttons[value] = b
        lay.addLayout(row)
        self.setFixedWidth(WIDTH)
        self.adjustSize()

    def _choose(self, value: str) -> None:
        self._decide(self.req_id, value)
        self.close()

    def show_near(self, anchor: QRect) -> None:
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.adjustSize()
        w, h = self.width(), self.height()
        x = anchor.left() - w + int(anchor.width() * 0.15)
        if x < area.left():
            x = anchor.right() - int(anchor.width() * 0.15)
        x = max(area.left(), min(x, area.right() - w))
        y = max(area.top(), min(anchor.top() + int(anchor.height() * 0.2), area.bottom() - h))
        self.move(QPoint(x, y))
        self.show()
        self.raise_()
        self.activateWindow()
