"""Line icons drawn on a 20 by 20 grid, coloured to match the theme."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from . import theme

SHAPES = {
    "checkup": '<path d="M5 3H4v5a4 4 0 0 0 8 0V3h-1"/><path d="M8 12v1.5a3.5 3.5 0 0 0 7 0V11"/><circle cx="15" cy="9.2" r="1.8"/>',
    "overview": '<path d="M2 10.5h3.5L8 4.5l4 11 2.5-5H18"/>',
    "cpu": '<rect x="5" y="5" width="10" height="10"/><path d="M8 2.5V5M12 2.5V5M8 15v2.5M12 15v2.5M2.5 8H5M2.5 12H5M15 8h2.5M15 12h2.5"/>',
    "memory": '<path d="M2.5 5.5h15v8h-15zM5.5 13.5V16M8.5 13.5V16M11.5 13.5V16M14.5 13.5V16M6 8.2v2.6M10 8.2v2.6M14 8.2v2.6"/>',
    "gpu": '<path d="M2.5 3.5v13M2.5 5.5h15v8h-15M5.5 13.5v2h6v-2"/><circle cx="12" cy="9.5" r="2.2"/><path d="M5.5 8v3"/>',
    "storage": '<rect x="3" y="3.5" width="14" height="5.6"/><rect x="3" y="11" width="14" height="5.6"/><path d="M6 6.3h.01M6 13.8h.01M10 6.3h4M10 13.8h4"/>',
    "battery": '<rect x="2" y="6" width="14" height="8"/><path d="M18 8.8v2.4M5 8.8v2.4M8 8.8v2.4"/>',
    "network": '<path d="M2.5 8a11 11 0 0 1 15 0M5 11a7.3 7.3 0 0 1 10 0M7.6 13.8a3.6 3.6 0 0 1 4.8 0M10 16.4h.01"/>',
    "processes": '<path d="M7.5 5H17M7.5 10H17M7.5 15H17M3.5 5h.01M3.5 10h.01M3.5 15h.01"/>',
    "findings": '<path d="M3 5l1.4 1.4L7 3.8M3 10.4l1.4 1.4L7 9.2M3 15.8l1.4 1.4L7 14.6M10 5.2h7M10 10.6h7M10 16h7"/>',
    "tests": '<path d="M7.5 3h5M8.3 3v5L4 15.2A1.3 1.3 0 0 0 5.2 17h9.6a1.3 1.3 0 0 0 1.2-1.8L11.7 8V3M6.3 12h7.4"/>',
    "logs": '<path d="M5 2.8h7l3.5 3.5v11H5zM11.8 3v3.6h3.6M7.6 10h5M7.6 13h5"/>',
    "history": '<path d="M3.2 10a6.8 6.8 0 1 0 2-4.8L3.2 7.2M3.2 3.4v3.8H7M10 6.4V10l2.6 1.8"/>',
    "report": '<path d="M10 3v9M6.6 8.8 10 12.2l3.4-3.4M3.5 13v3.5h13V13"/>',
    "settings": '<path d="M3 6h7M14 6h3M3 14h3M10 14h7"/><circle cx="12" cy="6" r="2"/><circle cx="8" cy="14" r="2"/>',
    "slow": '<path d="M3.2 14.5a7.6 7.6 0 1 1 13.6 0M10 12 6.4 8.2"/><circle cx="10" cy="12.2" r="1"/>',
    "shuts_off": '<path d="M10 3v6.5M6 5.2a6.4 6.4 0 1 0 8 0"/>',
    "freezes": '<path d="M10 2.5v15M3.5 6.2l13 7.6M16.5 6.2l-13 7.6M8 3.8 10 5.6l2-1.8M8 16.2l2-1.8 2 1.8"/>',
    "programs_crash": '<rect x="2.5" y="3.5" width="15" height="13"/><path d="M2.5 7h15M8 10l4 4M12 10l-4 4"/>',
    "hot": '<path d="M8 11.3V4.5a2 2 0 0 1 4 0v6.8a3.6 3.6 0 1 1-4 0zM10 8v6"/>',
    "internet": '<circle cx="10" cy="10" r="7.2"/><path d="M2.8 10h14.4M10 2.8c-4.4 4.6-4.4 9.8 0 14.4M10 2.8c4.4 4.6 4.4 9.8 0 14.4"/>',
    "screen": '<rect x="2.5" y="3.5" width="15" height="10"/><path d="M7 17h6M10 13.5V17"/>',
    "keyboard": '<rect x="2" y="5" width="16" height="10"/><path d="M5 8h.01M8 8h.01M11 8h.01M14 8h.01M6.5 12h7"/>',
    "sound": '<path d="M3 7.8v4.4h2.8L10 15.6V4.4L5.8 7.8zM12.8 7.4a3.8 3.8 0 0 1 0 5.2M15 5.2a7 7 0 0 1 0 9.6"/>',
    "wont_start": '<path d="M7 2.8v3.4M13 2.8v3.4M5 6.2h10v3a5 5 0 0 1-10 0zM10 14.2v3.2"/>',
    "fine": '<circle cx="10" cy="10" r="7.2"/><path d="M6.8 10.3l2.2 2.2 4.4-4.8"/>',
    "folder": '<path d="M2.5 5h5l1.8 2h8.2v9h-15z"/>',
    "file": '<path d="M5 2.8h7l3.5 3.5v11H5zM11.8 3v3.6h3.6"/>',
    "search": '<circle cx="8.8" cy="8.8" r="5.3"/><path d="M12.8 12.8 17 17"/>',
    "clear": '<path d="M5.5 5.5l9 9M14.5 5.5l-9 9"/>',
    "menu": '<path d="M3 5.5h14M3 10h14M3 14.5h14"/>',
    "temperature": '<path d="M8 11.3V4.5a2 2 0 0 1 4 0v6.8a3.6 3.6 0 1 1-4 0zM10 8v6"/>',
    "input": '<rect x="2" y="5" width="16" height="10"/><path d="M5 8h.01M8 8h.01M11 8h.01M14 8h.01M6.5 12h7"/>',
    "disk": '<rect x="3" y="3.5" width="14" height="5.6"/><rect x="3" y="11" width="14" height="5.6"/><path d="M6 6.3h.01M6 13.8h.01M10 6.3h4M10 13.8h4"/>',
    "display": '<rect x="2.5" y="3.5" width="15" height="10"/><path d="M7 17h6M10 13.5V17"/>',
}


@lru_cache(maxsize=256)
def pixmap(name: str, color: str, size: int, scale: float) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="none" stroke="{color}" stroke-width="1.5" '
           f'stroke-linecap="square" stroke-linejoin="miter">{SHAPES[name]}</svg>')
    result = QPixmap(QSize(round(size * scale), round(size * scale)))
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(result.rect()))
    painter.end()
    result.setDevicePixelRatio(scale)
    return result


NAV_SIZE = QSize(22, 18)  # wider than the drawing, which sets the gap before the title


def nav_icon(name: str) -> QIcon:
    result = QIcon()
    for scale in (1, 2):
        for color, state in ((theme.current.dim, QIcon.State.Off), (theme.current.accent, QIcon.State.On)):
            padded = QPixmap(NAV_SIZE * scale)
            padded.fill(Qt.GlobalColor.transparent)
            painter = QPainter(padded)
            painter.drawPixmap(QRectF(0, 0, 18 * scale, 18 * scale), pixmap(name, color, 18 * scale, 1), QRectF(0, 0, 18 * scale, 18 * scale))
            painter.end()
            padded.setDevicePixelRatio(scale)
            result.addPixmap(padded, QIcon.Mode.Normal, state)
    return result


def plain_icon(name: str, size: int = 16) -> QIcon:
    result = QIcon()
    for scale in (1, 2):
        result.addPixmap(pixmap(name, theme.current.dim, size, scale))
    return result


class Icon(QWidget):
    """An icon that follows the theme. `tone` is any colour name in theme.Colors."""

    def __init__(self, name: str, size: int = 20, tone: str = "dim") -> None:
        super().__init__()
        self._name, self._tone = name, tone
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.drawPixmap(0, 0, pixmap(self._name, getattr(theme.current, self._tone), self.width(), self.devicePixelRatioF()))