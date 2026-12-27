from __future__ import annotations

import time


from ... import fmt
from ..base import Page
from ..charts import Chart, Trace
from ..widgets import Choice, Columns, Mark, Panel, clear, column, dim, line, rule_line, text


class HistoryPage(Page):
    id, title, group = "history", "History", "Diagnose"

    def build(self) -> None:
        self._hours = 24
        choice = Choice([("6 hours", 6), ("Day", 24), ("Week", 168)], 24)
        choice.chosen.connect(self._pick)
        self.actions.addWidget(choice)
        config = self.engine.config
        self._charts = {
            "temp": ("Temperature", Chart(show=fmt.temp, top=110, warn=config.temp_warn, crit=96, height=120)), "cpu": ("Processor", Chart(warn=90, height=120)),
            "mem": ("Memory", Chart(warn=config.memory_warn, crit=96, height=120)), "disk": ("Drive activity", Chart(warn=90, height=120)),
            "rx": ("Download", Chart(show=fmt.rate, top=None, height=120)), "battery": ("Battery charge", Chart(height=120)),
        }
        self._events = column(spacing=0)
        self.body.addWidget(Panel("Problems", "", self._events))
        panels = [Panel(title, "", chart) for title, chart in self._charts.values()]
        for left, right in zip(panels[::2], panels[1::2]):
            self.body.addWidget(Columns(left, right))

    def _pick(self, hours: int) -> None:
        self._hours = hours
        self.shown()

    def shown(self) -> None:
        now = time.time()
        since = now - self._hours * 3600
        self.set_sub(f"Kept on this computer for {self.engine.config.history_days} days, only while Triage is running. Gaps are times it wasn't.")
        for metric, (title, chart) in self._charts.items():
            chart.set([Trace(title, self.engine.history.samples(metric, since))], since, now)
        clear(self._events)
        events = self.engine.history.events(since)
        if not events:
            self._events.addWidget(text("No problems in this period."))
        for index, event in enumerate(events):
            if index:
                self._events.addWidget(rule_line())
            when = f"{fmt.clock(event.started)}, " + (f"lasted {fmt.duration(event.ended - event.started)}" if event.ended else "still going on")
            row = line(Mark(event.severity), column(text(event.title, 13, 500), dim(when), spacing=1), spacing=10)
            row.setContentsMargins(0, 8, 0, 8)
            self._events.addLayout(row)
