"""Path handling: Windows known folders and safe path normalisation."""
from __future__ import annotations

import ctypes
import os
import uuid
from pathlib import Path

KNOWN_FOLDER_IDS = {
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
    "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
}


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]


def known_folder(name: str) -> Path | None:
    key = name.strip().lower()
    if key not in KNOWN_FOLDER_IDS and key + "s" in KNOWN_FOLDER_IDS:
        key += "s"
    if key not in KNOWN_FOLDER_IDS:
        return None
    if os.name == "nt":
        try:
            u = uuid.UUID(KNOWN_FOLDER_IDS[key])
            g = _GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
            out = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0:
                p = Path(out.value)
                ctypes.windll.ole32.CoTaskMemFree(out)
                return p
        except (OSError, AttributeError):
            pass
    return Path.home() / key.capitalize()


def resolve_path(raw: str, base: Path | None = None) -> Path:
    """Expand known-folder names ("Downloads", "Documents/Reports"), ~ and env vars."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("A file or folder path is required")
    s = os.path.expandvars(os.path.expanduser(raw.strip().strip('"')))
    parts = s.replace("\\", "/").split("/")
    head = parts[0]
    kf = known_folder(head) if head and ":" not in head else None
    if kf is not None:
        p = kf.joinpath(*[x for x in parts[1:] if x])
    else:
        p = Path(s)
        if not p.is_absolute():
            p = (base or Path.cwd()) / p
    return Path(os.path.realpath(p))


def is_within(path: Path, folder: Path) -> bool:
    try:
        path = Path(os.path.realpath(path))
        folder = Path(os.path.realpath(folder))
        return os.path.commonpath([str(path).lower(), str(folder).lower()]) == str(folder).lower()
    except ValueError:
        return False


def default_output_folder() -> Path:
    return (known_folder("documents") or Path.home() / "Documents") / "WorkMate"
