"""Render every animation state to a contact sheet (offscreen) for review.

Run:  python tools/render_states.py [output.png] [--scale 0.3]
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter  # noqa: E402

from workmate.character import Animator, CharacterRenderer, MascotRig  # noqa: E402
from workmate.character.renderer import RIG_BOUNDS  # noqa: E402
from workmate.core.states import AgentState  # noqa: E402
from workmate.paths import RIG_FILE  # noqa: E402


def render_frame(renderer, pose, scale, bg=QColor(236, 242, 248)):
    w, h = int(RIG_BOUNDS.width() * scale), int(RIG_BOUNDS.height() * scale)
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(bg)
    p = QPainter(img)
    p.scale(scale, scale)
    p.translate(-RIG_BOUNDS.left(), -RIG_BOUNDS.top())
    renderer.paint(p, pose)
    p.end()
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default=str(Path(__file__).resolve().parents[1] / "states_preview.png"))
    ap.add_argument("--scale", type=float, default=0.3)
    ap.add_argument("--settle", type=float, default=2.6, help="seconds to animate into each state")
    args = ap.parse_args()

    app = QGuiApplication(sys.argv)  # noqa: F841
    rig = MascotRig(RIG_FILE)
    rig.prepare(args.scale)
    renderer = CharacterRenderer(rig)
    states = list(AgentState)
    frames = []
    for st in states:
        anim = Animator(seed=7)
        anim.set_state(st)
        pose = None
        steps = int(args.settle * 50)
        for _ in range(steps):
            pose = anim.update(1 / 50)
        frames.append((st.label, render_frame(renderer, pose, args.scale)))

    fw, fh = frames[0][1].width(), frames[0][1].height()
    cols = 3
    rows = (len(frames) + cols - 1) // cols
    sheet = QImage(cols * fw, rows * (fh + 30), QImage.Format.Format_ARGB32_Premultiplied)
    sheet.fill(QColor(255, 255, 255))
    p = QPainter(sheet)
    f = QFont("Segoe UI")
    f.setPixelSize(18)
    f.setBold(True)
    p.setFont(f)
    for i, (label, img) in enumerate(frames):
        x, y = (i % cols) * fw, (i // cols) * (fh + 30)
        p.drawImage(QPointF(x, y + 30), img)
        p.setPen(QColor(11, 27, 46))
        p.drawText(QRectF(x, y, fw, 30), Qt.AlignmentFlag.AlignCenter, label)
    p.end()
    sheet.save(args.out)
    print(f"Saved {args.out}")


if __name__ == "__main__":
    main()
