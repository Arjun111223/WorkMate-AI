"""Render the robot through one request as a transparent sprite sheet (for animated SVG cards).

Frames are laid out in a grid, left to right, top to bottom.
Run:  python tools/render_sprite.py out.webp [--height 240] [--fps 8] [--cols 12]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402

from workmate.character import Animator, CharacterRenderer, MascotRig  # noqa: E402
from workmate.character.renderer import RIG_BOUNDS  # noqa: E402
from workmate.core.states import AgentState as S  # noqa: E402
from workmate.paths import RIG_FILE  # noqa: E402

# state, seconds: one request from start to finish (12 s loop)
TIMELINE = [(S.IDLE, 1.5), (S.LISTENING, 2.0), (S.THINKING, 1.5), (S.PLANNING, 1.5), (S.WORKING, 2.5),
            (S.WAITING_APPROVAL, 1.5), (S.COMPLETED, 1.5)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--height", type=int, default=200)
    ap.add_argument("--fps", type=int, default=8)
    ap.add_argument("--cols", type=int, default=12)
    args = ap.parse_args()

    app = QGuiApplication(sys.argv)  # noqa: F841
    scale = args.height / RIG_BOUNDS.height()
    rig = MascotRig(RIG_FILE)
    rig.prepare(scale)
    renderer = CharacterRenderer(rig)
    anim = Animator(seed=3)
    fw, fh = int(RIG_BOUNDS.width() * scale), args.height
    sub = 6                                        # physics steps per frame
    frames = []
    for state, secs in TIMELINE:
        anim.set_state(state)
        for _ in range(round(secs * args.fps)):
            pose = None
            for _ in range(sub):
                pose = anim.update(1 / (args.fps * sub))
            img = QImage(fw, fh, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.scale(scale, scale)
            p.translate(-RIG_BOUNDS.left(), -RIG_BOUNDS.top())
            renderer.paint(p, pose)
            p.end()
            img = img.convertToFormat(QImage.Format.Format_RGBA8888)
            frames.append(Image.frombuffer("RGBA", (fw, fh), bytes(img.constBits()), "raw", "RGBA", 0, 1).copy())

    cols = args.cols
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGBA", (cols * fw, rows * fh), (0, 0, 0, 0))
    for i, fr in enumerate(frames):
        sheet.paste(fr, ((i % cols) * fw, (i // cols) * fh))
    sheet.save(args.out, quality=62, alpha_quality=70, method=6)
    meta = {"frames": len(frames), "cols": cols, "w": fw, "h": fh, "fps": args.fps,
            "states": [(s.name, secs) for s, secs in TIMELINE]}
    Path(args.out).with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
    print(f"Saved {args.out}: {len(frames)} frames of {fw}x{fh}, {Path(args.out).stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
