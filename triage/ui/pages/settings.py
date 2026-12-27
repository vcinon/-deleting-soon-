from __future__ import annotations

import sqlite3

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QSystemTrayIcon, QWidget

from ...rules import RULES
from ..base import Page
from ..widgets import Choice, Columns, Panel, Stepper, Switch, button, clear, column, dim, line, rule_line, text


class SettingsPage(Page):
    id, title, group = "settings", "Settings", "More"

    def build(self) -> None:
        config = self.engine.config
        self._limits = QTimer(self, singleShot=True, interval=700)  # so passing through a value on the way doesn't raise an alarm
        self._limits.timeout.connect(self._rethink)
        self._looks = looks = Choice([("AMOLED black", "amoled"), ("Light", "light"), ("Match desktop", "desktop")], config.theme)
        looks.chosen.connect(lambda v: self._set("theme", v, self.window_.apply_theme))
        start = Choice([("Check-up questions", "checkup"), ("Overview", "overview")], config.start_page)
        start.chosen.connect(lambda v: self._set("start_page", v))
        speed = Choice([("1 s", 1.0), ("2 s", 2.0), ("5 s", 5.0)], config.interval)
        speed.chosen.connect(lambda v: self._set("interval", v, self._interval))
        self._tray_note = dim("")
        self.body.addWidget(self._section(
            "General", ("Colours", "", looks), ("Open with", "", start), ("Take readings every", "Longer uses less power.", speed),
            ("Notify me about new problems", "", self._switch("notify", "Notify me")),
            ("Keep watching after the window closes", self._tray_note, self._switch("keep_running", "Keep watching", self.window_.update_tray)),
        ))
        self.body.addWidget(self._section(
            "When to warn", ("Processor hotter than", "", self._stepper("temp_warn", 60, 100, 2, " °C", "temperature limit")),
            ("Memory fuller than", "", self._stepper("memory_warn", 50, 95, 5, "%", "memory limit")),
            ("Drive fuller than", "Ignored while at least 50 GB is free.", self._stepper("disk_warn", 50, 95, 5, "%", "drive limit")),
            ("Battery health below", "", self._stepper("battery_warn", 30, 90, 5, "%", "battery limit")),
        ))
        pages = column(spacing=10)
        for page_id, name in self.window_.optional_pages:
            switch = Switch(page_id not in config.hidden_pages, f"Show {name}")
            switch.toggled.connect(lambda on, p=page_id: self._toggle_page(p, on))
            pages.addLayout(line(switch, text(name)))
        self._ignored = column(spacing=8)
        self.body.addWidget(Columns(Panel("Pages to show", "", pages), Panel("Ignored checks", "", self._ignored)))
        self._forget, self._sure, self._keep = (
            button("Delete history", lambda: self._confirm(True), "danger"), button("Delete everything", self._clear, "danger"),
            button("Keep it", lambda: self._confirm(False)))
        choices = QWidget()  # "Keep it" takes the place of the first button, so a double click deletes nothing
        choices.setLayout(line(self._forget, self._sure, self._keep))
        self._confirm(False)
        self.body.addWidget(self._section(
            "History", ("Keep for", "Older history is deleted each time Triage starts.", self._stepper("history_days", 1, 90, 1, " d", "days to keep")),
            ("Recorded readings, problems and test results", "Deleting can't be undone.", choices)))

    def _section(self, title: str, *rows) -> Panel:
        panel = Panel(title)
        for index, (name, note, control) in enumerate(rows):
            if index:
                panel.body.addWidget(rule_line())
            words = [text(name)] + ([note if isinstance(note, QLabel) else dim(note)] if note else [])
            row = line(column(*words, spacing=1), control, spacing=16)
            row.setAlignment(control, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            panel.body.addLayout(row)
        return panel

    def _set(self, name: str, value, then=None) -> None:
        setattr(self.engine.config, name, value)
        try:
            self.engine.config.save()
        except OSError as error:
            self.window_.say(f"This applies until you quit, but it couldn't be saved: {error.strerror or error}.")
        if then:
            then()

    def _switch(self, name: str, label: str, then=None) -> Switch:
        switch = Switch(getattr(self.engine.config, name), label)
        switch.toggled.connect(lambda on: self._set(name, on, then))
        return switch

    def _stepper(self, name: str, low: int, high: int, step: int, unit: str, label: str) -> Stepper:
        stepper = Stepper(getattr(self.engine.config, name), low, high, step, unit, label)
        stepper.changed.connect(lambda value: self._set(name, value, self._limits.start))
        return stepper

    def _interval(self) -> None:
        self.engine.samples.seconds = self.engine.config.interval
        self.engine.samples.now()

    def _toggle_page(self, page_id: str, on: bool) -> None:
        hidden = [p for p in self.engine.config.hidden_pages if p != page_id]
        self._set("hidden_pages", hidden if on else [*hidden, page_id], self.window_.update_nav)

    def _rethink(self) -> None:
        if self.engine.snap:
            self.engine.rethink()
            self.engine.updated.emit()

    def _confirm(self, asking: bool) -> None:
        self._forget.setVisible(not asking)
        self._sure.setVisible(asking)
        self._keep.setVisible(asking)
        if asking:
            self._keep.setFocus(Qt.FocusReason.TabFocusReason if self._forget.property("keyboard") else Qt.FocusReason.OtherFocusReason)

    def _clear(self) -> None:
        self._confirm(False)
        try:
            self.engine.history.clear()
        except sqlite3.Error as error:
            self.window_.say(f"Couldn't delete the history: {error}.")
            return
        self.engine.tests.clear()
        self.engine.tests_changed.emit()
        self._rethink()
        self.window_.say("History deleted.")

    def refresh(self) -> None:
        self._looks.set_value(self.engine.config.theme)

    def shown(self) -> None:
        self._confirm(False)
        self._tray_note.setText("Triage stays in the system tray." if QSystemTrayIcon.isSystemTrayAvailable() else
                                "This desktop has no system tray, so closing the window quits Triage.")
        clear(self._ignored)
        names = {r.id: r.area for r in RULES}
        if not self.engine.config.ignored:
            self._ignored.addWidget(dim("None. Use “Ignore this” on a finding to add it here.", 13))
        for finding_id in self.engine.config.ignored:
            back = button("Check it again", lambda i=finding_id: (self.engine.set_ignored(i, False), self.shown()))
            self._ignored.addLayout(line(text(names.get(finding_id, finding_id)), back))
