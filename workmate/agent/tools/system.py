"""Whole-computer tools: installed-app catalogue, opening apps/websites/settings, searching every drive,
window management and system information.

Shells, terminals and script hosts are never started, whatever they are called."""
from __future__ import annotations

import difflib
import json
import os
import re
import string
import subprocess
import threading
import time
from pathlib import Path

from .base import PermissionDenied, Tool, ToolError, ToolResult

S = "string"

# anything that gives a command line is refused, by name or by target
SHELL_WORDS = re.compile(r"\b(cmd|command prompt|command line|powershell|pwsh|terminal|console|bash|shell|wsl|"
                         r"prompt|regedit|registry editor|kali|ubuntu|debian|script host|mshta)\b", re.I)
SHELL_TARGETS = re.compile(r"(cmd|powershell|pwsh|wt|bash|wsl|wscript|cscript|mshta|regedit|conhost)\.exe", re.I)

_catalog: list[dict] | None = None
_catalog_lock = threading.Lock()


def _squash(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


def app_catalog(refresh: bool = False) -> list[dict]:
    """Installed apps from the Start menu (desktop and Store apps): [{"name", "id"}]."""
    global _catalog
    with _catalog_lock:
        if _catalog is None or refresh:
            try:
                out = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                     "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
                    capture_output=True, text=True, timeout=30, creationflags=0x08000000)   # fixed command, no window
                data = json.loads(out.stdout or "[]")
                if isinstance(data, dict):
                    data = [data]
                _catalog = [{"name": d["Name"], "id": d["AppID"]} for d in data if d.get("Name") and d.get("AppID")]
            except Exception:
                _catalog = []
        return _catalog


def is_shell(name: str, app_id: str = "") -> bool:
    return bool(SHELL_WORDS.search(name) or SHELL_TARGETS.search(app_id or ""))


def find_app(query: str) -> dict | None:
    """Best catalogue match for a spoken/typed app name."""
    apps = [a for a in app_catalog() if not is_shell(a["name"], a["id"])
            and not a["id"].lower().endswith((".pdf", ".hlp", ".txt", ".url", ".chm", ".html"))]
    q = query.lower().strip()
    sq = _squash(q)
    if not sq:
        return None
    for test in (lambda a: a["name"].lower() == q,
                 lambda a: _squash(a["name"]) == sq,
                 lambda a: a["name"].lower().startswith(q),
                 lambda a: sq in _squash(a["name"])):
        hits = [a for a in apps if test(a)]
        if hits:
            return min(hits, key=lambda a: len(a["name"]))
    close = difflib.get_close_matches(q, [a["name"].lower() for a in apps], n=1, cutoff=0.75)
    if close:
        return next(a for a in apps if a["name"].lower() == close[0])
    return None


def launch_catalog_app(app: dict) -> None:
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app['id']}"], close_fds=True)


# ------------------------------------------------------------------ tools
def list_apps(ctx, a):
    q = (a.get("query") or "").strip()
    apps = [x["name"] for x in app_catalog() if not is_shell(x["name"], x["id"])]
    if q:
        sq = _squash(q)
        apps = [n for n in apps if sq in _squash(n)] or difflib.get_close_matches(q, apps, n=10, cutoff=0.5)
    apps = sorted(set(apps), key=str.lower)
    return ToolResult(value=apps[:200], summary=f"{len(apps)} installed app(s)" + (f" matching “{q}”" if q else "")
                      + ": " + ", ".join(apps[:80]))


def open_url(ctx, a):
    url = a["url"].strip()
    if not re.match(r"^https?://", url, re.I):
        if re.match(r"^[\w.-]+\.[a-z]{2,}(/.*)?$", url, re.I):
            url = "https://" + url
        else:
            raise ToolError("only web addresses (http/https) can be opened")
    os.startfile(url)  # noqa: S606 - http(s) only, opens the user's default browser
    return ToolResult(value=url, summary=f"Opened {url} in your default browser")


def web_search(ctx, a):
    from urllib.parse import quote_plus
    q = a["query"].strip()
    url = f"https://www.google.com/search?q={quote_plus(q)}"
    os.startfile(url)  # noqa: S606
    return ToolResult(value=url, summary=f"Searched the web for “{q}” in your default browser")


SETTINGS = {"display": "display", "sound": "sound", "bluetooth": "bluetooth", "wifi": "network-wifi",
            "wi-fi": "network-wifi", "network": "network", "battery": "batterysaver", "power": "powersleep",
            "apps": "appsfeatures", "default apps": "defaultapps", "notifications": "notifications",
            "storage": "storagesense", "windows update": "windowsupdate", "update": "windowsupdate",
            "privacy": "privacy", "camera": "privacy-webcam", "microphone": "privacy-microphone",
            "background": "personalization-background", "personalization": "personalization",
            "mouse": "mousetouchpad", "keyboard": "keyboard", "language": "regionlanguage",
            "date": "dateandtime", "time": "dateandtime", "printers": "printers", "about": "about",
            "night light": "nightlight", "vpn": "network-vpn", "accounts": "yourinfo", "focus": "quiethours"}


def open_settings(ctx, a):
    page = (a.get("page") or "").lower().strip()
    key = SETTINGS.get(page) or next((v for k, v in SETTINGS.items() if k in page), "")
    if not key and page and re.fullmatch(r"[a-z\-]+", page):
        key = page
    os.startfile(f"ms-settings:{key}")  # noqa: S606 - Windows Settings pages only
    return ToolResult(value=key, summary=f"Opened Windows Settings{(' → ' + page) if page else ''}")


SKIP_DIRS = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "appdata",
             "system volume information", "node_modules", ".git", "__pycache__", ".venv", "venv", "site-packages",
             "msocache", "recovery", "perflogs", "$windows.~bt", "$windows.~ws", "intel", "amd", "nvidia"}


def _roots() -> list[Path]:
    roots = [Path.home()]
    for letter in string.ascii_uppercase:
        d = Path(f"{letter}:\\")
        if letter != "C" and d.exists():
            try:
                import ctypes
                if ctypes.windll.kernel32.GetDriveTypeW(str(d)) in (2, 3):     # removable or fixed disks
                    roots.append(d)
            except Exception:
                pass
    return roots


def _search_sensitive(ctx, a):
    if ctx.permissions.full_access:
        return None
    where = ", ".join(str(r) for r in _roots())
    return f"Search your whole computer ({where}) for files named like “{a['name']}”? Only file names are looked at."


LIBRARY_PARTS = {"anaconda3", "miniconda3", "anaconda", "lib", "library", "pkgs", "share", "site-library",
                 "include", "vendor", "packages", ".cache", "cache", "temp", "tmp", "dist", "build", "r"}
# program and library trees: huge, and never where the user's own files are
SKIP_TREES = {"anaconda3", "miniconda3", "anaconda", ".conda", "pkgs", "site-library", "go", ".nuget", ".gradle",
              ".m2", ".cargo", ".rustup", "scoop", "envs", "lib", "libs", "library", "include", "dist-packages"}


def _words(text: str) -> list[str]:
    text = re.sub(r"\.(\w{1,5})$", "", text.strip())             # "report.pdf" -> "report"
    return [w for w in (_squash(x) for x in re.split(r"[\s_\-.]+", text)) if w]


def _start_dirs() -> list[Path]:
    home = Path.home()
    first = [home / n for n in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music", "OneDrive")]
    return [d for d in first if d.is_dir()] + _roots()


def search_computer(ctx, a):
    from collections import deque
    words = _words(a["name"])
    if not words:
        raise ToolError("give some words from the file or folder name")
    exts = {e.lower() if e.startswith(".") else "." + e.lower() for e in (a.get("extensions") or [])}
    want_folders = bool(a.get("folders"))
    limit = min(a.get("max_results") or 15, 100)
    deadline = time.monotonic() + 25
    hits, scanned, stopped = [], 0, False
    seen: set[str] = set()
    queue = deque(_start_dirs())          # shallow folders first, across every drive
    ctx.status("Searching your computer...")
    while queue:
        folder = queue.popleft()
        key = str(folder).lower()
        if key in seen:
            continue
        seen.add(key)
        ctx.control.checkpoint()
        if time.monotonic() > deadline or len(hits) > 5000:
            stopped = True
            break
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        sq_dir = _squash(str(folder))
        for e in entries:
            try:
                is_dir = e.is_dir(follow_symlinks=False)
            except OSError:
                continue
            low = e.name.lower()
            if is_dir and low not in SKIP_DIRS and low not in SKIP_TREES and not low.startswith((".", "$")):
                queue.append(Path(e.path))
            if is_dir != want_folders:
                continue
            scanned += 1
            if exts and not want_folders and Path(e.name).suffix.lower() not in exts:
                continue
            sq_name = _squash(e.name)
            in_name = sum(w in sq_name for w in words)
            # every word must appear in the name or the folders above it, at least one in the name itself
            if in_name and all(w in sq_name or w in sq_dir for w in words):
                parts = {x.lower() for x in folder.parts}
                hits.append((-in_name, bool(parts & LIBRARY_PARTS), e.path.count(os.sep), len(e.name), e.path))
    hits.sort()
    found = [h[-1] for h in hits[:limit]]
    note = " (the search stopped early; name a folder to look deeper)" if stopped else ""
    if not found:
        return ToolResult(value=[], summary=f"Nothing named like “{a['name']}” found ({scanned} items checked){note}.")
    more = f" (best {len(found)} of {len(hits)} shown)" if len(hits) > len(found) else ""
    return ToolResult(value=found, summary=f"Found {len(hits)} match(es){more}{note}, best first:\n" + "\n".join(found))


def window_action(ctx, a):
    from .desktop import _find_window
    w = _find_window(a["window"])
    act = a["action"].lower()
    try:
        if act == "minimize":
            w.minimize()
        elif act == "maximize":
            w.maximize()
        elif act in ("restore", "unminimize"):
            w.restore()
        else:
            raise ToolError("action must be minimize, maximize or restore")
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"could not {act} the window: {exc}")
    return ToolResult(value=w.window_text(), summary=f"{act.capitalize()}d “{w.window_text()}”")


def system_info(ctx, a):
    import ctypes
    import platform
    import shutil

    class MEM(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("avail", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                    ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]

    class PWR(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_byte), ("flag", ctypes.c_byte), ("pct", ctypes.c_byte), ("saver", ctypes.c_byte),
                    ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
    m = MEM()
    m.len = ctypes.sizeof(MEM)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    p = PWR()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p))
    lines = [f"Windows {platform.release()} ({platform.version()})", f"Computer name: {platform.node()}",
             f"Memory: {m.avail / 2**30:.1f} GB free of {m.total / 2**30:.1f} GB ({m.load}% used)"]
    if p.pct != -1 and p.pct <= 100:
        lines.append(f"Battery: {p.pct}% ({'charging / plugged in' if p.ac == 1 else 'on battery'})")
    up = ctypes.windll.kernel32.GetTickCount64() / 1000
    lines.append(f"Up time: {int(up // 3600)} h {int(up % 3600 // 60)} min")
    for r in _roots()[1:] + [Path("C:\\")]:
        try:
            u = shutil.disk_usage(r)
            lines.append(f"Drive {r}: {u.free / 2**30:.0f} GB free of {u.total / 2**30:.0f} GB")
        except OSError:
            pass
    lines.append(time.strftime("Date and time: %A %d %B %Y, %H:%M"))
    return ToolResult(value=lines, summary="\n".join(lines))


W = {"type": S, "description": "part of the window title"}
TOOLS = [
    Tool("list_apps", "List the applications installed on this PC (optionally filtered), to find the exact name.",
         {"type": "object", "properties": {"query": {"type": S}}},
         list_apps, "desktop", needs_control=True, status="Looking at your installed apps..."),
    Tool("open_url", "Open a website in the user's normal web browser (use browser_* tools only when WorkMate must "
         "read or operate the page itself).",
         {"type": "object", "properties": {"url": {"type": S}}, "required": ["url"]},
         open_url, "desktop", needs_control=True, status="Opening the website..."),
    Tool("web_search", "Search the web in the user's normal browser and show them the results.",
         {"type": "object", "properties": {"query": {"type": S}}, "required": ["query"]},
         web_search, "desktop", needs_control=True, status="Searching the web..."),
    Tool("open_settings", "Open a Windows Settings page, e.g. 'wifi', 'bluetooth', 'display', 'sound', 'battery', "
         "'windows update', 'default apps', 'storage', 'night light'.",
         {"type": "object", "properties": {"page": {"type": S}}},
         open_settings, "desktop", needs_control=True, status="Opening Settings..."),
    Tool("search_computer", "Search the WHOLE computer (user folder and all drives, including sub-folders) for files "
         "or folders by name. Use when the location is unknown. Put every distinctive word the user said in 'name' "
         "(e.g. 'workmate readme'); words may also match the folders the file is in. Results come best first.",
         {"type": "object", "properties": {"name": {"type": S}, "extensions": {"type": "array", "items": {"type": S}},
                                           "folders": {"type": "boolean", "description": "find folders, not files"},
                                           "max_results": {"type": "integer"}},
          "required": ["name"]},
         search_computer, "files", sensitive=_search_sensitive, status="Searching your computer..."),
    Tool("window_action", "Minimize, maximize or restore a window.",
         {"type": "object", "properties": {"window": W, "action": {"type": S, "enum": ["minimize", "maximize",
                                                                                       "restore"]}},
          "required": ["window", "action"]},
         window_action, "desktop", needs_control=True, status="Arranging windows..."),
    Tool("system_info", "Battery, memory, disk space, Windows version, up time, date and time.",
         {"type": "object", "properties": {}}, system_info, "files", status="Checking your system..."),
]

__all__ = ["TOOLS", "find_app", "launch_catalog_app", "is_shell", "app_catalog", "PermissionDenied"]
