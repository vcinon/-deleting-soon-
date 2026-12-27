from __future__ import annotations

import time

from ... import fmt
from ...history import Event
from ..base import Page
from ..charts import Chart, Trace
from ..widgets import Choice, Columns, Mark, Panel, button, clear, column, dim, line, rule_line, text

FEW = 6
REDRAW_EVERY = 15


class HistoryPage(Page):
    id, title, group = "history", "History", "Diagnose"

    def build(self) -> None:
        self._hours, self._all, self._drawn_at = 24, False, 0.0
        self._drawn: tuple | None = None
        choice = Choice([("6 hours", 6), ("Day", 24), ("Week", 168)], 24)
        choice.chosen.connect(self._pick)
        self.actions.addWidget(choice)
        self._charts = {
            "temp": Chart(show=fmt.temp, top=110, crit=96, height=120, name="Temperature"), "cpu": Chart(warn=90, height=120, name="Processor"),
            "mem": Chart(crit=96, height=120, name="Memory"), "disk": Chart(warn=90, height=120, name="Drive activity"),
            "rx": Chart(show=fmt.rate, top=None, height=120, name="Download"), "battery": Chart(height=120, name="Battery charge"),
        }
        self._titles = {"temp": "Temperature", "cpu": "Processor", "mem": "Memory", "disk": "Drive activity", "rx": "Download", "battery": "Battery charge"}
        self._panels = {metric: Panel(self._titles[metric], "", chart) for metric, chart in self._charts.items()}
        self._events = column(spacing=0)
        self.body.addWidget(Panel("Problems", "", self._events))
        panels = list(self._panels.values())
        for left, right in zip(panels[::2], panels[1::2]):
            self.body.addWidget(Columns(left, right))

    def _pick(self, hours: int) -> None:
        self._hours, self._all = hours, False
        self.shown()

    def refresh(self) -> None:
        if time.time() - self._drawn_at >= REDRAW_EVERY:
            self.shown()

    def shown(self) -> None:
        now = self._drawn_at = time.time()
        since, config = now - self._hours * 3600, self.engine.config
        self.set_sub(f"Kept on this computer for {fmt.plural(config.history_days, 'day')}, only while Triage is running. Gaps are times it wasn't.")
        self._charts["temp"].warn, self._charts["mem"].warn = config.temp_warn, config.memory_warn
        for metric, chart in self._charts.items():
            points = self.engine.history.samples(metric, since)
            chart.set([Trace(self._titles[metric], points)], since, now)
            self._panels[metric].set_note("" if len(points) > 1 else "No readings in this period yet.")
            if metric == "battery":
                self._panels[metric].setVisible(bool(points) or self.engine.snap is None or self.engine.snap.battery is not None)
        self._show_events(self.engine.history.events(since))

    def _show_events(self, events: list[Event]) -> None:
        if self._drawn == (events, self._all):
            return
        self._drawn = (events, self._all)
        clear(self._events)
        if not events:
            self._events.addWidget(text("No problems in this period."))
        shown = events if self._all else events[:FEW]
        for index, event in enumerate(shown):
            if index:
                self._events.addWidget(rule_line())
            row = line(Mark(event.severity), column(text(event.title, 13, 500), dim(self._when(event)), spacing=1), spacing=10)
            row.setContentsMargins(0, 8 if index else 0, 0, 8 if index + 1 < len(events) else 0)
            self._events.addLayout(row)
        if len(events) > FEW:
            more = button("Show fewer" if self._all else f"Show all {len(events)}", self._toggle_all)
            self._events.addWidget(rule_line())
            self._events.addSpacing(10)
            self._events.addLayout(line(more, None))

    @staticmethod
    def _when(event: Event) -> str:
        if event.ended is None:
            return f"{fmt.clock(event.started)}, still going on"
        lasted = event.ended - event.started
        return f"{fmt.clock(event.started)}, lasted " + (fmt.duration(lasted) if lasted >= 60 else "under a minute")

    def _toggle_all(self) -> None:
        self._all = not self._all
        self.shown()
