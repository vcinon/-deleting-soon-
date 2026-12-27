from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog, QPlainTextEdit

from ... import report
from .. import theme
from ..base import Page
from ..widgets import Flow, Switch, button, line, text

KINDS = {"html": "Web page (*.html)", "json": "JSON (*.json)"}
WAITING = "Taking the first readings"


class ReportPage(Page):
    id, title, group, scrolls = "report", "Report", "More", False
    subtitle = "Everything Triage knows, to keep or to send to whoever is helping you."

    def build(self) -> None:
        self._folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or Path.home())
        self._private = Switch(True, "Hide names and addresses")
        self._private.toggled.connect(lambda _: self.shown())
        self._preview = QPlainTextEdit()
        self._preview.setReadOnly(True)
        self._preview.setTabChangesFocus(True)
        self._preview.setFont(theme.font(12, mono=True))
        self._preview.setAccessibleName("Report preview")
        self._preview.setPlainText(WAITING)
        buttons = Flow(8)
        for item in (button("Save as web page", lambda: self.save("html"), "primary"), button("Save as JSON", lambda: self.save("json")),
                     button("Copy text", self.copy)):
            buttons.addWidget(item)
        self.body.addLayout(buttons)
        self.body.addLayout(line(self._private, text("Hide the computer's name, your user name and network addresses")))
        self.body.addWidget(self._preview, 1)

    def _make(self, kind: str) -> str:
        maker = {"html": report.as_html, "json": report.as_json, "text": report.as_text}[kind]
        return maker(self.engine.snap, self.engine.visible, self.engine.tests, self._private.isChecked())

    def _ready(self) -> bool:
        if not self.engine.snap:
            self.window_.say("Triage is still taking its first readings. Try again in a moment.")
        return self.engine.snap is not None

    def shown(self) -> None:
        if self.engine.snap:
            bar = self._preview.verticalScrollBar()
            place = bar.value()
            self._preview.setPlainText(self._make("text"))
            bar.setValue(place)

    def refresh(self) -> None:
        if self._preview.toPlainText() == WAITING:
            self.shown()

    def copy(self) -> None:
        if self._ready():
            QGuiApplication.clipboard().setText(self._make("text"))
            self.window_.say("Report copied.")

    def save(self, kind: str) -> None:
        if not self._ready():
            return
        folder = self._folder if self._folder.is_dir() else Path.home()
        path, _ = QFileDialog.getSaveFileName(self, "Save report", str(folder / f"triage-{time.strftime('%Y-%m-%d')}.{kind}"), KINDS[kind])
        if not path:
            return
        content = self._make(kind)
        try:
            with open(path, "w", encoding="utf-8", errors="replace") as file:
                file.write(content)
        except OSError as error:
            self.window_.say(f"Couldn't save the report: {error.strerror or error}.")
        else:
            self._folder = Path(path).parent
            self.window_.say(f"Saved {path}")
