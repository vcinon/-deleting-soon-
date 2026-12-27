"""Reads the machine's current state. Everything here works without root."""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import platform
import re
import shlex
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import psutil

try:
    import pwd
except ImportError:  # not on Windows
    pwd = None

from .model import (
    Battery, Cpu, Disk, Fan, Gpu, Host, Memory, Nic, Pressure, Process, Sensor,
    Smart, SmartAttribute, Snapshot, Volume,
)

CPU_CHIPS = ("coretemp", "k10temp", "zenpower", "cpu_thermal")
IMAGE_FILESYSTEMS = {"squashfs", "erofs", "iso9660", "udf"}
SKIP_DISKS = ("loop", "zram", "ram", "dm-", "sr", "md", "fd")
TICKS = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
PAGE = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
STATES = {"R": "running", "S": "sleeping", "D": "disk-sleep", "T": "stopped", "t": "tracing-stop", "Z": "zombie", "I": "idle"}

_running: set[subprocess.Popen] = set()
_halted = threading.Event()


def halt_commands(value: bool = True) -> None:
    """Stops helper programs and starts no more, so closing never has to wait for one."""
    _halted.set() if value else _halted.clear()
    if value:
        for child in list(_running):
            child.kill()


def run(args: list[str], timeout: float = 5.0) -> str:
    if _halted.is_set() or not shutil.which(args[0]):
        return ""
    try:
        child = subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"})
    except OSError:
        return ""
    _running.add(child)
    output = b""
    try:
        output, _ = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        child.kill()
        try:
            child.communicate(timeout=1)
        except subprocess.TimeoutExpired:  # stuck in the kernel, for example on a dead drive
            pass
    finally:
        _running.discard(child)
    return "" if _halted.is_set() else output.decode("utf-8", "replace")


def read(path: str | Path) -> str:
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return ""


def read_number(path: str | Path) -> float | None:
    try:
        return float(read(path))
    except ValueError:
        return None


def sensor_problem(value: float, crit: float | None) -> str:
    """Why a reading can't be real, or "" when it is plausible.

    ACPI firmware often reports 0 or 127/128 for sensors that aren't wired up.
    Believing them makes a cool laptop look like it is on fire.
    """
    if value <= 0:
        return "Reads zero, so it isn't connected"
    if value >= 115 and not (crit and crit <= 150 and value <= crit + 15):
        return f"Stuck at {value:.0f} °C, a placeholder value"
    return ""


def parse_pressure(text: str, kind: str) -> float | None:
    found = re.search(rf"^{kind} .*?avg60=([\d.]+)", text, re.M)
    return float(found.group(1)) if found else None


def parse_stat(data: bytes) -> tuple[int, str, str, int, int, int, int]:
    """(pid, name, state, processor ticks, threads, start in ticks since boot, memory pages) from /proc/PID/stat."""
    left, right = data.index(b"("), data.rindex(b")")  # names may contain spaces and brackets
    rest = data[right + 2:].split()
    return (int(data[:left]), data[left + 1:right].decode("utf-8", "replace"), STATES.get(rest[0].decode(), "?"),
            int(rest[11]) + int(rest[12]), int(rest[17]), int(rest[19]), max(0, int(rest[21])))


def parse_routes(four: str, six: str = "") -> tuple[str, str] | None:
    """(adapter, router address) of the preferred default route. Mobile and VPN links have no router address."""
    routes = []
    for line in four.splitlines()[1:]:
        cells = line.split()
        if len(cells) > 7 and cells[1] == cells[7] == "00000000" and int(cells[3], 16) & 0x201 == 1:
            address = "" if cells[2] == "00000000" else socket.inet_ntoa(bytes.fromhex(cells[2])[::-1])
            routes.append((0, int(cells[6]), cells[0], address))
    for line in six.splitlines():
        cells = line.split()
        if len(cells) > 9 and cells[0] == "0" * 32 and cells[1] == "00" and int(cells[8], 16) & 0x201 == 1 and cells[9] != "lo":
            address = "" if cells[4] == "0" * 32 else str(ipaddress.IPv6Address(int(cells[4], 16)))
            routes.append((1, int(cells[5], 16), cells[9], address))
    if not routes:
        return None
    _, _, adapter, address = min(routes)
    return adapter, address or "None, direct link"


def parse_wireless(text: str) -> dict[str, float]:
    found = re.findall(r"^\s*(\S+):\s+\S+\s+\S+\s+(-?\d+)", text, re.M)
    return {name: float(level) for name, level in found if -120 < int(level) < 0}


def read_pack(supply: Path, on_ac: bool) -> Battery | None:
    if read(supply / "type") != "Battery" or read(supply / "scope") == "Device" or read(supply / "present") == "0":
        return None
    kind = "energy" if (supply / "energy_full").exists() else "charge"
    now, full, design = (read_number(supply / f"{kind}_{name}") for name in ("now", "full", "full_design"))
    percent = read_number(supply / "capacity")
    if percent is None:
        if now is None or not full:
            return None
        percent = 100 * now / full
    volts = (read_number(supply / "voltage_now") or 0) / 1e6
    power, current = read_number(supply / "power_now"), read_number(supply / "current_now")
    watts = abs(power) / 1e6 if power is not None else abs(current) / 1e6 * volts if current is not None and volts else None
    status = read(supply / "status") or "Unknown"
    left = None
    if watts and now is not None and full and status in ("Discharging", "Charging"):
        wanted = now if status == "Discharging" else max(0.0, full - now)
        left = wanted / 1e6 * (1 if kind == "energy" else volts) / watts * 3600 or None
    scale = 1e6 if kind == "energy" else 1e3
    cycles = read_number(supply / "cycle_count")
    return Battery(
        percent=min(100.0, percent), status=status, on_ac=on_ac,
        full=full / scale if full else None, design=design / scale if design else None,
        unit="Wh" if kind == "energy" else "mAh", cycles=int(cycles) if cycles and cycles > 0 else None,
        watts=watts, voltage=volts or None, seconds_left=left,
        model=" ".join(filter(None, (read(supply / "manufacturer"), read(supply / "model_name")))),
    )


def merge_packs(packs: list[Battery]) -> Battery:
    """One battery as the user sees it: charge and power of all of them together."""
    comparable = len({p.unit for p in packs}) == 1 and all(p.full for p in packs)
    full = sum(p.full for p in packs) if comparable else None
    percent = sum(p.percent * p.full for p in packs) / full if full else sum(p.percent for p in packs) / len(packs)
    status = next((s for s in ("Discharging", "Charging") if any(p.status == s for p in packs)), packs[0].status)
    watts = sum(p.watts or 0 for p in packs) if any(p.watts is not None for p in packs) else None
    left = None
    if watts and full and packs[0].unit == "Wh" and status in ("Discharging", "Charging"):
        left = full * (percent if status == "Discharging" else 100 - percent) / 100 / watts * 3600 or None
    return Battery(
        percent, status, packs[0].on_ac, full, sum(p.design for p in packs) if comparable and all(p.design for p in packs) else None,
        packs[0].unit, max((p.cycles for p in packs if p.cycles), default=None), watts, None, left,
        " and ".join(dict.fromkeys(p.model for p in packs if p.model)), packs)


def parse_ata_smart(disk: str, props: dict, rows: list) -> Smart:
    smart = Smart(disk=disk, failing=bool(props.get("SmartFailing")))
    if props.get("SmartPowerOnSeconds"):
        smart.power_on_hours = int(props["SmartPowerOnSeconds"] // 3600)
    if props.get("SmartTemperature"):
        smart.temperature = props["SmartTemperature"] - 273.15
    fields = {5: "reallocated", 12: "power_cycles", 197: "pending", 198: "uncorrectable", 199: "crc_errors"}
    notes = {
        5: "Bad sectors already replaced with spares",
        197: "Sectors the drive could not read reliably and is watching",
        198: "Sectors that could not be read at all",
        199: "Garbled transfers, usually a loose or bad cable",
    }
    for attr_id, name, flags, value, _worst, threshold, pretty, unit, *_ in rows:
        if attr_id in fields:
            setattr(smart, fields[attr_id], int(pretty))
        if name in ("endurance-remaining", "ssd-life-left") and 0 <= pretty <= 100:
            smart.wear_percent = 100.0 - pretty
        if unit == 2:
            shown = f"{pretty / 3_600_000:,.0f} h"
        elif unit == 4:
            shown = f"{pretty / 1000 - 273.15:.0f} °C"
        elif unit == 6:
            shown = f"{pretty}%"
        else:
            shown = f"{pretty:,}"
        if name.startswith("attribute-"):
            continue
        if threshold and 0 < value <= threshold and flags & 1:  # without that flag it only means old age
            smart.warnings.append(name.replace("-", " "))
        smart.attributes.append(SmartAttribute(name.replace("-", " ").capitalize(), shown, notes.get(attr_id, "")))
    return smart


def parse_nvme_smart(disk: str, props: dict, extra: dict) -> Smart:
    smart = Smart(disk=disk)
    smart.warnings = [str(w).replace("_", " ") for w in props.get("SmartCriticalWarning") or []]
    smart.failing = any(w != "temperature" for w in smart.warnings)
    smart.power_on_hours = props.get("SmartPowerOnHours") or None
    if props.get("SmartTemperature"):
        smart.temperature = props["SmartTemperature"] - 273.15
    smart.wear_percent = extra.get("percent_used")
    smart.spare_percent = extra.get("avail_spare")
    smart.media_errors = extra.get("media_errors")
    smart.power_cycles = extra.get("power_cycles")
    names = {
        "percent_used": ("Rated life used", "%"), "avail_spare": ("Spare blocks left", "%"),
        "media_errors": ("Unrecovered read or write errors", ""), "power_cycles": ("Power cycles", ""),
        "unsafe_shutdowns": ("Unsafe shutdowns", ""), "num_err_log_entries": ("Logged errors", ""),
    }
    for key, (label, unit) in names.items():
        if key in extra:
            smart.attributes.append(SmartAttribute(label, f"{extra[key]:,}{unit}"))
    return smart


def read_smart() -> dict[str, Smart]:
    """SMART health through the udisks service, which already has the needed rights."""
    bus = ["busctl", "--json=short", "call", "org.freedesktop.UDisks2"]
    raw = run([*bus, "/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"], 8)
    try:
        objects = json.loads(raw)["data"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        return {}

    def props(path: str, interface: str) -> dict:
        return {k: v.get("data") for k, v in objects.get(path, {}).get("org.freedesktop.UDisks2." + interface, {}).items()}

    disks: dict[str, str] = {}
    for path, interfaces in objects.items():
        if "org.freedesktop.UDisks2.Block" not in interfaces or "org.freedesktop.UDisks2.Partition" in interfaces:
            continue
        block = props(path, "Block")
        device = bytes(block.get("Device") or []).rstrip(b"\0").decode("utf-8", "replace")
        if block.get("Drive", "/") != "/":
            disks[block["Drive"]] = device.removeprefix("/dev/")

    result: dict[str, Smart] = {}
    for drive, disk in disks.items():
        ata, nvme = props(drive, "Drive.Ata"), props(drive, "NVMe.Controller")
        interface = "Drive.Ata" if ata.get("SmartSupported") else "NVMe.Controller" if nvme else ""
        if not interface or not (ata or nvme).get("SmartUpdated"):  # never read means healthy or not is unknown
            continue
        reply = run([*bus, drive, f"org.freedesktop.UDisks2.{interface}", "SmartGetAttributes", "a{sv}", "0"], 8)
        try:
            data = json.loads(reply)["data"][0]
        except (ValueError, KeyError, IndexError, TypeError):
            data = []
        if ata.get("SmartSupported"):
            result[disk] = parse_ata_smart(disk, ata, data or [])
        else:
            result[disk] = parse_nvme_smart(disk, nvme, {k: v.get("data") for k, v in dict(data or {}).items()})
    return result


class Sampler:
    """Collects snapshots. Cheap values are read every time, costly ones less often."""

    def __init__(self) -> None:
        self._previous: dict[str, tuple[float, object]] = {}
        self._cache: dict[str, tuple[float, object]] = {}
        self._cpu_model = self._read_cpu_model()
        self._cores = psutil.cpu_count(logical=False) or 0
        self._threads = psutil.cpu_count() or 1
        self._gpu_names = self._read_gpu_names()
        self._nvidia_tool = bool(shutil.which("nvidia-smi"))
        self._users: dict[int, str] = {}
        self._known: dict[tuple[int, int, str], tuple[str, str]] = {}
        self._boot = 0.0
        self._disk_names: list[str] = []
        self._complained: set[str] = set()
        self._cpu_load()

    def _every(self, key: str, seconds: float, make):
        now = time.monotonic()
        cached = self._cache.get(key)
        if cached is None or now - cached[0] >= seconds:
            cached = (now, make())
            self._cache[key] = cached
        return cached[1]

    def forget(self, *keys: str) -> None:
        for key in keys:
            self._cache.pop(key, None)

    def _delta(self, key: str, value):
        """(seconds since last call, previous value); (0, None) on the first call."""
        now = time.monotonic()
        old = self._previous.get(key)
        self._previous[key] = (now, value)
        return (now - old[0], old[1]) if old else (0.0, None)

    def _try(self, make, fallback):
        """One reading that fails must not take all the others with it."""
        try:
            return make()
        except Exception as error:
            if make.__name__ not in self._complained:
                self._complained.add(make.__name__)
                logging.getLogger("triage").warning("%s: %s: %s", make.__name__, type(error).__name__, error)
            return fallback

    def sample(self) -> Snapshot:
        sensors, fans = self._try(self._sensors, ([], []))
        disks = self._try(self._disks, [])
        if self._disk_names != [d.name for d in disks]:  # something was plugged in or pulled out
            self._disk_names = [d.name for d in disks]
            self.forget("smart", "volumes")
        smart = self._cache.get("smart")
        return Snapshot(
            ts=time.time(),
            host=self._every("host", 600, self._host),
            cpu=self._cpu(sensors),
            memory=self._memory(),
            pressure=self._try(self._pressure, None),
            sensors=sensors,
            fans=fans,
            volumes=self._every("volumes", 10, lambda: self._try(self._volumes, [])),
            disks=disks,
            smart=self._every("smart", 900 if smart and smart[1] else 60, lambda: self._try(read_smart, {})),
            fs_errors=self._every("fs_errors", 60, lambda: self._try(self._fs_errors, {})),
            gpus=self._try(self._gpus, []),
            battery=self._every("battery", 5, lambda: self._try(self._battery, None)),
            nics=self._try(self._nics, []),
            gateway=self._try(self._gateway, None),
            processes=self._every("processes", 3.5, lambda: self._try(self._processes, [])),
        )

    # Host

    def _host(self) -> Host:
        uname = platform.uname()
        release = dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', read("/etc/os-release"), re.M))
        dmi = Path("/sys/class/dmi/id")
        vendor, product = read(dmi / "sys_vendor"), read(dmi / "product_name")
        machine = product if product.lower().startswith(vendor.lower()) else f"{vendor} {product}"
        modules = Path("/usr/lib/modules")
        running = modules / uname.release
        return Host(
            hostname=uname.node,
            os=release.get("PRETTY_NAME") or f"{uname.system} {uname.release}",
            kernel=uname.release,
            machine=machine.strip(),
            bios=" ".join(filter(None, (read(dmi / "bios_version"), read(dmi / "bios_date")))),
            arch=uname.machine,
            boot_time=psutil.boot_time(),
            # Add-on drivers can leave an empty folder behind, so look for the kernel's own files.
            kernel_modules_present=not modules.is_dir() or any((running / name).exists() for name in ("kernel", "modules.order", "modules.dep")),
            restart_requested=Path("/run/reboot-required").exists(),
        )

    # Processor

    @staticmethod
    def _read_cpu_model() -> str:
        found = re.search(r"^(?:model name|Model)\s*:\s*(.+)$", read("/proc/cpuinfo"), re.M)
        name = found.group(1) if found else platform.processor() or "Unknown processor"
        return re.sub(r"\((?:R|TM|r|tm)\)| CPU| Processor", "", name).split(" @ ")[0].strip()

    def _cpu(self, sensors: list[Sensor]) -> Cpu:
        per_core = self._cpu_load()
        freq = self._try(psutil.cpu_freq, None) if hasattr(psutil, "cpu_freq") else None
        chip = [s for s in sensors if s.trusted and s.chip in CPU_CHIPS]
        # Some Ryzens add up to 27 °C to Tctl on purpose. Where that happens, Tdie is the real one.
        whole = [s for s in chip if s.label.startswith("Tdie")] or [s for s in chip if s.label.startswith(("Package", "Tctl"))]
        hottest = max(whole or chip, key=lambda s: s.value, default=None)
        return Cpu(
            model=self._cpu_model, cores=self._cores, threads=self._threads,
            percent=sum(per_core) / len(per_core) if per_core else 0.0, per_core=per_core,
            freq=freq.current if freq else None, freq_max=(freq.max or None) if freq else None,
            load=os.getloadavg() if hasattr(os, "getloadavg") else None,
            temp=hottest.value if hottest else None,
            temp_crit=hottest.crit if hottest and hottest.crit and 60 <= hottest.crit <= 125 else None,
            throttle_events=self._throttle_events(),
        )

    def _cpu_load(self) -> list[float]:
        # psutil.cpu_percent keeps its last values per thread, so its first answer in the sampling thread is always 0.
        times = psutil.cpu_times(percpu=True)
        _, before = self._delta("cpu", times)
        shares = []
        for new, old in zip(times, before or times):
            idle = new.idle - old.idle + getattr(new, "iowait", 0) - getattr(old, "iowait", 0)
            total = sum(new) - sum(old) - sum(getattr(new, g, 0) - getattr(old, g, 0) for g in ("guest", "guest_nice"))
            shares.append(min(100.0, max(0.0, 100 * (1 - idle / total))) if total > 0 else 0.0)
        return shares

    @staticmethod
    def _throttle_events() -> int | None:
        cores: dict[str, float] = {}
        for cpu in Path("/sys/devices/system/cpu").glob("cpu[0-9]*"):
            count = read_number(cpu / "thermal_throttle/core_throttle_count")
            if count is not None:
                key = read(cpu / "topology/physical_package_id") + ":" + read(cpu / "topology/core_id")
                cores[key] = max(count, cores.get(key, 0))
        return int(sum(cores.values())) if cores else None

    @staticmethod
    def _sensors() -> tuple[list[Sensor], list[Fan]]:
        sensors: list[Sensor] = []
        for chip, entries in (getattr(psutil, "sensors_temperatures", dict)() or {}).items():
            for index, entry in enumerate(entries, 1):
                sensors.append(Sensor(
                    chip, entry.label or (f"Sensor {index}" if len(entries) > 1 else ""), entry.current,
                    *(limit if limit and 0 < limit <= 200 else None for limit in (entry.high, entry.critical)),
                    sensor_problem(entry.current, entry.critical),
                ))
        fans = [
            Fan(entry.label or chip, int(entry.current))
            for chip, entries in (getattr(psutil, "sensors_fans", dict)() or {}).items() for entry in entries
        ]
        return sensors, fans

    # Memory

    def _memory(self) -> Memory:
        virtual, swap = psutil.virtual_memory(), psutil.swap_memory()
        moved = swap.sin + swap.sout
        seconds, before = self._delta("swap", moved)
        devices = [line.split()[0] for line in read("/proc/swaps").splitlines()[1:]]
        return Memory(
            total=virtual.total, available=virtual.available, free=virtual.free,
            cached=getattr(virtual, "cached", 0) + getattr(virtual, "buffers", 0),
            swap_total=swap.total, swap_used=swap.used,
            swap_rate=max(0, moved - before) / seconds if seconds else 0.0,
            swap_on_disk=any("zram" not in device for device in devices),
        )

    @staticmethod
    def _pressure() -> Pressure | None:
        cpu, io, memory = (read(f"/proc/pressure/{name}") for name in ("cpu", "io", "memory"))
        if not (cpu and io and memory):
            return None
        return Pressure(
            parse_pressure(cpu, "some") or 0.0, parse_pressure(io, "some") or 0.0,
            parse_pressure(memory, "some") or 0.0, parse_pressure(memory, "full") or 0.0,
        )

    # Storage

    @staticmethod
    def _parent_disk(device: str) -> str:
        name = os.path.basename(os.path.realpath(device))
        for _ in range(6):
            block = Path("/sys/class/block") / name
            slaves = sorted(p.name for p in (block / "slaves").glob("*"))
            if slaves:
                name = slaves[0]
            elif (block / "partition").exists():
                name = block.resolve().parent.name
            else:
                break
        return name

    def _volumes(self) -> list[Volume]:
        volumes: dict[str, Volume] = {}
        fstab = [line.split() for line in read("/etc/fstab").splitlines() if not line.lstrip().startswith("#")]
        intended = {cells[1] for cells in fstab if len(cells) > 3 and "ro" in cells[3].split(",")}
        for part in psutil.disk_partitions(all=False):
            if not os.path.isdir(part.mountpoint):
                continue
            if part.device in volumes:
                volumes[part.device].mounts.append(part.mountpoint)
                volumes[part.device].readonly &= "ro" in part.opts.split(",")  # damage locks every mount, a choice only some
                continue
            try:
                stat = os.statvfs(part.mountpoint) if hasattr(os, "statvfs") else None
                usage = psutil.disk_usage(part.mountpoint)
            except OSError:
                continue
            if part.device.startswith("/dev/loop") or part.fstype in IMAGE_FILESYSTEMS:
                volumes[part.device] = Volume(
                    os.path.basename(part.mountpoint), part.device, part.fstype, [part.mountpoint], 0, 0, 0, True, True)
                continue
            volumes[part.device] = Volume(
                name="System" if part.mountpoint == "/" else os.path.basename(part.mountpoint) or part.mountpoint,
                device=part.device, fstype=part.fstype, mounts=[part.mountpoint],
                total=usage.total, used=usage.used, free=usage.free,
                readonly="ro" in part.opts.split(",") and part.mountpoint not in intended,
                inodes_percent=100 * (1 - stat.f_ffree / stat.f_files) if stat and stat.f_files else None,
                disk=self._parent_disk(part.device),
            )
        return sorted(volumes.values(), key=lambda v: (v.image, "/" not in v.mounts, -v.total))

    def _disks(self) -> list[Disk]:
        counters = psutil.disk_io_counters(perdisk=True) or {}
        disks = []
        for block in sorted(Path("/sys/block").glob("*")):
            if block.name.startswith(SKIP_DISKS) or block.name not in counters:
                continue
            now = counters[block.name]
            seconds, old = self._delta("disk:" + block.name, now)
            disk = Disk(
                block.name, read(block / "device/model") or block.name,
                int(read_number(block / "size") or 0) * 512, read(block / "queue/rotational") == "1",
            )
            if old:
                ops = now.read_count + now.write_count - old.read_count - old.write_count
                waited = now.read_time + now.write_time - old.read_time - old.write_time
                disk.read_rate = max(0, now.read_bytes - old.read_bytes) / seconds
                disk.write_rate = max(0, now.write_bytes - old.write_bytes) / seconds
                disk.busy = min(100.0, max(0.0, (now.busy_time - old.busy_time) / (seconds * 10)))
                disk.latency_ms = max(0, waited) / ops if ops > 0 else None
            if disk.size:
                disks.append(disk)
        return disks

    @staticmethod
    def _fs_errors() -> dict[str, int]:
        errors: dict[str, int] = {}
        for stats in Path("/sys/fs/btrfs").glob("*/devinfo/*/error_stats"):
            label = read(stats.parents[2] / "label") or stats.parents[2].name[:8]
            count = sum(int(n) for n in re.findall(r"\d+$", read(stats), re.M))
            errors[f"btrfs {label}"] = errors.get(f"btrfs {label}", 0) + count
        for counter in Path("/sys/fs/ext4").glob("*/errors_count"):
            errors[f"ext4 {counter.parent.name}"] = int(read_number(counter) or 0)
        return errors

    # Graphics

    @staticmethod
    def _read_gpu_names() -> dict[str, str]:
        names = {}
        for line in run(["lspci", "-D", "-mm"]).splitlines():
            try:
                slot, kind, vendor, device, *_ = shlex.split(line)
            except ValueError:
                continue
            if any(word in kind for word in ("VGA", "3D", "Display")):
                vendor = re.sub(r" (Corporation|Inc\.?|Co\..*)$", "", vendor.split(",")[0])
                bracket = re.search(r"\[([^\]]+)\]", device)
                names[slot] = f"{vendor} {bracket.group(1) if bracket else device}"
        return names

    def _gpus(self) -> list[Gpu]:
        gpus = []
        states = [read(p) for p in Path("/sys/bus/pci/drivers/nvidia").glob("*:*/power/runtime_status")]
        asleep = bool(states) and all(state == "suspended" for state in states)  # asking would wake it and drain the battery
        nvidia = dict(self._every("nvidia", 4, self._nvidia)) if self._nvidia_tool and not asleep else {}
        for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
            if "-" in card.name or not (card / "device").exists():
                continue
            device = (card / "device").resolve()
            driver = (device / "driver").resolve().name if (device / "driver").exists() else ""
            gpu = nvidia.pop(device.name, None)
            if gpu is None:
                gpu = Gpu(self._gpu_names.get(device.name, "Graphics"), driver)
                if driver == "nvidia" and asleep:
                    gpu.note = "Asleep to save power."
                self._fill_gpu(gpu, card, device)
            gpus.append(gpu)
        return gpus + list(nvidia.values())

    def _fill_gpu(self, gpu: Gpu, card: Path, device: Path) -> None:
        gpu.busy = read_number(device / "gpu_busy_percent")
        if gpu.busy is None:
            # Intel has no usage counter without root, but it does count time spent asleep.
            idle = read_number(card / "gt/gt0/rc6_residency_ms")
            if idle is None:
                idle = read_number(device / "tile0/gt0/gtidle/idle_residency_ms")
            if idle is not None:
                seconds, before = self._delta("gpu:" + card.name, idle)
                gpu.busy = max(0.0, min(100.0, 100 - (idle - before) / (seconds * 10))) if seconds else 0.0
                gpu.note = "Share of time the chip was awake. It can be awake without working hard."
        used, total = read_number(device / "mem_info_vram_used"), read_number(device / "mem_info_vram_total")
        gpu.vram_used, gpu.vram_total = (int(used), int(total)) if used is not None and total else (None, None)
        gpu.freq = read_number(card / "gt_act_freq_mhz")
        gpu.freq_max = read_number(card / "gt_max_freq_mhz")
        for source in device.glob("hwmon/hwmon*/temp1_input"):
            value = read_number(source)
            if value and not sensor_problem(value / 1000, None):
                gpu.temp = value / 1000

    @staticmethod
    def _nvidia() -> dict[str, Gpu]:
        fields = "pci.bus_id,name,utilization.gpu,temperature.gpu,memory.used,memory.total,clocks.gr,clocks.max.gr"
        gpus = {}
        for line in run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"]).splitlines():
            cells = [cell.strip() for cell in line.split(",")]
            if len(cells) != 8:
                continue
            busy, temp, used, total, freq, top = (float(c) if re.fullmatch(r"[\d.]+", c) else None for c in cells[2:])
            slot = cells[0].lower()[-12:]
            gpus[slot] = Gpu(
                cells[1], "nvidia", busy, temp, freq, top,
                int(used * 1048576) if used is not None else None, int(total * 1048576) if total else None,
            )
        return gpus

    # Battery

    @staticmethod
    def _battery() -> Battery | None:
        root = Path("/sys/class/power_supply")
        supplies = sorted(root.glob("*"))
        on_ac = any(read_number(s / "online") for s in supplies if read(s / "type") in ("Mains", "USB"))
        packs = [pack for supply in supplies if (pack := read_pack(supply, on_ac))]
        if packs:
            return packs[0] if len(packs) == 1 else merge_packs(packs)
        if root.is_dir():  # psutil would offer the battery of a wireless mouse here
            return None
        basic = getattr(psutil, "sensors_battery", lambda: None)()
        if basic is None:
            return None
        return Battery(basic.percent, "Charging" if basic.power_plugged else "Discharging", bool(basic.power_plugged))

    # Network

    @staticmethod
    def _gateway() -> tuple[str, str] | None:
        return parse_routes(read("/proc/net/route"), read("/proc/net/ipv6_route"))

    def _nics(self) -> list[Nic]:
        stats, addresses = psutil.net_if_stats(), psutil.net_if_addrs()
        signal = parse_wireless(read("/proc/net/wireless"))
        nics = []
        for name, io in psutil.net_io_counters(pernic=True).items():
            if name == "lo" or name not in stats:
                continue
            node = Path("/sys/class/net") / name
            kind = "wifi" if (node / "wireless").exists() or (node / "phy80211").exists() else "wired" if (node / "device").exists() else "virtual"
            seconds, old = self._delta("nic:" + name, io)
            address = next((a.address for a in addresses.get(name, []) if a.family == socket.AF_INET), "")
            nics.append(Nic(
                name, kind, stats[name].isup, address, stats[name].speed,
                max(0, io.bytes_recv - old.bytes_recv) / seconds if old else 0.0,
                max(0, io.bytes_sent - old.bytes_sent) / seconds if old else 0.0,
                io.bytes_recv, io.bytes_sent, io.errin + io.errout, io.packets_recv + io.packets_sent,
                signal.get(name),
            ))
        return sorted(nics, key=lambda n: (n.kind == "virtual", not n.up, n.name))

    # Processes

    def _processes(self) -> list[Process]:
        now, times, result = time.monotonic(), {}, []
        then, before = self._previous.get("processes", (now, {}))
        seconds = now - then
        for pid, started, name, user, spent, rss, threads, status in (self._read_proc() if os.path.exists("/proc/self/stat") else self._ask_psutil()):
            key = (pid, started)
            times[key] = spent
            share = 100 * max(0.0, spent - before.get(key, spent)) / seconds if seconds > 0.2 else 0.0
            result.append(Process(pid, name, user, share / self._threads, share, rss, threads, status, started))
        self._previous["processes"] = (now, times)
        return result

    def _read_proc(self):
        """Reads /proc directly, which costs a fraction of what psutil needs for hundreds of processes."""
        boot = psutil.boot_time()
        if abs(boot - self._boot) > 1:  # it wavers by a second, which must not turn every process into a new one
            self._boot = boot
        known, self._known = self._known, {}
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            try:
                with open(f"/proc/{entry}/stat", "rb") as file:
                    pid, short, status, spent, threads, ticks, pages = parse_stat(file.read())
            except (OSError, ValueError, IndexError):
                continue
            key = (pid, ticks, short)
            if key not in known:
                known[key] = self._describe(entry, short)
            name, user = self._known[key] = known[key]
            yield pid, self._boot + ticks / TICKS, name, user, spent / TICKS, pages * PAGE, threads, status

    def _describe(self, pid: str, short: str) -> tuple[str, str]:
        name = short
        if len(short) >= 15:  # the kernel cuts names off here
            longer = os.path.basename(read(f"/proc/{pid}/cmdline").split("\0")[0])
            name = longer if longer.startswith(short) else short
        found = re.search(r"^Uid:\s+(\d+)", read(f"/proc/{pid}/status"), re.M)
        if not found:
            return name, "?"
        uid = int(found.group(1))
        if uid not in self._users:
            try:
                self._users[uid] = pwd.getpwuid(uid).pw_name
            except KeyError:
                self._users[uid] = str(uid)
        return name, self._users[uid]

    @staticmethod
    def _ask_psutil():
        fields = ["pid", "name", "username", "cpu_times", "memory_info", "status", "num_threads", "create_time"]
        for process in psutil.process_iter(fields):
            info = process.info
            if info["cpu_times"] and info["memory_info"]:
                yield (info["pid"], info["create_time"] or 0.0, info["name"] or "?", info["username"] or "?",
                       info["cpu_times"].user + info["cpu_times"].system, info["memory_info"].rss, info["num_threads"] or 0, info["status"] or "?")
