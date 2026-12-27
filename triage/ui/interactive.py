"""Hardware tests as seen by the user, including those that need eyes, ears or fingers."""

from __future__ import annotations

import contextlib
import math
import shutil
import struct
import threading
import time
import wave
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QObject, QProcess, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QLinearGradient, QPainter
from PySide6.QtWidgets import QDialog, QPushButton, QWidget

from ..config import cache_dir
from ..hwtests import Cancelled
from ..model import Severity, TestResult
from . import theme
from .widgets import button, column, dim, line, text


class TestRunner(QObject):
    """Runs a test away from the GUI. A daemon thread, so a stuck name lookup can't keep Triage from closing."""

    progressed = Signal(float, str, object)
    ended = Signal(object)

    def __init__(self, key: str, job) -> None:
        super().__init__()
        self._key, self._job, self.cancelled = key, job, threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"test-{key}", daemon=True)
        self._last = 0.0

    def start(self) -> None:
        self._thread.start()

    def wait(self, milliseconds: int | None = None) -> bool:
        self._thread.join(None if milliseconds is None else milliseconds / 1000)
        return not self._thread.is_alive()

    def _progress(self, share: float, words: str, reading: float | None) -> None:
        now = time.monotonic()
        if now - self._last > 0.05:
            self._last = now
            self.progressed.emit(share, words, reading)

    def _run(self) -> None:
        with contextlib.suppress(RuntimeError):  # the window can be gone before a slow step returns
            self.ended.emit(self._result())

    def _result(self) -> TestResult | None:
        try:
            return self._job(self._progress, self.cancelled)
        except Cancelled:
            return None
        except Exception as error:
            return TestResult(self._key, Severity.UNKNOWN, "The test couldn't finish", [("Reason", str(error) or type(error).__name__)], time.time())


class AskDialog(QDialog):
    """A test the user judges."""

    test = ""
    question = ""
    good = ""
    bad = ""

    def __init__(self, parent, done: Callable[[TestResult], None]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Triage")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setModal(True)
        self._done = done

    def verdict(self) -> QWidget:
        holder = QWidget()
        answers = [button("Yes", lambda: self.answer(True), "primary"), button("No", lambda: self.answer(False)), button("Cancel", self.reject, "link")]
        holder.setLayout(column(text(self.question, 14, 600), line(*answers[:2], None, answers[2]), spacing=12))
        return holder

    def ask(self) -> None:
        """Opens without a default button, so a leftover key press can't answer."""
        for item in self.findChildren(QPushButton):
            item.setAutoDefault(False)
        self.setFocus()
        self.show()
        self.raise_()
        self.activateWindow()

    def answer(self, fine: bool) -> None:
        self._done(TestResult(self.test, Severity.OK if fine else Severity.WARN, self.good if fine else self.bad, [], time.time()))
        self.accept()


class ScreenFill(QWidget):
    """Fills the screen with plain colours, where dead pixels and stains stand out."""

    closed = Signal()
    COLORS = ("#ffffff", "#000000", "#ff0000", "#00ff00", "#0000ff", "#808080", "fade")

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("Triage screen test")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.BlankCursor)
        self._index = 0
        self._hint = True
        QTimer.singleShot(5000, self, self._hide_hint)  # it covers part of the white being judged

    def _hide_hint(self) -> None:
        self._hint = False
        self.update()

    def paintEvent(self, _event) -> None:
        painter, color = QPainter(self), self.COLORS[self._index]
        if color == "fade":
            gradient = QLinearGradient(0, 0, self.width(), 0)
            gradient.setColorAt(0, QColor("#000000"))
            gradient.setColorAt(1, QColor("#ffffff"))
            painter.fillRect(self.rect(), gradient)
        else:
            painter.fillRect(self.rect(), QColor(color))
        if self._index == 0 and self._hint:
            painter.setPen(QColor("#444444"))
            painter.setFont(theme.font(16))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Look for spots, lines and stains.\nClick or press Space for the next colour, Esc to stop.")

    def _step(self, by: int) -> None:
        self._index = max(0, self._index + by)
        if self._index >= len(self.COLORS):
            self._index = len(self.COLORS) - 1
            self.close()
        else:
            self.update()

    def mousePressEvent(self, _event) -> None:
        self._step(1)

    def keyPressEvent(self, event) -> None:
        if event.isAutoRepeat():
            return
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        elif event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Right):
            self._step(1)
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Backspace):
            self._step(-1)

    def closeEvent(self, event) -> None:
        super().closeEvent(event)
        self.closed.emit()


class DisplayDialog(AskDialog):
    test, question = "display", "Was every colour even, with no spots, lines or flicker?"
    good, bad = "The screen looked right", "The screen showed spots, lines or flicker"

    def __init__(self, parent, done) -> None:
        super().__init__(parent, done)
        self.setLayout(column(self.verdict(), margins=(24, 22, 24, 20)))
        self.setMinimumWidth(440)
        self._screen = ScreenFill()
        self._screen.closed.connect(self.ask)
        if parent:
            self._screen.setScreen(parent.screen())
        self._screen.showFullScreen()


# Linux key codes by position, so the picture is right for every keyboard language.
KEY_ROWS = (
    ((1, "Esc", 1), (0, "", 1), *((59 + i, f"F{i + 1}", 1) for i in range(10)), (87, "F11", 1), (88, "F12", 1)),
    ((41, "`", 1), *((2 + i, c, 1) for i, c in enumerate("1234567890-=")), (14, "Back", 2)),
    ((15, "Tab", 1.5), *((16 + i, c, 1) for i, c in enumerate("QWERTYUIOP[]")), (43, "\\", 1.5)),
    ((58, "Caps", 1.8), *((30 + i, c, 1) for i, c in enumerate("ASDFGHJKL;'")), (28, "Enter", 2.2)),
    ((42, "Shift", 2.3), *((44 + i, c, 1) for i, c in enumerate("ZXCVBNM,./")), (54, "Shift", 2.7)),
    ((29, "Ctrl", 1.4), (125, "Super", 1.2), (56, "Alt", 1.2), (57, "Space", 5.8), (100, "Alt", 1.2), (97, "Ctrl", 1.2),
     (105, "←", 1), (103, "↑", 1), (108, "↓", 1), (106, "→", 1)),
)
PICTURED = {key[0] for row in KEY_ROWS for key in row if key[0]}


class Keys(QWidget):
    pressed = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(620, 234)
        self.setAccessibleName("Keyboard picture. Press each key to mark it")
        self._labels: dict[int, str] = {}
        self._down: set[int] = set()
        self.seen: set[int] = set()
        self.others: list[str] = []

    def event(self, event) -> bool:
        if event.type() == event.Type.ShortcutOverride:
            event.accept()
            return True
        if event.type() in (event.Type.KeyPress, event.Type.KeyRelease):
            code = event.nativeScanCode() - 8
            if event.type() == event.Type.KeyPress:
                self._press(code, event)
            elif not event.isAutoRepeat():
                self._down.discard(code)
            self.update()
            event.accept()
            return True
        return super().event(event)

    def _press(self, code: int, event) -> None:
        self.seen.add(code)
        self._down.add(code)
        if code not in PICTURED:
            name = "Super" if event.key() == Qt.Key.Key_Meta else QKeySequence(event.key()).toString()
            name = ("Keypad " if event.modifiers() & Qt.KeyboardModifier.KeypadModifier else "") + name
            if name.strip() and name.isprintable() and name not in self.others:
                self.others.append(name)
        elif event.text().strip() and event.text().isprintable() and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            upper = event.text().upper()
            self._labels[code] = upper if len(upper) == 1 else event.text()
        self.pressed.emit(code)

    def focusOutEvent(self, event) -> None:
        self._down.clear()  # the releases go to another window
        self.update()
        super().focusOutEvent(event)

    def paintEvent(self, _event) -> None:
        painter, colors = QPainter(self), theme.current
        painter.setFont(theme.font(12))
        height = self.height() / len(KEY_ROWS)
        for index, row in enumerate(KEY_ROWS):
            unit, x = self.width() / sum(k[2] for k in row), 0.0
            top, bottom = round(index * height), round((index + 1) * height)
            for code, label, width in row:
                left, x = round(x), x + width * unit
                if not code:
                    continue
                box = QRect(left + 1, top + 1, round(x) - left - 4, bottom - top - 4)
                held, seen = code in self._down, code in self.seen
                painter.setPen(QColor(colors.accent if seen else colors.line))
                painter.setBrush(QColor(colors.accent if held else theme.mix(colors.bg, colors.accent, 0.22) if seen else colors.bg))
                painter.drawRect(box)
                painter.setPen(QColor(colors.on_accent if held else colors.text if seen else colors.dim))
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self._labels.get(code, label))


class KeyboardDialog(AskDialog):
    test, question = "keyboard", "Did every key light up once, and none by itself?"
    good, bad = "Every key works", "Some keys don't work or repeat by themselves"

    def __init__(self, parent, done) -> None:
        super().__init__(parent, done)
        self._keys, self._count = Keys(), dim("", 13)
        self._keys.pressed.connect(self._tell)
        self.setLayout(column(text("Press every key once", 17, 600),
                              dim("Every key counts, including Esc and Enter, so answer with the mouse. Media keys and shortcuts used by your desktop may not arrive.", 13),
                              self._keys, self._count, self.verdict(), spacing=14, margins=(24, 22, 24, 20)))
        self.layout().setStretch(2, 1)
        self._tell()
        for item in self.findChildren(QPushButton):
            item.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFocusProxy(self._keys)
        self.ask()

    def _tell(self, _code: int = 0) -> None:
        others = f" Also seen: {', '.join(self._keys.others)}." if self._keys.others else ""
        self._count.setText(f"{len(PICTURED & self._keys.seen)} of {len(PICTURED)} keys pressed.{others}")

    def keyPressEvent(self, event) -> None:
        event.accept()


def write_tone(path, side: str) -> None:
    rate, seconds = 44100, 1.0
    frames = bytearray()
    for index in range(int(rate * seconds)):
        fade = min(1, index / 2000, (rate * seconds - index) / 2000)
        value = int(9000 * fade * math.sin(2 * math.pi * 440 * index / rate))
        frames += struct.pack("<hh", value if side != "right" else 0, value if side != "left" else 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(2)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(bytes(frames))


class SoundDialog(AskDialog):
    test, question = "sound", "Did you hear a clear tone from the correct side each time?"
    good, bad = "Both speakers work", "A speaker is silent or distorted"

    def __init__(self, parent, done) -> None:
        super().__init__(parent, done)
        self._player = next((p for p in ("pw-play", "paplay", "aplay") if shutil.which(p)), None)
        self._process = QProcess(self)
        self._process.finished.connect(self._played)
        self._process.errorOccurred.connect(self._failed)
        plays = [button(f"Play {name}", lambda s=name: self._play(s)) for name in ("left", "right", "both")]
        for item in plays:
            item.setEnabled(self._player is not None)
        self._note = dim("Turn the volume to a comfortable level first." if self._player
                         else "No sound player was found. Install pipewire, pulseaudio or alsa-utils.", 13)
        self.setLayout(column(text("Play a tone on each side", 17, 600), self._note, line(*plays, None), self.verdict(), spacing=16, margins=(24, 22, 24, 20)))
        self.setMinimumWidth(440)
        self.ask()

    def _play(self, side: str) -> None:
        self._silence()
        path = cache_dir() / f"tone-{side}.wav"
        try:
            write_tone(path, side)
        except OSError as error:
            self._note.setText(f"The tone couldn't be written: {error.strerror or error}.")
            return
        self._note.setText(f"Playing {'on the ' + side if side != 'both' else 'on both sides'}.")
        self._process.start(self._player, [str(path)])

    def _played(self, code: int, _status) -> None:
        if code:
            self._failed()
        else:
            self._note.setText("Play it again if you aren't sure.")

    def _failed(self, _error=None) -> None:
        said = bytes(self._process.readAllStandardError()).decode("utf-8", "replace").strip().splitlines()
        self._note.setText(f"The tone couldn't be played, so this says nothing about the speakers. {said[-1] if said else self._process.errorString()}")

    def _silence(self) -> None:
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.blockSignals(True)
            self._process.kill()
            self._process.waitForFinished(500)
            self._process.blockSignals(False)

    def done(self, result: int) -> None:
        self._silence()
        super().done(result)


@dataclass(frozen=True)
class Test:
    name: str
    about: str
    open: Callable | None = None


TESTS = {
    "cpu": Test("Processor test", "Works every core for 45 seconds, checks the results and watches the heat. Stops by itself if it gets too hot."),
    "memory": Test("Memory test", "Fills half of the free memory with patterns and reads them back. It can't reach memory that is in use, so also run memtest86+ if you suspect a fault."),
    "disk": Test("Drive test", "Writes a 512 MB file, reads it back and compares. The file is deleted afterwards."),
    "network": Test("Network test", "Calls your router, then connects to 1.1.1.1 and looks up three websites."),
    "display": Test("Screen test", "Fills the screen with plain colours so dead pixels and stains stand out.", DisplayDialog),
    "keyboard": Test("Keyboard test", "Shows which keys arrive when you press them.", KeyboardDialog),
    "sound": Test("Speaker test", "Plays a tone on the left, the right and both.", SoundDialog),
}