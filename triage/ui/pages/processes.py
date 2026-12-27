from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass

import psutil
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QLineEdit, QMessageBox

from ... import fmt
from ...model import Process
from ..base import Page
from ..widgets import Switch, Table, button, dim, line

KERNEL = ("Linux itself", "kernel")
SESSION = {
    "Hyprland", "sway", "niri", "river", "labwc", "gnome-shell", "gnome-session-binary", "kwin_wayland", "kwin_x11", "plasmashell", "Xorg", "Xwayland",
    "systemd", "dbus-broker", "dbus-broker-launch", "dbus-daemon", "uwsm", "xfce4-session", "cinnamon", "mutter",
}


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


def is_kernel(process: Process) -> bool:
    return sys.platform == "linux" and process.rss == 0 and process.user == "root" and process.status != psutil.STATUS_ZOMBIE


def still_open(process: psutil.Process) -> bool:
    try:
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


class ProcessPage(Page):
    id, title, group, scrolls, subtitle = "processes", "Processes", "Monitor", False, "Taking the first reading"

    def build(self) -> None:
        self._me = psutil.Process().username()
        self._chosen: object = None
        self._changing = False
        self._find = QLineEdit()
        self._find.setPlaceholderText("Filter by name")
        self._find.setClearButtonEnabled(True)
        self._find.setMaximumWidth(260)
        self._find.setToolTip("Ctrl+F")
        self._group = Switch(True, "Group by program")
        self._group.toggled.connect(lambda _: self.refresh())
        self._end = button("End", lambda: self._stop(False))
        self._kill = button("Force stop", lambda: self._stop(True), "danger")
        self._end.setToolTip("Ask the program to close")
        self._kill.setToolTip("Stop it at once. Unsaved work is lost")
        bar = line(self._find, self._group, dim("Group by program", 13, wrap=False), None, self._end, self._kill, spacing=8)
        bar.setStretch(0, 4)
        self.body.addLayout(bar)
        now = time.time
        self._table = Table([
            ("Program", lambda e: f"{e.name} ({e.count})" if e.count > 1 else e.name, lambda e: e.name.lower(), False),
            # Most programs show 0.0%, so memory decides between equals and they don't trade places on every reading.
            ("Processor", lambda e: f"{e.cpu:.1f}%", lambda e: round(e.cpu, 1) * 1e6 + e.rss / 2**40, True),
            ("Memory", lambda e: fmt.mem(e.rss) if e.rss else "None", lambda e: float(e.rss), True),
            ("User", lambda e: e.user, lambda e: e.user, False),
            ("ID", lambda e: "" if e.count > 1 else str(e.members[0].pid), lambda e: e.members[0].pid, True),
            ("Running for", lambda e: fmt.duration(now() - e.started), lambda e: -e.started, True),
            ("Threads", lambda e: str(e.threads), lambda e: e.threads, True),
        ], key=lambda e: e.key, widths={1: 92, 2: 86, 3: 110, 4: 76, 5: 100, 6: 80}, sort=(1, True),
            tone=lambda e, c: "warn" if c == 1 and e.cpu >= 50 else None)
        self._find.textChanged.connect(self._filter)
        self._table.selectionModel().selectionChanged.connect(lambda *_: self._select())
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self._find.setFocus, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._note = dim("")
        self.body.addWidget(self._table, 1)
        self.body.addWidget(self._note)
        self._update()

    def _select(self) -> None:
        if not self._changing:
            entry = self._table.selected()
            self._chosen = entry.key if entry else None
            self._update()

    def _change(self, change) -> None:
        """Changes the rows. When the chosen one goes away, Qt selects its neighbour, which must not be ended by mistake."""
        self._changing = True
        change()
        entry = self._table.selected()
        if entry is None or entry.key != self._chosen:
            self._chosen = None
            self._table.selectionModel().clear()
        self._changing = False
        self._update()

    def _filter(self, words: str) -> None:
        self._change(lambda: self._table.proxy.setFilterFixedString(words.strip()))

    def _targets(self, entry: Entry) -> list[Process]:
        return [m for m in entry.members if m.pid not in (0, 1, os.getpid()) and m.status != psutil.STATUS_ZOMBIE]

    def _refusal(self, entry: Entry) -> str:
        """Why an entry can't be ended, or "" when it can."""
        if self.engine.demo:
            return "This is a simulated computer, so there is nothing to end."
        if any(is_kernel(m) for m in entry.members):
            return "This is part of Linux itself and can't be ended."
        if not self._targets(entry):
            pids = {m.pid for m in entry.members}
            if os.getpid() in pids:
                return "This is Triage itself. Close its window to end it."
            if 1 in pids:
                return f"{entry.name} runs everything else on this computer, so it can't be ended here."
            return f"{entry.name} has already ended and disappears once the program that started it notices."
        if entry.user != self._me and hasattr(os, "geteuid") and os.geteuid() != 0:
            return f"{entry.name} belongs to {entry.user}, so ending it needs administrator rights."
        return ""

    def _update(self) -> None:
        entry = self._table.selected()
        refusal = self._refusal(entry) if entry else ""
        for item in (self._end, self._kill):
            item.setEnabled(entry is not None and not refusal)
        wanted = self._find.text().strip()
        if refusal:
            self._note.setText(refusal)
        elif wanted and self.engine.snap and not self._table.proxy.rowCount():
            self._note.setText(f"No program has “{wanted}” in its name.")
        else:
            self._note.setText("Processor use is a share of the whole computer, so 100% means every core is busy.")

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        together = self._group.isChecked()
        groups: dict[object, list[Process]] = {}
        for process in snap.processes:
            key = (process.pid, process.started) if not together else KERNEL if is_kernel(process) else (process.name, process.user)
            groups.setdefault(key, []).append(process)
        rows = [Entry(key, key[0] if key == KERNEL else m[0].name, len(m), sum(p.cpu for p in m), sum(p.rss for p in m), m[0].user,
                      sum(p.threads for p in m), min(p.started for p in m), m) for key, m in groups.items()]
        self._change(lambda: self._table.set_rows(rows))
        count = fmt.plural(len(snap.processes), "process", "processes")
        self.set_sub(f"{count} from {fmt.plural(len(rows), 'program')}" if together else count)

    def _confirm(self, entry: Entry, targets: list[Process], force: bool) -> bool:
        what = entry.name if len(targets) == 1 else f"all {len(targets)} processes of {entry.name}"
        warnings = []
        if entry.name in SESSION:
            warnings.append("Your desktop depends on it, so you may be signed out and lose unsaved work in every program.")
        else:
            try:
                above = {p.pid for p in psutil.Process().parents()}
            except psutil.Error:
                above = set()
            if any(m.pid in above for m in targets):
                warnings.append("Triage was started from it, so Triage may close too.")
        warnings.append("Anything unsaved in it will be lost." if force else "It may ask you to save your work first.")
        if len(targets) < sum(m.status != psutil.STATUS_ZOMBIE for m in entry.members):
            warnings.append("Triage itself is left running.")
        box = QMessageBox(self)
        box.setWindowTitle("Triage")
        box.setText(f"{'Force' if force else 'Ask'} {what} to {'stop' if force else 'close'}?")
        box.setInformativeText(" ".join(warnings))
        go = box.addButton("Force stop" if force else "End", QMessageBox.ButtonRole.DestructiveRole)
        go.setProperty("kind", "danger" if force else "")
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        agreed = box.clickedButton() is go
        box.deleteLater()
        return agreed

    def _stop(self, force: bool) -> None:
        entry = self._table.selected()
        if entry is None or self._refusal(entry):
            return
        targets = self._targets(entry)
        if not self._confirm(entry, targets, force):
            return
        told, refused = [], 0
        for member in targets:
            try:
                process = psutil.Process(member.pid)
                if abs(process.create_time() - member.started) > 1:  # the id now belongs to something else
                    continue
                process.kill() if force else process.terminate()
                told.append(process)
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied:
                refused += 1
        if refused:
            self.window_.say(f"{entry.name} is protected, so {'it' if refused == len(targets) else 'part of it'} couldn't be ended without administrator rights.")
        elif not told:
            self.window_.say(f"{entry.name} had already closed.")
        else:
            self.window_.say(f"{'Stopped' if force else 'Asked'} {entry.name}{'' if force else ' to close'}.")
            QTimer.singleShot(4000, self, lambda: self._check(entry.name, told, force))
        self.engine.sampler.forget("processes")
        self.engine.samples.now()

    def _check(self, name: str, told: list[psutil.Process], force: bool) -> None:
        if any(still_open(p) for p in told):
            self.window_.say(f"{name} is still running. " + ("It may be waiting for a drive or device." if force else
                             "It may be asking you something. If not, use Force stop."))
        self.engine.sampler.forget("processes")
        self.engine.samples.now()
