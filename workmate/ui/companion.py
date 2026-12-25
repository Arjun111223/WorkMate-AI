"""The floating desktop companion: transparent, frameless, draggable."""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QElapsedTimer, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from workmate.character import Animator, CharacterRenderer, MascotRig
from workmate.character.renderer import RIG_BOUNDS
from workmate.core.states import AgentState

log = logging.getLogger(__name__)

BUBBLE_AREA = 74        # px reserved above the robot for the speech bubble
HEAD_CENTRE = QPointF(501, 276)   # artwork coordinates


class SpeechBubble:
    """State of the speech bubble drawn above the robot's head."""

    def __init__(self):
        self.text = ""
        self.opacity = 0.0
        self.target = 0.0
        self.expires: float | None = None
        self.accent = QColor(30, 200, 255)

    def say(self, text: str, duration: float | None = 4.0, accent: QColor | None = None) -> None:
        if not text:
            self.hide()
            return
        self.text = text
        self.target = 1.0
        self.expires = time.monotonic() + duration if duration else None
        if accent is not None:
            self.accent = accent

    def hide(self) -> None:
        self.target = 0.0
        self.expires = None

    def update(self, dt: float) -> None:
        if self.expires is not None and time.monotonic() >= self.expires:
            self.hide()
        self.opacity += (self.target - self.opacity) * min(1.0, dt * 9.0)


class CompanionWindow(QWidget):
    clicked = Signal()
    double_clicked = Signal()
    context_menu_requested = Signal(QPoint)
    moved = Signal(QPoint)

    def __init__(self, rig: MascotRig, animator: Animator, scale: float = 0.22, fps: int = 50,
                 always_on_top: bool = True):
        super().__init__(None)
        self.rig = rig
        self.animator = animator
        self.renderer = CharacterRenderer(rig)
        self.bubble = SpeechBubble()
        self.show_bubble = True
        self.eye_tracking = True
        self._scale = scale
        self._pose = animator.update(0.0)
        self._press: QPoint | None = None
        self._press_win = QPoint()
        self._dragging = False
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self.clicked.emit)
        self._bubble_font = QFont("Segoe UI", 9)
        self._bubble_font.setWeight(QFont.Weight.DemiBold)

        self.setWindowTitle("WorkMate")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.set_always_on_top(always_on_top, apply=False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._apply_scale()

        self._clock = QElapsedTimer()
        self._clock.start()
        self._last = 0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self.set_fps(fps)

    # ---------------------------------------------------------------- config
    def set_always_on_top(self, on: bool, apply: bool = True) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.NoDropShadowWindowHint
        if on:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        visible = self.isVisible()
        self.setWindowFlags(flags)
        if apply and visible:
            self.show()

    def set_fps(self, fps: int) -> None:
        self._timer.start(max(10, int(1000 / max(15, fps))))

    def set_scale(self, scale: float) -> None:
        if abs(scale - self._scale) < 1e-6:
            return
        anchor = self.geometry().bottomRight()
        self._scale = scale
        self._apply_scale()
        self.move(anchor - QPoint(self.width() - 1, self.height() - 1))
        self.keep_on_screen()

    def _apply_scale(self) -> None:
        s = self._scale
        w = int(RIG_BOUNDS.width() * s) + 8
        h = int(RIG_BOUNDS.height() * s) + BUBBLE_AREA
        self.setFixedSize(QSize(w, h))
        self.rig.prepare(s, self.devicePixelRatioF() or 1.0)

    def showEvent(self, ev):
        super().showEvent(ev)
        self.rig.prepare(self._scale, self.devicePixelRatioF() or 1.0)

    # ------------------------------------------------------------- geometry
    def robot_origin(self) -> QPointF:
        return QPointF(4 - RIG_BOUNDS.left() * self._scale, BUBBLE_AREA - RIG_BOUNDS.top() * self._scale)

    def to_widget(self, art: QPointF) -> QPointF:
        return self.robot_origin() + art * self._scale

    def head_global(self) -> QPoint:
        return self.mapToGlobal(self.to_widget(HEAD_CENTRE).toPoint())

    def place_default(self) -> None:
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(screen.right() - self.width() - 16, screen.bottom() - self.height() + 6)

    def keep_on_screen(self) -> None:
        screen = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        g = self.frameGeometry()
        margin_x = int(150 * self._scale)       # transparent margin may leave the screen
        x = min(max(g.x(), screen.left() - margin_x), screen.right() - g.width() + margin_x)
        y = min(max(g.y(), screen.top() - BUBBLE_AREA), screen.bottom() - g.height() + 20)
        if (x, y) != (g.x(), g.y()):
            self.move(x, y)

    # ------------------------------------------------------------------ loop
    def _tick(self) -> None:
        now = self._clock.elapsed()
        dt = (now - self._last) / 1000.0 if self._last else 1 / 50
        self._last = now
        if self.eye_tracking:
            self._track_pointer()
        else:
            self.animator.set_pointer(None)
        self._pose = self.animator.update(dt)
        self.bubble.update(dt)
        if self.isVisible():
            self.update()

    def _track_pointer(self) -> None:
        cur = QCursor.pos()
        head = self.head_global()
        dx, dy = cur.x() - head.x(), cur.y() - head.y()
        dist = (dx * dx + dy * dy) ** 0.5
        if dist < 1:
            self.animator.set_pointer(0.0, 0.0, near=True)
            return
        reach = 420.0
        k = min(1.0, dist / 160.0)
        self.animator.set_pointer(dx / dist * k, dy / dist * k, near=dist < reach)

    # --------------------------------------------------------------- painting
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.save()
        p.translate(self.robot_origin())
        p.scale(self._scale, self._scale)
        self.renderer.paint(p, self._pose)
        p.restore()
        if self.show_bubble and self.bubble.opacity > 0.01 and self.bubble.text:
            self._paint_bubble(p)
        p.end()

    def _paint_bubble(self, p: QPainter) -> None:
        b = self.bubble
        fm = QFontMetricsF(self._bubble_font)
        max_w = self.width() - 24
        text_rect = fm.boundingRect(QRectF(0, 0, max_w - 24, 200),
                                    int(Qt.TextFlag.TextWordWrap), b.text)
        w = min(max_w, text_rect.width() + 26)
        h = min(BUBBLE_AREA - 16, text_rect.height() + 14)
        head = self.to_widget(HEAD_CENTRE + QPointF(0, self._pose.body_y))
        x = min(max(6.0, head.x() - w / 2), self.width() - w - 6)
        rise = 6 * (1 - b.opacity)
        y = BUBBLE_AREA - h - 12 + rise
        top_of_head = self.to_widget(QPointF(501, 90 + self._pose.body_y)).y()
        y = min(y, top_of_head - h - 10)
        rect = QRectF(x, max(2.0, y), w, h)
        path = QPainterPath()
        path.addRoundedRect(rect, 11, 11)
        tail_x = min(max(rect.left() + 18, head.x()), rect.right() - 18)
        tail = QPainterPath(QPointF(tail_x - 8, rect.bottom() - 1))
        tail.lineTo(QPointF(tail_x, rect.bottom() + 9))
        tail.lineTo(QPointF(tail_x + 8, rect.bottom() - 1))
        tail.closeSubpath()
        path = path.united(tail)
        p.save()
        p.setOpacity(b.opacity)
        p.setPen(QPen(b.accent, 1.4))
        p.setBrush(QColor(11, 27, 46, 238))
        p.drawPath(path)
        p.setPen(QColor(236, 248, 255))
        p.setFont(self._bubble_font)
        p.drawText(rect.adjusted(12, 6, -12, -6), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                   b.text)
        p.restore()

    # ------------------------------------------------------------------ mouse
    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._press = ev.globalPosition().toPoint()
            self._press_win = self.pos()
            self._dragging = False
        elif ev.button() == Qt.MouseButton.RightButton:
            self.context_menu_requested.emit(ev.globalPosition().toPoint())

    def mouseMoveEvent(self, ev):
        if self._press is None:
            return
        delta = ev.globalPosition().toPoint() - self._press
        if not self._dragging and delta.manhattanLength() > 5:
            self._dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self._dragging:
            self.move(self._press_win + delta)

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton or self._press is None:
            return
        self._press = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if self._dragging:
            self._dragging = False
            self.keep_on_screen()
            self.moved.emit(self.pos())
        else:
            # wait a moment: if a second click follows, it's a double-click, not a click
            self._click_timer.start(max(250, min(400, QGuiApplication.styleHints().mouseDoubleClickInterval())))

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._press = None
            self._click_timer.stop()
            self.double_clicked.emit()

    @property
    def state(self) -> AgentState:
        return self.animator.state
