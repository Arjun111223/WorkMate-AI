"""System-wide emergency-stop hotkey (Windows RegisterHotKey)."""
from __future__ import annotations

import ctypes
import logging
import sys
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer

log = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
VK_F12 = 0x7B
HOTKEY_TEXT = "Ctrl+Shift+F12"


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id: int, callback: Callable[[], None]):
        super().__init__()
        self.hotkey_id = hotkey_id
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        try:
            if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
                from ctypes import wintypes
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == self.hotkey_id:
                    QTimer.singleShot(0, self.callback)
                    return True, 0
        except Exception:      # never let an exception escape into Qt's event loop
            log.exception("Hotkey filter error")
        return False, 0


class EmergencyHotkey:
    """Registers Ctrl+Shift+F12 globally; calls `callback` when pressed."""

    HOTKEY_ID = 0x5A11

    def __init__(self, app, callback: Callable[[], None]):
        self.app = app
        self.callback = callback
        self.registered = False
        self.error = ""
        self._filter: _Filter | None = None

    @property
    def text(self) -> str:
        return HOTKEY_TEXT

    def register(self) -> bool:
        if self.registered:
            return True
        if sys.platform != "win32":
            self.error = "global hotkeys are only supported on Windows"
            return False
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, self.HOTKEY_ID, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, VK_F12):
            self.error = f"{HOTKEY_TEXT} is already used by another program"
            log.warning("Could not register emergency hotkey: %s", self.error)
            return False
        self._filter = _Filter(self.HOTKEY_ID, self.callback)
        self.app.installNativeEventFilter(self._filter)
        self.registered = True
        self.error = ""
        log.info("Emergency stop hotkey registered: %s", HOTKEY_TEXT)
        return True

    def unregister(self) -> None:
        if not self.registered:
            return
        ctypes.windll.user32.UnregisterHotKey(None, self.HOTKEY_ID)
        if self._filter is not None:
            self.app.removeNativeEventFilter(self._filter)
        self._filter = None
        self.registered = False
