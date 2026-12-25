"""Visual theme: dark navy, cyan-blue and white, matching the mascot."""
from __future__ import annotations

from workmate.paths import ASSETS

CHECK_ICON = (ASSETS / "ui" / "check.svg").as_posix()

NAVY_900 = "#07111E"
NAVY_800 = "#0B1626"
NAVY_700 = "#102238"
NAVY_600 = "#16304D"
NAVY_500 = "#1E3A5A"
CYAN = "#1EC8FF"
CYAN_DARK = "#0EA5E9"
TEXT = "#E6F4FF"
MUTED = "#8DA9C4"
DANGER = "#FF5C6C"
WARNING = "#FFB547"
SUCCESS = "#34D399"

ICON_FONT = "Segoe MDL2 Assets"

# Segoe MDL2 Assets glyphs (built into Windows 10/11)
ICONS = {
    "overview": "\uE80F", "chat": "\uE8BD", "tasks": "\uE9D5", "history": "\uE81C",
    "workflow": "\uE9F5", "files": "\uE8B7", "memory": "\uE8F1", "security": "\uEA18",
    "settings": "\uE713", "mic": "\uE720", "send": "\uE724", "stop": "\uE71A",
    "pause": "\uE769", "play": "\uE768", "expand": "\uE740", "close": "\uE8BB",
    "add": "\uE710", "remove": "\uE738", "folder_open": "\uE838", "refresh": "\uE72C",
    "minimize": "\uE921", "check": "\uE73E", "warning": "\uE7BA", "eye": "\uE7B3",
}

STYLESHEET = f"""
* {{
    font-family: "Segoe UI";
    font-size: 10pt;
    color: {TEXT};
}}
QWidget#DashboardRoot, QMainWindow {{ background: {NAVY_800}; }}
QFrame#Sidebar {{ background: {NAVY_900}; border-right: 1px solid {NAVY_600}; }}
QLabel#Brand {{ font-size: 13pt; font-weight: 600; }}
QLabel#BrandSub {{ color: {MUTED}; font-size: 8.5pt; }}
QListWidget#Nav {{ background: transparent; border: none; outline: none; }}
QListWidget#Nav::item {{ padding: 9px 12px; margin: 2px 8px; border-radius: 8px; color: {MUTED}; }}
QListWidget#Nav::item:hover {{ background: {NAVY_700}; color: {TEXT}; }}
QListWidget#Nav::item:selected {{ background: {NAVY_600}; color: {CYAN}; }}

QLabel#PageTitle {{ font-size: 17pt; font-weight: 600; }}
QLabel#PageSubtitle {{ color: {MUTED}; }}
QLabel#SectionTitle {{ font-size: 11.5pt; font-weight: 600; }}
QLabel#Muted, QLabel[muted="true"] {{ color: {MUTED}; }}
QLabel#StatValue {{ font-size: 20pt; font-weight: 600; color: {CYAN}; }}
QLabel#Note {{ color: {MUTED}; font-size: 9pt; }}

QFrame#Card {{
    background: {NAVY_700};
    border: 1px solid {NAVY_600};
    border-radius: 12px;
}}
QFrame#Panel {{
    background: {NAVY_800};
    border: 1px solid {NAVY_500};
    border-radius: 16px;
}}

QPushButton {{
    background: {NAVY_600};
    border: 1px solid {NAVY_500};
    border-radius: 8px;
    padding: 7px 14px;
}}
QPushButton:hover {{ background: {NAVY_500}; border-color: {CYAN_DARK}; }}
QPushButton:pressed {{ background: {NAVY_700}; }}
QPushButton:disabled {{ color: #5B738C; background: {NAVY_700}; border-color: {NAVY_600}; }}
QPushButton#Primary {{ background: {CYAN_DARK}; border-color: {CYAN}; color: white; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {CYAN}; }}
QPushButton#Danger {{ background: rgba(255, 92, 108, 0.14); border-color: {DANGER}; color: {DANGER}; font-weight: 600; }}
QPushButton#Danger:hover {{ background: rgba(255, 92, 108, 0.28); }}
QToolButton#Icon {{
    font-family: "{ICON_FONT}"; font-size: 11pt;
    background: transparent; border: none; border-radius: 8px; padding: 6px;
    color: {MUTED};
}}
QToolButton#Icon:hover {{ background: {NAVY_600}; color: {TEXT}; }}
QToolButton#Icon:checked {{ background: {CYAN_DARK}; color: white; }}
QToolButton#RoundIcon {{
    font-family: "{ICON_FONT}"; font-size: 11pt;
    background: {NAVY_600}; border: 1px solid {NAVY_500}; border-radius: 17px;
    min-width: 34px; min-height: 34px; max-width: 34px; max-height: 34px;
}}
QToolButton#RoundIcon:hover {{ border-color: {CYAN}; }}
QToolButton#RoundIcon:checked {{ background: {DANGER}; border-color: {DANGER}; color: white; }}
QToolButton#SendIcon {{
    font-family: "{ICON_FONT}"; font-size: 11pt;
    background: {CYAN_DARK}; border: none; border-radius: 17px; color: white;
    min-width: 34px; min-height: 34px; max-width: 34px; max-height: 34px;
}}
QToolButton#SendIcon:hover {{ background: {CYAN}; }}

QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {{
    background: {NAVY_900};
    border: 1px solid {NAVY_500};
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: {CYAN_DARK};
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border-color: {CYAN}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {NAVY_700}; border: 1px solid {NAVY_500}; selection-background-color: {NAVY_500}; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid {NAVY_500}; background: {NAVY_900}; }}
QCheckBox::indicator:checked {{ background: {CYAN_DARK}; border-color: {CYAN}; image: url({CHECK_ICON}); }}
QCheckBox::indicator:disabled {{ background: {NAVY_600}; }}
QCheckBox:disabled {{ color: {MUTED}; }}

QSlider::groove:horizontal {{ height: 6px; background: {NAVY_600}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 16px; margin: -6px 0; border-radius: 8px; background: {CYAN}; }}
QSlider::sub-page:horizontal {{ background: {CYAN_DARK}; border-radius: 3px; }}

QTableWidget, QTreeView, QListWidget {{
    background: {NAVY_900};
    alternate-background-color: {NAVY_800};
    border: 1px solid {NAVY_600};
    border-radius: 10px;
    gridline-color: {NAVY_600};
    selection-background-color: {NAVY_500};
    outline: none;
}}
QHeaderView::section {{
    background: {NAVY_700}; color: {MUTED}; border: none;
    border-bottom: 1px solid {NAVY_600}; padding: 6px 8px; font-weight: 600;
}}
QTableCornerButton::section {{ background: {NAVY_700}; border: none; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {NAVY_500}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #2C5378; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {NAVY_500}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QProgressBar {{ background: {NAVY_600}; border: none; border-radius: 3px; max-height: 6px; }}
QProgressBar::chunk {{ background: {CYAN}; border-radius: 3px; }}

QMenu {{ background: {NAVY_700}; border: 1px solid {NAVY_500}; border-radius: 8px; padding: 6px; }}
QMenu::item {{ padding: 6px 22px 6px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: {NAVY_500}; }}
QMenu::item:disabled {{ color: {MUTED}; }}
QMenu::separator {{ height: 1px; background: {NAVY_500}; margin: 5px 8px; }}
QToolTip {{ background: {NAVY_700}; color: {TEXT}; border: 1px solid {NAVY_500}; padding: 4px 8px; }}

QLabel#Chip {{
    border-radius: 10px; padding: 2px 10px; font-size: 8.5pt; font-weight: 600;
}}
QFrame#BubbleUser {{ background: {CYAN_DARK}; border-radius: 12px; }}
QFrame#BubbleAssistant {{ background: {NAVY_600}; border: 1px solid {NAVY_500}; border-radius: 12px; }}
QLabel#BubbleText {{ background: transparent; }}
QLabel#BubbleTime {{ background: transparent; color: rgba(230, 244, 255, 0.55); font-size: 7.5pt; }}
"""
