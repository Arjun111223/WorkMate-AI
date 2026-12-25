"""Loads the cut-out rig produced by tools/build_mascot_assets.py.

All geometry is expressed in the pixel coordinates of the original artwork
(1024 x 1536).  Sprites are pre-scaled once for the current display size so
each frame is drawn close to 1:1, which keeps the character crisp and cheap
to render.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap

log = logging.getLogger(__name__)

REQUIRED_PARTS = (
    "head", "torso", "seg1", "seg2", "seg3", "seg4", "seg5",
    "arm_l", "arm_l_front", "hand_l", "arm_r", "arm_r_front", "hand_r",
    "eye_l", "eye_r", "pupil_l", "pupil_r", "brow_l", "brow_r", "mouth",
)


class RigError(RuntimeError):
    pass


@dataclass
class Part:
    name: str
    image: QImage
    rect: QRectF                      # placement in artwork coordinates
    pixmap: QPixmap | None = None     # pre-scaled for the current display


class MascotRig:
    def __init__(self, rig_file: Path):
        self.rig_file = Path(rig_file)
        if not self.rig_file.exists():
            raise RigError(f"Rig file not found: {self.rig_file}. Run tools/build_mascot_assets.py")
        data = json.loads(self.rig_file.read_text(encoding="utf-8"))
        base = self.rig_file.parent
        self.size = tuple(data["size"])
        self.parts: dict[str, Part] = {}
        for name, info in data["parts"].items():
            img = QImage(str(base / info["file"]))
            if img.isNull():
                raise RigError(f"Cannot load sprite {info['file']}")
            img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            x, y = info["offset"]
            self.parts[name] = Part(name, img, QRectF(x, y, img.width(), img.height()))
        missing = [p for p in REQUIRED_PARTS if p not in self.parts]
        if missing:
            raise RigError(f"Rig is missing parts: {', '.join(missing)}")
        self.joints = {k: QPointF(*v) for k, v in data["joints"].items()}
        self.pivots = {k: QPointF(*v) for k, v in data["pivots"].items()}
        self.segments: list[str] = data["segments"]
        self.segment_joints: list[str] = data["segment_joints"]
        self.features = data["features"]
        self.ground_y = float(data.get("ground_y", 1428))
        self._scale = 0.0
        self._dpr = 0.0

    # geometry helpers --------------------------------------------------------
    def feature_point(self, name: str, key: str = "center") -> QPointF:
        v = self.features[name][key]
        return QPointF(v[0], v[1])

    # display preparation -----------------------------------------------------
    def prepare(self, scale: float, dpr: float = 1.0) -> None:
        """Pre-scale every sprite for `scale` (screen px per artwork px)."""
        if abs(scale - self._scale) < 1e-6 and abs(dpr - self._dpr) < 1e-6:
            return
        self._scale, self._dpr = scale, dpr
        f = scale * dpr
        for part in self.parts.values():
            w = max(1, round(part.image.width() * f))
            h = max(1, round(part.image.height() * f))
            scaled = part.image.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
            part.pixmap = QPixmap.fromImage(scaled)
        log.debug("Rig prepared at scale %.3f (dpr %.2f)", scale, dpr)

    def draw(self, painter: QPainter, name: str) -> None:
        part = self.parts[name]
        if part.pixmap is None:
            painter.drawImage(part.rect, part.image)
        else:
            painter.drawPixmap(part.rect, part.pixmap, QRectF(part.pixmap.rect()))
