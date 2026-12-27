from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea, QScrollBar, QVBoxLayout, QWidget

from .. import fmt
from .charts import Chart, Trace
from .engine import Engine
from .widgets import Choice, column, dim, line, text

RANGES = [("1 min", 60), ("5 min", 300), ("1 hour", 3600)]


def level_tone(value: float | None, warn: float, crit: float) -> str:
    return "" if value is None or value < warn else "crit" if value >= crit else "warn"


def battery_state(battery) -> str:
    if battery.seconds_left and battery.status == "Discharging":
        return f"{fmt.duration(battery.seconds_left)} left"
    if battery.seconds_left and battery.status == "Charging":
        return f"Full in {fmt.duration(battery.seconds_left)}"
    return {"Discharging": "On battery", "Not charging": "Plugged in", "Full": "Full, plugged in"}.get(battery.status, battery.status)


class Page(QWidget):
    """One screen: a heading, optional actions, and a body that scrolls if needed."""

    id = ""
    title = ""
    group = ""
    subtitle = ""
    scrolls = True

    def __init__(self, engine: Engine, window) -> None:
        super().__init__()
        self.setObjectName("page")
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.engine, self.window_ = engine, window
        self.heading = text(self.title, 21, 600)
        self.heading.setMinimumHeight(30)  # as tall as the buttons beside it, so every page starts at the same height
        self.sub = dim(self.subtitle, 13)
        self.sub.setVisible(bool(self.subtitle))
        self.actions = line()
        top = line(column(self.heading, self.sub, spacing=2), self.actions, spacing=16)
        top.setAlignment(self.actions, Qt.AlignmentFlag.AlignTop)
        self.body = QVBoxLayout()
        self.body.setSpacing(16)
        inside = column(top, self.body, spacing=18, margins=(24, 20, 24, 24))
        self.build()
        if not self.scrolls:
            self.setLayout(inside)
            return
        inside.addStretch(1)
        content = QWidget()
        content.setObjectName("content")
        content.setLayout(inside)
        self.area = QScrollArea()
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.area.setWidget(content)
        self.setLayout(column(self.area, spacing=0))
        bar = self.area.verticalScrollBar()  # its width comes out of the margin, so content doesn't move when it appears
        bar.rangeChanged.connect(lambda _, last: inside.setContentsMargins(24, 20, 14 if last else 24, 24))

    def keyPressEvent(self, event) -> None:
        moves = {Qt.Key.Key_Down: QScrollBar.SliderAction.SliderSingleStepAdd, Qt.Key.Key_Up: QScrollBar.SliderAction.SliderSingleStepSub,
                 Qt.Key.Key_PageDown: QScrollBar.SliderAction.SliderPageStepAdd, Qt.Key.Key_PageUp: QScrollBar.SliderAction.SliderPageStepSub,
                 Qt.Key.Key_Space: QScrollBar.SliderAction.SliderPageStepAdd,
                 Qt.Key.Key_Home: QScrollBar.SliderAction.SliderToMinimum, Qt.Key.Key_End: QScrollBar.SliderAction.SliderToMaximum}
        if self.scrolls and event.key() in moves:
            self.area.verticalScrollBar().triggerAction(moves[event.key()])
        else:
            super().keyPressEvent(event)

    def set_sub(self, content: str) -> None:
        self.sub.setText(content)
        self.sub.setVisible(bool(content))

    def build(self) -> None:
        raise NotImplementedError

    def refresh(self) -> None:
        """Called with every new reading while the page is on screen."""

    def shown(self) -> None:
        """Called when the page is opened."""


class ChartPage(Page):
    """A monitoring page led by one large chart with a time range."""

    def range_choice(self) -> Choice:
        self.span = 300
        choice = Choice(RANGES, 300)

        def pick(seconds: int) -> None:
            self.span = seconds
            self.refresh()
        choice.chosen.connect(pick)
        self.actions.addWidget(choice)
        return choice

    def plot(self, chart: Chart, *names, titles: tuple[str, ...] = ()) -> None:
        now = self.engine.snap.ts
        chart.set([Trace(titles[i] if titles else n, self.engine.series.points(n, self.span), soft=i > 0)
                   for i, n in enumerate(names)], now - self.span, now)
