"""A made-up computer with made-up faults, for demonstrations, screenshots and tests."""

from __future__ import annotations

import math
import random
import time

from .model import (
    Battery, Cpu, Crash, Disk, FailedUnit, Fan, Gpu, Host, LogGroup, LogScan, Memory, Nic, Pressure,
    Process, Sensor, Smart, SmartAttribute, Snapshot, Volume,
)

SCENARIOS = {
    "healthy": "Nothing wrong",
    "overheating": "Blocked cooling, so the processor slows down",
    "failing-drive": "An SSD with growing damage and errors in the log",
    "low-memory": "A leaking program that fills the memory",
    "old-laptop": "Worn battery, full drive and weak Wi-Fi",
    "unstable": "Crashes everywhere, pointing to faulty memory",
}
GIB = 1024**3
GB = 1000**3
NAMES = [
    ("firefox", 9.0, 1.9), ("code", 5.0, 1.3), ("Hyprland", 3.0, 0.12), ("spotify", 2.0, 0.42), ("telegram", 1.0, 0.35),
    ("pipewire", 0.8, 0.03), ("foot", 0.5, 0.05), ("waybar", 0.4, 0.09), ("systemd", 0.1, 0.02), ("NetworkManager", 0.1, 0.03),
    ("dockerd", 0.3, 0.11), ("python3", 0.6, 0.08), ("gvfsd", 0.0, 0.01), ("udisksd", 0.0, 0.02), ("dbus-broker", 0.1, 0.01),
]


class DemoSampler:
    def __init__(self, scenario: str = "old-laptop", start: float | None = None) -> None:
        if scenario not in SCENARIOS:
            raise ValueError(scenario)
        self.scenario = scenario
        self.start = start or time.time()
        self._random = random.Random(7)
        self._throttled = 0

    def forget(self, *keys: str) -> None:
        pass

    def _wave(self, ts: float, base: float, swing: float, period: float, noise: float = 0.0) -> float:
        value = base + swing * math.sin(ts / period) + 0.4 * swing * math.sin(ts / period * 2.7 + 1)
        return value + self._random.gauss(0, noise)

    def sample(self, ts: float | None = None) -> Snapshot:
        ts = ts or time.time()
        fault, wave = self.scenario, self._wave
        burst = 30 * max(0.0, math.sin(ts / 47)) ** 6
        cpu = min(100, max(2, wave(ts, 16, 6, 31, 2.5) + burst))
        temp, freq, memory = 47 + cpu * 0.28 + wave(ts, 0, 1, 60, 0.3), 2400 + cpu * 14, wave(ts, 46, 2, 200, 0.1)
        disk_busy, read, write = max(0, wave(ts, 5, 4, 23, 2) + burst / 3), max(0, wave(ts, 4e6, 4e6, 19, 1e6)), max(0, wave(ts, 2e6, 2e6, 27, 6e5))
        battery = Battery(78, "Discharging", False, 47.2, 53.0, "Wh", 212, wave(ts, 9.5, 1.5, 50, 0.2), 11.9, 13900, "Example Cell")
        smart = Smart("nvme0n1", wear_percent=8, spare_percent=100, media_errors=0, power_on_hours=3120, power_cycles=840, temperature=38)
        used, signal, fans = 214, -52.0, [Fan("Fan", int(2100 + cpu * 14))]
        pressure = Pressure(3, 1, 0, 0)
        latency = 0.4

        if fault == "overheating":
            cpu = min(100, max(20, wave(ts, 62, 10, 25, 3)))
            temp, freq = min(99, 95.5 + wave(ts, 0, 1.2, 20, 0.4)), 1500 + wave(ts, 0, 250, 14, 60)
            self._throttled += 1 if self._random.random() < 0.3 else 0
            fans = [Fan("Fan", int(4900 + wave(ts, 0, 60, 9, 10)))]
        elif fault == "failing-drive":
            smart = Smart("sda", True, 38, 214, 12, 3, None, 71, None, 31240, 9100, 44, ["reallocated sector count"])
            disk_busy, read, write, latency = min(100, 97 + wave(ts, 0, 2, 9, 1)), 1.4e6, 0.5e6, 890.0
            pressure = Pressure(4, 71, 0, 0)
        elif fault == "low-memory":
            memory = min(98.4, 93 + (ts - self.start + 3600) / 720)
            pressure = Pressure(12, 38, 34, 24)
            disk_busy = min(100, wave(ts, 72, 14, 11, 4))
        elif fault == "old-laptop":
            battery = Battery(41, "Discharging", False, 21.8, 51.0, "Wh", 1104, wave(ts, 13, 1.5, 50, 0.2), 11.1, 2470, "Example Cell")
            used, signal = 472, -79.0

        sensors = [Sensor("coretemp", "Package id 0", temp, 100, 100), Sensor("coretemp", "Core 0", temp - 1, 100, 100),
                   Sensor("coretemp", "Core 1", temp - 3, 100, 100), Sensor("nvme", "Composite", 38, 80, 85),
                   Sensor("acpitz", "Sensor 1", 41), Sensor("acpitz", "Sensor 2", 127, problem="Stuck at 127 °C, a placeholder value")]
        sata = fault == "failing-drive"
        smart.attributes = [SmartAttribute("Rated life used", f"{smart.wear_percent:.0f}%"),
                            SmartAttribute("Power on hours", f"{smart.power_on_hours:,} h"),
                            SmartAttribute("Power cycles", f"{smart.power_cycles:,}")]
        if sata:
            smart.attributes += [SmartAttribute("Reallocated sector count", "214", "Bad sectors already replaced with spares"),
                                 SmartAttribute("Current pending sector", "38", "Sectors the drive could not read reliably and is watching")]
        name = smart.disk
        return Snapshot(
            ts=ts,
            host=Host("demo-pc", "Example Linux", "7.1.0", "Example Laptop 14", "1.20 03/01/2025", "x86_64", self.start - 93600),
            cpu=Cpu("Example Core 8", 4, 8, cpu, [min(100, max(0, cpu + self._random.gauss(0, 9))) for _ in range(8)],
                    freq, 4200, (cpu / 12, 1.6, 1.4), temp, 100, self._throttled),
            memory=Memory(16 * GIB, int(16 * GIB * (1 - memory / 100)), int(3.4 * GIB), int(0.8 * GIB), 8 * GIB,
                          int(GIB * (6.9 if fault == "low-memory" else 0.4)), 4.2e7 if fault == "low-memory" else 0, True),
            pressure=pressure, sensors=sensors, fans=fans,
            volumes=[Volume("System", f"/dev/{name}{'' if sata else 'p'}2", "btrfs", ["/", "/home"], 512 * GB, used * GB, (508 - used) * GB, disk=name),
                     Volume("boot", f"/dev/{name}{'' if sata else 'p'}1", "vfat", ["/boot"], 1 * GB, GB // 5, 4 * GB // 5, disk=name)],
            disks=[Disk(name, "Example SATA SSD" if sata else "Example NVMe SSD", 512 * GB, False, read, write, disk_busy, latency)],
            smart={name: smart}, fs_errors={"btrfs system": 6 if sata else 0},
            gpus=[Gpu("Example Graphics", "demo", max(0, wave(ts, 14, 9, 17, 3) + burst), 44 + cpu * 0.2, 800, 2200, int(1.1 * GIB), 4 * GIB)],
            battery=battery,
            nics=[Nic("wlan0", "wifi", True, "192.0.2.10", 0, max(0, wave(ts, 9e5, 8e5, 13, 2e5)), max(0, wave(ts, 1.2e5, 9e4, 17, 3e4)),
                      8 * GB, GB, 0, 900000, signal), Nic("eth0", "wired", False)],
            gateway=("wlan0", "192.0.2.1"),
            processes=self._processes(ts, cpu),
        )

    def _processes(self, ts: float, cpu: float) -> list[Process]:
        result = []
        for index, (name, share, memory) in enumerate(NAMES):
            core = share * 8 * (cpu / 24) * self._random.uniform(0.7, 1.3) / 4
            rss = memory * GIB
            if name == "firefox" and self.scenario == "low-memory":
                rss = 5 * GIB + max(0, ts - self.start + 3600) * 1.2 * 1048576
            result.append(Process(900 + index * 137, name, "demo", core / 8, core, int(rss), 4 + index, "sleeping", self.start - 5000 - index))
        if self.scenario == "overheating":
            result.append(Process(8841, "indexer", "demo", 12.4, 99.1, int(0.3 * GIB), 2, "running", self.start - 7000))
        return result

    def logs(self, ts: float | None = None) -> LogScan:
        ts = ts or time.time()
        scan = LogScan(ts, True, ts - 6 * 86400, last_shutdown_clean=True, clock_synced=True)
        scan.groups = [LogGroup("bluetoothd", "Failed to set mode: Failed (0x03)", 4, ts - 5400)]
        scan.crashes = [Crash("/usr/bin/photo-viewer", 1, ts - 180000, "SIGSEGV")]
        if self.scenario == "failing-drive":
            line = "ata1.00: exception Emask 0x0 SAct 0x40 SErr 0x0 action 0x0"
            scan.kernel_hits = {"disk": [line, "I/O error, dev sda, sector 88213504 op 0x0:(READ)"] * 14}
            scan.groups[:0] = [LogGroup("kernel", scan.kernel_hits["disk"][1], 14, ts - 240, True, "The drive failed to answer or returned an error."),
                               LogGroup("kernel", line, 14, ts - 240, True, "The drive failed to answer or returned an error.")]
        elif self.scenario == "low-memory":
            line = "Out of memory: Killed process 4411 (code) total-vm:5512340kB"
            scan.kernel_hits = {"memory": [line]}
            scan.groups.insert(0, LogGroup("kernel", line, 1, ts - 1500, True, "Memory ran out, so Linux closed a program."))
        elif self.scenario == "unstable":
            names = ("firefox", "code", "spotify", "foot", "python3", "waybar")
            scan.crashes = [Crash(f"/usr/bin/{n}", c, ts - 4000 * c, "SIGSEGV") for n, c in zip(names, (4, 3, 3, 2, 2, 1))]
            scan.last_shutdown_clean = False
            scan.kernel_hits = {"hardware": ["mce: [Hardware Error]: Machine check events logged"] * 3}
            scan.groups.insert(0, LogGroup("kernel", "mce: [Hardware Error]: Machine check events logged", 3, ts - 900, True,
                                           "The processor, memory or a slot reported a hardware error."))
            scan.failed_units = [FailedUnit("backup.service", "Nightly backup")]
        return scan