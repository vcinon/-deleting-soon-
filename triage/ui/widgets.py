"""Building blocks shared by the pages."""

from __future__ import annotations

import math

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPoint, QPointF, QRect, QRectF, QSize, QSortFilterProxyModel, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLayout, QPushButton, QSizePolicy, QStyledItemDelegate, QTableView, QVBoxLayout, QWidget,
)

from ..model import Finding, Severity, Step
from . import theme


def text(content: str = "", size: int = 13, weight: int = 400, tone: str = "", wrap: bool = True, mono: bool = False,
         digits: bool = False) -> QLabel:
    label = QLabel(content)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setFont(theme.font(size, weight, mono, digits))
    label.setWordWrap(wrap)
    if tone:
        label.setProperty("tone", tone)
    if wrap:
        policy = label.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
        policy.setHeightForWidth(True)
        label.setSizePolicy(policy)
        label.setMinimumWidth(40)
    return label


def dim(content: str = "", size: int = 12, wrap: bool = True) -> QLabel:
    return text(content, size, tone="dim", wrap=wrap)


def _restyle(widget: QWidget, name: str, value) -> None:
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def set_tone(label: QLabel, tone: str) -> None:
    _restyle(label, "tone", tone)


def button(title: str, action=None, kind: str = "") -> QPushButton:
    result = QPushButton(title)
    result.setCursor(Qt.CursorShape.PointingHandCursor)
    if kind:
        result.setProperty("kind", kind)
    if action:
        result.clicked.connect(lambda: action())
    return result


def rule_line() -> QFrame:
    line = QFrame()
    line.setObjectName("rule")
    line.setFixedHeight(1)
    return line


def column(*items, spacing: int = 8, margins: tuple[int, int, int, int] = (0, 0, 0, 0)) -> QVBoxLayout:
    layout = QVBoxLayout()
    layout.setSpacing(spacing)
    layout.setContentsMargins(*margins)
    for item in items:
        layout.addLayout(item) if hasattr(item, "addItem") and not isinstance(item, QWidget) else layout.addWidget(item)
    return layout


def line(*items, spacing: int = 8) -> QHBoxLayout:
    """A row of widgets; None adds stretch."""
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    layout.setContentsMargins(0, 0, 0, 0)
    for item in items:
        if item is None:
            layout.addStretch(1)
        elif isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return layout


def clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


class Panel(QFrame):
    """A titled block of content."""

    def __init__(self, title: str = "", note: str = "", *items) -> None:
        super().__init__()
        self.setObjectName("panel")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 13, 16, 16)
        self.body.setSpacing(10)
        self.note = dim(note)
        self.note.setVisible(bool(note))
        if title:
            self.title = text(title, 14, 600)
            self.body.addLayout(column(self.title, self.note, spacing=2))
        for item in items:
            self.body.addWidget(item) if isinstance(item, QWidget) else self.body.addLayout(item)

    def set_note(self, note: str) -> None:
        self.note.setText(note)
        self.note.setVisible(bool(note))


class Columns(QWidget):
    """Places widgets side by side, or stacked when there isn't room."""

    def __init__(self, *items: QWidget, breakpoint: int = 700, stretch: tuple[int, ...] = (), stack_order: tuple[int, ...] = ()) -> None:
        super().__init__()
        self._items, self._breakpoint = items, breakpoint
        self._stretch = stretch or (1,) * len(items)
        self._order = stack_order or tuple(range(len(items)))
        self._wide: bool | None = None
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(16)
        self._place(True)

    def _place(self, wide: bool) -> None:
        if wide == self._wide:
            return
        self._wide = wide
        for item in self._items:
            self._grid.removeWidget(item)
        for index, item in enumerate(self._items):
            if wide:
                self._grid.addWidget(item, 0, index, Qt.AlignmentFlag.AlignTop)
            else:
                self._grid.addWidget(item, self._order.index(index), 0)
            self._grid.setColumnStretch(index, self._stretch[index] if wide else int(index == 0))

    def resizeEvent(self, event) -> None:
        self._place(event.size().width() >= self._breakpoint)
        super().resizeEvent(event)

    def minimumSizeHint(self) -> QSize:
        return QSize(max(i.minimumSizeHint().width() for i in self._items), super().minimumSizeHint().height())


class Tiles(QWidget):
    """A grid that fits as many equal columns as the width allows."""

    def __init__(self, items: list[QWidget], minimum: int = 230) -> None:
        super().__init__()
        self._items, self._minimum, self._count = items, minimum, 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(10)
        self._place(3)

    def _place(self, count: int) -> None:
        if count == self._count:
            return
        for index in range(self._count):
            self._grid.setColumnStretch(index, 0)
        self._count = count
        for index, item in enumerate(self._items):
            self._grid.addWidget(item, index // count, index % count)
        for index in range(count):
            self._grid.setColumnStretch(index, 1)

    def resizeEvent(self, event) -> None:
        self._place(max(1, min(4, (event.size().width() + 10) // (self._minimum + 10))))
        super().resizeEvent(event)

    def minimumSizeHint(self) -> QSize:
        return QSize(self._minimum, super().minimumSizeHint().height())


class Row(QFrame):
    """A clickable area that also works from the keyboard."""

    clicked = Signal()

    def __init__(self, name: str = "row") -> None:
        super().__init__()
        self.setObjectName(name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)


class Mark(QWidget):
    """Severity as a shape, so it doesn't rely on colour."""

    def __init__(self, severity: Severity = Severity.UNKNOWN, size: int = 18) -> None:
        super().__init__()
        self.severity = severity
        self.setFixedSize(size, size)

    def set(self, severity: Severity) -> None:
        if severity != self.severity:
            self.severity = severity
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size, colors = self.width(), theme.current
        color = QColor(colors.of(self.severity))
        painter.translate(size / 2, size / 2)
        painter.scale(size / 18, size / 18)
        if self.severity in (Severity.WARN, Severity.CRIT):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            if self.severity == Severity.WARN:
                painter.drawPolygon(QPolygonF([QPointF(0, -8), QPointF(8.8, 7), QPointF(-8.8, 7)]))
                top, bottom, dot = -3, 2, 3.5
            else:
                painter.drawPolygon(QPolygonF([
                    QPointF(8.6 * math.cos(math.radians(a)), 8.6 * math.sin(math.radians(a))) for a in (22.5 + 45 * i for i in range(8))]))
                top, bottom, dot = -5, 1.5, 3
            painter.fillRect(QRectF(-1, top, 2, bottom - top), QColor(colors.bg))
            painter.fillRect(QRectF(-1, dot, 2, 2), QColor(colors.bg))
            return
        painter.setPen(QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
        if self.severity == Severity.OK:
            painter.drawPolyline(QPolygonF([QPointF(-5, 0.4), QPointF(-1.6, 3.8), QPointF(5.4, -3.8)]))
        elif self.severity == Severity.INFO:
            painter.drawEllipse(QPointF(0, 0), 7, 7)
            painter.fillRect(QRectF(-0.9, -4, 1.8, 1.8), color)
            painter.fillRect(QRectF(-0.9, -1, 1.8, 5), color)
        else:
            painter.drawLine(QPointF(-3.6, 0), QPointF(3.6, 0))


class Chevron(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.open = False
        self.setFixedSize(12, 12)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.current.dim), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
        shape = [QPointF(2, 4), QPointF(6, 8), QPointF(10, 4)] if self.open else [QPointF(4, 2), QPointF(8, 6), QPointF(4, 10)]
        painter.drawPolyline(QPolygonF(shape))


class Expander(QWidget):
    """A heading row that opens to show more."""

    toggled = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.head = Row()
        self.head.clicked.connect(lambda: self.set_open(not self.is_open))
        self._chevron = Chevron()
        self.inner = QWidget()
        self.content = column(spacing=12, margins=(37, 4, 12, 16))
        self.inner.setLayout(self.content)
        self.inner.hide()
        self.setLayout(column(self.head, self.inner, spacing=0))
        self.head.setAccessibleDescription("Closed")

    def build_head(self, *items) -> None:
        layout = line(*items, self._chevron, spacing=10)
        layout.setContentsMargins(8, 9, 10, 9)
        self.head.setLayout(layout)

    @property
    def is_open(self) -> bool:
        return self._chevron.open

    def set_open(self, value: bool) -> None:
        if value != self._chevron.open:
            self._chevron.open = value
            self._chevron.update()
            self.inner.setVisible(value)
            self.head.setAccessibleDescription("Open" if value else "Closed")
            self.toggled.emit(value)


class Facts(QWidget):
    """Pairs of names and values, updated in place. Names take what they need, within limits, so values stay close to them."""

    NARROWEST, WIDEST = 150, 200

    def __init__(self, rows=(), label_width: int = 0) -> None:
        super().__init__()
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(18)
        self._grid.setVerticalSpacing(6)
        self._grid.setColumnStretch(1, 1)
        self._least = label_width or self.NARROWEST
        self._values: dict[str, QLabel] = {}
        self._keys: list[str] = []
        self.set(rows)

    def set(self, rows) -> None:
        rows = [(k, str(v)) for k, v in rows]
        keys = [k for k, _ in rows]
        if keys != self._keys:
            clear(self._grid)
            self._values, self._keys = {}, keys
            metrics = QFontMetrics(theme.font(13))
            width = max(self._least, min(self.WIDEST, max((metrics.horizontalAdvance(k) + 2 for k in keys), default=0)))
            for index, (key, _) in enumerate(rows):
                name, value = dim(key, 13), text("")
                name.setFixedWidth(width)
                value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                self._grid.addWidget(name, index, 0, Qt.AlignmentFlag.AlignTop)
                self._grid.addWidget(value, index, 1, Qt.AlignmentFlag.AlignTop)
                self._values[key] = value
        for key, value in rows:
            if self._values[key].text() != value:
                self._values[key].setText(value)


class Bar(QWidget):
    """A filled share of a whole, optionally in several parts."""

    def __init__(self, height: int = 8) -> None:
        super().__init__()
        self._parts: list[tuple[float, str]] = []
        self.setFixedHeight(height)
        self.setMinimumWidth(40)

    def set(self, percent: float, tone: str = "accent") -> None:
        self.set_parts([(percent, tone)])

    def set_parts(self, parts: list[tuple[float, str]]) -> None:
        if parts != self._parts:
            self._parts = parts
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.current.line))
        left = 0.0
        for percent, tone in self._parts:
            width = self.width() * max(0.0, min(100.0, percent)) / 100
            color = QColor(theme.current.accent if tone == "soft" else getattr(theme.current, tone))
            if tone == "soft":
                color.setAlphaF(0.4)
            painter.fillRect(QRectF(left, 0, width, self.height()), color)
            left += width


class Flow(QLayout):
    """Lays items out like words, wrapping when a line is full."""

    def __init__(self, spacing: int = 6) -> None:
        super().__init__()
        self._items: list = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, True)

    def sizeHint(self) -> QSize:
        widths = [i.sizeHint().width() for i in self._items if not i.isEmpty()]
        width = sum(widths) + self.spacing() * max(0, len(widths) - 1)
        return QSize(width, self.minimumSize().height())

    def minimumSize(self) -> QSize:
        hints = [i.sizeHint() for i in self._items if not i.isEmpty()]
        return QSize(max((h.width() for h in hints), default=0), max((h.height() for h in hints), default=0))

    def _arrange(self, rect: QRect, apply: bool) -> int:
        x, y, tallest = rect.x(), rect.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            if x > rect.x() and x + hint.width() > rect.right() + 1:
                x, y, tallest = rect.x(), y + tallest + self.spacing(), 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self.spacing()
            tallest = max(tallest, hint.height())
        return y + tallest - rect.y()


class Choice(QWidget):
    """A few options of which one is active."""

    chosen = Signal(object)

    def __init__(self, options: list[tuple[str, object]], value=None) -> None:
        super().__init__()
        self._group = QButtonGroup(self)
        self._values = []
        layout = Flow()
        for index, (title, option) in enumerate(options):
            item = button(title, kind="choice")
            item.setCheckable(True)
            item.setChecked(option == value and value is not None)
            self._group.addButton(item, index)
            self._values.append(option)
            layout.addWidget(item)
        self.setLayout(layout)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self._group.idClicked.connect(lambda i: self.chosen.emit(self._values[i]))

    @property
    def value(self):
        index = self._group.checkedId()
        return self._values[index] if index >= 0 else None

    def set_value(self, value) -> None:
        if value in self._values:
            self._group.button(self._values.index(value)).setChecked(True)


class Switch(QAbstractButton):
    def __init__(self, checked: bool, name: str) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setAccessibleName(name)
        self.setFixedSize(40, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, _event) -> None:
        painter, colors = QPainter(self), theme.current
        on, focused = self.isChecked(), bool(self.property("keyboard"))
        fill = colors.accent if on else colors.hover if self.underMouse() else colors.bg
        frame = (colors.dim if on else colors.accent) if focused else colors.accent if on else colors.dim if self.underMouse() else colors.edge
        painter.fillRect(0, 2, 40, 20, QColor(frame))
        edge = 2 if focused else 1
        painter.fillRect(edge, 2 + edge, 40 - 2 * edge, 20 - 2 * edge, QColor(fill))
        painter.fillRect(24 if on else 4, 6, 12, 12, QColor(colors.on_accent if on else colors.dim))


class Stepper(QWidget):
    changed = Signal(int)

    def __init__(self, value: int, low: int, high: int, step: int, unit: str, name: str) -> None:
        super().__init__()
        self.value, self._low, self._high, self._step, self._unit = value, low, high, step, unit
        self._label = text("", wrap=False, digits=True)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setFixedWidth(62)
        less, more = self._ends = button("−", lambda: self._move(-1)), button("+", lambda: self._move(1))
        less.setAccessibleName(f"Lower {name}")
        more.setAccessibleName(f"Raise {name}")
        for item in (less, more):
            item.setFixedWidth(38)
            item.setAutoRepeat(True)
        self.setLayout(line(less, self._label, more, spacing=4))
        self._show()

    def _show(self) -> None:
        self._label.setText(f"{self.value}{self._unit}")
        for item, limit in zip(self._ends, (self._low, self._high)):  # only looks disabled, as really disabling it would move the focus
            _restyle(item, "limit", self.value == limit)

    def _move(self, direction: int) -> None:
        value = max(self._low, min(self._high, self.value + direction * self._step))
        if value != self.value:
            self.value = value
            self._show()
            self.changed.emit(value)


class Command(QWidget):
    """A terminal command with a copy button."""

    def __init__(self, command: str) -> None:
        super().__init__()
        label = text(command, 12, mono=True)
        label.setProperty("code", "true")
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        copy = button("Copied", kind="link")
        copy.setFixedWidth(copy.fontMetrics().horizontalAdvance("Copied") + 18)
        copy.setText("Copy")

        def run() -> None:
            QGuiApplication.clipboard().setText(command)
            copy.setText("Copied")
            QTimer.singleShot(1500, copy, lambda: copy.setText("Copy"))
        copy.clicked.connect(run)
        self.setLayout(line(label, copy))


def steps_view(steps: list[Step] | tuple[Step, ...]) -> QWidget:
    holder = QWidget()
    layout = QGridLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setHorizontalSpacing(8)
    layout.setVerticalSpacing(6)
    layout.setColumnStretch(1, 1)
    row = 0
    for number, step in enumerate(steps, 1):
        layout.addWidget(dim(f"{number}.", 13, wrap=False), row, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(text(step.text), row, 1)
        row += 1
        if step.command:
            layout.addWidget(Command(step.command), row, 1)
            row += 1
    return holder


class FindingView(Expander):
    """One finding: what's wrong, how it was measured and what to do."""

    go = Signal(str)
    ignore = Signal(str)

    def __init__(self, finding: Finding, page_name: str = "", ignorable: bool = True) -> None:
        super().__init__()
        self._mark = Mark(finding.severity)
        self._title = text("", 13, 600)
        self._word = dim("", wrap=False)
        self.build_head(self._mark, self._title, self._word)
        self._detail, self._evidence = text(""), Facts()
        self._steps_key: tuple = ()
        self._steps_box = column(spacing=8)
        self.content.addWidget(self._detail)
        self.content.addWidget(self._evidence)
        self.content.addLayout(self._steps_box)
        actions = []
        if page_name:
            actions.append(button(f"Open {page_name}", lambda: self.go.emit(self.finding.page)))
        self._ignore = button("Ignore this", lambda: self.ignore.emit(self.finding.id), "link") if ignorable else None
        if self._ignore:
            actions.append(self._ignore)
        if actions:
            self.content.addLayout(line(*actions, None))
        self.update_finding(finding)

    def update_finding(self, finding: Finding) -> None:
        self.finding = finding
        self._mark.set(finding.severity)
        self._title.setText(finding.title)
        self._word.setText(finding.severity.word if finding.severity >= Severity.INFO else "")
        self.head.setAccessibleName(f"{finding.severity.word}: {finding.title}")
        self._detail.setText(finding.detail)
        self._detail.setVisible(bool(finding.detail))
        self._evidence.set(finding.evidence)
        self._evidence.setVisible(bool(finding.evidence))
        if self._ignore:
            self._ignore.setVisible(finding.severity >= Severity.INFO)
        key = tuple((s.text, s.command) for s in finding.steps)
        if key != self._steps_key:
            self._steps_key = key
            clear(self._steps_box)
            if finding.steps:
                self._steps_box.addWidget(text("What to do", 13, 600))
                self._steps_box.addWidget(steps_view(finding.steps))


class FindingList(QWidget):
    """Keeps finding rows alive between updates, so an open one stays open."""

    go = Signal(str)
    ignore = Signal(str)

    def __init__(self, page_names: dict[str, str], empty: str = "", ignorable: bool = True) -> None:
        super().__init__()
        self._names, self._ignorable = page_names, ignorable
        self._views: dict[str, FindingView] = {}
        self._order: list[str] = []
        self._empty = dim(empty, 13)
        self._layout = column(self._empty, spacing=2)
        self.setLayout(self._layout)

    def set(self, findings: list[Finding]) -> None:
        order = [f.id for f in findings]
        for gone in [i for i in self._views if i not in order]:
            view = self._views.pop(gone)
            self._layout.removeWidget(view)
            view.hide()
            view.deleteLater()
        for finding in findings:
            if finding.id in self._views:
                self._views[finding.id].update_finding(finding)
            else:
                view = FindingView(finding, self._names.get(finding.page, ""), self._ignorable)
                view.go.connect(self.go)
                view.ignore.connect(self.ignore)
                self._views[finding.id] = view
        if order != self._order:
            for index, finding_id in enumerate(order):
                self._layout.insertWidget(index, self._views[finding_id])
            self._order = order
        self._empty.setVisible(not findings and bool(self._empty.text()))

    def open(self, finding_id: str) -> None:
        if finding_id in self._views:
            self._views[finding_id].set_open(True)


class TableModel(QAbstractTableModel):
    """Rows of objects; each column is (title, text, sort key, right aligned)."""

    def __init__(self, columns, key, tone=None) -> None:
        super().__init__()
        self.columns, self._key, self._tone = columns, key, tone
        self.rows: list = []
        self._sorted: tuple[int, Qt.SortOrder] | None = None

    def set_sorted(self, section: int, order: Qt.SortOrder) -> None:
        self._sorted = section, order
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(self.columns) - 1)

    def set_rows(self, rows: list) -> None:
        fresh = {self._key(row): row for row in rows}
        for index in range(len(self.rows) - 1, -1, -1):
            if self._key(self.rows[index]) not in fresh:
                self.beginRemoveRows(QModelIndex(), index, index)
                del self.rows[index]
                self.endRemoveRows()
        for index, row in enumerate(self.rows):
            self.rows[index] = fresh.pop(self._key(row))
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.columns) - 1))
        if fresh:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(fresh) - 1)
            self.rows.extend(fresh.values())
            self.endInsertRows()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            title, _, _, right = self.columns[section]
            if role == Qt.ItemDataRole.DisplayRole:
                if self._sorted is None or self._sorted[0] != section:
                    return title
                arrow = "↑" if self._sorted[1] == Qt.SortOrder.AscendingOrder else "↓"
                return f"{arrow} {title}" if right else f"{title} {arrow}"
            if role == Qt.ItemDataRole.InitialSortOrderRole:
                return Qt.SortOrder.DescendingOrder if right else Qt.SortOrder.AscendingOrder
            if role == Qt.ItemDataRole.TextAlignmentRole:
                side = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
                return side | Qt.AlignmentFlag.AlignVCenter
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row, spec = self.rows[index.row()], self.columns[index.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            return spec[1](row)
        if role == Qt.ItemDataRole.UserRole:
            return spec[2](row)
        if role == Qt.ItemDataRole.ToolTipRole and not spec[3]:
            return spec[1](row)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            side = Qt.AlignmentFlag.AlignRight if spec[3] else Qt.AlignmentFlag.AlignLeft
            return side | Qt.AlignmentFlag.AlignVCenter
        if role == Qt.ItemDataRole.ForegroundRole and self._tone:
            tone = self._tone(row, index.column())
            return QColor(getattr(theme.current, tone)) if tone else None
        return None


class _Flush(QStyledItemDelegate):
    """Lines the outer cells up with the edges of the panel around the table."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        table = self.parent()
        visible = [i for i in range(index.model().columnCount()) if not table.isColumnHidden(i)]
        option.rect = option.rect.adjusted(-8 if index.column() == visible[0] else 0, 0, 8 if index.column() == visible[-1] else 0, 0)


class Table(QTableView):
    """A table without scrolling sideways: when there isn't room, the first column shrinks and the last ones are left out."""

    def __init__(self, columns, key, stretch: int = 0, widths: dict[int, int] | None = None, tone=None, sort: tuple[int, bool] | None = None,
                 fit: bool = False) -> None:
        super().__init__()
        self.source = TableModel(columns, key, tone)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.source)
        self.proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setModel(self.proxy)
        self._fit, self._stretch = fit, stretch
        self.setProperty("fit", fit)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTabKeyNavigation(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(28)
        head = self.horizontalHeader()
        head.setHighlightSections(False)
        head.setMinimumSectionSize(50)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        metrics = QFontMetrics(theme.font(13))
        self._widths = {}
        for index, spec in enumerate(columns):
            head.setSectionResizeMode(index, QHeaderView.ResizeMode.Stretch if index == stretch else QHeaderView.ResizeMode.Fixed)
            if index != stretch:
                needed = metrics.horizontalAdvance(spec[0] + (" ↓" if sort else "")) + 20
                self._widths[index] = max(needed, (widths or {}).get(index, 100))
                self.setColumnWidth(index, self._widths[index])
        if sort:
            head.sortIndicatorChanged.connect(self.source.set_sorted)
            self.setSortingEnabled(True)
            self.sortByColumn(sort[0], Qt.SortOrder.DescendingOrder if sort[1] else Qt.SortOrder.AscendingOrder)
        if fit:
            self.setItemDelegate(_Flush(self))
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)

    def set_rows(self, rows: list) -> None:
        self.source.set_rows(rows)
        if self._fit:
            self.setFixedHeight(self.horizontalHeader().sizeHint().height() + 28 * len(rows))

    def resizeEvent(self, event) -> None:
        room = event.size().width() - (150 if self._stretch == 0 else 90)
        widths = dict(self._widths)
        if 0 in widths:
            widths[0] = max(min(130, widths[0]), min(widths[0], room - sum(w for i, w in widths.items() if i)))
        for index in sorted(widths, reverse=True):
            if index > 1 and sum(widths.values()) > room:
                del widths[index]
        for index in self._widths:
            self.setColumnHidden(index, index not in widths)
            if index in widths:
                self.setColumnWidth(index, widths[index])
        super().resizeEvent(event)

    def wheelEvent(self, event) -> None:
        event.ignore() if self._fit else super().wheelEvent(event)

    def selected(self):
        rows = self.selectionModel().selectedRows()
        return self.source.rows[self.proxy.mapToSource(rows[0]).row()] if rows else None