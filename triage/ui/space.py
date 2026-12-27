"""Measures folders to show where the space went."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QWidget

from .. import fmt
from .widgets import Bar, Row, button, clear, column, dim, line, text

SMALL = 1_000_000
VIRTUAL = {"/proc", "/sys", "/dev", "/run"}


@dataclass(slots=True)
class Node:
    path: str
    size: int = 0
    folder: bool = True
    children: list["Node"] = field(default_factory=list)
    unreadable: int = 0

    @property
    def name(self) -> str:
        return os.path.basename(self.path) or self.path


def measure(root: str, cancelled: threading.Event, progress=lambda count, path: None) -> Node | None:
    """Adds up space used on disk. Items under 1 MB count towards their folder but aren't kept."""
    top = Node(root)
    stack: list[tuple[Node, Node | None, bool]] = [(top, None, False)]
    seen_links: set[tuple[int, int]] = set()
    count = 0
    while stack:
        node, parent, finished = stack.pop()
        if finished:
            node.children.sort(key=lambda c: -c.size)
            if parent is not None:
                parent.size += node.size
                parent.unreadable += node.unreadable
                if node.size >= SMALL:
                    parent.children.append(node)
            continue
        if cancelled.is_set():
            return None
        stack.append((node, parent, True))
        try:
            entries = list(os.scandir(node.path))
        except OSError:
            node.unreadable += 1
            continue
        for entry in entries:
            count += 1
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.path not in VIRTUAL:
                        stack.append((Node(entry.path), node, False))
                    continue
                stat = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.st_nlink > 1:
                if (stat.st_dev, stat.st_ino) in seen_links:
                    continue
                seen_links.add((stat.st_dev, stat.st_ino))
            size = getattr(stat, "st_blocks", stat.st_size // 512) * 512
            node.size += size
            if size >= SMALL:
                node.children.append(Node(entry.path, size, False))
        if count % 500 < len(entries):
            progress(count, node.path)
    return top


class Measure(QThread):
    progressed = Signal(int, str)
    finished_with = Signal(object)

    def __init__(self, path: str) -> None:
        super().__init__()
        self.path, self.cancelled = path, threading.Event()

    def run(self) -> None:
        self.finished_with.emit(measure(self.path, self.cancelled, lambda c, p: self.progressed.emit(c, p)))


class SpaceView(QWidget):
    def __init__(self, engine) -> None:
        super().__init__()
        self._job: Measure | None = None
        self._trail: list[Node] = []
        self._home = button("Home folder", lambda: self._start(str(Path.home())))
        self._all = button("Whole computer", lambda: self._start(os.path.abspath(os.sep)))
        self._pick = button("Choose a folder", self._choose)
        self._stop = button("Stop", self.stop)
        self._stop.hide()
        self._status = dim("")
        self._status.hide()
        self._crumbs, self._rows = line(spacing=2), column(spacing=0)
        self.setLayout(column(line(self._home, self._all, self._pick, self._stop, None), self._status, self._crumbs, self._rows, spacing=10))
        for item in (self._home, self._all, self._pick):
            item.setEnabled(not engine.demo)

    def _choose(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Measure a folder", str(Path.home()))
        if folder:
            self._start(folder)

    def _start(self, path: str) -> None:
        self.stop()
        self._job = Measure(path)
        self._job.progressed.connect(lambda n, p: self._say(f"{n:,} items measured. {self._short(p)}"))
        self._job.finished_with.connect(self._done)
        self._busy(True)
        self._say("Measuring")
        self._job.start()

    def stop(self) -> None:
        if self._job:
            self._job.cancelled.set()
            self._job.wait()
            self._job = None
            self._busy(False)
            self._say("Stopped.")

    def _short(self, path: str) -> str:
        return self._status.fontMetrics().elidedText(path, Qt.TextElideMode.ElideMiddle, 380)

    def _busy(self, value: bool) -> None:
        for item in (self._home, self._all, self._pick):
            item.setVisible(not value)
        self._stop.setVisible(value)

    def _say(self, content: str) -> None:
        self._status.setText(content)
        self._status.setVisible(bool(content))

    def _done(self, node: Node | None) -> None:
        if node is None:
            return
        self._job = None
        self._busy(False)
        self._say(f"{fmt.plural(node.unreadable, 'folder')} couldn't be opened without administrator rights." if node.unreadable else "")
        self._trail = [node]
        self._show()

    def _show(self) -> None:
        clear(self._crumbs)
        clear(self._rows)
        for index, node in enumerate(self._trail):
            title = node.path if index == 0 else node.name
            self._crumbs.addWidget(button(title, lambda i=index: self._back(i), "link"))
        here = self._trail[-1]
        self._crumbs.addWidget(dim(fmt.size(here.size), 13, wrap=False))
        self._crumbs.addStretch(1)
        self._crumbs.addWidget(button("Open in file manager", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(here.path)), "link"))
        shown = here.children[:25]
        for child in shown:
            self._rows.addWidget(self._row(child, here.size))
        rest = here.size - sum(c.size for c in shown)
        if rest > 0:
            self._rows.addWidget(dim(f"Everything else here adds up to {fmt.size(rest)}."))

    def _row(self, node: Node, total: int) -> QWidget:
        opens = node.folder and bool(node.children)
        holder = Row() if opens else QWidget()
        bar, size = Bar(), text(fmt.size(node.size), wrap=False)
        bar.set(100 * node.size / max(1, total))
        bar.setFixedWidth(150)
        size.setFixedWidth(70)
        layout = line(text(node.name + ("/" if node.folder else ""), wrap=True), bar, size, spacing=12)
        layout.setContentsMargins(8, 6, 8, 6)
        holder.setLayout(layout)
        if opens:
            holder.setAccessibleName(f"{node.name}, {fmt.size(node.size)}")
            holder.clicked.connect(lambda: self._enter(node))
        return holder

    def _enter(self, node: Node) -> None:
        self._trail.append(node)
        self._show()

    def _back(self, index: int) -> None:
        self._trail = self._trail[:index + 1]
        self._show()