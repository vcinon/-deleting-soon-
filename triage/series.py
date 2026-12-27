"""Recent readings kept in memory, so rules can ask about minutes instead of moments."""

from __future__ import annotations

from collections import defaultdict, deque

from .model import Snapshot

KEEP_SECONDS = 3600


class Series:
    def __init__(self) -> None:
        self._data: dict[str, deque[tuple[float, float]]] = defaultdict(deque)
        self.processes: dict[tuple[int, float], deque[tuple[float, float, int]]] = {}
        self.names: dict[tuple[int, float], str] = {}
        self.now = 0.0
        self._process_ts = 0.0

    def add(self, name: str, ts: float, value: float | None) -> None:
        if value is None:
            return
        points = self._data[name]
        points.append((ts, value))
        while points and points[0][0] < ts - KEEP_SECONDS:
            points.popleft()

    def points(self, name: str, seconds: float | None = None) -> list[tuple[float, float]]:
        points = self._data.get(name, ())
        if seconds is None:
            return list(points)
        return [p for p in points if p[0] >= self.now - seconds]

    def _window(self, name: str, seconds: float) -> list[float] | None:
        """Values for the window, or None while there isn't enough of it yet."""
        points = self.points(name, seconds)
        if len(points) < 3 or self.now - points[0][0] < seconds * 0.8:
            return None
        return [value for _, value in points]

    def mean(self, name: str, seconds: float) -> float | None:
        values = self._window(name, seconds)
        return sum(values) / len(values) if values else None

    def lowest(self, name: str, seconds: float) -> float | None:
        values = self._window(name, seconds)
        return min(values) if values else None

    def growth(self, name: str, seconds: float) -> float:
        points = self.points(name, seconds)
        return points[-1][1] - points[0][1] if len(points) > 1 else 0.0

    def push(self, snap: Snapshot) -> None:
        ts = self.now = snap.ts
        cpu, memory = snap.cpu, snap.memory
        self.add("cpu", ts, cpu.percent)
        for index, value in enumerate(cpu.per_core):
            self.add(f"core{index}", ts, value)
        self.add("freq", ts, cpu.freq)
        self.add("temp", ts, cpu.temp)
        self.add("throttle", ts, cpu.throttle_events)
        self.add("mem", ts, memory.percent)
        self.add("swap", ts, 100 * memory.swap_used / memory.swap_total if memory.swap_total else None)
        self.add("swap_rate", ts, memory.swap_rate)
        for index, gpu in enumerate(snap.gpus):
            self.add(f"gpu{index}", ts, gpu.busy)
            self.add(f"gpu_temp{index}", ts, gpu.temp)
        self.add("disk", ts, max((d.busy for d in snap.disks), default=None))
        for disk in snap.disks:
            self.add(f"disk:{disk.name}:busy", ts, disk.busy)
            self.add(f"disk:{disk.name}:read", ts, disk.read_rate)
            self.add(f"disk:{disk.name}:write", ts, disk.write_rate)
        nic = snap.main_nic
        self.add("rx", ts, nic.rx_rate if nic else 0.0)
        self.add("tx", ts, nic.tx_rate if nic else 0.0)
        if nic:
            self.add(f"nic:{nic.name}:errors", ts, nic.errors)
            self.add(f"nic:{nic.name}:packets", ts, nic.packets)
        if snap.battery:
            self.add("battery", ts, snap.battery.percent)
            self.add("watts", ts, snap.battery.watts)
        self._push_processes(snap)

    def _push_processes(self, snap: Snapshot) -> None:
        if self._process_ts and snap.ts - self._process_ts < 10:
            return
        self._process_ts = snap.ts
        alive = set()
        for process in snap.processes:
            if process.core_share < 40 and process.rss < 200 * 1048576:
                continue
            key = (process.pid, process.started)
            alive.add(key)
            points = self.processes.setdefault(key, deque(maxlen=KEEP_SECONDS // 10))
            points.append((snap.ts, process.core_share, process.rss))
            self.names[key] = process.name
        for key in [k for k in self.processes if k not in alive]:
            del self.processes[key], self.names[key]
