"""Build the animation rig for the WorkMate mascot from the original artwork.

The original illustration (assets/mascot/workmate_original.jpg) is the single
source of truth for the character.  This script does NOT redraw or regenerate
the robot; it only separates the original pixels into layered parts so they
can be moved independently:

    head (with a clean face plate), eyes, pupils, eyebrows, mouth,
    chest, five body segments, two arms, two hands.

Outputs:
    assets/mascot/parts/*.png   RGBA sprites at original resolution
    assets/mascot/rig.json      offsets, pivots, joints and feature geometry
    assets/mascot/workmate_cutout.png   full robot with transparent background
    assets/mascot/icon.png      head icon used for the tray / window icon

Run:  python tools/build_mascot_assets.py [--debug]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "assets" / "mascot" / "workmate_original.jpg"
OUT_DIR = ROOT / "assets" / "mascot" / "parts"
RIG_PATH = ROOT / "assets" / "mascot" / "rig.json"

# --- hand-measured anatomy of the original artwork (1024 x 1536 pixels) ---------
HEAD_ELLIPSE = (501, 276, 232, 206)          # cx, cy, rx, ry (generous, includes rim glow)
HEAD_BOTTOM = 474                            # head pixels end above this row
TORSO_SHAPE = (509, 604, 172, 140, 2.6)       # cx, cy, rx, ry, superellipse power
NECK_BAND = (450, 570, 460, 500)             # x0, x1, y0, y1 – gap pixels under the head
SEGMENT_CUTS = [736, 940, 1105, 1233, 1336, 1410]   # torso/seg1 ... seg5 bottom
SEGMENT_HALF_WIDTH = 132
CENTRE_X = 510
SHADOW_ROW = 1410                            # the ground shadow starts below this row

# joints (glowing white dots) in original pixel coordinates
JOINTS = {
    "neck": (510, 479),
    "j0": (510, 735),
    "j1": (512, 940),
    "j2": (512, 1105),
    "j3": (512, 1233),
    "j4": (512, 1336),
}
SHOULDER_L = (345, 605)
SHOULDER_R = (675, 605)
WRIST_L = (175, 912)
WRIST_R = (2 * CENTRE_X - 175, 912)

# approximate feature locations (refined automatically below)
EYE_GUESS = {"eye_l": (412, 275), "eye_r": (572, 262)}
BROW_BOX = {"brow_l": (376, 198, 456, 236), "brow_r": (520, 180, 590, 232)}
MOUTH_BOX = (405, 318, 610, 405)

LABELS = ["head", "torso", "seg1", "seg2", "seg3", "seg4", "seg5",
          "arm_l", "hand_l", "arm_r", "hand_r", "arm_l_front", "arm_r_front"]
# The second arm coil overlaps the chest edge *in front* of it, while the top
# coil sits *behind* it.  Pixels in this corner region belong to the arm's
# front layer (same rigid transform as the arm, drawn above the chest).
FRONT_COIL = (341, 684, 38, 45)  # ellipse around the coil end (left; mirrored on the right)


def ellipse_inside(xx, yy, e):
    cx, cy, rx, ry = e
    return ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1.0


def superellipse_inside(xx, yy, e):
    cx, cy, rx, ry, p = e
    return np.abs((xx - cx) / rx) ** p + np.abs((yy - cy) / ry) ** p <= 1.0


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def complete_torso(rgb, alpha, labels):
    """Chest sprite including the edge hidden behind the front arm coils.

    The hidden pixels are inpainted from the surrounding shell so that no hole
    appears when an arm swings away from the body.
    """
    h, w = labels.shape
    yy, xx = np.mgrid[0:h, 0:w]
    shape = superellipse_inside(xx, yy, TORSO_SHAPE) & (yy >= HEAD_BOTTOM) & (yy < SEGMENT_CUTS[0])
    own = part_mask(labels, alpha, 1)
    hidden = shape & ~own & (labels != 0)
    base = rgb.copy()
    base[~(own | hidden)] = (14, 34, 52)           # dark shell tone instead of white background
    filled = cv2.inpaint(base, hidden.astype(np.uint8) * 255, 9, cv2.INPAINT_TELEA)
    mask = own | hidden
    a = np.where(own, alpha, 0.0)
    a[hidden] = 1.0
    x0, y0, x1, y1 = crop_box(mask)
    return mask, a[y0:y1, x0:x1], decontaminate(filled, np.where(mask, a, 1.0)), (x0, y0, x1, y1)


SEAM_OVERLAP = 4   # px each part extends into its neighbours (hides anti-aliasing seams)


def part_mask(labels: np.ndarray, alpha: np.ndarray, idx: int) -> np.ndarray:
    """Pixels of one part, grown slightly into neighbouring parts.

    Neighbouring sprites are scaled independently, so a hard cut would leave a
    faint see-through seam.  A small overlap of identical original pixels is
    invisible at rest and closes the seam during movement.
    """
    m = (labels == idx).astype(np.uint8)
    k = 2 * SEAM_OVERLAP + 1
    grown = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool)
    return grown & (labels >= 0) & (alpha > 0)


def extract_alpha(rgb: np.ndarray) -> np.ndarray:
    """Alpha matte: white background connected to the border becomes transparent.

    Interior white details (eye whites, glowing mouth, joint dots) stay opaque
    because they are not connected to the outer background.
    """
    h, w, _ = rgb.shape
    dist = 255.0 - rgb.min(axis=2).astype(np.float32)      # distance from white
    cand = (dist < 30).astype(np.uint8)
    _, lab = cv2.connectedComponents(cand, connectivity=4)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    border = border[border > 0]
    bg = np.isin(lab, border)
    band = cv2.dilate(bg.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    alpha = np.ones((h, w), np.float32)
    soft = smoothstep(8.0, 75.0, dist)
    alpha[band] = soft[band]
    alpha[SHADOW_ROW:, :] = 0.0
    # the soft floor shadow begins just above the tail tip: keep only the tail there
    xs = np.arange(w)
    alpha[SHADOW_ROW - 14:SHADOW_ROW, np.abs(xs - CENTRE_X) > 45] = 0.0
    return alpha


def decontaminate(rgb: np.ndarray, alpha: np.ndarray, bg=255.0) -> np.ndarray:
    """Remove the white background colour mixed into semi-transparent edges."""
    a = alpha[..., None]
    out = rgb.astype(np.float32).copy()
    m = (alpha > 0.02) & (alpha < 0.999)
    out[m] = ((rgb[m].astype(np.float32) - (1 - a[m]) * bg) / a[m])
    return np.clip(out, 0, 255)


def label_map(alpha: np.ndarray) -> np.ndarray:
    h, w = alpha.shape
    yy, xx = np.mgrid[0:h, 0:w]
    lab = np.full((h, w), -1, np.int16)
    fg = alpha > 0.0
    head = fg & ellipse_inside(xx, yy, HEAD_ELLIPSE) & (yy < HEAD_BOTTOM)
    lab[head] = 0
    x0, x1, y0, y1 = NECK_BAND
    mxx = 2 * CENTRE_X - xx
    front = ((xx < CENTRE_X) & ellipse_inside(xx, yy, FRONT_COIL)) | \
            ((xx >= CENTRE_X) & ellipse_inside(mxx, yy, FRONT_COIL))
    torso = fg & (lab < 0) & ~front & (yy < SEGMENT_CUTS[0]) & (
        superellipse_inside(xx, yy, TORSO_SHAPE)
        | ((xx >= x0) & (xx < x1) & (yy >= y0) & (yy < y1)))
    lab[torso] = 1
    centre = np.abs(xx - CENTRE_X) < SEGMENT_HALF_WIDTH
    for i in range(5):
        seg = fg & (lab < 0) & centre & (yy >= SEGMENT_CUTS[i]) & (yy < SEGMENT_CUTS[i + 1])
        lab[seg] = 2 + i
    rest = fg & (lab < 0)
    left = rest & (xx < CENTRE_X)
    right = rest & (xx >= CENTRE_X)
    # wrist cut: hand = below a slanted line through the wrist (mirrored on the right)
    mx = 2 * CENTRE_X - xx
    hand_l = left & (yy > 900 + (xx - 60) * 0.175)
    hand_r = right & (yy > 900 + (mx - 60) * 0.175)
    lab[left & ~hand_l] = 7
    lab[hand_l] = 8
    lab[right & ~hand_r] = 9
    lab[hand_r] = 10
    lab[(lab == 7) & front] = 11
    lab[(lab == 9) & front] = 12
    # drop stray glow specks: keep each part's main body plus a thin soft edge
    for i in range(len(LABELS)):
        m = (lab == i)
        solid = (m & (alpha > 0.35)).astype(np.uint8)
        n, cc, stats, _ = cv2.connectedComponentsWithStats(solid, connectivity=8)
        if n <= 1:
            continue
        sizes = stats[1:, cv2.CC_STAT_AREA]
        keep = np.isin(cc, 1 + np.nonzero(sizes >= max(400, 0.02 * sizes.max()))[0])
        keep = cv2.dilate(keep.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
        lab[m & ~keep] = -1
    return lab


def save_rgba(path: Path, rgb: np.ndarray, alpha: np.ndarray):
    rgba = np.dstack([np.clip(rgb, 0, 255), np.clip(alpha * 255, 0, 255)]).astype(np.uint8)
    cv2.imwrite(str(path), cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))


def crop_box(mask: np.ndarray, pad: int = 2):
    ys, xs = np.nonzero(mask)
    h, w = mask.shape
    return (max(int(xs.min()) - pad, 0), max(int(ys.min()) - pad, 0),
            min(int(xs.max()) + pad + 1, w), min(int(ys.max()) + pad + 1, h))


def feature_alpha_light(orig, clean):
    """Alpha of a white/glowing feature drawn over the clean face."""
    o = orig.astype(np.float32)
    c = clean.astype(np.float32)
    a = ((o - c) / np.maximum(255.0 - c, 1.0)).mean(axis=2)
    return np.clip(a, 0.0, 1.0)


def feature_alpha_dark(orig, clean):
    o = orig.astype(np.float32).mean(axis=2)
    c = clean.astype(np.float32).mean(axis=2)
    a = (c - o) / np.maximum(c - 12.0, 1.0)
    return np.clip(a * 1.15, 0.0, 1.0)


def unmix(orig, clean, a):
    o = orig.astype(np.float32)
    c = clean.astype(np.float32)
    aa = np.maximum(a, 1e-3)[..., None]
    return np.clip((o - (1 - aa) * c) / aa, 0, 255)


def measure_eye(rgb, guess):
    gx, gy = guess
    r = 56
    sub = rgb[gy - r:gy + r, gx - r:gx + r].astype(np.int32)
    yy, xx = np.mgrid[-r:r, -r:r]
    disk = xx ** 2 + yy ** 2 < r * r
    white = ((sub.min(axis=2) > 215) & disk).astype(np.uint8)
    n, lab, stats, cents = cv2.connectedComponentsWithStats(white)
    k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    blob = (lab == k).astype(np.uint8)
    contours, _ = cv2.findContours(blob, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    (cx, cy), radius = cv2.minEnclosingCircle(max(contours, key=cv2.contourArea))
    inside = (xx - (cx - r)) ** 2 + (yy - (cy - r)) ** 2 < (radius - 2) ** 2
    dark = (sub.max(axis=2) < 90) & inside
    ys, xs = np.nonzero(dark)
    px, py = (xs.min() + xs.max()) / 2.0, (ys.min() + ys.max()) / 2.0   # highlight biases the mean
    pr = ((xs.max() - xs.min()) + (ys.max() - ys.min())) / 4.0
    return {
        "center": [float(gx - r + cx), float(gy - r + cy)],
        "radius": float(radius),
        "pupil_center": [float(gx - r + px), float(gy - r + py)],
        "pupil_radius": float(pr + 1.5),
    }


def build(debug: bool = False):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    bgr = cv2.imread(str(SRC), cv2.IMREAD_COLOR)
    if bgr is None:
        raise SystemExit(f"Cannot read {SRC}")
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w, _ = rgb.shape

    alpha = extract_alpha(rgb)
    colour = decontaminate(rgb, alpha)
    labels = label_map(alpha)

    # ---------------------------------------------------------------- face work
    eyes = {k: measure_eye(rgb, g) for k, g in EYE_GUESS.items()}

    feature_mask = np.zeros((h, w), np.uint8)
    for e in eyes.values():
        cx, cy = e["center"]
        cv2.circle(feature_mask, (round(cx), round(cy)), round(e["radius"] + 17), 255, -1)
    brow_masks = {}
    for k, (x0, y0, x1, y1) in BROW_BOX.items():
        m = np.zeros((h, w), np.uint8)
        sub = rgb[y0:y1, x0:x1].astype(np.int32)
        m[y0:y1, x0:x1] = (sub.max(axis=2) < 110).astype(np.uint8) * 255
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        brow_masks[k] = m
        feature_mask |= cv2.dilate(m, np.ones((15, 15), np.uint8))
    x0, y0, x1, y1 = MOUTH_BOX
    mouth_m = np.zeros((h, w), np.uint8)
    sub = rgb[y0:y1, x0:x1].astype(np.int32)
    mouth_m[y0:y1, x0:x1] = (sub[..., 0] > 70).astype(np.uint8) * 255   # face red channel is low
    mouth_m = cv2.morphologyEx(mouth_m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    feature_mask |= cv2.dilate(mouth_m, np.ones((19, 19), np.uint8))

    clean = cv2.inpaint(rgb, feature_mask, 11, cv2.INPAINT_TELEA)
    clean = cv2.GaussianBlur(clean, (0, 0), 2.0) * (feature_mask[..., None] > 0) + \
        clean * (feature_mask[..., None] == 0)
    clean = clean.astype(np.uint8)

    rig = {
        "source": SRC.name,
        "size": [w, h],
        "parts": {},
        "joints": {k: list(v) for k, v in JOINTS.items()},
        "pivots": {
            "head": [508, 470],
            "torso": [509, 610],
            "arm_l": list(SHOULDER_L), "arm_r": list(SHOULDER_R),
            "hand_l": list(WRIST_L), "hand_r": list(WRIST_R),
        },
        "segments": ["seg1", "seg2", "seg3", "seg4", "seg5"],
        "segment_joints": ["j0", "j1", "j2", "j3", "j4"],
        "features": {},
        "ground_y": 1428,
    }

    # ------------------------------------------------------------ body parts
    head_colour = colour.copy()
    fm = feature_mask > 0
    head_colour[fm] = clean[fm]
    for idx, name in enumerate(LABELS):
        m = part_mask(labels, alpha, idx)
        x0, y0, x1, y1 = crop_box(m)
        a = np.where(m, alpha, 0.0)[y0:y1, x0:x1]
        src = head_colour if name == "head" else colour
        if name == "torso":
            m, a, src, (x0, y0, x1, y1) = complete_torso(rgb, alpha, labels)
        save_rgba(OUT_DIR / f"{name}.png", src[y0:y1, x0:x1], a)
        rig["parts"][name] = {"file": f"parts/{name}.png", "offset": [x0, y0]}

    # ---------------------------------------------------------- face features
    for k, e in eyes.items():
        cx, cy = e["center"]
        r_core = e["radius"]
        R = int(r_core + 18)
        bx0, by0 = int(cx) - R, int(cy) - R
        bx1, by1 = int(cx) + R + 1, int(cy) + R + 1
        o = rgb[by0:by1, bx0:bx1]
        c = clean[by0:by1, bx0:bx1]
        yy, xx = np.mgrid[by0:by1, bx0:bx1]
        d = np.hypot(xx - cx, yy - cy)
        # sclera without the pupil (pupil is a separate, movable sprite)
        pcx, pcy = e["pupil_center"]
        pmask = (np.hypot(xx - pcx, yy - pcy) < e["pupil_radius"] + 4).astype(np.uint8) * 255
        sclera = cv2.inpaint(o, pmask, 7, cv2.INPAINT_TELEA)
        inner = d <= r_core - 1.0
        light = feature_alpha_light(o, c)
        a = np.where(inner, 1.0, np.where(d < R, light, 0.0))
        a = np.where(a < 0.03, 0.0, a)
        col = np.where(inner[..., None], sclera.astype(np.float32), unmix(o, c, a))
        save_rgba(OUT_DIR / f"{k}.png", col, a)
        # pupil sprite (black iris + highlight), antialiased disc
        pr = e["pupil_radius"]
        P = int(pr + 3)
        qx0, qy0 = int(pcx) - P, int(pcy) - P
        qy, qx = np.mgrid[qy0:qy0 + 2 * P + 1, qx0:qx0 + 2 * P + 1]
        pd = np.hypot(qx - pcx, qy - pcy)
        pa = np.clip(pr - pd + 0.5, 0.0, 1.0)
        save_rgba(OUT_DIR / f"pupil_{k[-1]}.png", rgb[qy0:qy0 + 2 * P + 1, qx0:qx0 + 2 * P + 1], pa)
        rig["parts"][k] = {"file": f"parts/{k}.png", "offset": [bx0, by0]}
        rig["parts"][f"pupil_{k[-1]}"] = {"file": f"parts/pupil_{k[-1]}.png", "offset": [qx0, qy0]}
        rig["features"][k] = e

    for k, m in brow_masks.items():
        region = cv2.dilate(m, np.ones((11, 11), np.uint8)) > 0
        x0, y0, x1, y1 = crop_box(region)
        o = rgb[y0:y1, x0:x1]
        c = clean[y0:y1, x0:x1]
        a = np.where(region[y0:y1, x0:x1], feature_alpha_dark(o, c), 0.0)
        a = np.where(a < 0.04, 0.0, a)
        save_rgba(OUT_DIR / f"{k}.png", unmix(o, c, a), a)
        ys, xs = np.nonzero(m)
        rig["parts"][k] = {"file": f"parts/{k}.png", "offset": [x0, y0]}
        rig["features"][k] = {"center": [float(xs.mean()), float(ys.mean())]}

    region = cv2.dilate(mouth_m, np.ones((25, 25), np.uint8)) > 0
    x0, y0, x1, y1 = crop_box(region)
    o = rgb[y0:y1, x0:x1]
    c = clean[y0:y1, x0:x1]
    a = np.where(region[y0:y1, x0:x1], feature_alpha_light(o, c), 0.0)
    a = np.where(a < 0.03, 0.0, np.clip(a * 1.05, 0, 1))
    save_rgba(OUT_DIR / "mouth.png", unmix(o, c, a), a)
    ys, xs = np.nonzero(mouth_m)
    rig["parts"]["mouth"] = {"file": "parts/mouth.png", "offset": [x0, y0]}
    rig["features"]["mouth"] = {
        "center": [float(xs.mean()), float(ys.mean())],
        "left": [float(xs.min()), float(ys[xs == xs.min()].mean())],
        "right": [float(xs.max()), float(ys[xs == xs.max()].mean())],
        "bottom": float(ys.max()),
        "thickness": 22.0,
    }

    # ------------------------------------------------------------- extras
    full_a = alpha.copy()
    x0, y0, x1, y1 = crop_box(full_a > 0)
    save_rgba(ROOT / "assets" / "mascot" / "workmate_cutout.png", colour[y0:y1, x0:x1], full_a[y0:y1, x0:x1])
    hx0, hy0, hx1, hy1 = 270, 72, 734, 480
    side = max(hx1 - hx0, hy1 - hy0)
    icon_rgb = np.zeros((side, side, 3), np.float32)
    icon_a = np.zeros((side, side), np.float32)
    ox = (side - (hx1 - hx0)) // 2
    oy = (side - (hy1 - hy0)) // 2
    hm = (labels == 0)[hy0:hy1, hx0:hx1]
    icon_rgb[oy:oy + hy1 - hy0, ox:ox + hx1 - hx0] = colour[hy0:hy1, hx0:hx1]
    icon_a[oy:oy + hy1 - hy0, ox:ox + hx1 - hx0] = np.where(hm, alpha[hy0:hy1, hx0:hx1], 0)
    icon = np.dstack([icon_rgb, icon_a * 255]).astype(np.uint8)
    icon = cv2.resize(icon, (256, 256), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(ROOT / "assets" / "mascot" / "icon.png"), cv2.cvtColor(icon, cv2.COLOR_RGBA2BGRA))

    RIG_PATH.write_text(json.dumps(rig, indent=2), encoding="utf-8")
    print(f"Rig written: {RIG_PATH}")
    print(json.dumps(rig["features"], indent=2))

    if debug:
        palette = np.array([[255, 80, 80], [80, 255, 80], [80, 80, 255], [255, 255, 80], [255, 80, 255],
                            [80, 255, 255], [255, 160, 60], [160, 60, 255], [60, 160, 120],
                            [200, 200, 200], [120, 60, 30], [255, 0, 128], [0, 128, 255]], np.float32)
        dbg = rgb.astype(np.float32).copy()
        for i in range(len(LABELS)):
            m = labels == i
            dbg[m] = dbg[m] * 0.5 + palette[i] * 0.5
        cv2.imwrite(str(ROOT / "assets" / "mascot" / "debug_labels.png"),
                    cv2.cvtColor(dbg.astype(np.uint8), cv2.COLOR_RGB2BGR))
        cv2.imwrite(str(ROOT / "assets" / "mascot" / "debug_clean_face.png"),
                    cv2.cvtColor(clean[60:480, 260:740], cv2.COLOR_RGB2BGR))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--debug", action="store_true", help="also write label / clean-face debug images")
    build(ap.parse_args().debug)
