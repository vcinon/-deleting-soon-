from __future__ import annotations

import time
from dataclasses import dataclass

import psutil
from PySide6.QtWidgets import QLineEdit, QMessageBox

from ... import fmt
from ..base import Page
from ..widgets import Switch, Table, button, dim, line


@dataclass
class Entry:
    key: object
    name: str
    count: int
    cpu: float
    rss: int
    user: str
    threads: int
    started: float
    members: list


class ProcessPage(Page):
    id, title, group, scrolls = "processes", "Processes", "Monitor", False

    def build(self) -> None:
        self._find = QLineEdit()
        self._find.setPlaceholderText("Filter by name")
        self._find.setClearButtonEnabled(True)
        self._find.setMaximumWidth(260)
        self._group = Switch(True, "Group by program")
        self._group.toggled.connect(lambda _: self.refresh())
        self._end = button("End", lambda: self._stop(False))
        self._kill = button("Force", lambda: self._stop(True), "danger")
        self._end.setToolTip("Ask the program to close")
        self._kill.setToolTip("Stop it at once. Unsaved work is lost")
        self.body.addLayout(line(self._find, self._group, dim("Group by program", 13, wrap=False), None, self._end, self._kill, spacing=8))
        now = time.time
        self._table = Table([
            ("Program", lambda e: f"{e.name} ({e.count})" if e.count > 1 else e.name, lambda e: e.name.lower(), False),
            ("Processor", lambda e: f"{e.cpu:.1f}%", lambda e: e.cpu, True),
            ("Memory", lambda e: fmt.mem(e.rss), lambda e: e.rss, True),
            ("User", lambda e: e.user, lambda e: e.user, False),
            ("ID", lambda e: "" if e.count > 1 else str(e.members[0].pid), lambda e: e.members[0].pid, True),
            ("Threads", lambda e: str(e.threads), lambda e: e.threads, True),
            ("Running for", lambda e: fmt.duration(now() - e.started), lambda e: -e.started, True),
        ], key=lambda e: e.key, widths={1: 86, 2: 86, 3: 96, 4: 76, 5: 72, 6: 100}, sort=(1, True),
            tone=lambda e, c: "warn" if c == 1 and e.cpu >= 50 else None)
        self._find.textChanged.connect(self._table.proxy.setFilterFixedString)
        self._table.selectionModel().selectionChanged.connect(lambda *_: self._buttons())
        self._note = dim("")
        self.body.addWidget(self._table, 1)
        self.body.addWidget(self._note)
        self._buttons()

    def _buttons(self) -> None:
        chosen = self._table.selected() is not None and not self.engine.demo
        self._end.setEnabled(chosen)
        self._kill.setEnabled(chosen)

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        groups: dict[object, list] = {}
        for process in snap.processes:
            key = (process.name, process.user) if self._group.isChecked() else (process.pid, process.started)
            groups.setdefault(key, []).append(process)
        self._table.set_rows([
            Entry(key, m[0].name, len(m), sum(p.cpu for p in m), sum(p.rss for p in m), m[0].user, sum(p.threads for p in m),
                  min(p.started for p in m), m) for key, m in groups.items()])
        self._note.setText(f"{len(snap.processes)} processes. Processor use is a share of the whole computer, so 100% means every core is busy.")
        self._buttons()

    def _stop(self, force: bool) -> None:
        entry = self._table.selected()
        if entry is None:
            return
        many = f" and its {entry.count} processes" if entry.count > 1 else ""
        box = QMessageBox(self)
        box.setWindowTitle("Triage")
        box.setText(f"{'Force' if force else 'Ask'} {entry.name}{many} to {'stop' if force else 'close'}?")
        box.setInformativeText("Anything unsaved in it will be lost." if force else "It may ask you to save your work first.")
        go = box.addButton("Force stop" if force else "End", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not go:
            return
        refused = 0
        for member in entry.members:
            try:
                process = psutil.Process(member.pid)
                if abs(process.create_time() - member.started) > 1:  # the id now belongs to something else
                    continue
                process.kill() if force else process.terminate()
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied:
                refused += 1
        if refused:
            self.window_.say(f"{entry.name} belongs to {entry.user}, so you aren't allowed to stop it.")
        else:
            self.window_.say(f"{'Stopped' if force else 'Asked'} {entry.name}{'' if force else ' to close'}.")
        self.engine.sampler.forget("processes")
        self.engine.samples.now()
