"""The animated rig must reproduce the original artwork when at rest."""
import numpy as np
from PySide6.QtGui import QColor, QImage, QPainter

from workmate.character import CharacterRenderer, MascotRig
from workmate.character.animator import Pose
from workmate.core.states import AgentState
from workmate.paths import MASCOT_DIR, RIG_FILE


def rest_pose():
    return Pose(t=0.0, state=AgentState.IDLE, body_y=0.0, lift=0.5, breath=1.0, lean=0.0, head_tilt=0.0,
                arm_l=0.0, arm_r=0.0, hand_l=0.0, hand_r=0.0, tail=[0.0] * 5, glow=0.0,
                look_x=0.0, look_y=0.0, eye_open=1.0, eye_scale=1.0, brow_raise=0.0, brow_l=0.0, brow_r=0.0,
                mouth_smile=1.0, mouth_scale=1.0, mouth_wavy=0.0, mouth_flat=0.0, indicators={})


def to_array(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h = img.width(), img.height()
    buf = np.frombuffer(img.constBits(), np.uint8, count=img.bytesPerLine() * h)
    return buf.reshape(h, img.bytesPerLine())[:, : w * 3].reshape(h, w, 3).astype(np.int16)


def test_rig_has_all_parts(qapp):
    rig = MascotRig(RIG_FILE)
    assert len(rig.parts) >= 20


def test_rest_pose_matches_original(qapp):
    rig = MascotRig(RIG_FILE)          # unscaled: draws the original-resolution sprites
    w, h = rig.size
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(255, 255, 255))
    p = QPainter(img)
    CharacterRenderer(rig).paint(p, rest_pose())
    p.end()
    rendered = to_array(img)
    original = to_array(QImage(str(MASCOT_DIR / "workmate_original.jpg")))
    region = (slice(60, 1400), slice(30, 1000))         # the robot, excluding the floor shadow
    diff = np.abs(rendered[region] - original[region]).mean(axis=2)
    # the robot is reproduced from its own pixels: tiny average error, no large regions changed
    assert diff.mean() < 4.0, diff.mean()
    assert (diff > 60).mean() < 0.01, (diff > 60).mean()
