from __future__ import annotations

import re
import shlex

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

from ... import fmt
from ...model import LogScan, Severity
from ..base import Page
from ..widgets import Choice, Mark, Panel, button, clear, column, dim, line, rule_line, text

SHOWN = 60


def breakable(message: str) -> str:
    """Lets long paths and codes wrap, which labels only do between words."""
    return re.sub(r"(\S{16})(?=\S)", "\\1\u200b", message)


class LogsPage(Page):
    id, title, group = "logs", "Logs", "Diagnose"

    def build(self) -> None:
        self._view = Choice([("Errors", "errors"), ("Crashes", "crashes"), ("Services", "services")], "errors")
        self._view.chosen.connect(lambda _: self._fill())
        self._again = button("Read again", self._read)
        self.actions.addWidget(self._again)
        self.body.addWidget(self._view)
        self._box = column(spacing=0)
        self._drawn: tuple | None = None
        self.body.addWidget(Panel("", "", self._box))
        self.engine.logs_changed.connect(self._arrived)
        self.engine.scans.failed.connect(lambda _: self._arrived())
        self._fill()

    def _read(self) -> None:
        self._again.setEnabled(False)
        self._again.setText("Reading")
        self.engine.scans.now()

    def _arrived(self) -> None:
        self._again.setEnabled(True)
        self._again.setText("Read again")
        self._fill()

    def _rows(self, logs: LogScan, view: str) -> tuple[list[tuple], str]:
        """Title, note, explanation, severity, what the button says, what it copies."""
        if view == "errors":
            rows = [(g.message, f"{g.source}, {fmt.plural(g.count, 'time')}, last {fmt.clock(g.last)}", g.meaning,
                     Severity.WARN if g.meaning else Severity.INFO, "Copy message", g.message) for g in logs.groups]
            return rows, "No errors were logged." if logs.readable else "The log can't be read, so there may be errors that aren't shown here."
        if view == "crashes":
            rows = [(c.name, f"{fmt.plural(c.count, 'crash', 'crashes')}, last {fmt.clock(c.last)}, {c.signal}",
                     "Runs inside a container or Android, so it isn't counted against this computer." if c.container else "",
                     Severity.UNKNOWN if c.container else Severity.WARN if c.count >= 3 else Severity.INFO,
                     "Copy command", "" if c.container or "/" not in c.exe else f"coredumpctl info {shlex.quote(c.exe)}") for c in logs.crashes]
            return rows, "No program crashed in the last 7 days."
        rows = [(u.name, u.description, "A one-off command that ended with an error, so it isn't counted." if u.transient else "",
                 Severity.UNKNOWN if u.transient else Severity.WARN, "Copy command", f"systemctl {'--user ' if u.user else ''}status {shlex.quote(u.name)}")
                for u in logs.failed_units]
        return rows, "No background service has failed."

    def _fill(self) -> None:
        logs = self.engine.logs
        if logs is None:
            if self._drawn is None:
                self._drawn = ()
                self._box.addWidget(dim("Reading the system log", 13))
            return
        since = (f"The log goes back to {fmt.clock(logs.since)}." if logs.since else "Covers the last 7 days." if logs.readable
                 else "The system log is empty or can't be read.")
        hidden = f" {fmt.plural(logs.container_messages, 'message')} from containers left out." if logs.container_messages else ""
        self.set_sub(since + hidden)
        rows, empty = self._rows(logs, self._view.value)
        if self._drawn == (self._view.value, rows, empty):  # keeps focus and place when a new scan finds nothing new
            return
        self._drawn = (self._view.value, rows, empty)
        clear(self._box)
        if not rows:
            self._box.addWidget(text(empty))
        for index, (title, note, meaning, severity, action, content) in enumerate(rows[:SHOWN]):
            if index:
                self._box.addWidget(rule_line())
            words = [text(breakable(title), 13, 500)] + ([dim(note)] if note else []) + ([text(meaning)] if meaning else [])
            mark = Mark(severity)
            entry = line(mark, column(*words, spacing=2), spacing=10)
            entry.setAlignment(mark, Qt.AlignmentFlag.AlignTop)
            entry.setContentsMargins(0, 10 if index else 0, 0, 10 if index + 1 < len(rows) else 0)
            if content:
                copy = button(action, lambda c=content, a=action: self._copy(c, a), "link")
                copy.setAccessibleName(f"{action}: {title[:80]}")
                entry.addWidget(copy, 0, Qt.AlignmentFlag.AlignTop)
            self._box.addLayout(entry)
        if len(rows) > SHOWN:
            self._box.addWidget(rule_line())
            more = dim(f"{len(rows) - SHOWN:,} more aren't shown. Run journalctl -p3 in a terminal to see everything.")
            more.setContentsMargins(0, 10, 0, 0)
            self._box.addWidget(more)

    def _copy(self, content: str, action: str) -> None:
        QGuiApplication.clipboard().setText(content)
        self.window_.say("Message copied." if action == "Copy message" else "Command copied. Paste it into a terminal.")
