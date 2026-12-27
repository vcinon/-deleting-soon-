from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import fmt
from . import theme

Points = list[tuple[float, float]]


@dataclass
class Trace:
    name: str
    points: Points
    soft: bool = False


class Chart(QWidget):
    """A reading over time. The line changes colour only above its warning level."""

    def __init__(self, show: Callable[[float], str] = fmt.pct, top: float | None = 100, warn: float | None = None,
                 crit: float | None = None, height: int = 150, axis: bool = True, name: str = "") -> None:
        super().__init__()
        self._show, self._top, self.warn, self.crit, self._axis = show, top, warn, crit, axis
        self._traces: list[Trace] = []
        self._start = self._end = 0.0
        self._hover: float | None = None
        self._margin = 46.0
        self.setMinimumHeight(height)
        self.setMaximumHeight(height)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        if name:
            self.setAccessibleName(f"{name} over time")

    def set(self, traces: list[Trace], start: float, end: float) -> None:
        self._traces, self._start, self._end = traces, start, end
        if self._axis:
            metrics, ceiling = QFontMetricsF(theme.font(11, digits=True)), self._ceiling()
            self._margin = 10 + max(metrics.horizontalAdvance(self._show(ceiling * share)) for share in (0, 0.5, 1))
        self.update()

    def leaveEvent(self, _event) -> None:
        self._hover = None
        self.update()

    def mouseMoveEvent(self, event) -> None:
        self._hover = event.position().x()
        self.update()
        event.ignore()

    def _area(self) -> QRectF:
        return QRectF(self.rect()).adjusted(0, 22 if len(self._traces) > 1 else 6, -self._margin, -20) if self._axis else QRectF(self.rect()).adjusted(0, 3, 0, -3)

    def _ceiling(self) -> float:
        if self._top is not None:
            return self._top
        peak = max((v for t in self._traces for _, v in t.points), default=0.0)
        scale = 1000.0
        for step in range(40):
            for factor in (1, 2, 5):
                if peak <= factor * scale:
                    return factor * scale
            scale *= 10
        return peak

    def paintEvent(self, _event) -> None:
        painter, colors, area = QPainter(self), theme.current, self._area()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ceiling, span = self._ceiling(), max(1.0, self._end - self._start)

        def place(ts: float, value: float) -> QPointF:
            return QPointF(area.left() + (ts - self._start) / span * area.width(),
                           area.bottom() - min(1.0, max(0.0, value / ceiling)) * area.height())

        painter.setPen(QPen(QColor(colors.line), 1))
        for share in (0, 0.5, 1) if self._axis else (0,):
            y = round(area.bottom() - share * area.height()) + 0.5
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
        if self._axis:
            self._paint_axis(painter, area, ceiling, span)

        painter.save()
        painter.setClipRect(area.adjusted(0, -2, 0, 2))
        for trace in sorted(self._traces, key=lambda t: not t.soft):
            path, fill = self._paths(trace.points, place, area)
            color = QColor(colors.dim if trace.soft else colors.accent)
            self._stroke(painter, path, None if trace.soft else fill, color)
            if trace.soft:
                continue
            for level, tone in ((self.warn, colors.warn), (self.crit, colors.crit)):
                if level is None:
                    continue
                painter.save()
                painter.setClipRect(QRectF(area.left(), area.top() - 2, area.width(), place(0, level).y() - area.top() + 2),
                                    Qt.ClipOperation.IntersectClip)
                self._stroke(painter, path, fill, QColor(tone))
                painter.restore()
        painter.restore()
        if self._axis and len(self._traces) > 1:
            self._paint_names(painter)
        if self._hover is not None and self._traces:
            self._paint_hover(painter, area, span, place)

    def _paint_names(self, painter: QPainter) -> None:
        painter.setFont(theme.font(12))
        x = 0.0
        for trace in self._traces:
            painter.fillRect(QRectF(x, 7, 12, 2), QColor(theme.current.dim if trace.soft else theme.current.accent))
            painter.setPen(QColor(theme.current.dim))
            painter.drawText(QPointF(x + 18, 12), trace.name)
            x += 36 + QFontMetricsF(painter.font()).horizontalAdvance(trace.name)

    @staticmethod
    def _stroke(painter: QPainter, path: QPainterPath, fill: QPainterPath | None, color: QColor) -> None:
        if fill is not None:
            shade = QColor(color)
            shade.setAlphaF(0.13)
            painter.fillPath(fill, shade)
        painter.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.BevelJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

    @staticmethod
    def _paths(points: Points, place, area: QRectF) -> tuple[QPainterPath, QPainterPath]:
        path, fill = QPainterPath(), QPainterPath()
        if len(points) < 2:
            return path, fill
        steps = sorted(b[0] - a[0] for a, b in zip(points, points[1:]))
        gap = max(12.0, steps[len(steps) // 2] * 4)
        section: list[QPointF] = []

        def finish() -> None:
            if len(section) > 1:
                path.moveTo(section[0])
                fill.moveTo(section[0].x(), area.bottom())
                for point in section:
                    path.lineTo(point)
                    fill.lineTo(point)
                fill.lineTo(section[-1].x(), area.bottom())
                fill.closeSubpath()
        before = None
        for ts, value in points:
            if before is not None and ts - before > gap:
                finish()
                section = []
            section.append(place(ts, value))
            before = ts
        finish()
        return path, fill

    def _paint_axis(self, painter: QPainter, area: QRectF, ceiling: float, span: float) -> None:
        painter.setFont(theme.font(11, digits=True))
        painter.setPen(QColor(theme.current.dim))
        for share in (0, 0.5, 1):
            y = area.bottom() - share * area.height()
            painter.drawText(QRectF(area.right() + 8, y - 8, self._margin, 16), Qt.AlignmentFlag.AlignVCenter, self._show(ceiling * share))
        if span <= 3700:
            left, middle, right = f"{fmt.duration(span)} ago", "", "now"
        else:
            left, middle, right = fmt.clock(self._start), fmt.clock(self._start + span / 2), "now"
        row = QRectF(area.left(), area.bottom() + 4, area.width(), 15)
        painter.drawText(row, Qt.AlignmentFlag.AlignLeft, left)
        painter.drawText(row, Qt.AlignmentFlag.AlignHCenter, middle)
        painter.drawText(row, Qt.AlignmentFlag.AlignRight, right)

    def _paint_hover(self, painter: QPainter, area: QRectF, span: float, place) -> None:
        wanted = self._start + (min(max(self._hover, area.left()), area.right()) - area.left()) / max(1, area.width()) * span
        lines, x = [], None
        for trace in self._traces:
            if not trace.points:
                continue
            ts, value = min(trace.points, key=lambda p: abs(p[0] - wanted))
            spot = place(ts, value)
            x = spot.x()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.current.text))
            painter.drawEllipse(spot, 3, 3)
            lines.append((f"{trace.name} " if len(self._traces) > 1 else "") + self._show(value))
            stamp = ts
        if x is None:
            return
        painter.setPen(QPen(QColor(theme.current.dim), 1))
        painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
        lines.append(time.strftime("%H:%M:%S" if span <= 90000 else "%d %b %H:%M", time.localtime(stamp)))
        painter.setFont(theme.font(12))
        metrics = QFontMetricsF(painter.font())
        content = "   ".join(lines)
        width = metrics.horizontalAdvance(content) + 16
        box = QRectF(min(max(0.0, x - width / 2), self.width() - width), area.top(), width, 22)
        painter.setPen(QPen(QColor(theme.current.edge), 1))
        painter.setBrush(QColor(theme.current.bg))
        painter.drawRect(box)
        painter.setPen(QColor(theme.current.text))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, content)