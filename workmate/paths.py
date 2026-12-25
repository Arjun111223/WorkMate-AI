"""Filesystem locations used by the application."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
MASCOT_DIR = ASSETS / "mascot"
RIG_FILE = MASCOT_DIR / "rig.json"
ICON_FILE = MASCOT_DIR / "icon.png"
CUTOUT_FILE = MASCOT_DIR / "workmate_cutout.png"
DATA_DIR = ROOT / "data"
LOG_DIR = ROOT / "logs"
SETTINGS_FILE = DATA_DIR / "settings.json"
DATABASE_FILE = DATA_DIR / "workmate.db"
LOCK_FILE = DATA_DIR / "workmate.lock"


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
