"""Long-term readings, past problems and test results, kept in a small local database."""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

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
    def __init__(self, path: Path | None) -> None:
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path or ":memory:", timeout=2, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        # Problems still open belong to a run that has ended; they ended when it stopped recording.
        last = self._db.execute("SELECT max(ts) FROM samples").fetchone()[0]
        self._db.execute("UPDATE events SET ended = max(started, ?) WHERE ended IS NULL", (last or time.time(),))

    def close(self) -> None:
        self._db.close()

    def add_sample(self, ts: float, values: dict[str, float | None]) -> None:
        self._db.execute(
            f"INSERT OR REPLACE INTO samples VALUES (?{', ?' * len(METRICS)})", (ts, *(values.get(m) for m in METRICS)))

    def samples(self, metric: str, since: float, points: int = 400, now: float | None = None) -> list[tuple[float, float]]:
        if metric not in METRICS:
            raise ValueError(metric)
        bucket = max(1.0, ((now or time.time()) - since) / points)
        return self._db.execute(
            f"SELECT avg(ts), avg({metric}) FROM samples WHERE ts >= ? AND {metric} IS NOT NULL "
            "GROUP BY CAST(ts / ? AS INTEGER) ORDER BY 1", (since, bucket)).fetchall()

    def open_event(self, finding: Finding, ts: float) -> None:
        self._db.execute("INSERT INTO events (finding, severity, title, started) VALUES (?, ?, ?, ?)",
                         (finding.id, int(finding.severity), finding.title, ts))

    def worsen_event(self, finding: Finding) -> None:
        self._db.execute("UPDATE events SET severity = ?, title = ? WHERE finding = ? AND ended IS NULL AND severity < ?",
                         (int(finding.severity), finding.title, finding.id, int(finding.severity)))

    def close_event(self, finding_id: str, ts: float) -> None:
        self._db.execute("UPDATE events SET ended = ? WHERE finding = ? AND ended IS NULL", (ts, finding_id))

    def events(self, since: float, limit: int = 200) -> list[Event]:
        rows = self._db.execute(
            "SELECT finding, severity, title, started, ended FROM events WHERE ended IS NULL OR ended >= ? "
            "ORDER BY started DESC LIMIT ?", (since, limit)).fetchall()
        return [Event(f, Severity(s), t, a, b) for f, s, t, a, b in rows]

    def save_test(self, result: TestResult) -> None:
        self._db.execute("INSERT INTO tests VALUES (?, ?, ?, ?, ?)",
                         (result.ts, result.id, int(result.severity), result.headline, json.dumps(result.details)))

    def latest_tests(self, since: float = 0) -> dict[str, TestResult]:
        rows = self._db.execute("SELECT id, severity, headline, details, ts FROM tests WHERE ts >= ? ORDER BY ts", (since,))
        return {i: TestResult(i, Severity(s), h, [tuple(d) for d in json.loads(raw)], ts) for i, s, h, raw, ts in rows}

    def save_battery_health(self, ts: float, health: float) -> None:
        self._db.execute("INSERT OR REPLACE INTO battery_health VALUES (?, ?)",
                         (time.strftime("%Y-%m-%d", time.localtime(ts)), health))

    def battery_health(self) -> list[tuple[float, float]]:
        rows = self._db.execute("SELECT day, health FROM battery_health ORDER BY day").fetchall()
        return [(time.mktime(time.strptime(day, "%Y-%m-%d")), health) for day, health in rows]

    def prune(self, days: int, now: float | None = None) -> None:
        cutoff = (now or time.time()) - days * 86400
        self._db.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
        self._db.execute("DELETE FROM events WHERE ended < ?", (cutoff,))

    def clear(self) -> None:
        for table in ("samples", "events", "tests", "battery_health"):
            self._db.execute(f"DELETE FROM {table}")
        self._db.execute("VACUUM")