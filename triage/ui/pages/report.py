from __future__ import annotations

import time

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog, QPlainTextEdit

from ... import report
from .. import theme
from ..base import Page
from ..widgets import Switch, button, dim, line


class ReportPage(Page):
    id, title, group, scrolls = "report", "Report", "More", False
    subtitle = "Everything Triage knows, to keep or to send to whoever is helping you."

    def build(self) -> None:
        self._private = Switch(True, "Hide names and addresses")
        self._private.toggled.connect(lambda _: self.shown())
        self._preview = QPlainTextEdit()
        self._preview.setReadOnly(True)
        self._preview.setFont(theme.font(12, mono=True))
        self._preview.setAccessibleName("Report preview")
        self.body.addLayout(line(button("Save as web page", lambda: self.save("html"), "primary"), button("Save as JSON", lambda: self.save("json")),
                                 button("Copy text", self.copy), None))
        self.body.addLayout(line(self._private, dim("Hide the computer's name, your user name and network addresses", 13)))
        self.body.addWidget(self._preview, 1)

    def _make(self, kind: str) -> str:
        maker = {"html": report.as_html, "json": report.as_json, "text": report.as_text}[kind]
        return maker(self.engine.snap, self.engine.visible, self.engine.tests, self._private.isChecked())

    def shown(self) -> None:
        self._preview.setPlainText(self._make("text") if self.engine.snap else "Taking the first readings")

    def copy(self) -> None:
        if self.engine.snap:
            QGuiApplication.clipboard().setText(self._make("text"))
            self.window_.say("Report copied.")

    def save(self, kind: str) -> None:
        if not self.engine.snap:
            return
        name = f"triage-{time.strftime('%Y-%m-%d')}.{kind}"
        path, _ = QFileDialog.getSaveFileName(self, "Save report", name)
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as file:
                file.write(self._make(kind))
        except OSError as error:
            self.window_.say(f"Couldn't save the report: {error.strerror}.")
        else:
            self.window_.say(f"Saved {path}")
