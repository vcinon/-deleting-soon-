"""Colours and styling. Everything is black, white and grey until something is wrong."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

from ..model import Severity

OMARCHY = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "omarchy/current"
OMARCHY_OLD = Path.home() / ".config/omarchy/current"
SANS = ("Adwaita Sans", "Inter", "Segoe UI Variable", "Segoe UI", "Noto Sans", "DejaVu Sans")
MONO = ("JetBrainsMono Nerd Font", "Adwaita Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono")


def mix(a: str, b: str, amount: float) -> str:
    one, two = QColor(a), QColor(b)
    channels = ((x + (y - x) * amount) for x, y in ((one.red(), two.red()), (one.green(), two.green()), (one.blue(), two.blue())))
    return "#%02x%02x%02x" % tuple(round(c) for c in channels)


def luminance(color: str) -> float:
    c = QColor(color)
    linear = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF())]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def readable(color: str, background: str, target: str, minimum: float) -> str:
    """Moves a colour towards `target` until it can be read on the background."""
    for step in range(21):
        candidate = mix(color, target, step / 20)
        if contrast(candidate, background) >= minimum:
            return candidate
    return target


@dataclass(frozen=True)
class Colors:
    bg: str
    side: str
    raised: str
    hover: str
    line: str
    edge: str
    text: str
    dim: str
    accent: str
    on_accent: str
    ok: str
    warn: str
    crit: str

    def of(self, severity: Severity) -> str:
        return {Severity.OK: self.ok, Severity.INFO: self.text, Severity.WARN: self.warn, Severity.CRIT: self.crit}.get(severity, self.dim)


def build(bg: str, side: str, text: str, accent: str, ok: str, warn: str, crit: str) -> Colors:
    raised, hover = mix(bg, text, 0.045), mix(bg, text, 0.10)  # text also has to stay readable while hovered
    accent = readable(accent, hover, text, 4.5)
    return Colors(
        bg=bg, side=side, raised=raised, hover=hover, line=mix(bg, text, 0.17), edge=mix(bg, text, 0.32), text=text,
        dim=readable(mix(bg, text, 0.55), hover, text, 4.6), accent=accent,
        on_accent=max((bg, text, "#000000", "#ffffff"), key=lambda c: contrast(c, accent)),
        ok=readable(ok, hover, text, 4.5), warn=readable(warn, hover, text, 4.5), crit=readable(crit, hover, text, 4.5),
    )


AMOLED = build("#000000", "#000000", "#f4f4f4", "#ffffff", "#f4f4f4", "#ffb224", "#ff4d4f")
LIGHT = build("#ffffff", "#ffffff", "#0c0c0c", "#000000", "#0c0c0c", "#8a5a00", "#c4161c")
current = AMOLED


def desktop_folder() -> Path | None:
    return next((p for p in (OMARCHY, OMARCHY_OLD) if (p / "theme/colors.toml").is_file()), None)


def from_desktop() -> Colors | None:
    folder = desktop_folder()
    if folder is None:
        return None
    try:
        found = dict(re.findall(r'^\s*(\w+)\s*=\s*"(#[0-9a-fA-F]{6})', (folder / "theme/colors.toml").read_text(), re.M))
    except OSError:
        return None
    try:
        bg = found["background"]
        return build(
            bg, found.get("dark_background") or mix(bg, "#000000", 0.2), found["foreground"], found["accent"],
            found["foreground"], found.get("yellow") or found["color3"], found.get("red") or found["color1"],
        )
    except KeyError:
        return None


def choose(name: str) -> Colors:
    if name == "light":
        return LIGHT
    if name != "desktop":
        return AMOLED
    app = QApplication.instance()
    light = app is not None and app.styleHints().colorScheme().name == "Light"
    return from_desktop() or (LIGHT if light else AMOLED)


def _family(names: tuple[str, ...], fallback: QFontDatabase.SystemFont) -> str:
    installed = set(QFontDatabase.families())
    return next((n for n in names if n in installed), QFontDatabase.systemFont(fallback).family())


def font(pixels: int = 13, weight: int = 400, mono: bool = False, digits: bool = False) -> QFont:
    """`digits` keeps numbers the same width, so live values don't jitter. It also widens hyphens, so it isn't for prose."""
    general = QFontDatabase.SystemFont.FixedFont if mono else QFontDatabase.SystemFont.GeneralFont
    result = QFont(_family(MONO if mono else SANS, general))
    result.setPixelSize(pixels)
    result.setWeight(QFont.Weight(weight))
    if digits and hasattr(result, "setFeature"):
        result.setFeature(QFont.Tag("tnum"), 1)
    return result


def apply(app: QApplication, colors: Colors) -> None:
    global current
    current = c = colors
    off = mix(c.bg, c.text, 0.42)
    if not app.styleSheet():  # the desktop's own style would change arrows, spacing and popups
        app.setStyle("Fusion")
    app.setFont(font())
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, value in (
        (roles.Window, c.bg), (roles.Base, c.bg), (roles.AlternateBase, c.raised), (roles.Button, c.raised),
        (roles.WindowText, c.text), (roles.Text, c.text), (roles.ButtonText, c.text), (roles.PlaceholderText, c.dim),
        (roles.Highlight, c.accent), (roles.HighlightedText, c.on_accent), (roles.ToolTipBase, c.raised),
        (roles.ToolTipText, c.text), (roles.Link, c.accent),
    ):
        palette.setColor(role, QColor(value))
    app.setPalette(palette)
    app.setStyleSheet(f"""
* {{ outline: 0; border-radius: 0; }}
QPushButton, QTableView, QHeaderView, QLineEdit, QMenu, QListWidget, QToolTip {{ font-family: "{font().family()}"; font-size: 13px; }}
QWidget {{ color: {c.text}; }}
QMainWindow, QDialog, #page {{ background: {c.bg}; }}
QDialog {{ border: 1px solid {c.line}; }}
QScrollArea, #scroll, #content {{ background: transparent; border: 0; }}
#sidebar {{ background: {c.side}; border-right: 1px solid {c.line}; }}
#topbar {{ background: {c.side}; border-bottom: 1px solid {c.line}; }}
#banner {{ background: {c.bg}; border-bottom: 1px solid {c.warn}; }}
#toast {{ background: {c.hover}; border-top: 1px solid {c.edge}; }}
#palette {{ border: 1px solid {c.edge}; }}
#panel {{ background: {c.bg}; border: 1px solid {c.line}; }}
#rule {{ background: {c.line}; }}
QLabel {{ background: transparent; }}
QLabel[tone="dim"] {{ color: {c.dim}; }}
QLabel[tone="ok"] {{ color: {c.ok}; }}
QLabel[tone="warn"] {{ color: {c.warn}; }}
QLabel[tone="crit"] {{ color: {c.crit}; }}
QLabel[code="true"] {{ background: {c.raised}; border: 1px solid {c.line}; padding: 6px 9px; }}
#row {{ border: 1px solid transparent; background: transparent; }}
#row:hover {{ background: {c.hover}; }}
#row[keyboard="true"] {{ border-color: {c.accent}; }}
#tile {{ background: {c.bg}; border: 1px solid {c.line}; }}
#tile:hover {{ background: {c.hover}; border-color: {c.dim}; }}
#tile[keyboard="true"] {{ border-color: {c.accent}; }}
QPushButton {{ background: {c.bg}; border: 1px solid {c.edge}; padding: 5px 12px; min-height: 18px; }}
QPushButton:hover {{ background: {c.hover}; border-color: {c.dim}; }}
QPushButton:pressed {{ background: {c.line}; }}
QPushButton[kind="primary"] {{ background: {c.accent}; border-color: {c.accent}; color: {c.on_accent}; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {mix(c.accent, c.bg, 0.16)}; border-color: {mix(c.accent, c.bg, 0.16)}; }}
QPushButton[kind="primary"]:pressed {{ background: {mix(c.accent, c.bg, 0.3)}; border-color: {mix(c.accent, c.bg, 0.3)}; }}
QPushButton[kind="danger"] {{ color: {c.crit}; }}
QPushButton[kind="link"] {{ background: transparent; border-color: transparent; padding: 3px 6px; text-decoration: underline; }}
QPushButton[kind="link"]:hover {{ background: {c.hover}; }}
QPushButton[kind="link"]:pressed {{ background: {c.line}; }}
QPushButton[kind="nav"] {{ background: transparent; border-color: transparent; text-align: left; padding: 5px 9px; color: {mix(c.dim, c.text, 0.35)}; }}
QPushButton[kind="nav"]:hover {{ background: {c.raised}; color: {c.text}; }}
QPushButton[kind="nav"]:checked {{ background: {c.hover}; color: {c.text}; font-weight: 600; }}
QPushButton[kind="choice"] {{ font-weight: 500; }}
QPushButton[kind="choice"]:checked {{ background: {c.accent}; border-color: {c.accent}; color: {c.on_accent}; }}
QPushButton:disabled, QPushButton[kind]:disabled, QPushButton[limit="true"] {{ color: {off}; border-color: {c.line}; background: {c.bg}; }}
QPushButton[kind="link"]:disabled {{ border-color: transparent; background: transparent; }}
QPushButton[kind="choice"]:checked:disabled {{ color: {c.bg}; background: {off}; }}
QPushButton[keyboard="true"] {{ border: 1px solid {c.accent}; background: {c.line}; color: {c.text}; }}
QPushButton[kind="primary"][keyboard="true"], QPushButton[kind="choice"][keyboard="true"]:checked {{ background: {c.accent}; color: {c.on_accent}; border: 2px solid {c.dim}; padding: 4px 11px; }}
QLineEdit {{ background: {c.bg}; border: 1px solid {c.edge}; padding: 5px 9px; selection-background-color: {c.accent}; selection-color: {c.on_accent}; placeholder-text-color: {c.dim}; }}
QLineEdit:focus {{ border-color: {c.accent}; }}
QPlainTextEdit {{ background: {c.bg}; border: 1px solid {c.line}; padding: 10px; selection-background-color: {c.accent}; selection-color: {c.on_accent}; }}
QPlainTextEdit[keyboard="true"], QTableView[keyboard="true"] {{ border: 1px solid {c.accent}; }}
QTableView, QListWidget {{ background: transparent; border: 1px solid transparent; gridline-color: transparent; selection-background-color: {c.hover}; selection-color: {c.text}; }}
QTableView::item {{ padding: 0 5px; border: 0; }}
QTableView::item:selected, QListWidget::item:selected {{ background: {c.hover}; color: {c.text}; }}
QListWidget::item {{ padding: 7px 10px; }}
QHeaderView {{ background: transparent; border: 0; }}
QHeaderView::section {{ background: {c.bg}; color: {c.dim}; border: 0; border-bottom: 1px solid {c.line}; padding: 5px 8px; }}
QTableView[fit="true"] {{ border: 0; }}
QTableView[fit="true"] QHeaderView::section:first {{ padding-left: 0; }}
QTableView[fit="true"] QHeaderView::section:last {{ padding-right: 0; }}
QTableView[fit="false"] QHeaderView::section:hover {{ color: {c.text}; }}
QHeaderView::up-arrow, QHeaderView::down-arrow {{ image: none; width: 0; height: 0; }}
QTableCornerButton::section {{ background: {c.bg}; border: 0; }}
QScrollBar {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ width: 10px; }}
QScrollBar:horizontal {{ height: 10px; }}
QScrollBar::handle {{ background: {c.edge}; margin: 2px 3px; min-height: 32px; min-width: 32px; }}
QScrollBar::handle:hover {{ background: {c.dim}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: 0; width: 0; height: 0; }}
QMenu {{ background: {c.bg}; border: 1px solid {c.edge}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; }}
QMenu::icon {{ padding-left: 10px; }}
QMenu::item:selected {{ background: {c.hover}; }}
QMenu::separator {{ height: 1px; background: {c.line}; margin: 4px 0; }}
QToolTip {{ background: {c.bg}; color: {c.text}; border: 1px solid {c.edge}; padding: 5px 8px; }}
""")