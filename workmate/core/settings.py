"""User interface settings persisted as JSON."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

log = logging.getLogger(__name__)

SIZE_PRESETS = {"small": 0.17, "medium": 0.22, "large": 0.28}


@dataclass
class Settings:
    always_on_top: bool = True
    character_size: str = "medium"
    fps: int = 30
    show_bubble: bool = True
    eye_tracking: bool = True
    emergency_hotkey: bool = True
    position: list[int] | None = None
    path: Path | None = field(default=None, repr=False, compare=False)

    @property
    def scale(self) -> float:
        return SIZE_PRESETS.get(self.character_size, SIZE_PRESETS["medium"])

    @classmethod
    def load(cls, path: Path) -> "Settings":
        s = cls(path=path)
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                known = {f.name for f in fields(cls)} - {"path"}
                for k, v in raw.items():
                    if k in known:
                        setattr(s, k, v)
            except (OSError, ValueError) as exc:
                log.warning("Could not read settings (%s); using defaults", exc)
        s._sanitise()
        return s

    def _sanitise(self) -> None:
        if self.character_size not in SIZE_PRESETS:
            self.character_size = "medium"
        if self.fps not in (30, 45, 60):
            self.fps = 30
        if self.position is not None and (not isinstance(self.position, list) or len(self.position) != 2):
            self.position = None

    def save(self) -> None:
        if self.path is None:
            return
        data = asdict(self)
        data.pop("path", None)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError as exc:
            log.error("Could not save settings: %s", exc)
