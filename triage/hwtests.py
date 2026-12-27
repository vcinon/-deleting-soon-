"""Tests that push the hardware and verify what comes back.

Each test takes a progress callback `(fraction, message, reading)` and a
`cancelled` event, and returns a TestResult.
"""

from __future__ import annotations

import hashlib
import ipaddress
import os
import random
import shutil
import socket
import statistics
import threading
import time
from pathlib import Path
from typing import Callable

import psutil

from . import fmt
from .config import cache_dir
from .model import Severity, TestResult
from .sample import CPU_CHIPS, Sampler, run

Progress = Callable[[float, str, float | None], None]
MB = 1024 * 1024


class Cancelled(Exception):
    pass


def _finish(test: str, severity: Severity, headline: str, details: list[tuple[str, str]]) -> TestResult:
    return TestResult(test, severity, headline, details, time.time())


def _cpu_temp() -> tuple[float | None, float]:
    sensors, _ = Sampler._sensors()
    chip = [s for s in sensors if s.trusted and s.chip in CPU_CHIPS]
    hottest = max(chip, key=lambda s: s.value, default=None)
    return (hottest.value, hottest.crit or 100.0) if hottest else (None, 100.0)


def _cpu_freq():
    try:
        return psutil.cpu_freq()
    except (OSError, NotImplementedError):  # some virtual machines
        return None


def _write(handle: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(handle, view):]


def _read(handle: int, size: int) -> bytes:
    """All of it: a short read must not pass for damaged data."""
    parts = []
    while size and (part := os.read(handle, size)):
        parts.append(part)
        size -= len(part)
    return b"".join(parts)


def cpu(progress: Progress, cancelled: threading.Event, seconds: float = 45) -> TestResult:
    """Loads every core and checks each result against a known answer."""
    block = bytes(range(256)) * 4096
    expected = hashlib.sha256(block).digest()
    stop, rounds, wrong = threading.Event(), [], []

    def burn() -> None:
        done = 0
        while not stop.is_set():
            if hashlib.sha256(block).digest() != expected:
                wrong.append(1)
            done += 1
        rounds.append(done)

    start_temp, limit = _cpu_temp()
    throttled = Sampler._throttle_events()
    threads = [threading.Thread(target=burn, daemon=True) for _ in range(psutil.cpu_count() or 1)]
    began, temps, freqs, too_hot = time.monotonic(), [], [], False
    for thread in threads:
        thread.start()
    try:
        while (elapsed := time.monotonic() - began) < seconds:
            if cancelled.wait(0.5):
                raise Cancelled
            now, _ = _cpu_temp()
            freq = _cpu_freq()
            if freq:
                freqs.append(freq.current)
            if now is not None:
                temps.append(now)
                if now >= limit:
                    too_hot = True
                    break
            progress(elapsed / seconds, f"All cores working. {fmt.temp(now)}", now)
    finally:
        stop.set()
        for thread in threads:
            thread.join(2)

    peak = max(temps, default=None)
    slowdowns = (Sampler._throttle_events() or 0) - throttled if throttled is not None else 0
    details = [("Calculations checked", f"{sum(rounds):,}"), ("Wrong results", f"{len(wrong):,}")]
    if peak is not None:
        details += [("Temperature before", fmt.temp(start_temp)), ("Highest temperature", fmt.temp(peak)), ("Limit", fmt.temp(limit))]
    if len(freqs) >= 6:
        third = len(freqs) // 3
        first, last = statistics.mean(freqs[:third]), statistics.mean(freqs[-third:])
        details += [("Speed at the start", fmt.freq(first)), ("Speed at the end", fmt.freq(last))]
    if throttled is not None:
        details.append(("Slowed down by heat", f"{slowdowns:,} times"))
    if wrong:
        return _finish("cpu", Severity.CRIT, "The processor made calculation errors", details)
    if too_hot:
        return _finish("cpu", Severity.CRIT, f"Stopped early: the processor reached its {limit:.0f} °C limit", details)
    if slowdowns or (peak is not None and peak >= limit - 5):
        return _finish("cpu", Severity.WARN, "The processor overheats under load", details)
    if peak is None:
        return _finish("cpu", Severity.OK, "No errors under load. Temperature couldn't be measured", details)
    return _finish("cpu", Severity.OK, f"No errors, and it peaked at {peak:.0f} °C", details)


def memory(progress: Progress, cancelled: threading.Event, size: int | None = None) -> TestResult:
    """Fills free memory with patterns and reads them back."""
    chunk = 8 * MB
    if size is None:
        size = min(psutil.virtual_memory().available // 2, 4096 * MB)
    count = max(1, size // chunk)
    noise = os.urandom(chunk)
    patterns = [("zeros", bytes(chunk)), ("ones", b"\xff" * chunk), ("alternating", b"\xaa" * chunk),
                ("alternating, flipped", b"\x55" * chunk), ("random", noise)]
    blocks: list[bytearray] = []
    total, done, errors = count * (1 + 2 * len(patterns)), 0, 0

    def step(message: str) -> None:
        nonlocal done
        done += 1
        if cancelled.is_set():
            raise Cancelled
        progress(done / total, message, None)

    for _ in range(count):
        blocks.append(bytearray(chunk))
        step("Reserving memory")
    for name, pattern in patterns:
        for block in blocks:
            block[:] = pattern
            step(f"Writing {name}")
        for block in blocks:
            if block != pattern:
                errors += sum(a != b for a, b in zip(block, pattern))
            step(f"Checking {name}")
    total_memory = psutil.virtual_memory().total
    details = [("Tested", f"{fmt.mem(count * chunk)} of {fmt.mem(total_memory)}"), ("Patterns", str(len(patterns))),
               ("Damaged bytes", f"{errors:,}")]
    if errors:
        return _finish("memory", Severity.CRIT, "Memory returned damaged data", details)
    return _finish("memory", Severity.OK, f"No errors in the {fmt.mem(count * chunk)} that was free", details)


def disk(progress: Progress, cancelled: threading.Event, folder: Path | None = None, megabytes: int = 512) -> TestResult:
    """Writes a temporary file, reads it back past the cache and compares it."""
    folder = folder or cache_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < megabytes * MB * 3:
        return _finish("disk", Severity.UNKNOWN, "Not enough free space to test the drive", [("Needed", fmt.size(megabytes * MB * 3))])
    path, chunk = folder / f"drive-test-{os.getpid()}.bin", 4 * MB
    for old in folder.glob("drive-test-*.bin"):  # left by a run that was killed
        owner = old.stem.rsplit("-", 1)[-1]
        if owner == str(os.getpid()) or not (owner.isdigit() and psutil.pid_exists(int(owner))):
            old.unlink(missing_ok=True)
    chunks = megabytes * MB // chunk
    drop = getattr(os, "posix_fadvise", None)
    digests, write_time, read_time, waits, damaged = [], 0.0, 0.0, [], 0
    handle = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        for index in range(chunks):
            if cancelled.is_set():
                raise Cancelled
            data = os.urandom(chunk)
            digests.append(hashlib.blake2b(data).digest())
            began = time.perf_counter()
            _write(handle, data)
            if index % 4 == 3:  # otherwise the system flushes for free while the clock is stopped
                os.fsync(handle)
            write_time += time.perf_counter() - began
            progress(0.5 * index / chunks, "Writing a test file", None)
        began = time.perf_counter()
        os.fsync(handle)
        write_time += time.perf_counter() - began
        if drop:  # read from the drive itself, without the system fetching ahead while we compare
            drop(handle, 0, 0, os.POSIX_FADV_DONTNEED)
            drop(handle, 0, 0, os.POSIX_FADV_RANDOM)
        os.lseek(handle, 0, os.SEEK_SET)
        for index in range(chunks):
            if cancelled.is_set():
                raise Cancelled
            began = time.perf_counter()
            data = _read(handle, chunk)
            read_time += time.perf_counter() - began
            damaged += hashlib.blake2b(data).digest() != digests[index]
            progress(0.5 + 0.4 * index / chunks, "Reading it back", None)
        if drop:
            drop(handle, 0, 0, os.POSIX_FADV_DONTNEED)
            for index in range(500):
                if cancelled.is_set():
                    raise Cancelled
                began = time.perf_counter()
                os.pread(handle, 4096, random.randrange(chunks * chunk // 4096) * 4096)
                waits.append((time.perf_counter() - began) * 1000)
                progress(0.9 + 0.1 * index / 500, "Jumping around the file", None)
    finally:
        os.close(handle)
        path.unlink(missing_ok=True)

    amount = chunks * chunk
    write_speed, read_speed = amount / max(write_time, 1e-6), amount / max(read_time, 1e-6)
    details = [("Reading", fmt.rate(read_speed)), ("Writing", fmt.rate(write_speed)), ("Damaged blocks", f"{damaged} of {chunks}")]
    if waits:
        details += [("Typical wait for a small read", f"{statistics.median(waits):.2f} ms"), ("Longest wait", f"{max(waits):.0f} ms")]
    if damaged:
        return _finish("disk", Severity.CRIT, "The drive returned damaged data", details)
    if waits and max(waits) > 2000:
        return _finish("disk", Severity.WARN, "The drive stalled during the test", details)
    if read_speed < 60e6:
        return _finish("disk", Severity.WARN, f"The drive is slow, reading at {fmt.rate(read_speed)}", details)
    return _finish("disk", Severity.OK, f"No damage. Reads {fmt.rate(read_speed)}, writes {fmt.rate(write_speed)}", details)


def network(progress: Progress, cancelled: threading.Event) -> TestResult:
    """Works outwards: router, then internet, then name lookups."""
    def step(fraction: float, message: str) -> None:
        if cancelled.is_set():
            raise Cancelled
        progress(fraction, message, None)

    gateway = Sampler._gateway()
    if gateway is None:
        return _finish("network", Severity.CRIT, "Not connected to a router", [("Router", "none found")])
    step(0.05, "Calling the router")
    try:
        local = ipaddress.ip_address(gateway[1]).is_link_local
        answer = run(["ping", "-c", "10", "-i", "0.2", "-W", "1", gateway[1] + (f"%{gateway[0]}" if local and ":" in gateway[1] else "")], 15)
    except ValueError:  # a direct link has no router
        answer = ""
    lost = next((float(w.rstrip("%")) for w in answer.replace(",", " ").split() if w.endswith("%")), None)
    timing = answer.rsplit("=", 1)[-1].split("/") if "min/avg/max" in answer else []
    details = [("Router replies", "no answer to ping" if lost in (None, 100.0) else f"{100 - lost:.0f}% answered")]
    if len(timing) > 1:
        details.append(("Router delay", f"{float(timing[1]):.0f} ms"))

    delays, failures = [], 0
    for index in range(10):
        step(0.35 + index * 0.04, "Reaching the internet")
        began = time.perf_counter()
        try:
            socket.create_connection(("1.1.1.1", 443), 2).close()
            delays.append((time.perf_counter() - began) * 1000)
        except OSError:
            failures += 1
    details.append(("Internet connections", f"{len(delays)} of 10 worked"))
    if delays:
        details += [("Internet delay", f"{statistics.median(delays):.0f} ms"), ("Variation", f"{max(delays) - min(delays):.0f} ms")]

    names, lookups = ("example.com", "wikipedia.org", "archlinux.org"), []
    for index, name in enumerate(names):
        step(0.78 + index * 0.07, f"Looking up {name}")
        began = time.perf_counter()
        try:
            socket.getaddrinfo(name, 443)
            lookups.append((time.perf_counter() - began) * 1000)
        except OSError:
            pass
    details.append(("Website name lookups", f"{len(lookups)} of {len(names)} worked"
                    + (f", {statistics.median(lookups):.0f} ms" if lookups else "")))

    if not delays and lookups:
        return _finish("network", Severity.WARN, "Names can be looked up, but 1.1.1.1 can't be reached. A firewall may block it", details)
    if not delays:
        where = "The router answers, but the internet doesn't" if lost not in (None, 100.0) else "The internet doesn't answer, and neither does the router"
        return _finish("network", Severity.CRIT, where, details)
    if not lookups:
        return _finish("network", Severity.CRIT, "Connected, but website names can't be looked up", details)
    if failures >= 2 or (lost is not None and 20 <= lost < 100):
        return _finish("network", Severity.WARN, "The connection is dropping data", details)
    if statistics.median(delays) > 200:
        return _finish("network", Severity.WARN, "The connection responds slowly", details)
    return _finish("network", Severity.OK, f"Everything answers, with a {statistics.median(delays):.0f} ms delay", details)


AUTOMATIC = {"cpu": cpu, "memory": memory, "disk": disk, "network": network}
