"""Reusable widgets for the quick panel and the dashboard."""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from workmate.core.states import STATE_COLOURS, AgentState

from .theme import CYAN, ICON_FONT, ICONS, MUTED


def glyph_icon(glyph: str, colours: tuple[str, str] = (MUTED, CYAN), size: int = 32) -> QIcon:
    """Icon from a Segoe MDL2 glyph: normal colour plus a 'selected' colour."""
    icon = QIcon()
    font = QFont(ICON_FONT)
    font.setPixelSize(int(size * 0.62))
    for colour, mode in ((colours[0], QIcon.Mode.Normal), (colours[1], QIcon.Mode.Selected)):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setFont(font)
        p.setPen(QColor(colour))
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, ICONS.get(glyph, glyph))
        p.end()
        icon.addPixmap(pm, mode)
    return icon


def icon_button(glyph: str, tooltip: str, name: str = "Icon", checkable: bool = False) -> QToolButton:
    b = QToolButton()
    b.setObjectName(name)
    b.setText(ICONS.get(glyph, glyph))
    b.setToolTip(tooltip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setCheckable(checkable)
    return b


def card(parent: QWidget | None = None) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame(parent)
    f.setObjectName("Card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(8)
    return f, lay


def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def fmt_time(ts: float, with_date: bool = False) -> str:
    lt = time.localtime(ts)
    if with_date or time.strftime("%Y%m%d", lt) != time.strftime("%Y%m%d"):
        return time.strftime("%d %b %H:%M", lt)
    return time.strftime("%H:%M", lt)


class StatusChip(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Chip")
        self.set_state(AgentState.IDLE)

    def set_state(self, state: AgentState) -> None:
        colour = STATE_COLOURS[state]
        self.setText(f"●  {state.label}")
        self.setStyleSheet(f"QLabel#Chip {{ color: {colour}; background: rgba(255,255,255,0.06);"
                           f" border: 1px solid {colour}; }}")


class MessageBubble(QFrame):
    def __init__(self, role: str, text: str, ts: float, max_width: int):
        super().__init__()
        self.setObjectName("BubbleUser" if role == "user" else "BubbleAssistant")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 6)
        lay.setSpacing(2)
        body = QLabel(text)
        body.setObjectName("BubbleText")
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.setMaximumWidth(max_width)
        stamp = QLabel(fmt_time(ts))
        stamp.setObjectName("BubbleTime")
        stamp.setAlignment(Qt.AlignmentFlag.AlignRight)
        lay.addWidget(body)
        lay.addWidget(stamp)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)


class ChatView(QScrollArea):
    """Scrolling list of chat bubbles."""

    def __init__(self, bubble_width: int = 260, parent=None):
        super().__init__(parent)
        self.bubble_width = bubble_width
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        self._lay = QVBoxLayout(inner)
        self._lay.setContentsMargins(4, 4, 8, 4)
        self._lay.setSpacing(8)
        self._lay.addStretch(1)
        self.setWidget(inner)
        self._typing = QLabel("WorkMate is thinking…")
        self._typing.setObjectName("Note")
        self._typing.hide()
        self._lay.addWidget(self._typing)
        self.empty_label = QLabel("No messages yet. Say hello, or type \"help\".")
        self.empty_label.setObjectName("Note")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lay.insertWidget(0, self.empty_label)

    def add_message(self, role: str, text: str, ts: float | None = None, scroll: bool = True) -> None:
        self.empty_label.hide()
        bubble = MessageBubble(role, text, ts or time.time(), self.bubble_width)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if role == "user":
            row.addStretch(1)
            row.addWidget(bubble)
        else:
            row.addWidget(bubble)
            row.addStretch(1)
        self._lay.insertLayout(self._lay.count() - 1, row)
        if scroll:
            self.scroll_to_bottom()

    def clear(self) -> None:
        while self._lay.count() > 3:     # empty label, stretch, typing label stay
            item = self._lay.takeAt(2)
            lay = item.layout()
            if lay is not None:
                while lay.count():
                    w = lay.takeAt(0).widget()
                    if w is not None:
                        w.deleteLater()
        self.empty_label.show()

    def set_typing(self, on: bool) -> None:
        self._typing.setVisible(on)
        if on:
            self.scroll_to_bottom()

    def scroll_to_bottom(self) -> None:
        QTimer.singleShot(30, lambda: self.verticalScrollBar().setValue(self.verticalScrollBar().maximum()))


class ChatInput(QWidget):
    """Text field with microphone and send buttons."""

    submitted = Signal(str)
    typing = Signal(bool)          # True while the user is composing
    mic_toggled = Signal(bool)

    def __init__(self, placeholder: str = "Ask WorkMate…", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        self.edit.setClearButtonEnabled(True)
        self.mic = icon_button("mic", "Voice input (preview)", "RoundIcon", checkable=True)
        self.send = icon_button("send", "Send (Enter)", "SendIcon")
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.mic)
        lay.addWidget(self.send)
        self.edit.returnPressed.connect(self._submit)
        self.send.clicked.connect(self._submit)
        self.edit.textEdited.connect(lambda t: self.typing.emit(bool(t.strip())))
        self.mic.toggled.connect(self.mic_toggled.emit)
        self.edit.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if obj is self.edit:
            if ev.type() == QEvent.Type.FocusIn:
                self.typing.emit(True)
            elif ev.type() == QEvent.Type.FocusOut and not self.edit.text().strip():
                self.typing.emit(False)
        return super().eventFilter(obj, ev)

    def _submit(self) -> None:
        text = self.edit.text().strip()
        if text:
            self.edit.clear()
            self.submitted.emit(text)

    def set_mic(self, on: bool) -> None:
        self.mic.blockSignals(True)
        self.mic.setChecked(on)
        self.mic.blockSignals(False)
