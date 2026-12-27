from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget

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
