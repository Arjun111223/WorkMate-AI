"""Full dashboard window with sidebar navigation."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont, QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QStackedWidget, QVBoxLayout, QWidget)

from workmate import APP_NAME, __version__
from workmate.paths import ICON_FILE

from . import pages
from .widgets import StatusChip, glyph_icon

if TYPE_CHECKING:
    from .controller import AppController

PAGES = [
    ("overview", "Overview", pages.OverviewPage),
    ("chat", "AI Chat", pages.ChatPage),
    ("tasks", "Current Tasks", pages.TasksPage),
    ("history", "Task History", pages.HistoryPage),
    ("workflow", "Workflow Automation", pages.WorkflowsPage),
    ("files", "File Manager", pages.FilesPage),
    ("memory", "Memory & Preferences", pages.MemoryPage),
    ("security", "Permissions & Security", pages.SecurityPage),
    ("settings", "Settings", pages.SettingsPage),
]


class Dashboard(QWidget):
    def __init__(self, ctl: "AppController"):
        super().__init__(None)
        self.ctl = ctl
        self.setObjectName("DashboardRoot")
        self.setWindowTitle(f"{APP_NAME} — Dashboard")
        self.setWindowIcon(QIcon(str(ICON_FILE)))
        avail = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(min(1120, int(avail.width() * 0.92)), min(720, int(avail.height() * 0.9)))
        self.setMinimumSize(860, 560)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(240)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 18, 0, 14)
        sl.setSpacing(6)
        brand = QHBoxLayout()
        brand.setContentsMargins(18, 0, 12, 8)
        logo = QLabel()
        logo.setPixmap(QPixmap(str(ICON_FILE)).scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation))
        names = QVBoxLayout()
        names.setSpacing(0)
        t = QLabel(APP_NAME)
        t.setObjectName("Brand")
        sub = QLabel("Your desktop coworker")
        sub.setObjectName("BrandSub")
        names.addWidget(t)
        names.addWidget(sub)
        brand.addWidget(logo)
        brand.addSpacing(6)
        brand.addLayout(names)
        brand.addStretch(1)
        sl.addLayout(brand)

        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        self.nav.setIconSize(QSize(18, 18))
        for key, title, _ in PAGES:
            item = QListWidgetItem(glyph_icon(key), f"  {title}")
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.nav.addItem(item)
        self.nav.setFont(QFont("Segoe UI", 10))
        sl.addWidget(self.nav, 1)

        foot = QVBoxLayout()
        foot.setContentsMargins(18, 0, 18, 0)
        self.chip = StatusChip()
        ver = QLabel(f"Version {__version__}")
        ver.setObjectName("BrandSub")
        foot.addWidget(self.chip, 0, Qt.AlignmentFlag.AlignLeft)
        foot.addWidget(ver)
        sl.addLayout(foot)
        root.addWidget(side)

        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}
        for key, _, cls in PAGES:
            page = cls(ctl)
            self.pages[key] = page
            self.stack.addWidget(page)
        root.addWidget(self.stack, 1)

        self.nav.currentRowChanged.connect(self._switch)
        self.nav.setCurrentRow(0)
        ctl.state_changed.connect(lambda s, _t: self.chip.set_state(s))
        self.chip.set_state(ctl.state)

    def _switch(self, row: int) -> None:
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        page = self.stack.currentWidget()
        if hasattr(page, "refresh"):
            page.refresh()

    def show_page(self, key: str | None) -> None:
        if key:
            for i, (k, _, _) in enumerate(PAGES):
                if k == key:
                    self.nav.setCurrentRow(i)
                    break
        else:
            page = self.stack.currentWidget()
            if hasattr(page, "refresh"):
                page.refresh()
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
