from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QWidget

from ... import fmt, hwtests
from ...model import Severity, TestResult
from .. import interactive
from ..base import Page
from ..charts import Chart, Trace
from ..widgets import Bar, Facts, Mark, Panel, button, column, dim, line, text


class TestRow(Panel):
    """One test: what it does, how far it is, and what it found last time."""

    def __init__(self, test: interactive.Test, run, stop, temp_warn: int) -> None:
        super().__init__()
        self.mark, self.outcome, self.note, self.facts = Mark(), text(""), dim("", 13), Facts()
        self.bar, self.message = Bar(), dim("", 13)
        self.chart = Chart(show=fmt.temp, top=110, warn=temp_warn, crit=96, height=96, name="Temperature during the test")
        self.start, self.stop = button("Run", run), button("Stop", stop)
        self.start.setAccessibleName(f"Run the {test.name.lower()}")
        self.stop.setAccessibleName(f"Stop the {test.name.lower()}")
        self._temps: list[tuple[float, float]] = []
        self.body.addLayout(line(self.mark, column(text(test.name, 14, 600), dim(test.about, 13), spacing=2), self.start, self.stop, spacing=10))
        self.detail = QWidget()
        self.detail.setLayout(column(self.outcome, self.note, self.facts, self.bar, self.message, self.chart, spacing=8, margins=(28, 0, 0, 0)))
        self.body.addWidget(self.detail)
        self.body.setContentsMargins(16, 11, 16, 12)
        self.show_result(None, "")

    def show_result(self, result: TestResult | None, note: str) -> None:
        for item in (self.bar, self.message, self.chart, self.stop):
            item.hide()
        self.start.show()
        self.mark.set(result.severity if result else Severity.UNKNOWN)
        if result:
            self.outcome.setText(f"{result.headline}. Tested {fmt.ago(result.ts)}.")
            self.facts.set(result.details)
        self.note.setText(note)
        self.outcome.setVisible(result is not None)
        self.facts.setVisible(bool(result and result.details))
        self.note.setVisible(bool(note))
        self.detail.setVisible(result is not None or bool(note))

    def show_running(self) -> None:
        self._temps = []
        for item in (self.outcome, self.note, self.facts, self.start):
            item.hide()
        self.mark.set(Severity.UNKNOWN)
        self.bar.set(0)
        self.message.setText("Starting")
        self.stop.setEnabled(True)
        for item in (self.bar, self.message, self.stop, self.detail):
            item.show()

    def show_progress(self, share: float, words: str, reading: float | None) -> None:
        self.bar.set(share * 100)
        self.message.setText(words.removesuffix(" –"))
        if reading is not None:
            now = time.time()
            self._temps.append((now, reading))
            self.chart.set([Trace("Temperature", self._temps)], now - 45, now)
            self.chart.setVisible(len(self._temps) > 1)


class TestsPage(Page):
    id, title, group = "tests", "Hardware tests", "Diagnose"
    subtitle = "Each test pushes one part and checks what comes back. Save your work before the processor test."

    def build(self) -> None:
        self._job: interactive.TestRunner | None = None
        self._running = ""
        self._asking = False
        self._queue: list[str] = []
        self._notes: dict[str, str] = {}
        self._rows: dict[str, TestRow] = {}
        self._all, self._stop = button("Run all automatic tests", self.run_all, "primary"), button("Stop testing", self.cancel)
        self._stop.hide()
        self.actions.addWidget(self._all)
        self.actions.addWidget(self._stop)
        self.body.setSpacing(10)
        for key, test in interactive.TESTS.items():
            self._rows[key] = TestRow(test, lambda k=key: self.run(k), self.cancel, self.engine.config.temp_warn)
            self.body.addWidget(self._rows[key])
        self.refresh()

    def _show(self, key: str) -> None:
        if key != self._running:
            self._rows[key].show_result(self.engine.tests.get(key), self._notes.get(key, ""))

    def refresh(self) -> None:
        for key in self._rows:
            self._show(key)

    def run_all(self) -> None:
        self._queue = list(hwtests.AUTOMATIC)
        self._next()

    def _next(self) -> None:
        if self._queue and self._job is None:
            self.run(self._queue.pop(0))

    def run(self, key: str) -> None:
        if self._job is not None or self._asking:
            self.window_.say("Another test is still running.")
            return
        self._notes.pop(key, None)
        if key not in hwtests.AUTOMATIC:
            self._asking = True
            self._enable()
            self._reveal(key)
            interactive.TESTS[key].open(self.window_, self._finished).finished.connect(self._asked)
            return
        row, self._running = self._rows[key], key
        reached = row.start.hasFocus() and row.start.property("keyboard")
        row.chart.warn = self.engine.config.temp_warn
        row.show_running()
        self._job = interactive.TestRunner(key, hwtests.AUTOMATIC[key])
        self._job.progressed.connect(self._progress)
        self._job.ended.connect(self._ended)
        self._enable()
        if reached:
            row.stop.setFocus(Qt.FocusReason.TabFocusReason)
        else:
            self.setFocus()
        self._reveal(key)
        self._job.start()

    def _reveal(self, key: str) -> None:
        QTimer.singleShot(0, self, lambda: self.area.ensureWidgetVisible(self._rows[key], 0, 24))

    def _enable(self) -> None:
        for row in self._rows.values():
            row.start.setEnabled(self._job is None and not self._asking)
        self._all.setEnabled(not self._asking)
        self._all.setVisible(self._job is None)
        self._stop.setVisible(self._job is not None)
        self._stop.setEnabled(True)

    def cancel(self) -> None:
        self._queue = []
        if self._job:
            self._job.cancelled.set()
            row = self._rows[self._running]
            row.message.setText("Stopping")
            row.stop.setEnabled(False)
            self._stop.setEnabled(False)

    def _progress(self, share: float, words: str, reading: float | None) -> None:
        if self._job and not self._job.cancelled.is_set():
            self._rows[self._running].show_progress(share, words, reading)

    def _ended(self, result: TestResult | None) -> None:
        self._job.wait()
        key, reached = self._running, bool(self._rows[self._running].stop.property("keyboard"))
        self._job, self._running = None, ""
        self._enable()
        if result is None:
            self._notes[key] = "The last run was stopped before it finished."
        elif result.severity == Severity.UNKNOWN:
            self._notes[key] = f"The last run couldn't finish. {dict(result.details).get('Reason', '')}".strip()
        else:
            self.engine.save_test(result)
        self._show(key)
        self._reveal(key)
        if reached and not self._queue:
            self._rows[key].start.setFocus(Qt.FocusReason.TabFocusReason)
        self._next()

    def _asked(self) -> None:
        self._asking = False
        self._enable()

    def _finished(self, result: TestResult) -> None:
        self.engine.save_test(result)
        self._show(result.id)
        self._reveal(result.id)
