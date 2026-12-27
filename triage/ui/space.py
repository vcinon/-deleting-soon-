"""Measures folders to show where the space went."""

from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QSizePolicy, QWidget

from .. import fmt
from .icons import Icon
from .widgets import Bar, Chevron, Flow, Row, button, clear, column, dim, line, text

SMALL = 1_000_000
SHOWN = 25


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


def mounts() -> dict[str, bool]:
    """Every mount point, and whether its files take up space on a drive of this computer."""
    try:
        lines = Path("/proc/self/mountinfo").read_text(errors="surrogateescape").splitlines()
    except OSError:
        return {}
    found = {}
    for entry in lines:
        place, _, source = entry.partition(" - ")
        path = re.sub(r"\\(\d{3})", lambda m: chr(int(m[1], 8)), place.split()[4])
        kind, device, *_ = source.split()
        # Loop devices are image files that are counted where they are stored.
        found[path] = kind in ("zfs", "bcachefs") or (
            device.startswith("/dev/") and not device.startswith(("/dev/loop", "/dev/fuse")) and not kind.startswith("fuse."))
    return found


def measure(root: str, cancelled: threading.Event, progress=lambda count, size, path: None) -> Node | None:
    """Adds up space used on disk. Items under 1 MB count towards their folder but aren't kept."""
    root = os.path.realpath(root)
    places = mounts()
    skipped = {path for path, real in places.items() if not real and path != root}
    home = max((p for p in places if root == p or root.startswith(p.rstrip("/") + "/")), key=len, default="")
    trusted = places.get(home, True)  # network and FUSE file systems can reuse file numbers, so folders there are never taken for repeats
    top = Node(root)
    stack: list[tuple[Node, Node | None, bool]] = [(top, None, False)]
    seen: set[tuple[int, int]] = set()
    count = total = 0
    told = time.monotonic()

    def is_new(stat: os.stat_result) -> bool:
        if not stat.st_ino:
            return True
        key = (stat.st_dev, stat.st_ino)
        if key in seen:
            return False
        seen.add(key)
        return True

    def used(stat: os.stat_result) -> int:
        return stat.st_blocks * 512 if hasattr(stat, "st_blocks") else stat.st_size
    try:
        stat = os.stat(root)
        is_new(stat)
        top.size = total = used(stat)
    except OSError:
        pass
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
        stack.append((node, parent, True))
        try:
            with os.scandir(node.path) as entries:
                for entry in entries:
                    if cancelled.is_set():
                        return None
                    count += 1
                    if entry.path in skipped:
                        continue
                    try:
                        stat, folder = entry.stat(follow_symlinks=False), entry.is_dir(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    # The same folder can be mounted twice, and the same file can have several names.
                    if (folder and trusted or not folder and stat.st_nlink > 1) and not is_new(stat):
                        continue
                    size = used(stat)
                    total += size
                    if folder:
                        stack.append((Node(entry.path, size), node, False))
                        continue
                    node.size += size
                    if size >= SMALL:
                        node.children.append(Node(entry.path, size, False))
        except FileNotFoundError:
            continue
        except OSError:
            node.unreadable += 1
        if time.monotonic() - told > 0.15:
            told = time.monotonic()
            progress(count, total, node.path)
    return top


def printable(path: str) -> str:
    """File names can hold line breaks and bytes that aren't text."""
    return re.sub(r"[\x00-\x1f]", " ", path.encode("utf-8", "replace").decode())


class Measure(QThread):
    progressed = Signal(object, object, object, str)
    measured = Signal(object, object)

    def __init__(self, path: str) -> None:
        super().__init__()
        self.path, self.cancelled = path, threading.Event()

    def run(self) -> None:
        self.measured.emit(self, measure(self.path, self.cancelled, lambda c, s, p: self.progressed.emit(self, c, s, printable(p))))


class PathLabel(QLabel):
    """One line that shortens in the middle, where a path matters least."""

    def __init__(self, tone: str = "") -> None:
        super().__init__()
        self._full = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setFont(text(size=12 if tone else 13).font())
        self.setProperty("tone", tone)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set(self, content: str) -> None:
        self._full = content
        self._fit()

    def _fit(self) -> None:
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, self.width()))
        self.setToolTip(self._full if self.text() != self._full else "")

    def sizeHint(self) -> QSize:
        return QSize(80, self.fontMetrics().height())

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()


class SpaceView(QWidget):
    def __init__(self, engine) -> None:
        super().__init__()
        self._job: Measure | None = None
        self._ending: list[Measure] = []
        self._trail: list[Node] = []
        self._home = button("Home folder", lambda: self._start(str(Path.home())))
        self._all = button("Whole computer", lambda: self._start(os.path.abspath(os.sep)))
        self._pick = button("Choose a folder", self._choose)
        self._stop = button("Stop", self._cancel)
        self._stop.hide()
        self._status, self._where = text("", 12, tone="dim", digits=True), PathLabel("dim")
        self._status.hide()
        self._where.hide()
        self._crumbs, self._rows = Flow(2), column(spacing=0)
        self._result = QWidget()
        self._result.setLayout(column(self._crumbs, self._rows, spacing=6))
        self._result.hide()
        self.setLayout(column(line(self._home, self._all, self._pick, self._stop, None), self._status, self._where, self._result, spacing=10))
        if engine.demo:
            for item in (self._home, self._all, self._pick):
                item.setEnabled(False)
            self._say("Not available for a simulated computer.")

    def _choose(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Measure a folder", self._trail[-1].path if self._trail else str(Path.home()))
        if folder:
            self._start(folder)

    def _start(self, path: str) -> None:
        if self._job:
            self._cancel()
        self._job = Measure(path)
        self._job.progressed.connect(self._progress)
        self._job.measured.connect(self._done)
        self._job.finished.connect(self._reap)
        self._busy(True)
        self._say("Measuring")
        self._where.set(printable(path))
        self._job.start(QThread.Priority.LowPriority)

    def _cancel(self) -> None:
        self._job.cancelled.set()
        self._end()
        self._say("Stopped before it was finished.")

    def _end(self) -> None:
        self._ending.append(self._job)  # the thread needs its object until it has really finished
        self._job = None
        self._busy(False)

    def _reap(self) -> None:
        self._ending = [job for job in self._ending if not job.isFinished()]

    def stop(self) -> None:
        """Ends any measuring and waits for it, for when the app closes."""
        if self._job:
            self._cancel()
        for job in self._ending:
            job.wait(5000)

    def _busy(self, value: bool) -> None:
        for item in (self._home, self._all, self._pick):
            item.setVisible(not value)
        self._stop.setVisible(value)
        self._where.setVisible(value)
        self._result.setVisible(not value and bool(self._trail))

    def _say(self, content: str) -> None:
        self._status.setText(content)
        self._status.setVisible(bool(content))

    def _progress(self, job: Measure, count: int, size: int, path: str) -> None:
        if job is self._job:
            self._say(f"{fmt.plural(count, 'item')}, {fmt.size(size)} so far")
            self._where.set(path)

    def _done(self, job: Measure, node: Node | None) -> None:
        if job is not self._job or node is None:
            return
        self._trail = [node]
        self._show()
        self._end()

    def _show(self) -> None:
        focus = QApplication.focusWidget()
        typed = focus is not None and self._result.isAncestorOf(focus) and bool(focus.property("keyboard"))
        clear(self._crumbs)
        clear(self._rows)
        here = self._trail[-1]
        for index, node in enumerate(self._trail):
            title = printable(node.path if index == 0 else node.name)
            short = self.fontMetrics().elidedText(title, Qt.TextElideMode.ElideMiddle, 260)
            if node is here:
                item = text(f"{short}, {fmt.size(here.size)}", 13, 600, wrap=False)
                item.setContentsMargins(7, 0, 7, 0)
            else:
                item = button(short, lambda i=index: self._back(i), "link")
            item.setToolTip(title if short != title else "")
            self._crumbs.addWidget(item)
            if node is not here:
                self._crumbs.addWidget(dim("/", 13, wrap=False))
        self._crumbs.addWidget(button("Open in file manager", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(here.path)), "link"))
        tallest = max(self._crumbs.itemAt(i).sizeHint().height() for i in range(self._crumbs.count()))
        for index in range(self._crumbs.count()):
            self._crumbs.itemAt(index).widget().setFixedHeight(tallest)
        shown = here.children[:SHOWN]
        for child in shown:
            self._rows.addWidget(self._row(child, here.size))
        rest = here.size - sum(c.size for c in shown)
        if rest > 0:
            words = f"Everything else here adds up to {fmt.size(rest)}." if shown else "Only small files are in here."
            note = dim(words)
            note.setContentsMargins(8, 6, 8, 0)
            self._rows.addWidget(note)
        if not here.unreadable:
            self._say("" if here.size else "This folder is empty.")
        elif here.unreadable == 1 and not here.size:
            self._say("This folder can't be opened without administrator rights.")
        else:
            self._say(f"{fmt.plural(here.unreadable, 'folder')} in here couldn't be opened without administrator rights, so more is used than shown.")
        if typed:
            first = next((w for w in self._result.findChildren(Row) if not w.isHidden()), None)
            (first or self._crumbs.itemAt(0).widget()).setFocus(Qt.FocusReason.TabFocusReason)

    def _row(self, node: Node, total: int) -> QWidget:
        opens = node.folder and bool(node.children)
        holder = Row() if opens else QWidget()
        name, bar, size = PathLabel(), Bar(), text(fmt.size(node.size), wrap=False, digits=True)
        name.set(printable(node.name))
        bar.set(100 * node.size / max(1, total))
        bar.setFixedWidth(150)
        size.setFixedWidth(70)
        size.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        mark = Chevron() if opens else QWidget()
        mark.setFixedSize(12, 12)
        layout = line(Icon("folder" if node.folder else "file", 18), name, bar, size, mark, spacing=12)
        margin = 5 if opens else 6  # a clickable row has a border
        layout.setContentsMargins(margin + 2, margin, margin + 2, margin)
        holder.setLayout(layout)
        if opens:
            holder.setAccessibleName(f"{printable(node.name)}, {fmt.size(node.size)}")
            holder.clicked.connect(lambda: self._enter(node))
        return holder

    def _enter(self, node: Node) -> None:
        self._trail.append(node)
        self._show()

    def _back(self, index: int) -> None:
        self._trail = self._trail[:index + 1]
        self._show()
