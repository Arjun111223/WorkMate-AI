"""Render the animated robot walking through one request, for the README and portfolio.

Run:  python tools/render_gif.py [out.gif|out.webp] [--theme dark|light] [--scale 0.2]
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPen  # noqa: E402

from workmate.character import Animator, CharacterRenderer, MascotRig  # noqa: E402
from workmate.character.renderer import RIG_BOUNDS  # noqa: E402
from workmate.core.states import AgentState as S  # noqa: E402
from workmate.paths import RIG_FILE  # noqa: E402

FPS = 16
THEMES = {"dark": dict(bg=QColor(6, 12, 22), ink=QColor(236, 244, 252), dim=QColor(140, 160, 184)),
          "light": dict(bg=QColor(240, 245, 251), ink=QColor(11, 27, 46), dim=QColor(84, 104, 128))}
ACCENT = {S.IDLE: QColor(34, 211, 238), S.LISTENING: QColor(56, 189, 248), S.THINKING: QColor(167, 139, 250),
          S.PLANNING: QColor(129, 140, 248), S.WORKING: QColor(34, 211, 238), S.WAITING_APPROVAL: QColor(251, 191, 36),
          S.COMPLETED: QColor(52, 211, 153)}
# one request, start to finish: (state, seconds, title, line, pointer path for the eyes)
SCRIPT = [
    (S.IDLE, 2.8, "Ready", "Click me to talk · double-click to chat",
     lambda t: (0.5 + 0.45 * math.sin(t * 2.2), 0.4)),
    (S.LISTENING, 2.6, "Listening…", "“Find my budget plan and open it”", None),
    (S.THINKING, 2.2, "Thinking…", "Understanding what you want", None),
    (S.PLANNING, 2.0, "Planning", "search_computer  →  open_path", None),
    (S.WORKING, 2.8, "Working", "Searching every drive, shallow folders first…", None),
    (S.WAITING_APPROVAL, 2.2, "Needs your OK", "Deleting, sending and paying always ask first", None),
    (S.COMPLETED, 3.0, "Done!", "“Budget Plan Final.xlsx is open.”", None),
]


def to_pil(img: QImage) -> Image.Image:
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    return Image.frombuffer("RGBA", (img.width(), img.height()), bytes(img.constBits()), "raw", "RGBA", 0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default=str(ROOT / "docs" / "workmate.gif"))
    ap.add_argument("--theme", choices=THEMES, default="dark")
    ap.add_argument("--scale", type=float, default=0.2)
    args = ap.parse_args()
    th = THEMES[args.theme]

    app = QGuiApplication(sys.argv)  # noqa: F841
    rig = MascotRig(RIG_FILE)
    rig.prepare(args.scale)
    renderer = CharacterRenderer(rig)
    anim = Animator(seed=3)
    rw, rh = int(RIG_BOUNDS.width() * args.scale), int(RIG_BOUNDS.height() * args.scale)
    W, H = int(rw * 2.5), rh + 24
    title_f = QFont("Segoe UI")
    title_f.setPixelSize(max(18, rh // 9))
    title_f.setBold(True)
    line_f = QFont("Segoe UI")
    line_f.setPixelSize(max(12, rh // 20))
    step_f = QFont("Segoe UI")
    step_f.setPixelSize(max(10, rh // 26))
    text_x = rw + 28

    frames = []
    for n, (state, secs, title, line, pointer) in enumerate(SCRIPT):
        anim.set_state(state)
        anim.set_pointer(None)
        acc = ACCENT[state]
        for i in range(int(secs * FPS)):
            if pointer:
                anim.set_pointer(*pointer(i / FPS))
            pose = None
            for _ in range(3):                      # simulate at 48 Hz, keep every 3rd frame
                pose = anim.update(1 / 48)
            fade = min(1.0, i / 5)
            img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(th["bg"])
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            p.save()
            p.translate(8, 12)
            p.scale(args.scale, args.scale)
            p.translate(-RIG_BOUNDS.left(), -RIG_BOUNDS.top())
            renderer.paint(p, pose)
            p.restore()
            # progress dots: one per state
            for k in range(len(SCRIPT)):
                c = QColor(ACCENT[SCRIPT[k][0]]) if k <= n else QColor(th["dim"])
                c.setAlpha(255 if k <= n else 90)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawEllipse(QRectF(text_x + k * 16, H * 0.28, 9, 9))
            p.setFont(step_f)
            p.setPen(th["dim"])
            p.drawText(QRectF(text_x, H * 0.28 + 14, W - text_x - 12, 20), Qt.AlignmentFlag.AlignLeft,
                       f"STEP {n + 1} OF {len(SCRIPT)}")
            c = QColor(acc)
            c.setAlphaF(fade)
            p.setFont(title_f)
            p.setPen(c)
            p.drawText(QRectF(text_x, H * 0.38, W - text_x - 12, title_f.pixelSize() * 1.5),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
            c = QColor(th["ink"])
            c.setAlphaF(fade)
            p.setFont(line_f)
            p.setPen(c)
            p.drawText(QRectF(text_x, H * 0.38 + title_f.pixelSize() * 1.6, W - text_x - 12, H * 0.3),
                       Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, line)
            p.setPen(QPen(QColor(th["dim"]), 1))
            p.setFont(step_f)
            p.drawText(QRectF(text_x, H - 30, W - text_x - 12, 20), Qt.AlignmentFlag.AlignLeft,
                       "WorkMate AI · character designed by Arjun Chambarge")
            p.end()
            frames.append(to_pil(img).convert("RGB"))

    out_path = Path(args.out)
    if out_path.suffix.lower() == ".webp":
        frames[0].save(out_path, save_all=True, append_images=frames[1:], duration=int(1000 / FPS), loop=0,
                       quality=80, method=6)
    else:
        # palette from a strip of frames across every state, so each accent colour survives
        picks = frames[::max(1, len(frames) // 14)]
        strip = Image.new("RGB", (picks[0].width, picks[0].height * len(picks)))
        for k, f in enumerate(picks):
            strip.paste(f, (0, k * f.height))
        pal = strip.quantize(colors=192, method=Image.Quantize.MEDIANCUT)
        out = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
        out[0].save(out_path, save_all=True, append_images=out[1:], duration=int(1000 / FPS), loop=0, optimize=True)
    print(f"Saved {out_path}: {len(frames)} frames, {W}x{H}, {out_path.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
