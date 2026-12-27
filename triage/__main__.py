"""Command line entry point. Without options it opens the window."""

from __future__ import annotations

import argparse
import hashlib
import os
import signal
import sys
import time
import traceback

from . import __version__, demo, report
from .config import Config, data_dir
from .model import Severity
from .sample import halt_commands


def check(options) -> int:
    """Diagnoses in the terminal. Exits 1 when something needs attention, 2 when it failed."""
    from . import logs
    from .rules import Context, diagnose
    from .sample import Sampler
    from .series import Series

    config, series = Config.load(), Series()
    if options.demo:
        sampler = demo.DemoSampler(options.demo)
        now = time.time()
        for index in range(1800):
            snap = sampler.sample(now - 3600 + index * 2)
            series.push(snap)
        scan = sampler.logs()
    else:
        sampler, scan = Sampler(), logs.scan()
        end = time.monotonic() + options.seconds
        if sys.stderr.isatty():
            print(f"Taking readings for {options.seconds} seconds", file=sys.stderr)
        while True:
            snap = sampler.sample()
            series.push(snap)
            if time.monotonic() >= end:
                break
            time.sleep(1)
    findings = [f for f in diagnose(Context(snap, series, scan, config)) if f.id not in config.ignored]
    maker = report.as_json if options.json else report.as_text
    print(maker(snap, findings, {}, not options.show_names), end="")
    return int(any(f.severity >= Severity.WARN for f in findings))


def already_running(name: str) -> bool:
    """Asks a running copy to show its window. Only an answer counts, so a hung copy doesn't block a new one."""
    from PySide6.QtNetwork import QLocalSocket
    socket = QLocalSocket()
    socket.connectToServer(name)
    return socket.waitForConnected(500) and socket.waitForReadyRead(2000)


def listen(name: str, show):
    from PySide6.QtNetwork import QLocalServer
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def greet() -> None:
        client = server.nextPendingConnection()
        client.write(b"shown")
        client.flush()
        client.disconnected.connect(client.deleteLater)
        show()
    server.newConnection.connect(greet)
    QLocalServer.removeServer(name)
    server.listen(name)
    return server


def window(options) -> int:
    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
    except ImportError as error:
        print(f"The window needs PySide6 ({error}). “triage --check” works without it.", file=sys.stderr)
        return 2

    from . import logs
    from .history import History
    from .sample import Sampler
    from .ui import theme
    from .ui.engine import Engine
    from .ui.window import Window

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Triage")
    app.setDesktopFileName("triage")
    app.setQuitOnLastWindowClosed(False)
    name = "triage-" + hashlib.sha256(str(data_dir()).encode()).hexdigest()[:16]
    if not options.demo and already_running(name):
        print("Triage is already running, so its window was opened.", file=sys.stderr)
        return 0
    stopping: list[int] = []
    for number in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, number):
            signal.signal(getattr(signal, number), lambda *_: stopping.append(1))
    config = Config.load()
    if options.demo:
        config.path = None
        sampler = demo.DemoSampler(options.demo)
        engine = Engine(config, sampler, sampler.logs, History(None), options.demo)
        engine.seed_demo()
    else:
        engine = Engine(config, Sampler(), logs.scan, History(data_dir() / "history.db"))
    theme.apply(app, theme.choose(config.theme))
    main_window = Window(engine)
    config.on_error = main_window.say
    engine.start()
    main_window.show()
    if engine.history.problem:
        main_window.say(engine.history.problem)

    def show() -> None:
        main_window.showNormal() if main_window.isMinimized() else main_window.show()
        main_window.raise_()
        main_window.activateWindow()
    server = None if options.demo else listen(name, show)
    wake = QTimer()  # lets Python see signals while Qt is waiting
    wake.timeout.connect(lambda: stopping and main_window.quit())
    wake.start(500)
    code = app.exec()
    if server:
        server.close()
    halt_commands()
    main_window.shut_down()
    if engine.samples.isRunning() or engine.scans.isRunning():  # stuck on a dead drive; Qt would abort on the way out
        os._exit(code)
    return code


def main() -> int:
    parser = argparse.ArgumentParser(prog="triage", description="Watches a computer's health and works out what's wrong with it.")
    parser.add_argument("--check", action="store_true", help="diagnose in the terminal instead of opening the window")
    parser.add_argument("--json", action="store_true", help="with --check, print JSON")
    parser.add_argument("--seconds", type=int, default=65, help="with --check, how long to take readings (default: %(default)s)")
    parser.add_argument("--show-names", action="store_true", help="with --check, keep computer and user names in the output")
    parser.add_argument("--demo", choices=demo.SCENARIOS, metavar="FAULT", help="simulate a computer: " + ", ".join(demo.SCENARIOS))
    parser.add_argument("--version", action="version", version=f"triage {__version__}")
    options = parser.parse_args()
    if not options.check:
        if options.json or options.show_names:
            parser.error("--json and --show-names only work with --check")
        return window(options)
    try:
        code = check(options)
        sys.stdout.flush()
        return code
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:  # the reader, such as head, has seen enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        return 0
    except Exception:  # 1 means "needs attention", so a failure has to look different
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    sys.exit(main())
