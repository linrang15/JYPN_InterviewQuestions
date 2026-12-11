"""深色 / 浅色主题：统一调色板、QSS 与持久化。

界面各处（含自绘 delegate、发光按钮）都从这里取色，避免硬编码导致
切换主题后出现“深底深字 / 浅底浅字”。
"""
from __future__ import annotations

from string import Template

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

DARK = "dark"
LIGHT = "light"

COLORS = {
    DARK: {
        "window": "#15171b",
        "panel": "#1c1f24",
        "border": "#2a2e35",
        "input": "#23262b",
        "inputBorder": "#33383f",
        "text": "#e8eaed",
        "sub": "#9aa0a6",
        "accent": "#4a90d9",
        "accentHover": "#5a9fe8",
        "accentText": "#0d1117",
        "navCheckedBg": "#2a3a4d",
        "navCheckedText": "#8ab4f8",
        "rate": "#f5b301",
        "placeholder": "#2b2f36",
        "scrollbar": "#3a3f47",
        "disabled": "#6b7178",
        "menuBg": "#1f2228",
        "menuBorder": "#33383f",
        "selection": "#2a3a4d",
        "selectedBg": "#2a3a4d",
        "glowCore": "#bfe0ff",
        "glowHalo": "#4a90d9",
    },
    LIGHT: {
        "window": "#f4f6f8",
        "panel": "#ffffff",
        "border": "#d8dde3",
        "input": "#ffffff",
        "inputBorder": "#c7ced6",
        "text": "#1f2328",
        "sub": "#5c6570",
        "accent": "#2f6fb2",
        "accentHover": "#285f99",
        "accentText": "#ffffff",
        "navCheckedBg": "#e4eefb",
        "navCheckedText": "#1d4ed8",
        "rate": "#b45309",
        "placeholder": "#e6e9ed",
        "scrollbar": "#c4cbd3",
        "disabled": "#9aa2ac",
        "menuBg": "#ffffff",
        "menuBorder": "#d8dde3",
        "selection": "#dbeafe",
        "selectedBg": "#dbeafe",
        "glowCore": "#ffffff",
        "glowHalo": "#60a5fa",
    },
}

QSS_TEMPLATE = Template("""
QMainWindow { background-color: $window; }
QMenuBar { background-color: $panel; border-bottom: 1px solid $border; }
QMenuBar::item { padding: 6px 12px; background: transparent; }
QMenuBar::item:selected { background: $selection; border-radius: 4px; }
QMenu { background-color: $menuBg; border: 1px solid $menuBorder; padding: 4px; }
QMenu::item { padding: 6px 22px; border-radius: 4px; }
QMenu::item:selected { background: $selection; }
QLabel#appTitle { font-size: 22px; font-weight: 700; color: $text; }
QLabel#appSub, QLabel#navHint, QLabel#detailSub, QLabel#sectionTitle { color: $sub; }
QLabel#sectionTitle { font-weight: 600; }
QLabel#detailRate { color: $rate; font-size: 16px; font-weight: 600; }
QLabel#detailPoster { background-color: $placeholder; border-radius: 6px; color: $sub; }
QFrame#panel { background-color: $panel; border: 1px solid $border; border-radius: 10px; }
QPushButton#navButton {
    text-align: left; padding: 9px 12px; border: none; border-radius: 7px;
    color: $text; background: transparent;
}
QPushButton#navButton:hover { background: $placeholder; }
QPushButton#navButton:checked { background: $navCheckedBg; color: $navCheckedText; font-weight: 600; }
QLineEdit, QComboBox {
    background-color: $input; border: 1px solid $inputBorder; border-radius: 7px;
    padding: 6px 9px; selection-background-color: $accent; color: $text;
}
QLineEdit:focus, QComboBox:focus { border-color: $accent; }
QComboBox QAbstractItemView {
    background-color: $input; border: 1px solid $inputBorder;
    selection-background-color: $selection; color: $text;
}
QPushButton {
    background-color: $input; border: 1px solid $inputBorder; border-radius: 7px;
    padding: 6px 16px; color: $text;
}
QPushButton:hover { border-color: $accent; }
QPushButton#primaryButton {
    background-color: $accent; border: none; color: $accentText; font-weight: 600;
}
QPushButton#primaryButton:hover { background-color: $accentHover; }
QPushButton#primaryButton:disabled { background-color: $placeholder; color: $disabled; }
QStatusBar { background-color: $panel; border-top: 1px solid $border; color: $sub; }
QLabel#cacheHint { color: $rate; padding-right: 8px; }
QListView, QScrollArea { background: transparent; border: none; }
QScrollArea#introScroll, QScrollArea#introScroll > QWidget { background: transparent; border: none; }
QLabel#introText { background: transparent; color: $text; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: $scrollbar; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle:horizontal { background: $scrollbar; border-radius: 5px; min-width: 30px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
""")


def _settings() -> QSettings:
    return QSettings("DoubanTools", "DoubanMovie")


def saved_theme() -> str:
    value = str(_settings().value("ui/theme", DARK))
    return value if value in COLORS else DARK


def colors(name: str | None = None) -> dict:
    return COLORS[name or saved_theme()]


def qss(name: str | None = None) -> str:
    return QSS_TEMPLATE.substitute(colors(name))


def palette(name: str | None = None) -> QPalette:
    c = colors(name)
    p = QPalette()
    p.setColor(QPalette.ColorRole.Window, QColor(c["window"]))
    p.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.Base, QColor(c["input"]))
    p.setColor(QPalette.ColorRole.AlternateBase, QColor(c["panel"]))
    p.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.Button, QColor(c["input"]))
    p.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.Highlight, QColor(c["accent"]))
    p.setColor(QPalette.ColorRole.HighlightedText, QColor(c["accentText"]))
    p.setColor(QPalette.ColorRole.ToolTipBase, QColor(c["menuBg"]))
    p.setColor(QPalette.ColorRole.ToolTipText, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.PlaceholderText, QColor(c["sub"]))
    p.setColor(QPalette.ColorRole.Link, QColor(c["accent"]))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(c["disabled"]))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(c["disabled"]))
    return p


def apply(app: QApplication, name: str | None = None) -> str:
    name = name or saved_theme()
    app.setStyle("Fusion")
    app.setPalette(palette(name))
    app.setStyleSheet(qss(name))
    return name


def set_theme(name: str) -> None:
    if name not in COLORS:
        return
    _settings().setValue("ui/theme", name)
    app = QApplication.instance()
    if app is not None:
        apply(app, name)


def next_theme(name: str | None = None) -> str:
    return LIGHT if (name or saved_theme()) == DARK else DARK
