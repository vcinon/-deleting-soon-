"""Plain data passed between the collectors, the diagnosis rules and the GUI."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Severity(IntEnum):
    OK = 0
    UNKNOWN = 1
    INFO = 2
    WARN = 3
    CRIT = 4

    @property
    def word(self) -> str:
        return {
            Severity.OK: "Fine",
            Severity.UNKNOWN: "Not checked",
            Severity.INFO: "Worth knowing",
            Severity.WARN: "Needs attention",
            Severity.CRIT: "Act now",
        }[self]


@dataclass(slots=True)
class Sensor:
    chip: str
    label: str
    value: float
    high: float | None = None
    crit: float | None = None
    problem: str = ""

    @property
    def trusted(self) -> bool:
        return not self.problem


@dataclass(slots=True)
class Fan:
    label: str
    rpm: int

    @property
    def cooling_cpu(self) -> bool:
        """Graphics cards stop their own fans when idle, which says nothing about the processor's."""
        return self.label not in ("amdgpu", "radeon", "nouveau", "nvidia", "i915", "xe")


@dataclass(slots=True)
class Cpu:
    model: str = ""
    cores: int = 0
    threads: int = 0
    percent: float = 0.0
    per_core: list[float] = field(default_factory=list)
    freq: float | None = None
    freq_max: float | None = None
    load: tuple[float, float, float] | None = None
    temp: float | None = None
    temp_crit: float | None = None
    throttle_events: int | None = None


@dataclass(slots=True)
class Memory:
    total: int = 0
    available: int = 0
    cached: int = 0
    free: int = 0
    swap_total: int = 0
    swap_used: int = 0
    swap_rate: float = 0.0
    swap_on_disk: bool = True

    @property
    def used(self) -> int:
        return max(0, self.total - self.available)

    @property
    def percent(self) -> float:
        return 100.0 * self.used / self.total if self.total else 0.0


@dataclass(slots=True)
class Pressure:
    """Share of the last minute in which work was stalled (Linux PSI)."""

    cpu: float
    io: float
    memory: float
    memory_full: float


@dataclass(slots=True)
class Volume:
    name: str
    device: str
    fstype: str
    mounts: list[str]
    total: int
    used: int
    free: int
    readonly: bool = False
    image: bool = False
    inodes_percent: float | None = None
    disk: str = ""

    @property
    def percent(self) -> float:
        usable = self.used + self.free
        return 100.0 * self.used / usable if usable else 0.0


@dataclass(slots=True)
class Disk:
    name: str
    model: str
    size: int
    rotational: bool
    read_rate: float = 0.0
    write_rate: float = 0.0
    busy: float = 0.0
    latency_ms: float | None = None


@dataclass(slots=True)
class SmartAttribute:
    name: str
    value: str
    note: str = ""


@dataclass(slots=True)
class Smart:
    disk: str
    failing: bool = False
    pending: int | None = None
    reallocated: int | None = None
    uncorrectable: int | None = None
    crc_errors: int | None = None
    media_errors: int | None = None
    wear_percent: float | None = None
    spare_percent: float | None = None
    power_on_hours: int | None = None
    power_cycles: int | None = None
    temperature: float | None = None
    warnings: list[str] = field(default_factory=list)
    attributes: list[SmartAttribute] = field(default_factory=list)


@dataclass(slots=True)
class Gpu:
    name: str
    driver: str = ""
    busy: float | None = None
    temp: float | None = None
    freq: float | None = None
    freq_max: float | None = None
    vram_used: int | None = None
    vram_total: int | None = None
    note: str = ""


@dataclass(slots=True)
class Battery:
    percent: float
    status: str
    on_ac: bool
    full: float | None = None
    design: float | None = None
    unit: str = "mAh"
    cycles: int | None = None
    watts: float | None = None
    voltage: float | None = None
    seconds_left: float | None = None
    model: str = ""
    packs: list["Battery"] = field(default_factory=list)  # each one, on machines with several

    @property
    def health(self) -> float | None:
        if self.full and self.design:
            return min(100.0, 100.0 * self.full / self.design)
        return None


@dataclass(slots=True)
class Nic:
    name: str
    kind: str
    up: bool
    address: str = ""
    speed: int = 0
    rx_rate: float = 0.0
    tx_rate: float = 0.0
    rx_total: int = 0
    tx_total: int = 0
    errors: int = 0
    packets: int = 0
    signal_dbm: float | None = None


@dataclass(slots=True)
class Process:
    pid: int
    name: str
    user: str
    cpu: float
    core_share: float
    rss: int
    threads: int
    status: str
    started: float


@dataclass(slots=True)
class Host:
    hostname: str = ""
    os: str = ""
    kernel: str = ""
    machine: str = ""
    bios: str = ""
    arch: str = ""
    boot_time: float = 0.0
    kernel_modules_present: bool = True
    restart_requested: bool = False


@dataclass(slots=True)
class Snapshot:
    ts: float
    host: Host = field(default_factory=Host)
    cpu: Cpu = field(default_factory=Cpu)
    memory: Memory = field(default_factory=Memory)
    pressure: Pressure | None = None
    sensors: list[Sensor] = field(default_factory=list)
    fans: list[Fan] = field(default_factory=list)
    volumes: list[Volume] = field(default_factory=list)
    disks: list[Disk] = field(default_factory=list)
    smart: dict[str, Smart] = field(default_factory=dict)
    fs_errors: dict[str, int] = field(default_factory=dict)
    gpus: list[Gpu] = field(default_factory=list)
    battery: Battery | None = None
    nics: list[Nic] = field(default_factory=list)
    gateway: tuple[str, str] | None = None
    processes: list[Process] = field(default_factory=list)

    @property
    def main_nic(self) -> Nic | None:
        if self.gateway:
            for nic in self.nics:
                if nic.name == self.gateway[0]:
                    return nic
        return next((n for n in self.nics if n.up and n.kind != "virtual"), None)

    @property
    def wifi_nic(self) -> Nic | None:
        """The Wi-Fi adapter carrying the traffic, also when a VPN sits on top of it."""
        nic = self.main_nic
        if nic is not None and nic.kind == "virtual":
            nic = next((n for n in self.nics if n.up and n.kind == "wifi" and n.address), None)
        return nic if nic is not None and nic.kind == "wifi" else None

    @property
    def root_volume(self) -> Volume | None:
        real = [v for v in self.volumes if not v.image]
        return next((v for v in real if "/" in v.mounts), real[0] if real else None)


@dataclass(slots=True)
class LogGroup:
    source: str
    message: str
    count: int
    last: float
    kernel: bool = False
    meaning: str = ""


@dataclass(slots=True)
class Crash:
    exe: str
    count: int
    last: float
    signal: str
    container: bool = False

    @property
    def name(self) -> str:
        return self.exe.rsplit("/", 1)[-1] or self.exe


@dataclass(slots=True)
class FailedUnit:
    name: str
    description: str
    user: bool = False
    transient: bool = False


@dataclass(slots=True)
class LogScan:
    ts: float = 0.0
    readable: bool = False
    since: float | None = None
    groups: list[LogGroup] = field(default_factory=list)
    crashes: list[Crash] = field(default_factory=list)
    failed_units: list[FailedUnit] = field(default_factory=list)
    kernel_hits: dict[str, list[str]] = field(default_factory=dict)
    kernel_last: dict[str, float] = field(default_factory=dict)
    crashes_known: bool = True
    services_known: bool = True
    last_shutdown_clean: bool | None = None
    clock_synced: bool | None = None
    container_messages: int = 0


@dataclass(slots=True)
class Step:
    text: str
    command: str = ""


@dataclass(slots=True)
class Finding:
    id: str
    severity: Severity
    title: str
    detail: str = ""
    evidence: list[tuple[str, str]] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    page: str = ""
    area: str = ""


@dataclass(slots=True)
class TestResult:
    id: str
    severity: Severity
    headline: str
    details: list[tuple[str, str]] = field(default_factory=list)
    ts: float = 0.0
