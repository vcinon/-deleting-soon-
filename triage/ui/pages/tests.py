from __future__ import annotations


from PySide6.QtWidgets import QProgressBar

from ... import fmt, hwtests
from ...model import Severity, TestResult
from .. import interactive
from ..base import Page
from ..widgets import Bar, Facts, Mark, Panel, button, column, dim, line, text


class TestsPage(Page):
    id, title, group = "tests", "Hardware tests", "Diagnose"
    subtitle = "Each test pushes one part and checks what comes back. Save your work before the processor test."

    def build(self) -> None:
        self._job: interactive.TestRunner | None = None
        self._queue: list[str] = []
        self._rows: dict[str, tuple] = {}
        self.actions.addWidget(button("Run the first four", self.run_all, "primary"))
        for key, test in interactive.TESTS.items():
            mark, name, about, outcome = Mark(), text(test.name, 14, 600), dim(test.about, 13), text("")
            start = button("Run", lambda k=key: self.run(k))
            start.setAccessibleName(f"Run the {test.name.lower()}")
            stop = button("Stop", self.cancel)
            stop.hide()
            progress = QProgressBar()
            progress.setTextVisible(False)
            progress.hide()
            bar = Bar()
            bar.hide()
            message, facts = dim("", 13), Facts()
            for item in (message, facts, outcome):
                item.hide()
            detail = column(outcome, bar, message, facts, spacing=8, margins=(28, 0, 0, 0))
            panel = Panel("", "", line(mark, column(name, about, spacing=2), start, stop, spacing=10), detail)
            self._rows[key] = (mark, outcome, facts, bar, message, start, stop)
            self.body.addWidget(panel)
        for key in interactive.TESTS:
            self._show(key)

    def _show(self, key: str) -> None:
        mark, outcome, facts, *_ = self._rows[key]
        result = self.engine.tests.get(key)
        mark.set(result.severity if result else Severity.UNKNOWN)
        outcome.setVisible(result is not None)
        facts.setVisible(bool(result and result.details))
        if result:
            outcome.setText(f"{result.headline}. Tested {fmt.ago(result.ts)}.")
            facts.set(result.details)

    def shown(self) -> None:
        for key in self._rows:
            self._show(key)

    def run_all(self) -> None:
        self._queue = list(hwtests.AUTOMATIC)
        self._next()

    def _next(self) -> None:
        if self._queue and self._job is None:
            self.run(self._queue.pop(0))

    def run(self, key: str) -> None:
        if self._job is not None:
            return
        self.area.ensureWidgetVisible(self._rows[key][0].parentWidget())
        if key not in hwtests.AUTOMATIC:
            interactive.TESTS[key].open(self.window_, self._finished)
            return
        mark, outcome, facts, bar, message, start, stop = self._rows[key]
        for item in (outcome, facts):
            item.hide()
        mark.set(Severity.UNKNOWN)
        bar.set(0)
        message.setText("Starting")
        for item in (bar, message, stop):
            item.show()
        self._enable(False)
        start.hide()
        self._job = interactive.TestRunner(key, hwtests.AUTOMATIC[key])
        self._job.progressed.connect(lambda share, words: (bar.set(share * 100), message.setText(words)))
        self._job.ended.connect(lambda result: self._ended(key, result))
        self._job.start()

    def _enable(self, value: bool) -> None:
        for row in self._rows.values():
            row[5].setEnabled(value)

    def cancel(self) -> None:
        self._queue = []
        if self._job:
            self._job.cancelled.set()

    def _ended(self, key: str, result: TestResult | None) -> None:
        job, self._job = self._job, None
        if job:
            job.wait()
        _, _, _, bar, message, start, stop = self._rows[key]
        for item in (bar, message, stop):
            item.hide()
        start.show()
        self._enable(True)
        if result:
            self._finished(result)
        else:
            self._show(key)
        self._next()

    def _finished(self, result: TestResult) -> None:
        self.engine.save_test(result)
        self._show(result.id)
