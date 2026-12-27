"""Long-term readings, past problems and test results, kept in a small local database."""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

try:
    import fcntl
except ImportError:  # not on Windows
    fcntl = None

from .model import Finding, Severity, TestResult

METRICS = ("cpu", "mem", "temp", "gpu", "disk", "rx", "tx", "battery")
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS samples (ts REAL PRIMARY KEY, {', '.join(f'{m} REAL' for m in METRICS)});
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, finding TEXT, severity INTEGER, title TEXT, started REAL, ended REAL);
CREATE TABLE IF NOT EXISTS tests (ts REAL, id TEXT, severity INTEGER, headline TEXT, details TEXT);
CREATE TABLE IF NOT EXISTS battery_health (day TEXT PRIMARY KEY, health REAL);
CREATE INDEX IF NOT EXISTS events_started ON events (started);
"""


@dataclass
class Event:
    finding: str
    severity: Severity
    title: str
    started: float
    ended: float | None


class History:
    """Never raises for a damaged, full or read-only disk: it carries on in memory and says so in `problem`.

    Only one running copy records. Others leave its open problems alone and take over once it has closed.
    """

    def __init__(self, path: Path | None) -> None:
        self.problem = ""
        self._lock, self._path = None, path
        self._waiting: dict[str, tuple[Finding, float]] = {}
        try:
            self._db = self._open(path)
        except sqlite3.OperationalError as error:
            self._fall_back(f"History can't be saved: {error}")
        except sqlite3.DatabaseError:
            try:
                for suffix in ("-wal", "-shm"):
                    path.with_name(path.name + suffix).unlink(missing_ok=True)
                path.replace(path.with_name(path.name + ".damaged"))
                self._db = self._open(path)
                self.problem = "The history was damaged, so a new one was started"
            except (OSError, sqlite3.Error) as error:
                self._fall_back(f"History can't be saved: {error}")
        except OSError as error:
            self._fall_back(f"History can't be saved: {error.strerror}")
        self.recording = False
        self._take_over()

    @staticmethod
    def _open(path: Path | None) -> sqlite3.Connection:
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path or ":memory:", timeout=2, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.executescript(SCHEMA)
            db.execute("SELECT count(*) FROM samples, events").fetchone()
        except sqlite3.Error:
            db.close()
            raise
        return db

    def _fall_back(self, problem: str) -> None:
        self.problem, self._path = problem, None
        self._db = self._open(None)

    def _take_over(self) -> None:
        if self.recording:
            return
        if self._path and fcntl:
            try:
                self._lock = self._lock or open(self._path.with_name(self._path.name + ".lock"), "w")
                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return
        self.recording = True
        # Problems still open belong to a run that has ended; they ended when it stopped recording.
        last = self._read("SELECT max(ts) FROM samples")
        self._write("UPDATE events SET ended = max(started, ?) WHERE ended IS NULL", (last and last[0][0] or time.time(),))
        for finding, ts in self._waiting.values():
            self.open_event(finding, ts)
        self._waiting.clear()

    def _write(self, query: str, values: tuple = ()) -> None:
        try:
            self._db.execute(query, values)
        except sqlite3.Error as error:
            self.problem = f"History can't be saved: {error}"

    def _read(self, query: str, values: tuple = ()) -> list[tuple]:
        try:
            return self._db.execute(query, values).fetchall()
        except sqlite3.Error as error:
            self.problem = f"History can't be read: {error}"
            return []

    def close(self) -> None:
        self._db.close()
        if self._lock:
            self._lock.close()
            self._lock = None

    def add_sample(self, ts: float, values: dict[str, float | None]) -> None:
        self._take_over()
        if not self.recording:
            return
        self._write(
            f"INSERT OR REPLACE INTO samples VALUES (?{', ?' * len(METRICS)})", (ts, *(values.get(m) for m in METRICS)))

    def samples(self, metric: str, since: float, points: int = 400, now: float | None = None) -> list[tuple[float, float]]:
        if metric not in METRICS:
            raise ValueError(metric)
        bucket = max(1.0, ((now or time.time()) - since) / points)
        return self._read(
            f"SELECT avg(ts), avg({metric}) FROM samples WHERE ts >= ? AND {metric} IS NOT NULL "
            "GROUP BY CAST(ts / ? AS INTEGER) ORDER BY 1", (since, bucket))

    def open_event(self, finding: Finding, ts: float) -> None:
        if not self.recording:
            self._waiting[finding.id] = (finding, ts)
            return
        self._write("INSERT INTO events (finding, severity, title, started) VALUES (?, ?, ?, ?)",
                    (finding.id, int(finding.severity), finding.title, ts))

    def worsen_event(self, finding: Finding) -> None:
        if not self.recording:
            return
        self._write("UPDATE events SET severity = ?, title = ? WHERE finding = ? AND ended IS NULL AND severity < ?",
                    (int(finding.severity), finding.title, finding.id, int(finding.severity)))

    def close_event(self, finding_id: str, ts: float) -> None:
        if not self.recording:
            self._waiting.pop(finding_id, None)
            return
        self._write("UPDATE events SET ended = max(started, ?) WHERE finding = ? AND ended IS NULL", (ts, finding_id))

    def events(self, since: float, limit: int = 200) -> list[Event]:
        rows = self._read(
            "SELECT finding, severity, title, started, ended FROM events WHERE ended IS NULL OR ended >= ? "
            "ORDER BY started DESC LIMIT ?", (since, limit))
        return [Event(f, Severity(s), t, a, b) for f, s, t, a, b in rows]

    def save_test(self, result: TestResult) -> None:
        self._write("INSERT INTO tests VALUES (?, ?, ?, ?, ?)",
                    (result.ts, result.id, int(result.severity), result.headline, json.dumps(result.details)))

    def latest_tests(self, since: float = 0) -> dict[str, TestResult]:
        rows = self._read("SELECT id, severity, headline, details, ts FROM tests WHERE ts >= ? ORDER BY ts", (since,))
        found = {}
        for test, severity, headline, raw, ts in rows:
            try:
                found[test] = TestResult(test, Severity(severity), headline, [tuple(d) for d in json.loads(raw)], ts)
            except (ValueError, TypeError):
                continue
        return found

    def save_battery_health(self, ts: float, health: float) -> None:
        self._write("INSERT OR REPLACE INTO battery_health VALUES (?, ?)",
                    (time.strftime("%Y-%m-%d", time.localtime(ts)), health))

    def battery_health(self) -> list[tuple[float, float]]:
        rows = self._read("SELECT day, health FROM battery_health ORDER BY day")
        return [(time.mktime(time.strptime(day, "%Y-%m-%d")), health) for day, health in rows]

    def prune(self, days: int, now: float | None = None) -> None:
        cutoff = (now or time.time()) - days * 86400
        self._write("DELETE FROM samples WHERE ts < ? OR ts > ?", (cutoff, (now or time.time()) + 86400))
        self._write("DELETE FROM events WHERE ended < ?", (cutoff,))

    def clear(self) -> None:
        for table in ("samples", "events", "tests", "battery_health"):
            self._write(f"DELETE FROM {table}")
        self._write("VACUUM")
