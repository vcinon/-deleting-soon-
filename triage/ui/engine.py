"""Connects collection, diagnosis and history, and tells the GUI when things change."""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, QThread, Signal

from ..config import Config
from ..history import History
from ..model import Finding, LogScan, Severity, Snapshot, TestResult
from ..rules import Context, diagnose
from ..sample import halt_commands
from ..series import Series

RECORD_EVERY = 15
TESTS_VALID_FOR = 30 * 86400


class Loop(QThread):
    """Repeats a slow job away from the GUI and hands over each result."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, job, seconds: float) -> None:
        super().__init__()
        self._job, self.seconds = job, seconds
        self._wake, self._stopping = threading.Event(), False
        self.paused = False

    def run(self) -> None:
        while not self._stopping:
            if not self.paused:
                try:
                    self.done.emit(self._job())
                except Exception as error:
                    self.failed.emit(f"{type(error).__name__}: {error}")
            self._wake.wait(self.seconds)
            self._wake.clear()

    def now(self) -> None:
        self._wake.set()

    def ask_to_stop(self) -> None:
        self._stopping = True
        self._wake.set()

    def stop(self) -> None:
        self.ask_to_stop()
        self.wait(6000)


class Engine(QObject):
    updated = Signal()
    logs_changed = Signal()
    tests_changed = Signal()
    problem_started = Signal(object)
    error = Signal(str)

    def __init__(self, config: Config, sampler, read_logs, history: History, demo: str = "") -> None:
        super().__init__()
        self.config, self.sampler, self.history, self.demo = config, sampler, history, demo
        self.series = Series()
        self.snap: Snapshot | None = None
        self.logs: LogScan | None = None
        self.tests: dict[str, TestResult] = history.latest_tests(time.time() - TESTS_VALID_FOR)
        self.findings: list[Finding] = []
        self._seen: dict[str, int] = {}
        self._gone: dict[str, int] = {}
        self._last_bad: dict[str, float] = {}
        self._complaint = ""
        self._active: set[str] = set()
        self._recorded = 0.0
        self._health_day = ""
        self.samples = Loop(sampler.sample, config.interval)
        self.scans = Loop(read_logs, 180)
        self.samples.done.connect(self.take)
        self.scans.done.connect(self.take_logs)
        self.samples.failed.connect(self._complain)
        self.scans.failed.connect(self._complain)

    def _complain(self, words: str) -> None:
        """Passes a failure on once, not with every reading."""
        if words and words != self._complaint:
            self._complaint = words
            self.error.emit(words)

    def start(self) -> None:
        halt_commands(False)
        self.history.prune(self.config.history_days)
        self.samples.start()
        self.scans.start()

    def stop(self) -> None:
        for loop in (self.samples, self.scans):
            loop.ask_to_stop()
        halt_commands()
        self.samples.stop()
        self.scans.stop()
        self.history.close()

    @property
    def paused(self) -> bool:
        return self.samples.paused

    def set_paused(self, value: bool) -> None:
        self.samples.paused = value
        if not value:
            self.samples.now()

    def refresh(self) -> None:
        self.sampler.forget("smart", "volumes", "battery", "fs_errors")
        self.samples.now()
        self.scans.now()

    # Findings the user chose to ignore stay out of every list and count.

    @property
    def visible(self) -> list[Finding]:
        return [f for f in self.findings if f.id not in self.config.ignored]

    @property
    def problems(self) -> list[Finding]:
        return [f for f in self.visible if f.severity >= Severity.INFO]

    def set_ignored(self, finding_id: str, ignored: bool) -> None:
        kept = [i for i in self.config.ignored if i != finding_id]
        self.config.ignored = [*kept, finding_id] if ignored else kept
        self.config.save()
        self.updated.emit()

    def take(self, snap: Snapshot) -> None:
        self.snap = snap
        self.series.push(snap)
        self.rethink()
        self._track()  # only here, so the same reading never counts twice
        if not 0 <= snap.ts - self._recorded < RECORD_EVERY:  # also after the clock was set back
            self._record(snap)
        self.updated.emit()

    def take_logs(self, logs: LogScan) -> None:
        self.logs = logs
        if self.snap:
            self.rethink()
        self.logs_changed.emit()

    def save_test(self, result: TestResult) -> None:
        self.tests[result.id] = result
        self.history.save_test(result)
        if self.snap:
            self.rethink()
        self.tests_changed.emit()
        self.updated.emit()

    def rethink(self) -> None:
        self.findings = diagnose(Context(self.snap, self.series, self.logs, self.config, self.tests))

    def _track(self) -> None:
        """Opens an event once a problem holds for two looks, closes it after ten clear ones."""
        for finding in self.findings:
            if finding.severity >= Severity.WARN and finding.id not in self.config.ignored:
                self._gone.pop(finding.id, None)
                self._last_bad[finding.id] = self.snap.ts
                self._seen[finding.id] = self._seen.get(finding.id, 0) + 1
                if finding.id in self._active:
                    self.history.worsen_event(finding)
                elif self._seen[finding.id] >= 2:
                    self._active.add(finding.id)
                    self.history.open_event(finding, self.snap.ts)
                    self.problem_started.emit(finding)
            elif finding.severity != Severity.UNKNOWN:
                self._seen.pop(finding.id, None)
                if finding.id in self._active:
                    self._gone[finding.id] = self._gone.get(finding.id, 0) + 1
                    if self._gone[finding.id] >= 10:
                        self._active.discard(finding.id)
                        self._gone.pop(finding.id)
                        self.history.close_event(finding.id, self._last_bad.pop(finding.id, self.snap.ts))

    def _record(self, snap: Snapshot) -> None:
        self._recorded = snap.ts

        def recent(name: str) -> float | None:
            values = [v for _, v in self.series.points(name, RECORD_EVERY)]
            return sum(values) / len(values) if values else None
        self.history.add_sample(snap.ts, {
            "cpu": recent("cpu"), "mem": recent("mem"), "temp": recent("temp"), "gpu": recent("gpu0"),
            "disk": recent("disk"), "rx": recent("rx"), "tx": recent("tx"), "battery": recent("battery"),
        })
        self._complain(self.history.problem)
        day = time.strftime("%Y-%m-%d", time.localtime(snap.ts))
        if day == self._health_day:
            return
        self._health_day = day
        self.history.prune(self.config.history_days)
        if snap.battery and snap.battery.health:
            self.history.save_battery_health(snap.ts, snap.battery.health)

    def seed_demo(self) -> None:
        """Gives the simulated computer a past, so charts and rules have something to look at."""
        now = time.time()
        for index in range(288 * 7):
            ts = now - 7 * 86400 + index * 300
            if (index // 12) % 24 < 7:
                continue
            snap = self.sampler.sample(ts)
            nic = snap.nics[0]
            self.history.add_sample(ts, {
                "cpu": snap.cpu.percent, "mem": min(snap.memory.percent, 70), "temp": snap.cpu.temp, "gpu": snap.gpus[0].busy,
                "disk": snap.disks[0].busy, "rx": nic.rx_rate, "tx": nic.tx_rate, "battery": 60 + 35 * ((index % 60) / 60)})
        health = self.sampler.sample(now).battery.health
        for week in range(26):
            self.history.save_battery_health(now - week * 7 * 86400, min(100, health + week * 0.45))
        for title, start, length, severity in (
            ("The Wi-Fi signal is weak", 52, 1.5, Severity.WARN), ("Memory is 92% full", 29, 0.4, Severity.WARN),
            ("Example SSD has been fully busy for a minute", 8, 0.1, Severity.WARN)):
            event = Finding(f"past{start}", severity, title)
            self.history.open_event(event, now - start * 3600)
            self.history.close_event(event.id, now - (start - length) * 3600)
        for index in range(1800):
            self.series.push(self.sampler.sample(now - 3600 + index * 2))
