"""Finds faults recorded in the system journal, crash dumps and service states."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import time

from .model import Crash, FailedUnit, LogGroup, LogScan
from .sample import read, run

DAYS = 7

# kind: (pattern, what it means)
KERNEL_FAULTS = {
    "disk": (
        # Discs, floppies and disk images fail harmlessly, and so do "discard" hints that a drive doesn't support.
        r"(?:I/O|critical (?:medium|target)) error(?:,| on) dev (?!sr|fd|loop|nbd|zram)(?!.*(?:DISCARD|WRITE_ZEROES))|"
        r"^sd .*Medium Error|ata\d.*(?:failed command|exception Emask|\bUNC\b)|"
        r"nvme.*(?:I/O .*timeout|controller is down|Device not ready)",
        "The drive failed to answer or returned an error.",
    ),
    "filesystem": (
        r"(?:EXT4-fs|BTRFS|XFS|F2FS)(?!.*mount option).*(?:\berror\b|corrupt|checksum verify failed|csum failed|transid verify failed)|"
        r"Remounting filesystem read-only",
        "The file system found damaged data.",
    ),
    "memory": (r"(?<!cgroup )out of memory: Killed|^Killed .* due to memory", "Memory ran out, so Linux closed a program."),
    "hardware": (
        r"mce: \[Hardware Error\]|Machine check events logged|EDAC MC\d+: \d+ (?:CE|UE)\b|PCIe Bus Error.*(?:Fatal|Uncorrect)",
        "The processor, memory or a slot reported a hardware error.",
    ),
    "graphics": (
        r"GPU HANG|\[drm\].*(?:GPU reset|ring .*timeout|Resetting)|amdgpu.*ring \S+ timeout|NVRM: Xid",
        "The graphics chip or its driver reported a failure.",
    ),
    "thermal": (r"temperature above threshold|critical temperature reached|cpu clock throttled", "The processor got too hot and slowed down."),
    "usb": (r"usb .*(?:device descriptor read.*error|unable to enumerate|device not accepting address)", "A USB device or port isn't responding properly."),
    "lockup": (r"soft lockup|hard LOCKUP|blocked for more than \d+ seconds|rcu.*detected stall", "Part of the system froze for a while."),
}
CLEAN_SHUTDOWN = re.compile(r"Reached target .*(?:Power.?Off|Reboot|Shutdown|Halt)|^Shutting down\.|System is (?:powering|rebooting)", re.I)


def journal(*args: str, limit: int = 8000) -> list[dict]:
    fields = "MESSAGE,SYSLOG_IDENTIFIER,_TRANSPORT,_COMM,CONTAINER_NAME,PRIORITY"
    rows = []
    for line in run(["journalctl", "--no-pager", "-q", "-o", "json", f"--output-fields={fields}", f"-n{limit}", *args], 25).splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        row = {key: plain(value) for key, value in row.items()}
        row.setdefault("MESSAGE", "")
        row["ts"] = int(row.get("__REALTIME_TIMESTAMP", 0)) / 1e6
        rows.append(row)
    return rows


def plain(value) -> str:
    """Journal fields are text, a list of bytes when they aren't clean text, or a list of values when repeated."""
    if isinstance(value, list) and value:
        if all(isinstance(b, int) for b in value):
            return bytes(b & 255 for b in value).decode("utf-8", "replace")
        return plain(value[0])
    return value if isinstance(value, str) else ""


def normalise(message: str) -> str:
    """Drops the parts that change between repeats, so repeats can be counted together."""
    text = re.sub(r"\x1b\[[\d;]*m", "", message.strip().split("\n")[0])
    text = re.sub(r"\b0x[0-9a-fA-F]+\b|\b[0-9a-fA-F]{8,}\b", "…", text)
    text = re.sub(r"\b(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b", "…", text)
    return re.sub(r"\d+", "#", text)[:300]


def meaning_of(message: str) -> tuple[str, str]:
    for kind, (pattern, meaning) in KERNEL_FAULTS.items():
        if re.search(pattern, message, re.I):
            return kind, meaning
    return "", ""


def group(rows: list[dict]) -> list[LogGroup]:
    groups: dict[tuple[str, str], LogGroup] = {}
    for row in rows:
        message = row["MESSAGE"].strip()
        source = row.get("SYSLOG_IDENTIFIER") or row.get("_COMM") or "unknown"
        if not message or source in ("systemd-coredump", "(sd-parse-elf)"):
            continue
        key = (source, normalise(message))
        if key in groups:
            groups[key].count += 1
            groups[key].last = max(groups[key].last, row["ts"])
        else:
            kernel = row.get("_TRANSPORT") == "kernel"
            groups[key] = LogGroup(
                source, message.split("\n")[0][:400], 1, row["ts"], kernel, meaning_of(message)[1] if kernel else "")
    return sorted(groups.values(), key=lambda g: (not g.kernel, -g.last))


def parse_crashes(text: str) -> list[Crash]:
    try:
        rows = json.loads(text) if text.strip() else []
    except ValueError:
        return []
    crashes: dict[str, Crash] = {}
    for row in rows:
        exe = row.get("exe") or "unknown program"
        when = (row.get("time") or 0) / 1e6
        try:
            name = signal.Signals(row.get("sig") or 0).name
        except ValueError:
            name = "unknown"
        if exe in crashes:
            crashes[exe].count += 1
            if when > crashes[exe].last:
                crashes[exe].last, crashes[exe].signal = when, name
        else:
            # Android apps under Waydroid and other containers run as very high user ids.
            uid = row.get("uid") or 0
            foreign = uid != getattr(os, "getuid", int)() and (10000 <= uid < 20000 or uid >= 100000)
            container = exe.startswith(("/system/", "/vendor/", "/apex/")) or foreign
            crashes[exe] = Crash(exe, 1, when, name, container)
    return sorted(crashes.values(), key=lambda c: (c.container, -c.count, -c.last))


def failed_units() -> list[FailedUnit] | None:
    """None when the system's services can't be asked about."""
    units = []
    for user in (False, True):
        text = run(["systemctl", *(["--user"] if user else []), "--failed", "--output=json", "--no-pager"])
        try:
            rows = json.loads(text)
        except ValueError:
            if not user:
                return None
            rows = []
        for row in rows:
            name = row.get("unit", "")
            units.append(FailedUnit(name, row.get("description") or "", user, name.startswith("run-")))
    return units


def last_shutdown_clean() -> bool | None:
    """Whether the previous session ended properly; None when the journal no longer says."""
    rows = journal("-b", "-1", "_PID=1", limit=80)
    if not rows:
        return None
    return any(CLEAN_SHUTDOWN.search(row["MESSAGE"]) for row in rows)


def scan() -> LogScan:
    since = f"--since=-{DAYS}days"
    kernel = journal(since, "_TRANSPORT=kernel", limit=20000)
    errors = journal(since, "-p3")
    own = [row for row in errors if "CONTAINER_NAME" not in row]
    result = LogScan(ts=time.time(), readable=bool(kernel))  # without rights only your own programs show
    result.since = kernel[0]["ts"] if kernel else None
    result.container_messages = len(errors) - len(own)
    for row in kernel:
        kind, _ = meaning_of(row["MESSAGE"])
        if kind:
            result.kernel_hits.setdefault(kind, []).append(row["MESSAGE"])
            result.kernel_last[kind] = row["ts"]
    for row in journal(since, "SYSLOG_IDENTIFIER=systemd-oomd", limit=200):
        if row["MESSAGE"].startswith("Killed "):
            result.kernel_hits.setdefault("memory", []).append(row["MESSAGE"])
            result.kernel_last["memory"] = max(row["ts"], result.kernel_last.get("memory", 0))
    priority = [row for row in kernel if meaning_of(row["MESSAGE"])[0] and int(row.get("PRIORITY") or 6) > 3]
    result.groups = group(own + priority)
    result.crashes = parse_crashes(run(["coredumpctl", "list", "--json=short", "--no-pager", since], 15))
    result.crashes_known = bool(shutil.which("coredumpctl")) and "systemd-coredump" in read("/proc/sys/kernel/core_pattern")
    units = failed_units()
    result.failed_units, result.services_known = units or [], units is not None
    result.last_shutdown_clean = last_shutdown_clean()
    synced = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"]).strip()
    result.clock_synced = {"yes": True, "no": False}.get(synced)
    return result
