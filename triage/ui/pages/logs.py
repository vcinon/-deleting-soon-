from __future__ import annotations


from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

from ... import fmt
from ...model import Severity
from ..base import Page
from ..widgets import Choice, Mark, Panel, button, clear, column, dim, line, rule_line, text


class LogsPage(Page):
    id, title, group = "logs", "Logs", "Diagnose"

    def build(self) -> None:
        self._view = Choice([("Errors", "errors"), ("Crashes", "crashes"), ("Services", "services")], "errors")
        self._view.chosen.connect(lambda _: self._fill())
        self.actions.addWidget(button("Read again", self.engine.scans.now))
        self.body.addWidget(self._view)
        self._box = column(spacing=0)
        self._panel = Panel("", "", self._box)
        self.body.addWidget(self._panel)
        self.engine.logs_changed.connect(self._fill)
        self._fill()

    def _fill(self) -> None:
        logs = self.engine.logs
        if logs is None:
            self.set_sub("Reading the system log")
            return
        clear(self._box)
        since = f"The log goes back to {fmt.clock(logs.since)}." if logs.since else "The system log is empty or can't be read."
        hidden = f" {logs.container_messages:,} messages from containers are left out." if logs.container_messages else ""
        self.set_sub(since + hidden)
        view = self._view.value
        if view == "errors":
            rows = [(g.message, f"{g.source}, {fmt.plural(g.count, 'time')}, last {fmt.clock(g.last)}", g.meaning, Severity.WARN if g.meaning else Severity.INFO, "")
                    for g in logs.groups[:60]]
            empty = "No errors were logged."
        elif view == "crashes":
            rows = [(c.name, f"{fmt.plural(c.count, 'crash', 'crashes')}, last {fmt.clock(c.last)}, {c.signal}",
                     "Runs inside a container or Android, so it isn't counted against this computer." if c.container else "",
                     Severity.UNKNOWN if c.container else Severity.WARN if c.count >= 3 else Severity.INFO, "" if c.container else f"coredumpctl info {c.exe}")
                    for c in logs.crashes]
            empty = "No program crashed in the last 7 days."
        else:
            rows = [(u.name, u.description, "A one-off command that ended with an error, so it isn't counted." if u.transient else "",
                     Severity.UNKNOWN if u.transient else Severity.WARN, f"systemctl {'--user ' if u.user else ''}status {u.name}") for u in logs.failed_units]
            empty = "Every background service is running."
        if not rows:
            self._box.addWidget(text(empty))
        for index, (title, sub, meaning, severity, command) in enumerate(rows):
            if index:
                self._box.addWidget(rule_line())
            words = [text(title, 13, 500), dim(sub)] + ([text(meaning)] if meaning else [])
            entry = line(Mark(severity), column(*words, spacing=2), spacing=10)
            entry.setContentsMargins(0, 10, 0, 10)
            if command:
                copy = button("Copy details command", lambda c=command: (QGuiApplication.clipboard().setText(c), self.window_.say("Copied. Paste it into a terminal.")), "link")
                entry.addWidget(copy, 0, Qt.AlignmentFlag.AlignTop)
            self._box.addLayout(entry)
