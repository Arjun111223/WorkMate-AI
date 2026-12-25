"""Application bootstrap."""
from __future__ import annotations

import logging
import sys

from workmate import APP_NAME, __version__
from workmate.core.logging_setup import setup_logging
from workmate.paths import DATABASE_FILE, ICON_FILE, LOCK_FILE, LOG_DIR, RIG_FILE, SETTINGS_FILE, ensure_dirs

log = logging.getLogger("workmate")


def main() -> int:
    ensure_dirs()
    setup_logging(LOG_DIR)
    log.info("Starting %s %s", APP_NAME, __version__)

    from PySide6.QtCore import QLockFile, Qt
    from PySide6.QtGui import QGuiApplication, QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(QIcon(str(ICON_FILE)))

    lock = QLockFile(str(LOCK_FILE))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, APP_NAME, "WorkMate is already running. Look for it on your desktop "
                                "or in the system tray.")
        return 0

    from workmate.character import MascotRig
    from workmate.character.rig import RigError
    from workmate.core.settings import Settings
    from workmate.engine import OfflineEngine
    from workmate.storage.database import Database
    from workmate.ui.controller import AppController
    from workmate.ui.theme import STYLESHEET

    app.setStyleSheet(STYLESHEET)
    try:
        rig = MascotRig(RIG_FILE)
    except RigError as exc:
        log.error("%s", exc)
        QMessageBox.critical(None, APP_NAME, f"The character assets could not be loaded:\n{exc}")
        return 1

    settings = Settings.load(SETTINGS_FILE)
    db = Database(DATABASE_FILE)
    try:
        from pathlib import Path

        from workmate.agent.folders import default_output_folder
        from workmate.engine.ai_engine import AIEngine

        def output_folder():
            p = db.get_pref("sys.output_folder")
            return Path(p) if p else default_output_folder()
        engine = AIEngine(db, output_folder=output_folder)
    except ImportError as exc:          # automation packages missing: still start, honestly offline
        log.error("AI engine unavailable (%s); starting offline", exc)
        engine = OfflineEngine()
    ctl = AppController(app, settings, db, rig, engine)
    app.aboutToQuit.connect(ctl.shutdown)
    ctl.start()

    def excepthook(exc_type, exc, tb):
        log.critical("Unhandled exception", exc_info=(exc_type, exc, tb))
    sys.excepthook = excepthook

    code = app.exec()
    db.close()
    lock.unlock()
    log.info("Exited with code %s", code)
    return code
