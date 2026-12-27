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


def _gap(points: Points) -> float:
    """How far apart two readings can be before the line between them would be made up."""
    steps = sorted(b[0] - a[0] for a, b in zip(points, points[1:]))
    return max(12.0, steps[len(steps) // 2] * 4 if steps else 0.0)


class Chart(QWidget):
    """A reading over time. The line changes colour only above its warning level."""

    EMPTY = "No readings yet"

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
            if trace.soft:
                self._stroke(painter, path, None, QColor(colors.dim))
                continue
            floor = area.bottom() + 2
            for tone, high in self._bands(place, area):  # each stretch of the scale is painted once, in its own colour
                if high < floor:
                    painter.save()
                    painter.setClipRect(QRectF(area.left(), high, area.width(), floor - high), Qt.ClipOperation.IntersectClip)
                    self._stroke(painter, path, fill, QColor(tone))
                    painter.restore()
                    floor = high
        painter.restore()
        if self._axis and not any(t.points for t in self._traces):
            painter.setFont(theme.font(12))
            painter.setPen(QColor(colors.dim))
            painter.drawText(area.adjusted(0, 0, 0, -area.height() / 2), Qt.AlignmentFlag.AlignCenter, self.EMPTY)
        if self._axis and len(self._traces) > 1:
            self._paint_names(painter)
        if self._hover is not None and self._traces:
            self._paint_hover(painter, area, span, place)

    def _bands(self, place, area: QRectF) -> list[tuple[str, float]]:
        """The colours from the bottom up, each with the height where it ends."""
        colors, tone, bands = theme.current, theme.current.accent, []
        for level, following in ((self.warn, colors.warn), (self.crit, colors.crit)):
            if level is not None:
                bands.append((tone, round(place(0, level).y())))
                tone = following
        return [*bands, (tone, area.top() - 2)]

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
        gap = _gap(points)
        section: list[QPointF] = []

        def finish() -> None:
            if len(section) == 1:  # a lone reading has no line to be part of
                path.moveTo(section[0] - QPointF(1.5, 0))
                path.lineTo(section[0] + QPointF(1.5, 0))
            elif section:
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
            wide = painter.fontMetrics().horizontalAdvance
            if wide(middle) / 2 + max(wide(left), wide(right)) + 12 > area.width() / 2:
                middle = ""
        row = QRectF(area.left(), area.bottom() + 4, area.width(), 15)
        painter.drawText(row, Qt.AlignmentFlag.AlignLeft, left)
        painter.drawText(row, Qt.AlignmentFlag.AlignHCenter, middle)
        painter.drawText(row, Qt.AlignmentFlag.AlignRight, right)

    def _paint_hover(self, painter: QPainter, area: QRectF, span: float, place) -> None:
        wanted = self._start + (min(max(self._hover, area.left()), area.right()) - area.left()) / max(1, area.width()) * span
        near, lines, x = 24 / max(1, area.width()) * span, [], None
        spots: list[QPointF] = []
        for trace in self._traces:
            if not trace.points:
                continue
            ts, value = min(trace.points, key=lambda p: abs(p[0] - wanted))
            if abs(ts - wanted) > max(near, _gap(trace.points)):
                continue
            spots.append(place(ts, value))
            x = round(spots[-1].x()) + 0.5
            lines.append((f"{trace.name} " if len(self._traces) > 1 else "") + self._show(value))
            stamp = ts
        if x is None:
            return
        painter.setPen(QPen(QColor(theme.current.dim), 1))
        painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
        for spot in spots:
            painter.fillRect(QRectF(round(spot.x()) - 2, round(spot.y()) - 2, 5, 5), QColor(theme.current.text))
        lines.append(time.strftime("%H:%M:%S" if span <= 90000 else "%d %b %H:%M", time.localtime(stamp)))
        painter.setFont(theme.font(12))
        metrics = QFontMetricsF(painter.font())
        content = metrics.elidedText("   ".join(lines), Qt.TextElideMode.ElideRight, self.width() - 17)
        width = round(metrics.horizontalAdvance(content)) + 16
        top = round(area.top())
        if min(s.y() for s in spots) < top + 26 < area.bottom() - 26:  # keep the reading itself in view
            top = round(area.bottom()) - 25
        box = QRectF(max(0, min(round(x - width / 2), self.width() - width - 1)) + 0.5, top + 0.5, width, 21)
        painter.setPen(QPen(QColor(theme.current.edge), 1))
        painter.setBrush(QColor(theme.current.bg))
        painter.drawRect(box)
        painter.setPen(QColor(theme.current.text))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, content)