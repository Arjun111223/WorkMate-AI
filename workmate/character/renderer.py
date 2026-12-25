"""Draws the mascot rig for a given Pose.

Only rigid transforms (translate / rotate / uniform scale) are applied to the
original sprites, so the robot's proportions are never stretched.  Status
indicators (sound waves, thought cloud, task cards ...) are drawn procedurally
around the robot in the same navy / cyan / white palette.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QPainter, QPainterPath, QPen,
                           QRadialGradient)

from .animator import PLANNING_ORBIT_SPEED, Pose
from .rig import MascotRig

# Area (artwork coordinates) the animated robot can occupy, incl. raised arms
RIG_BOUNDS = QRectF(-190, -10, 1400, 1480)

CYAN = QColor(30, 200, 255)
CYAN_SOFT = QColor(120, 220, 255)
NAVY = QColor(11, 27, 46)
WHITE = QColor(255, 255, 255)
AMBER = QColor(255, 181, 71)
RED = QColor(255, 92, 108)
GREEN = QColor(52, 211, 153)

BADGE_POS = QPointF(752, 118)


def _alpha(c: QColor, a: float) -> QColor:
    q = QColor(c)
    q.setAlphaF(max(0.0, min(1.0, a)))
    return q


def _rotate_about(p: QPainter, pt: QPointF, deg: float) -> None:
    p.translate(pt)
    p.rotate(deg)
    p.translate(-pt)


def _rot(v: QPointF, deg: float) -> QPointF:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return QPointF(v.x() * c - v.y() * s, v.x() * s + v.y() * c)


class CharacterRenderer:
    def __init__(self, rig: MascotRig):
        self.rig = rig
        f = rig.features
        self.eye = {k: (QPointF(*f[k]["center"]), f[k]["radius"],
                        QPointF(*f[k]["pupil_center"]), f[k]["pupil_radius"]) for k in ("eye_l", "eye_r")}
        self.brow = {k: QPointF(*f[k]["center"]) for k in ("brow_l", "brow_r")}
        m = f["mouth"]
        self.mouth_c = QPointF(*m["center"])
        self.mouth_l = QPointF(*m["left"])
        self.mouth_r = QPointF(*m["right"])


    # ======================================================================
    def paint(self, p: QPainter, pose: Pose) -> None:
        rig = self.rig
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self._shadow(p, pose)

        p.save()
        p.translate(0, pose.body_y)

        # ---- tail chain hanging from the chest joint
        tops = [rig.joints[j] for j in rig.segment_joints]
        pos, ang = QPointF(tops[0]), 0.0
        chain = []
        for i, name in enumerate(rig.segments):
            ang += pose.tail[i]
            chain.append((name, QPointF(pos), ang, tops[i]))
            if i + 1 < len(tops):
                pos = pos + _rot(tops[i + 1] - tops[i], ang)
        for name, at, a, rest in reversed(chain):
            p.save()
            p.translate(at)
            p.rotate(a)
            p.translate(-rest)
            rig.draw(p, name)
            p.restore()

        # ---- upper body leans about the chest joint
        p.save()
        _rotate_about(p, tops[0], pose.lean)
        sides = (("l", pose.arm_l, pose.hand_l, 1.0), ("r", pose.arm_r, pose.hand_r, -1.0))
        for s, arm, hand, sign in sides:
            p.save()
            _rotate_about(p, rig.pivots[f"arm_{s}"], sign * arm)
            p.save()
            _rotate_about(p, rig.pivots[f"hand_{s}"], sign * hand)
            rig.draw(p, f"hand_{s}")
            p.restore()
            rig.draw(p, f"arm_{s}")
            p.restore()

        torso_c = rig.pivots["torso"]
        p.save()
        p.translate(torso_c)
        p.scale(pose.breath, pose.breath)
        p.translate(-torso_c)
        rig.draw(p, "torso")
        self._chest_glow(p, pose)
        p.restore()

        for s, arm, _, sign in sides:
            p.save()
            _rotate_about(p, rig.pivots[f"arm_{s}"], sign * arm)
            rig.draw(p, f"arm_{s}_front")
            p.restore()

        self._joint_glow(p, rig.joints["neck"], pose.glow, 0.0)
        if "planning" in pose.indicators:
            self._planning(p, pose, front=False)

        p.save()
        _rotate_about(p, rig.pivots["head"], pose.head_tilt)
        rig.draw(p, "head")
        self._face(p, pose)
        p.restore()
        p.restore()   # lean

        for i, (_, at, _, _) in enumerate(chain):
            self._joint_glow(p, at, pose.glow, i + 1.0)

        self._indicators(p, pose)
        p.restore()   # float

    # ======================================================================
    def _shadow(self, p: QPainter, pose: Pose) -> None:
        k = 1.0 - 0.22 * pose.lift
        c = QPointF(510, self.rig.ground_y)
        g = QRadialGradient(c, 200 * k)
        g.setColorAt(0.0, QColor(20, 40, 80, int(70 * k)))
        g.setColorAt(1.0, QColor(20, 40, 80, 0))
        p.save()
        p.translate(c)
        p.scale(1.0, 0.12)
        p.translate(-c)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(c, 200 * k, 200 * k)
        p.restore()

    def _chest_glow(self, p: QPainter, pose: Pose) -> None:
        c = QPointF(509, 608)
        g = QRadialGradient(c, 100)
        a = 0.10 + 0.22 * max(0.0, pose.glow - 0.35)
        g.setColorAt(0.0, _alpha(CYAN_SOFT, a))
        g.setColorAt(1.0, _alpha(CYAN_SOFT, 0.0))
        p.save()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(c, 100, 100)
        p.restore()

    def _joint_glow(self, p: QPainter, c: QPointF, glow: float, phase: float) -> None:
        r = 15 + 13 * glow
        a = 0.35 + 0.5 * glow + 0.08 * math.sin(phase)
        g = QRadialGradient(c, r)
        g.setColorAt(0.0, _alpha(WHITE, min(1.0, a)))
        g.setColorAt(0.35, _alpha(WHITE, min(1.0, a * 0.8)))
        g.setColorAt(0.6, _alpha(CYAN, a * 0.45))
        g.setColorAt(1.0, _alpha(CYAN, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(c, r, r)

    # ======================================================================
    def _face(self, p: QPainter, pose: Pose) -> None:
        rig = self.rig
        shift = QPointF(pose.look_x * 7.0, pose.look_y * 5.0)

        for k, side in (("eye_l", "l"), ("eye_r", "r")):
            c, r, pc, pr = self.eye[k]
            p.save()
            p.translate(c + shift)
            p.scale(pose.eye_scale, pose.eye_scale * pose.eye_open)
            p.translate(-c)
            rig.draw(p, k)
            rest = pc - c
            v = rest + QPointF(pose.look_x * 11.0, pose.look_y * 9.0)
            limit = r - pr - 1.5
            d = math.hypot(v.x(), v.y())
            if d > limit > 0:
                v = v * (limit / d)
            clip = QPainterPath()
            clip.addEllipse(c, r - 0.5, r - 0.5)
            p.setClipPath(clip)
            p.translate(v - rest)
            rig.draw(p, f"pupil_{side}")
            p.restore()

        for k, ang in (("brow_l", pose.brow_l), ("brow_r", pose.brow_r)):
            c = self.brow[k]
            p.save()
            p.translate(c + shift * 0.85 + QPointF(0, -pose.brow_raise))
            p.rotate(ang)
            p.translate(-c)
            rig.draw(p, k)
            p.restore()

        mc = self.mouth_c + shift * 0.9
        if pose.mouth_smile > 0.01:
            p.save()
            p.setOpacity(min(1.0, pose.mouth_smile))
            p.translate(mc)
            p.scale(pose.mouth_scale, pose.mouth_scale)
            p.translate(-self.mouth_c)
            rig.draw(p, "mouth")
            p.restore()
        if pose.mouth_flat > 0.01:
            path = QPainterPath(QPointF(mc.x() - 48, mc.y() - 6))
            path.quadTo(QPointF(mc.x(), mc.y() + 4), QPointF(mc.x() + 44, mc.y() - 12))
            self._glow_stroke(p, path, pose.mouth_flat)
        if pose.mouth_wavy > 0.01:
            path = QPainterPath(QPointF(mc.x() - 62, mc.y()))
            n = 24
            for i in range(1, n + 1):
                x = -62 + 124 * i / n
                path.lineTo(QPointF(mc.x() + x, mc.y() + 9 * math.sin(i / n * 2.5 * math.tau)))
            self._glow_stroke(p, path, pose.mouth_wavy)

    def _glow_stroke(self, p: QPainter, path: QPainterPath, opacity: float) -> None:
        p.save()
        p.setOpacity(min(1.0, opacity))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for width, colour in ((40, QColor(140, 230, 255, 45)), (28, QColor(190, 240, 255, 90)),
                              (17, QColor(255, 255, 255, 255))):
            pen = QPen(colour, width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawPath(path)
        p.restore()

    # ======================================================================
    def _indicators(self, p: QPainter, pose: Pose) -> None:
        ind = pose.indicators
        t = pose.t
        if "listening" in ind:
            self._listening(p, t, ind["listening"])
        if "thinking" in ind:
            self._thinking(p, t, ind["thinking"])
        if "planning" in ind:
            self._planning(p, pose, front=True)
        if "working" in ind:
            self._working(p, t, ind["working"])
        if "approval" in ind:
            self._badge(p, t, ind["approval"], AMBER, "?")
        if "completed" in ind:
            self._completed(p, t, ind["completed"])
        if "error" in ind:
            self._badge(p, t, ind["error"], RED, "!")
            self._question_marks(p, t, ind["error"])
        if "paused" in ind:
            self._paused(p, t, ind["paused"])

    def _listening(self, p: QPainter, t: float, a: float) -> None:
        p.save()
        p.setBrush(Qt.BrushStyle.NoBrush)
        for side in (1, -1):
            cx = 510 + side * 250
            for i in range(3):
                ph = (t * 0.9 + i / 3.0) % 1.0
                r = 30 + 70 * ph
                al = a * (1.0 - ph) * 0.9
                pen = QPen(_alpha(CYAN, al), 11)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                rect = QRectF(cx - r, 280 - r, 2 * r, 2 * r)
                start = -40 if side > 0 else 140
                p.drawArc(rect, start * 16, 80 * 16)
        p.restore()

    def _thinking(self, p: QPainter, t: float, a: float) -> None:
        p.save()
        p.setOpacity(a)
        bob = 6 * math.sin(t * 2.0)
        p.setPen(QPen(_alpha(CYAN, 0.9), 6))
        p.setBrush(_alpha(WHITE, 0.96))
        p.drawEllipse(QPointF(716, 196 + bob * 0.3), 13, 13)
        p.drawEllipse(QPointF(758, 160 + bob * 0.6), 20, 20)
        cloud = QPainterPath()
        cloud.setFillRule(Qt.FillRule.WindingFill)
        cx, cy = 880, 100 + bob
        for dx, dy, r in ((-62, 6, 42), (-20, -18, 52), (34, -10, 48), (72, 12, 38), (8, 22, 46), (-40, 26, 38)):
            cloud.addEllipse(QPointF(cx + dx, cy + dy), r, r)
        cloud = cloud.simplified()
        p.drawPath(cloud)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            ph = (t * 1.6 - i * 0.22) % 1.0
            up = 10 * max(0.0, math.sin(ph * math.pi * 2)) if ph < 0.5 else 0
            p.setBrush(_alpha(QColor(14, 90, 140), 0.55 + 0.45 * (up / 10)))
            p.drawEllipse(QPointF(cx - 36 + i * 36, cy + 6 - up), 11, 11)
        p.restore()

    def _planning(self, p: QPainter, pose: Pose, front: bool) -> None:
        a_ind = pose.indicators.get("planning", 0.0)
        p.save()
        for i in range(3):
            a = pose.t * PLANNING_ORBIT_SPEED + i * math.tau / 3
            depth = math.sin(a)
            if (depth >= 0) != front:
                continue
            x = 510 + 360 * math.cos(a)
            y = 300 + 80 * depth - 10 * math.sin(pose.t * 2 + i)
            sc = 0.82 + 0.2 * depth
            p.save()
            p.translate(x, y)
            p.scale(sc, sc)
            p.rotate(6 * math.sin(pose.t * 1.5 + i))
            p.setOpacity(a_ind * (0.6 + 0.4 * (depth + 1) / 2))
            p.setPen(QPen(CYAN, 6))
            p.setBrush(_alpha(NAVY, 0.92))
            p.drawRoundedRect(QRectF(-48, -38, 96, 76), 14, 14)
            for row in range(3):
                yy = -18 + row * 18
                done = row < ((int(pose.t * 1.2) + i) % 4)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(GREEN if done else _alpha(CYAN_SOFT, 0.7))
                p.drawEllipse(QPointF(-30, yy), 6, 6)
                p.setBrush(_alpha(WHITE, 0.85))
                p.drawRoundedRect(QRectF(-18, yy - 4, 50 - row * 8, 8), 4, 4)
            p.restore()
        p.restore()

    def _working(self, p: QPainter, t: float, a: float) -> None:
        p.save()
        p.setOpacity(a)
        c = BADGE_POS
        p.translate(c)
        p.rotate(t * 120)
        teeth = QPainterPath()
        n = 8
        for i in range(n * 2):
            ang = math.pi * i / n
            r = 46 if i % 2 == 0 else 36
            pt = QPointF(r * math.cos(ang), r * math.sin(ang))
            if i == 0:
                teeth.moveTo(pt)
            else:
                teeth.lineTo(pt)
        teeth.closeSubpath()
        p.setPen(QPen(NAVY, 5))
        p.setBrush(CYAN)
        p.drawPath(teeth)
        p.setBrush(NAVY)
        p.drawEllipse(QPointF(0, 0), 15, 15)
        p.restore()
        # sparks rising near the hands
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(6):
            ph = (t * 0.8 + i / 6.0) % 1.0
            side = -1 if i % 2 else 1
            x = 510 + side * (300 + 40 * math.sin(i * 1.7 + t))
            y = 960 - 260 * ph
            p.setBrush(_alpha(CYAN if i % 3 else WHITE, a * (1 - ph) * 0.9))
            s = 12 * (1 - ph) + 4
            p.drawRoundedRect(QRectF(x - s / 2, y - s / 2, s, s), 3, 3)
        p.restore()

    def _badge(self, p: QPainter, t: float, a: float, colour: QColor, glyph: str) -> None:
        p.save()
        p.setOpacity(a)
        pulse = 0.5 + 0.5 * math.sin(t * 4.0)
        c = BADGE_POS
        p.setPen(QPen(_alpha(colour, 0.45 * (1 - pulse)), 8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        rr = 56 + 22 * pulse
        p.drawEllipse(c, rr, rr)
        p.setPen(QPen(WHITE, 6))
        p.setBrush(colour)
        p.drawEllipse(c, 50, 50)
        self._glyph(p, c, glyph, WHITE, 1.0)
        p.restore()

    def _glyph(self, p: QPainter, c: QPointF, glyph: str, colour: QColor, size: float) -> None:
        """'!' or '?' drawn as shapes, so they never depend on installed fonts."""
        p.save()
        p.translate(c)
        p.scale(size, size)
        pen = QPen(colour, 11)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if glyph == "!":
            p.drawLine(QPointF(0, -26), QPointF(0, 6))
        else:
            path = QPainterPath(QPointF(-15, -14))
            path.arcTo(QRectF(-15, -30, 30, 30), 180, -230)
            path.quadTo(QPointF(0, -6), QPointF(0, 6))
            p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawEllipse(QPointF(0, 23), 6.5, 6.5)
        p.restore()

    def _completed(self, p: QPainter, t: float, a: float) -> None:
        p.save()
        p.setOpacity(a)
        c = BADGE_POS
        pop = 1.0 + 0.08 * math.sin(t * 5.0)
        p.translate(c)
        p.scale(pop, pop)
        p.setPen(QPen(WHITE, 6))
        p.setBrush(GREEN)
        p.drawEllipse(QPointF(0, 0), 50, 50)
        tick = QPainterPath(QPointF(-22, 2))
        tick.lineTo(QPointF(-6, 18))
        tick.lineTo(QPointF(24, -16))
        pen = QPen(WHITE, 11)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(tick)
        p.restore()
        # sparkles around the robot
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        spots = ((180, 300), (850, 420), (120, 620), (900, 700), (300, 110), (700, 900), (260, 860))
        for i, (x, y) in enumerate(spots):
            tw = max(0.0, math.sin(t * 3.2 + i * 1.9))
            if tw <= 0.02:
                continue
            s = 26 * tw
            star = QPainterPath(QPointF(x, y - s))
            star.quadTo(QPointF(x, y), QPointF(x + s, y))
            star.quadTo(QPointF(x, y), QPointF(x, y + s))
            star.quadTo(QPointF(x, y), QPointF(x - s, y))
            star.quadTo(QPointF(x, y), QPointF(x, y - s))
            p.setBrush(_alpha(WHITE if i % 2 else CYAN_SOFT, a * tw))
            p.drawPath(star)
        p.restore()

    def _question_marks(self, p: QPainter, t: float, a: float) -> None:
        for i in range(2):
            ph = (t * 0.45 + i * 0.5) % 1.0
            self._glyph(p, QPointF(262 - i * 62, 150 - 80 * ph), "?",
                        _alpha(CYAN_SOFT, a * math.sin(ph * math.pi)), 1.15 - 0.3 * i)

    def _paused(self, p: QPainter, t: float, a: float) -> None:
        p.save()
        p.setOpacity(a)
        c = BADGE_POS
        p.setPen(QPen(WHITE, 6))
        p.setBrush(QColor(80, 110, 140))
        p.drawEllipse(c, 50, 50)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(WHITE)
        p.drawRoundedRect(QRectF(c.x() - 20, c.y() - 22, 13, 44), 4, 4)
        p.drawRoundedRect(QRectF(c.x() + 7, c.y() - 22, 13, 44), 4, 4)
        p.restore()
