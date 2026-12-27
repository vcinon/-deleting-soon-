"""Command line entry point. Without options it opens the window."""

from __future__ import annotations

import argparse
import signal
import sys
import time

from . import __version__, demo, report
from .config import Config, data_dir
from .model import Severity


def check(options) -> int:
    """Diagnoses in the terminal. Exits 1 when something needs attention."""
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


def window(options) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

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
    engine.start()
    main_window.show()

    signal.signal(signal.SIGINT, lambda *_: main_window.quit())
    signal.signal(signal.SIGTERM, lambda *_: main_window.quit())
    wake = QTimer()  # lets Python see signals while Qt is waiting
    wake.start(500)
    wake.timeout.connect(lambda: None)
    code = app.exec()
    main_window.shut_down()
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
    return check(options) if options.check else window(options)


if __name__ == "__main__":
    sys.exit(main())