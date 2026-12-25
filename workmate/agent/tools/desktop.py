"""Windows application control.

Preference order: Windows UI Automation (pywinauto: named controls, no
coordinates) -> OCR-located text -> raw mouse/keyboard (PyAutoGUI).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time

from .base import PermissionDenied, Tool, ToolError, ToolResult

S = "string"

APPS = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe", "paint": "mspaint.exe",
    "wordpad": "write.exe", "file explorer": "explorer.exe", "explorer": "explorer.exe",
    "excel": "excel", "word": "winword", "powerpoint": "powerpnt", "outlook": "outlook", "onenote": "onenote",
    "chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "microsoft edge": "msedge",
    "firefox": "firefox", "teams": "ms-teams", "snipping tool": "snippingtool.exe",
}
BLOCKED = {"cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "wscript", "cscript", "regedit", "mshta",
           "rundll32", "msiexec", "bash", "wsl", "python", "pythonw", "reg", "schtasks", "sc", "bcdedit",
           "diskpart", "format", "net", "taskkill", "certutil", "bitsadmin", "mmc", "gpedit.msc"}
RISKY_WORDS = re.compile(r"\b(send|submit|pay|buy|purchase|order|checkout|check out|confirm|transfer|delete|remove|"
                         r"erase|uninstall|install|sign|post|publish|accept|agree|approve|place)\b", re.I)


def _pywinauto():
    sys.coinit_flags = 2   # apartment-threaded COM in the agent thread
    import warnings
    warnings.filterwarnings("ignore", message="Apply externally defined coinit_flags")
    import pywinauto
    return pywinauto


def _desktop():
    return _pywinauto().Desktop(backend="uia")


def _find_window(title: str, timeout: float = 5.0):
    title_l = title.lower().strip()
    end = time.monotonic() + timeout
    while True:
        wins = [w for w in _desktop().windows() if w.is_visible() and w.window_text().strip()]
        exact = [w for w in wins if w.window_text().lower() == title_l]
        part = [w for w in wins if title_l in w.window_text().lower()]
        if exact or part:
            return (exact or part)[0]
        if time.monotonic() > end:
            names = ", ".join(sorted({w.window_text()[:40] for w in wins})[:15])
            raise ToolError(f"no open window matches “{title}”. Open windows: {names}")
        time.sleep(0.3)


def _escape_keys(text: str) -> str:
    out = []
    for ch in text:
        if ch in "{}+^%~()[]":
            out.append("{" + ch + "}")
        elif ch == "\n":
            out.append("{ENTER}")
        elif ch == "\t":
            out.append("{TAB}")
        else:
            out.append(ch)
    return "".join(out)


def _gui():
    import pyautogui
    pyautogui.FAILSAFE = True      # slam the mouse into a screen corner to abort
    pyautogui.PAUSE = 0.05
    return pyautogui


# ----------------------------------------------------------------------------
def list_windows(ctx, a):
    wins = [w.window_text() for w in _desktop().windows() if w.is_visible() and w.window_text().strip()]
    wins = [w for w in wins if w not in ("Program Manager",)]
    return ToolResult(value=wins, summary="Open windows:\n" + "\n".join(f"- {w}" for w in wins))


def _app_command(name: str) -> str:
    from .system import is_shell
    key = name.lower().strip()
    if key in BLOCKED or key.removesuffix(".exe") in BLOCKED or is_shell(key):
        raise PermissionDenied(f"WorkMate is not allowed to run {name} (command lines and shells are blocked)")
    if any(c in key for c in "\\/:") or key.endswith((".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".lnk")):
        raise PermissionDenied("WorkMate only opens installed applications by name, not programs or scripts by path")
    return APPS.get(key, key)


def launch_app(ctx, a):
    name = a["app"].strip()
    cmd = _app_command(name)
    ctx.permissions.ask_app(ctx, name.lower())
    ctx.control.checkpoint()
    before = {w.handle for w in _desktop().windows()}
    args = [str(x) for x in (a.get("open_file"),) if x]
    if args:
        from ..folders import resolve_path
        f = resolve_path(args[0])
        if not ctx.permissions.can_read(f, ctx):
            ctx.permissions._ask_folder(ctx, f, write=False)
        args = [str(f)]
    from .system import find_app, launch_catalog_app
    exe = shutil.which(cmd) if name.lower().strip() in APPS else None
    app = None if exe else find_app(name)
    try:
        if exe:
            subprocess.Popen([exe, *args], close_fds=True)
        elif args and (app is not None or cmd in ("excel", "winword", "powerpnt")):
            os.startfile(args[0])            # the file opens in its default app
        elif app is not None:
            launch_catalog_app(app)          # any installed desktop or Store app, from the Start menu
            name = app["name"]
        else:
            os.startfile(cmd)                # registered App Paths name, e.g. "excel"
    except OSError:
        from .system import app_catalog, is_shell
        import difflib
        names = [x["name"] for x in app_catalog() if not is_shell(x["name"], x["id"])]
        near = difflib.get_close_matches(name, names, n=5, cutoff=0.4)
        raise ToolError(f"no installed app called “{name}”" + (f". Did you mean: {', '.join(near)}?" if near else
                                                                ". Use list_apps to see what is installed."))
    end = time.monotonic() + 15
    title = ""
    while time.monotonic() < end:
        ctx.control.checkpoint()
        new = [w for w in _desktop().windows() if w.handle not in before and w.window_text().strip()]
        if new:
            title = new[0].window_text()
            break
        time.sleep(0.4)
    if not title:
        return ToolResult(value=name, summary=f"Started {name}, but no new window appeared yet", verified=None)
    return ToolResult(value=title, summary=f"Opened {name}: window “{title}”")


def focus_window(ctx, a):
    w = _find_window(a["window"])
    try:
        if w.is_minimized():
            w.restore()
        w.set_focus()
    except Exception as exc:
        raise ToolError(f"could not bring the window forward: {exc}")
    return ToolResult(value=w.window_text(), summary=f"Focused “{w.window_text()}”")


def read_window(ctx, a):
    w = _find_window(a["window"])
    limit = a.get("max_controls") or 120
    lines, n = [], 0
    for el in w.descendants():
        ctx.control.checkpoint()
        try:
            info = el.element_info
            name = (info.name or "").strip()
            ctype = info.control_type or ""
            if not name and ctype not in ("Edit", "Document"):
                continue
            val = ""
            if ctype in ("Edit", "Document"):
                try:
                    val = (el.get_value() or "")[:200]
                except Exception:
                    val = ""
            n += 1
            lines.append(f"[{ctype}] {name[:80]}" + (f" = “{val}”" if val else "") +
                         ("" if el.is_enabled() else " (disabled)"))
        except Exception:
            continue
        if n >= limit:
            lines.append("[... more controls not listed]")
            break
    return ToolResult(value=lines, summary=f"Window “{w.window_text()}” controls:\n" + "\n".join(lines))


def _find_control(w, name: str, control_type: str | None):
    name_l = name.lower().strip()
    best = None
    for el in w.descendants():
        info = el.element_info
        if control_type and (info.control_type or "").lower() != control_type.lower():
            continue
        n = (info.name or "").strip().lower()
        if not n:
            continue
        if n == name_l:
            return el
        if best is None and name_l in n:
            best = el
    if best is None:
        raise ToolError(f"no control named “{name}” in “{w.window_text()}” (use read_window to see controls)")
    return best


def _risky_control(ctx, a):
    if RISKY_WORDS.search(a.get("name", "")):
        return f"Click “{a['name']}” in “{a['window']}”? This may send, submit, buy or delete something."
    return None


def click_control(ctx, a):
    from .screen import screen_change, screenshot
    w = _find_window(a["window"])
    el = _find_control(w, a["name"], a.get("control_type"))
    before, _ = screenshot()
    try:
        w.set_focus()
    except Exception:
        pass
    try:
        el.invoke()
    except Exception:
        try:
            el.click_input()
        except Exception as exc:
            raise ToolError(f"could not click “{a['name']}”: {exc}")
    ctx.control.sleep(0.6)
    after, _ = screenshot()
    ch = screen_change(before, after)
    return ToolResult(value=a["name"], summary=f"Clicked “{a['name']}” in “{w.window_text()}”"
                      + ("" if ch > 0.0005 else " (no visible change on screen)"))


def type_into(ctx, a):
    w = _find_window(a["window"])
    text = a["text"]
    try:
        w.set_focus()
    except Exception:
        pass
    if a.get("control"):
        el = _find_control(w, a["control"], a.get("control_type"))
        try:
            if a.get("replace", True):
                el.set_edit_text(text)
            else:
                el.type_keys(_escape_keys(text), with_spaces=True, with_newlines=True, pause=0.005)
        except Exception:
            el.click_input()
            el.type_keys(_escape_keys(text), with_spaces=True, with_newlines=True, pause=0.005)
    else:
        from pywinauto.keyboard import send_keys
        send_keys(_escape_keys(text), with_spaces=True, with_newlines=True, pause=0.005)
    return ToolResult(value=len(text), summary=f"Typed {len(text)} characters into “{w.window_text()}”")


def _verify_typed(ctx, a, r):
    """Read the text back from the window's text boxes."""
    want = " ".join(a["text"].split())[:40]
    time.sleep(0.3)
    try:
        w = _find_window(a["window"], timeout=2)
        readable = False
        for el in w.descendants():
            if (el.element_info.control_type or "") not in ("Edit", "Document"):
                continue
            try:
                val = el.get_value() or ""
            except Exception:
                try:
                    val = el.iface_value.CurrentValue or ""
                except Exception:
                    continue
            readable = True
            if want in " ".join(val.split()):
                return True, "text read back from the window"
        if readable:
            return False, "the typed text could not be found in the window afterwards"
    except ToolError:
        pass
    r.summary += " (this app doesn't let WorkMate read the text back, so it could not be double-checked)"
    return True, "typed; could not be read back"


def _risky_keys(ctx, a):
    k = a["keys"].lower().replace(" ", "")
    if k in ("alt+f4", "ctrl+w", "ctrl+shift+delete", "shift+delete", "delete", "ctrl+enter"):
        return f"Press {a['keys']}? This may close, delete or send something."
    return None


def press_keys(ctx, a):
    keys = [k.strip().lower() for k in a["keys"].replace("-", "+").split("+") if k.strip()]
    if a.get("window"):
        _find_window(a["window"]).set_focus()
    _gui().hotkey(*keys)
    return ToolResult(value=a["keys"], summary=f"Pressed {a['keys']}")


def mouse_click(ctx, a):
    from .screen import screen_change, screenshot
    g = _gui()
    before, _ = screenshot()
    g.click(int(a["x"]), int(a["y"]), clicks=2 if a.get("double") else 1, button=a.get("button") or "left")
    ctx.control.sleep(0.5)
    after, _ = screenshot()
    ch = screen_change(before, after)
    return ToolResult(value=(a["x"], a["y"]), summary=f"Clicked at ({a['x']}, {a['y']})"
                      + ("" if ch > 0.0005 else " (no visible change)"))


def _risky_text(ctx, a):
    if RISKY_WORDS.search(a.get("text", "")):
        return f"Click “{a['text']}” on screen? This may send, submit, buy or delete something."
    return None


def click_text(ctx, a):
    from .screen import find_text, ocr_image, screen_change, screenshot
    img, (ox, oy) = screenshot()
    _, words = ocr_image(img)
    boxes = find_text(words, a["text"])
    if not boxes:
        raise ToolError(f"“{a['text']}” is not visible on screen")
    idx = min(max((a.get("occurrence") or 1) - 1, 0), len(boxes) - 1)
    x, y, w, h = boxes[idx]
    _gui().click(x + w // 2 + ox, y + h // 2 + oy)
    ctx.control.sleep(0.5)
    after, _ = screenshot()
    ch = screen_change(img, after)
    return ToolResult(value=a["text"], summary=f"Clicked “{a['text']}”" + ("" if ch > 0.0005 else " (no visible change)"))


def scroll(ctx, a):
    g = _gui()
    if a.get("x") is not None and a.get("y") is not None:
        g.moveTo(int(a["x"]), int(a["y"]))
    g.scroll(int(a["amount"]) * 120)
    return ToolResult(value=a["amount"], summary=f"Scrolled {'up' if int(a['amount']) > 0 else 'down'}")


def close_window(ctx, a):
    w = _find_window(a["window"])
    title = w.window_text()
    w.close()
    ctx.control.sleep(0.8)
    still = [x for x in _desktop().windows() if x.window_text() == title and x.is_visible()]
    return ToolResult(value=title, summary=f"Closed “{title}”" + (" (it may be asking to save changes)" if still else ""))


def wait(ctx, a):
    secs = max(0.0, min(float(a.get("seconds") or 1), 30.0))
    ctx.control.sleep(secs)
    return ToolResult(value=secs, summary=f"Waited {secs:.0f}s")


W = {"type": S, "description": "part of the window title"}
TOOLS = [
    Tool("list_windows", "List the titles of open windows.", {"type": "object", "properties": {}},
         list_windows, "desktop", needs_control=True, status="Checking open windows..."),
    Tool("launch_app", "Open an application (e.g. 'notepad', 'excel', 'word', 'calculator', 'chrome'), optionally "
         "with a file. Shells and system tools are blocked.",
         {"type": "object", "properties": {"app": {"type": S}, "open_file": {"type": S}}, "required": ["app"]},
         launch_app, "desktop", needs_control=True, status="Opening the application..."),
    Tool("focus_window", "Bring a window to the front.",
         {"type": "object", "properties": {"window": W}, "required": ["window"]},
         focus_window, "desktop", needs_control=True, status="Switching windows..."),
    Tool("read_window", "List the buttons, fields, menus and text of a window (UI Automation). Use before clicking.",
         {"type": "object", "properties": {"window": W, "max_controls": {"type": "integer"}}, "required": ["window"]},
         read_window, "desktop", needs_control=True, status="Reading the window..."),
    Tool("click_control", "Click a named button/menu/control in a window (UI Automation).",
         {"type": "object", "properties": {"window": W, "name": {"type": S},
                                           "control_type": {"type": S, "description": "e.g. Button, MenuItem"}},
          "required": ["window", "name"]},
         click_control, "desktop", needs_control=True, sensitive=_risky_control, status="Clicking..."),
    Tool("type_into", "Type text into a window, optionally into a named field (control).",
         {"type": "object", "properties": {"window": W, "text": {"type": S}, "control": {"type": S},
                                           "control_type": {"type": S}, "replace": {"type": "boolean"}},
          "required": ["window", "text"]},
         type_into, "desktop", needs_control=True, verify=_verify_typed, status="Typing..."),
    Tool("press_keys", "Press a key or shortcut such as 'ctrl+s', 'enter', 'alt+tab', optionally in a window.",
         {"type": "object", "properties": {"keys": {"type": S}, "window": W}, "required": ["keys"]},
         press_keys, "desktop", needs_control=True, sensitive=_risky_keys, status="Pressing keys..."),
    Tool("click_text", "Click on text visible on screen (found with OCR). Use when UI Automation can't see a control.",
         {"type": "object", "properties": {"text": {"type": S}, "occurrence": {"type": "integer"}}, "required": ["text"]},
         click_text, "desktop", needs_control=True, sensitive=_risky_text, status="Clicking..."),
    Tool("mouse_click", "Click at screen coordinates (last resort; prefer click_control or click_text).",
         {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"},
                                           "button": {"type": S, "enum": ["left", "right"]}, "double": {"type": "boolean"}},
          "required": ["x", "y"]},
         mouse_click, "desktop", needs_control=True, status="Clicking..."),
    Tool("scroll", "Scroll the mouse wheel (positive = up, negative = down), optionally at a screen point.",
         {"type": "object", "properties": {"amount": {"type": "integer"}, "x": {"type": "integer"}, "y": {"type": "integer"}},
          "required": ["amount"]},
         scroll, "desktop", needs_control=True, status="Scrolling..."),
    Tool("close_window", "Close a window (asks the user first; unsaved work could be lost).",
         {"type": "object", "properties": {"window": W}, "required": ["window"]},
         close_window, "desktop", needs_control=True,
         sensitive=lambda ctx, a: f"Close the window “{a['window']}”? Unsaved work in it could be lost.",
         status="Closing the window..."),
    Tool("wait", "Wait a few seconds (max 30) for something to load.",
         {"type": "object", "properties": {"seconds": {"type": "integer"}}, "required": ["seconds"]},
         wait, "desktop", status="Waiting..."),
]
