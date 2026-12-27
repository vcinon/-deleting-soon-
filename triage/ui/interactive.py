"""Hardware tests as seen by the user, including those that need eyes, ears or fingers."""

from __future__ import annotations

import math
import shutil
import struct
import threading
import time
import wave
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QProcess, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QDialog, QWidget

from ..config import cache_dir
from ..hwtests import Cancelled
from ..model import Severity, TestResult
from . import theme
from .widgets import button, column, dim, line, text


class TestRunner(QThread):
    progressed = Signal(float, str)
    ended = Signal(object)

    def __init__(self, key: str, job) -> None:
        super().__init__()
        self._key, self._job, self.cancelled = key, job, threading.Event()
        self._last = 0.0

    def _progress(self, share: float, words: str, _reading: float | None) -> None:
        now = time.monotonic()
        if now - self._last > 0.05:
            self._last = now
            self.progressed.emit(share, words)

    def run(self) -> None:
        try:
            result = self._job(self._progress, self.cancelled)
        except Cancelled:
            result = None
        except Exception as error:
            result = TestResult(self._key, Severity.UNKNOWN, "The test couldn't finish", [("Reason", str(error) or type(error).__name__)], time.time())
        self.ended.emit(result)


class AskDialog(QDialog):
    """A test the user judges."""

    test = ""
    question = ""
    good = ""
    bad = ""

    def __init__(self, parent, done: Callable[[TestResult], None]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Triage")
        self._done = done

    def verdict(self) -> QWidget:
        holder = QWidget()
        holder.setLayout(column(text(self.question, 14, 600), line(
            button("Yes", lambda: self.answer(True), "primary"), button("No", lambda: self.answer(False)), None,
            button("Cancel", self.reject, "link")), spacing=12))
        return holder

    def answer(self, fine: bool) -> None:
        self._done(TestResult(self.test, Severity.OK if fine else Severity.WARN, self.good if fine else self.bad, [], time.time()))
        self.accept()


class ScreenFill(QWidget):
    """Fills the screen with plain colours, where dead pixels and stains stand out."""

    closed = Signal()
    COLORS = ("#ffffff", "#000000", "#ff0000", "#00ff00", "#0000ff", "#808080", "fade")

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.BlankCursor)
        self._index = 0

    def paintEvent(self, _event) -> None:
        painter, color = QPainter(self), self.COLORS[self._index]
        if color == "fade":
            gradient = QLinearGradient(0, 0, self.width(), 0)
            gradient.setColorAt(0, QColor("#000000"))
            gradient.setColorAt(1, QColor("#ffffff"))
            painter.fillRect(self.rect(), gradient)
        else:
            painter.fillRect(self.rect(), QColor(color))
        if self._index == 0:
            painter.setPen(QColor("#444444"))
            painter.setFont(theme.font(16))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Look for spots, lines and stains.\nClick or press Space for the next colour, Esc to stop.")

    def _advance(self) -> None:
        self._index += 1
        if self._index >= len(self.COLORS):
            self.close()
        else:
            self.update()

    def mousePressEvent(self, _event) -> None:
        self._advance()

    def keyPressEvent(self, event) -> None:
        self.close() if event.key() == Qt.Key.Key_Escape else self._advance()

    def closeEvent(self, event) -> None:
        self.closed.emit()
        super().closeEvent(event)


class DisplayDialog(AskDialog):
    test, question = "display", "Was every colour even, with no spots, lines or flicker?"
    good, bad = "The screen looked right", "The screen showed spots, lines or flicker"

    def __init__(self, parent, done) -> None:
        super().__init__(parent, done)
        self.setLayout(column(self.verdict(), margins=(24, 22, 24, 20)))
        self.setMinimumWidth(440)
        self._screen = ScreenFill()
        self._screen.closed.connect(self.show)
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


class Keys(QWidget):
    pressed = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(560, 226)
        self.setAccessibleName("Keyboard picture. Press each key to mark it")
        self._labels: dict[int, str] = {}
        self._down: set[int] = set()
        self.seen: set[int] = set()

    def event(self, event) -> bool:
        if event.type() in (event.Type.KeyPress, event.Type.KeyRelease, event.Type.ShortcutOverride):
            if event.type() == event.Type.ShortcutOverride:
                event.accept()
                return True
            code = event.nativeScanCode() - 8
            if event.type() == event.Type.KeyPress:
                self.seen.add(code)
                self._down.add(code)
                if event.text().strip() and event.text().isprintable():
                    self._labels[code] = event.text().upper()
                self.pressed.emit(code)
            elif not event.isAutoRepeat():
                self._down.discard(code)
            self.update()
            event.accept()
            return True
        return super().event(event)

    def paintEvent(self, _event) -> None:
        painter, colors = QPainter(self), theme.current
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(theme.font(12))
        height = self.height() / len(KEY_ROWS)
        for index, row in enumerate(KEY_ROWS):
            unit, x = self.width() / sum(k[2] for k in row), 0.0
            for code, label, width in row:
                box = QRectF(x + 2, index * height + 2, width * unit - 4, height - 4)
                x += width * unit
                if not code:
                    continue
                held, seen = code in self._down, code in self.seen
                painter.setPen(QPen(QColor(colors.accent if seen else colors.line), 1.2))
                painter.setBrush(QColor(colors.accent if held else theme.mix(colors.bg, colors.accent, 0.22) if seen else colors.raised))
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
                              dim("Media keys and shortcuts used by your desktop may not reach this window.", 13),
                              self._keys, self._count, self.verdict(), spacing=14, margins=(24, 22, 24, 20)))
        self._tell(-1)
        self.show()
        self._keys.setFocus()

    def _tell(self, _code: int) -> None:
        wanted = {k[0] for row in KEY_ROWS for k in row if k[0]}
        self._count.setText(f"{len(wanted & self._keys.seen)} of {len(wanted)} keys pressed")

    def reject(self) -> None:
        if not self._keys.hasFocus() or not self._keys._down & {1}:
            super().reject()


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
        plays = [button(f"Play {name}", lambda s=name: self._play(s)) for name in ("left", "right", "both")]
        for item in plays:
            item.setEnabled(self._player is not None)
        about = "Turn the volume to a comfortable level first." if self._player else "No sound player was found. Install pipewire, pulseaudio or alsa-utils."
        self.setLayout(column(text("Play a tone on each side", 17, 600), dim(about, 13), line(*plays, None), self.verdict(), spacing=16, margins=(24, 22, 24, 20)))
        self.setMinimumWidth(440)
        self.show()

    def _play(self, side: str) -> None:
        path = cache_dir() / f"tone-{side}.wav"
        if not path.exists():
            write_tone(path, side)
        QProcess.startDetached(self._player, [str(path)])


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