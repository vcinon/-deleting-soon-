from __future__ import annotations

import shutil

from PySide6.QtCore import QEvent, QFileSystemWatcher, QObject, QProcess, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QLineEdit, QListWidget, QMainWindow, QMenu, QScrollArea, QStackedWidget, QSystemTrayIcon, QWidget,
)

from ..demo import SCENARIOS
from ..model import Finding, Severity
from . import theme
from .engine import Engine
from .icons import NAV_SIZE, nav_icon, plain_icon
from .interactive import TESTS
from .pages import PAGES
from .space import SpaceView
from .widgets import button, clear, column, dim, line, text

NARROW = 820


def icon() -> QIcon:
    result = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size / 64, size / 64)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#000000"))
        painter.drawRect(0, 0, 64, 64)
        trace = QPainterPath()
        trace.moveTo(9, 35)
        for x, y in ((20, 35), (26, 19), (35, 48), (41, 30), (45, 35), (55, 35)):
            trace.lineTo(x, y)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#ffffff"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
        painter.drawPath(trace)
        painter.end()
        result.addPixmap(pixmap)
    return result


class KeyboardFocus(QObject):
    """Marks the focused widget only when it was reached with the keyboard."""

    REASONS = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason)
    PASSING = (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason)

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind in (QEvent.Type.FocusIn, QEvent.Type.FocusOut) and isinstance(watched, QWidget) and event.reason() not in self.PASSING:
            marked = kind == QEvent.Type.FocusIn and event.reason() in self.REASONS
            if bool(watched.property("keyboard")) != marked:
                watched.setProperty("keyboard", marked)
                watched.style().unpolish(watched)
                watched.style().polish(watched)
                watched.update()
        return False


class Palette(QDialog):
    """Type to jump to a page or run a command."""

    def __init__(self, window: "Window", commands: list[tuple[str, object]]) -> None:
        super().__init__(window, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("palette")
        self._commands = commands
        self._field, self._list = QLineEdit(), QListWidget()
        self._field.setPlaceholderText("Go to a page or run a command")
        self._field.textChanged.connect(self._filter)
        self._field.returnPressed.connect(self._run)
        self._list.setMouseTracking(True)
        self._list.itemEntered.connect(self._list.setCurrentItem)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._none = dim("Nothing matches", 13)
        self._none.setContentsMargins(11, 4, 0, 0)
        self._none.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._list.itemClicked.connect(lambda _: self._run())
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setLayout(column(self._field, self._none, self._list, margins=(10, 10, 10, 10)))
        self.setFixedSize(min(460, window.width() - 40), min(380, window.height() - 90))
        corner = window.mapToGlobal(window.rect().topLeft())
        self.move(corner.x() + (window.width() - self.width()) // 2, corner.y() + 70)
        self._filter("")
        self._field.setFocus()

    def _filter(self, wanted: str) -> None:
        words = wanted.lower().split()
        self._shown = [c for c in self._commands if all(w in c[0].lower() for w in words)]
        self._list.clear()
        self._list.addItems([c[0] for c in self._shown])
        self._list.setCurrentRow(0)
        self._none.setVisible(not self._shown)
        self._list.setVisible(bool(self._shown))

    def _run(self) -> None:
        row = self._list.currentRow()
        self.accept()
        if 0 <= row < len(self._shown):
            self._shown[row][1]()

    def keyPressEvent(self, event) -> None:
        steps = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1, Qt.Key.Key_PageDown: 9, Qt.Key.Key_PageUp: -9}
        if event.key() in steps:
            self._list.setCurrentRow(max(0, min(self._list.count() - 1, self._list.currentRow() + steps[event.key()])))
        else:
            super().keyPressEvent(event)


class Window(QMainWindow):
    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self.engine = engine
        self._focus = KeyboardFocus(self)
        QApplication.instance().installEventFilter(self._focus)
        self.setWindowTitle("Triage")
        self.setWindowIcon(icon())
        self.resize(1160, 720)
        self.setMinimumSize(480, 420)
        self.page_names = {p.id: p.title for p in PAGES if p.id != "overview"}
        self.optional_pages = [(p.id, p.title) for p in PAGES if p.group in ("Monitor", "Diagnose")]
        self._current = ""
        self._nav: dict[str, object] = {}
        self._stack = QStackedWidget()
        self._pages = {p.id: p(engine, self) for p in PAGES}
        for page in self._pages.values():
            self._stack.addWidget(page)

        self._sidebar = QFrame()
        self._sidebar.setObjectName("sidebar")
        self._sidebar.setFixedWidth(184)
        self._nav_box = column(spacing=1)
        self._status = dim("", wrap=True)
        name = text("Triage", 16, 700)
        name.setContentsMargins(10, 0, 0, 0)
        self._status.setContentsMargins(10, 0, 0, 0)
        nav = QWidget()
        nav.setObjectName("content")
        self._nav_box.setAlignment(Qt.AlignmentFlag.AlignTop)
        nav.setLayout(self._nav_box)
        self._nav_scroll = scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidget(nav)
        self._sidebar.setLayout(column(name, scroll, self._status, spacing=10, margins=(10, 16, 10, 12)))

        self._topbar = QFrame()
        self._topbar.setObjectName("topbar")
        self._menu_button = button("Menu", self._open_menu)
        self._where, self._state = text("", 14, 600), dim("", wrap=False)
        self._topbar.setLayout(line(self._menu_button, self._where, self._state, spacing=12))
        self._topbar.layout().setContentsMargins(24, 8, 24, 8)

        self._banner = QFrame()
        self._banner.setObjectName("banner")
        self._banner.setLayout(line(text(f"Simulated computer: {SCENARIOS.get(engine.demo, '')}. These aren't your readings.")))
        self._banner.layout().setContentsMargins(24, 7, 24, 7)
        self._banner.setVisible(bool(engine.demo))
        self._toast = dim("", 13)
        self._toast.setObjectName("toast")
        self._toast.setIndent(0)
        self._toast.setContentsMargins(24, 8, 24, 8)
        self._toast.hide()
        self._toast_timer = QTimer(self, singleShot=True, interval=5000)
        self._toast_timer.timeout.connect(self._toast.hide)

        right, root = QWidget(), QWidget()
        right.setObjectName("page")
        right.setLayout(column(self._topbar, self._banner, self._stack, self._toast, spacing=0))
        root.setLayout(line(self._sidebar, right, spacing=0))
        self.setCentralWidget(root)

        self.update_nav()
        self._update_fields()
        self._shortcuts()
        self._tray: QSystemTrayIcon | None = None
        self.update_tray()
        self._watch_theme()
        engine.updated.connect(self._updated)
        engine.logs_changed.connect(self._updated)
        engine.problem_started.connect(self._notify)
        engine.error.connect(lambda words: self.say(f"A reading failed: {words}"))
        self.open_page(engine.config.start_page if engine.config.start_page in self._pages else "checkup")

    # Navigation

    def _visible_pages(self) -> list:
        return [p for p in PAGES if p.id not in self.engine.config.hidden_pages]

    def update_nav(self) -> None:
        clear(self._nav_box)
        self._nav, group = {}, ""
        for page in self._visible_pages():
            if page.group != group:
                group = page.group
                label = dim(group, wrap=False)
                label.setContentsMargins(10, 12, 0, 3)
                self._nav_box.addWidget(label)
            item = button(page.title, lambda i=page.id: self.open_page(i), "nav")
            item.setIcon(nav_icon(page.id))
            item.setIconSize(NAV_SIZE)
            item.setCheckable(True)
            item.setChecked(page.id == self._current)
            self._nav[page.id] = item
            self._nav_box.addWidget(item)

    def open_page(self, page_id: str) -> None:
        if page_id not in self._pages:
            page_id = "overview"
        self._current = page_id
        for key, item in self._nav.items():
            item.setChecked(key == page_id)
        if page_id in self._nav:
            self._nav_scroll.ensureWidgetVisible(self._nav[page_id], 0, 0)
        page = self._pages[page_id]
        self._where.setText(page.title)
        self._stack.setCurrentWidget(page)
        page.setFocus()
        page.shown()
        page.refresh()

    def run_test(self, key: str) -> None:
        self.open_page("tests")
        QTimer.singleShot(50, lambda: self._pages["tests"].run(key))

    def _open_menu(self) -> None:
        menu, group = QMenu(self), ""
        for page in self._visible_pages():
            if page.group != group:
                menu.addSeparator()
                group = page.group
            action = menu.addAction(plain_icon(page.id), page.title, lambda i=page.id: self.open_page(i))
            if page.id == self._current:
                menu.setActiveAction(action)
        menu.exec(self._menu_button.mapToGlobal(self._menu_button.rect().bottomLeft()))
        menu.deleteLater()

    def _shortcuts(self) -> None:
        def on(keys: str, action) -> None:
            QShortcut(QKeySequence(keys), self, activated=action)
        for index in range(9):
            on(f"Ctrl+{index + 1}", lambda i=index: i < len(self._visible_pages()) and self.open_page(self._visible_pages()[i].id))
        on("Ctrl+K", self.open_palette)
        on("Ctrl+P", self.toggle_pause)
        on("F5", self.engine.refresh)
        on("Ctrl+S", lambda: self._pages["report"].save("html"))
        on("Ctrl+Q", self.quit)

    def open_palette(self) -> None:
        commands = [(p.title, lambda i=p.id: self.open_page(i)) for p in PAGES]
        commands += [(f"Run the {t.name.lower()}", lambda k=k: self.run_test(k)) for k, t in TESTS.items()]
        commands += [
            ("Resume readings" if self.engine.paused else "Pause readings", self.toggle_pause), ("Check everything again", self.engine.refresh),
            ("Save report as web page", lambda: self._pages["report"].save("html")), ("Copy report", self._pages["report"].copy),
            ("Use AMOLED black", lambda: self._pick_theme("amoled")), ("Use light colours", lambda: self._pick_theme("light")),
            ("Match the desktop's colours", lambda: self._pick_theme("desktop")), ("Quit", self.quit)]
        palette = Palette(self, commands)
        palette.exec()
        palette.deleteLater()

    def toggle_pause(self) -> None:
        self.engine.set_paused(not self.engine.paused)
        self._updated()

    # Updates

    def _updated(self) -> None:
        problems = sum(f.severity >= Severity.WARN for f in self.engine.problems)
        state = "Paused. Ctrl+P to resume" if self.engine.paused else "Watching"
        words = state if not problems or self.engine.paused else f"Watching. {problems} to look at"
        self._status.setText(words)
        self._state.setText(words)
        self.setWindowTitle(f"Triage ({problems})" if problems else "Triage")
        if self.isVisible() and not self.isMinimized():
            self._pages[self._current].refresh()

    def say(self, words: str) -> None:
        self._toast.setText(words)
        self._toast.show()
        self._toast_timer.start()

    def _notify(self, finding: Finding) -> None:
        if not self.engine.config.notify or self.engine.demo or self.isActiveWindow():
            return
        if shutil.which("notify-send"):
            urgency = "critical" if finding.severity == Severity.CRIT else "normal"
            QProcess.startDetached("notify-send", ["-a", "Triage", "-u", urgency, finding.title, finding.detail])
        elif self._tray:
            self._tray.showMessage(finding.title, finding.detail)

    # Appearance

    def _pick_theme(self, name: str) -> None:
        self.engine.config.theme = name
        self.engine.config.save()
        self.apply_theme()

    def apply_theme(self) -> None:
        theme.apply(QApplication.instance(), theme.choose(self.engine.config.theme))
        self.update_nav()
        self._update_fields()
        for widget in self.findChildren(QWidget):
            widget.update()

    def _update_fields(self) -> None:
        for field in self.findChildren(QLineEdit):  # Qt's own clear button is dark on every theme
            action = field.findChild(QAction, "_q_qlineeditclearaction")
            if action:
                action.setIcon(plain_icon("clear"))

    def _watch_theme(self) -> None:
        self._later = QTimer(self, singleShot=True, interval=400)
        self._later.timeout.connect(lambda: self.engine.config.theme == "desktop" and self.apply_theme())
        folder = theme.desktop_folder()
        if folder:
            self._watcher = QFileSystemWatcher([str(folder)], self)
            self._watcher.directoryChanged.connect(lambda _: self._later.start())
        QApplication.instance().styleHints().colorSchemeChanged.connect(lambda _: self._later.start())

    def resizeEvent(self, event) -> None:
        narrow = event.size().width() < NARROW
        self._sidebar.setVisible(not narrow)
        self._topbar.setVisible(narrow)
        super().resizeEvent(event)

    # Tray and closing

    def update_tray(self) -> None:
        wanted = self.engine.config.keep_running and QSystemTrayIcon.isSystemTrayAvailable()
        if wanted and self._tray is None:
            self._tray = QSystemTrayIcon(icon(), self)
            menu = QMenu(self)
            for title, action in (("Open Triage", self._raise), ("Pause or resume", self.toggle_pause), ("Quit", self.quit)):
                entry = QAction(title, self)
                entry.triggered.connect(lambda _=False, a=action: a())
                menu.addAction(entry)
            self._tray.setContextMenu(menu)
            self._tray.activated.connect(lambda reason: reason == QSystemTrayIcon.ActivationReason.Trigger and self._raise())
            self._tray.show()
        elif not wanted and self._tray is not None:
            self._tray.hide()
            self._tray = None

    def _raise(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def quit(self) -> None:
        self.hide()
        QApplication.instance().quit()

    def closeEvent(self, event) -> None:
        if self._tray is not None:
            self.hide()
            event.ignore()
        else:
            event.accept()
            QApplication.instance().quit()

    def shut_down(self) -> None:
        self._pages["tests"].cancel()
        job = self._pages["tests"]._job
        if job:
            job.wait(5000)
        for view in self.findChildren(SpaceView):
            view.stop()
        self.engine.stop()