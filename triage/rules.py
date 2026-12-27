"""The diagnosis rules.

Each rule looks at one kind of fault and returns a Finding, including when all is
well or when it can't tell, so the GUI can show exactly what was and wasn't checked.
Rules look at minutes of readings where a single moment would raise false alarms.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Callable

from . import fmt
from .config import Config
from .model import Finding, LogScan, Severity, Snapshot, Step, TestResult
from .series import Series

OK, UNKNOWN, INFO, WARN, CRIT = Severity.OK, Severity.UNKNOWN, Severity.INFO, Severity.WARN, Severity.CRIT
GB = 1000**3


@dataclass
class Context:
    snap: Snapshot
    series: Series = field(default_factory=Series)
    logs: LogScan | None = None
    config: Config = field(default_factory=Config)
    tests: dict[str, TestResult] = field(default_factory=dict)


@dataclass
class Rule:
    id: str
    area: str
    page: str
    check: Callable[[Context], Finding]


RULES: list[Rule] = []


def rule(rule_id: str, area: str, page: str):
    def register(check):
        RULES.append(Rule(rule_id, area, page, check))
        return check
    return register


def result(severity: Severity, title: str, detail: str = "", evidence=(), steps=()) -> Finding:
    return Finding("", severity, title, detail, list(evidence), list(steps))


def diagnose(ctx: Context) -> list[Finding]:
    findings = []
    for item in RULES:
        try:
            finding = item.check(ctx)
        except Exception as error:  # one broken sensor must not hide every other fault
            finding = result(UNKNOWN, f"Could not check {item.area.lower()}", f"{type(error).__name__}: {error}")
        finding.id, finding.area, finding.page = item.id, item.area, item.page
        findings.append(finding)
    return sorted(findings, key=lambda f: -f.severity)


def busiest(ctx: Context, count: int = 3) -> list[tuple[str, str]]:
    top = sorted(ctx.snap.processes, key=lambda p: -p.cpu)[:count]
    return [(p.name, f"{p.cpu:.0f}% of the processor") for p in top if p.cpu >= 1]


def largest(ctx: Context, count: int = 3) -> list[tuple[str, str]]:
    totals: dict[str, int] = {}
    for process in ctx.snap.processes:
        totals[process.name] = totals.get(process.name, 0) + process.rss
    return [(name, fmt.mem(rss)) for name, rss in sorted(totals.items(), key=lambda i: -i[1])[:count]]


def kernel_rule(ctx: Context, kind: str, title: str, fine: str, severity: Severity, steps: list[Step], detail: str = "") -> Finding:
    if ctx.logs is None:
        return result(UNKNOWN, fine, "The system log hasn't been read yet.")
    if not ctx.logs.readable:
        return result(UNKNOWN, fine, "The system log is empty, or your user isn't allowed to read it.", steps=[
            Step("If it isn't allowed, give your user access to the log, then sign out and back in", "sudo usermod -aG systemd-journal $USER")])
    hits = ctx.logs.kernel_hits.get(kind, [])
    since = f"since {fmt.clock(ctx.logs.since)}" if ctx.logs.since else "in the log"
    if not hits:
        whole = ctx.logs.since and ctx.logs.ts - ctx.logs.since > 6.5 * 86400
        return result(OK, fine, "No entries in the last 7 days." if whole else f"No entries {since}, which is as far back as the log goes.")
    evidence = [("Log entries", f"{len(hits)} {since}"), ("Most recent", hits[-1][:220])]
    if kind in ctx.logs.kernel_last:
        evidence.append(("Last seen", fmt.ago(ctx.logs.kernel_last[kind], ctx.snap.ts)))
    return result(severity, title, detail, evidence, steps)


# Processor and heat

@rule("cpu_load", "Processor load", "cpu")
def cpu_load(ctx: Context) -> Finding:
    average = ctx.series.mean("cpu", 60)
    if average is None:
        return result(UNKNOWN, "Processor load over a minute", "Needs a minute of readings.")
    if average >= 90:
        return result(
            WARN, f"The processor has been at {average:.0f}% for a minute",
            "Everything else has to wait its turn, so the computer feels slow. That's normal during a game, "
            "an export or an update, and a fault if you aren't doing anything heavy.",
            [("Average, last minute", fmt.pct(average)), *busiest(ctx)],
            [Step("Open Processes and close whatever you don't recognise needing right now")])
    return result(OK, "Processor load is normal", f"{average:.0f}% on average over the last minute.")


@rule("runaway", "Runaway programs", "processes")
def runaway(ctx: Context) -> Finding:
    stuck, working = [], []
    for key, points in ctx.series.processes.items():
        recent = [p for p in points if p[0] >= ctx.series.now - 310]
        gap = max((b[0] - a[0] for a, b in zip(recent, recent[1:])), default=0)
        if len(recent) >= 10 and recent[-1][0] - recent[0][0] >= 285 and gap <= 30 and min(p[1] for p in recent) >= 90:
            average = sum(p[1] for p in recent) / len(recent)
            (stuck if average <= 115 else working).append((ctx.series.names[key], key[0], average))
    if working and not stuck:  # a loop fills one core; more than that is usually real work
        return result(INFO, f"{max(working, key=lambda s: s[2])[0]} has been working hard for 5 minutes",
                      "Normal for games, exports and builds. Worth a look if you didn't start anything heavy.",
                      [(n, f"{share:.0f}% of one core, process {p}") for n, p, share in working])
    if stuck:
        name, pid, _ = max(stuck, key=lambda s: s[2])
        return result(
            WARN, f"{name} has kept a processor core busy for 5 minutes",
            "A program that never lets go is often stuck in a loop. It wastes battery and makes heat.",
            [(n, f"{share:.0f}% of one core, process {p}") for n, p, share in stuck],
            [Step("If it isn't doing work you asked for, end it from the Processes page"),
             Step("Or end it from a terminal", f"kill {pid}")])
    return result(OK, "No program is stuck in a loop", "None has held a full core for 5 minutes.")


@rule("heat", "Processor temperature", "cpu")
def heat(ctx: Context) -> Finding:
    cpu = ctx.snap.cpu
    if cpu.temp is None:
        return result(UNKNOWN, "Processor temperature", "No processor temperature sensor was found.", steps=[
            Step("Detect sensors with lm_sensors", "sudo sensors-detect --auto")])
    average, load = ctx.series.mean("temp", 30), ctx.series.mean("cpu", 30)
    limit = cpu.temp_crit or 100
    if average is None:
        return result(UNKNOWN, "Processor temperature", f"{cpu.temp:.0f} °C now. Needs 30 seconds of readings.")
    evidence = [("Average, last 30 seconds", fmt.temp(average)), ("Processor's limit" if cpu.temp_crit else "Usual limit, this one doesn't report it", fmt.temp(limit)),
                ("Load at the same time", fmt.pct(load))]
    steps = [Step("Clear the vents and stand the machine on something hard and flat"),
             Step("Blow dust out of the fan and heatsink with the machine switched off"),
             Step("If it's several years old and still hot, renew the thermal paste"),
             Step("Run the processor test before and after to see whether it helped")]
    if average >= limit - 4:
        return result(CRIT, f"The processor is overheating at {average:.0f} °C",
                      "It is at its limit, where it slows itself down and can switch off without warning.", evidence, steps)
    if average >= ctx.config.temp_warn:
        idle = load is not None and load < 30
        detail = ("It is this hot while doing very little, which can point to blocked cooling." if idle
                  else "High, but it is also working hard. Watch whether it settles when the load drops.")
        return result(WARN, f"The processor is hot at {average:.0f} °C", detail, evidence, steps)
    return result(OK, f"Processor temperature is fine at {average:.0f} °C", f"Its limit is {limit:.0f} °C.", evidence)


@rule("throttle", "Heat slowdowns", "cpu")
def throttle(ctx: Context) -> Finding:
    total, logged = ctx.snap.cpu.throttle_events, ctx.logs.kernel_hits.get("thermal", []) if ctx.logs else []
    fatal = [line for line in logged if "critical temperature" in line]
    if fatal:
        return result(CRIT, "The computer got so hot that Linux switched it off", "This was recorded in the system log.",
                      [("Log entry", fatal[-1][:220])], [Step("Clean the fan and vents"), Step("Run the processor test and watch the temperature")])
    if total is None and logged:
        return result(INFO, "The processor got too hot earlier", "The system log says it slowed itself down.", [("Log entries", f"{len(logged):,}")])
    if total is None:
        return result(UNKNOWN, "Heat slowdowns", "This processor doesn't report them.")
    recent = ctx.series.growth("throttle", 600)
    if recent >= 10:
        return result(WARN, "The processor is slowing itself down to stay cool",
                      "You lose speed exactly when you need it, because heat isn't getting out fast enough.",
                      [("In the last 10 minutes", f"{recent:.0f} times"), ("Since startup", f"{total:,} times")],
                      [Step("Clean the fan and vents"), Step("Run the processor test to measure how much speed is lost")])
    if total:
        return result(INFO, "The processor overheated earlier in this session",
                      "It slowed itself down briefly to stay safe.", [("Since startup", f"{total:,} times")])
    return result(OK, "No heat slowdowns since startup")


@rule("fan", "Fans", "cpu")
def fan(ctx: Context) -> Finding:
    fans, temp = ctx.snap.fans, ctx.snap.cpu.temp
    if not fans:
        return result(UNKNOWN, "Fan speed", "This machine doesn't report fan speed. Listen for the fan during the processor test.")
    speeds = [(f.label, f"{f.rpm:,} rpm") for f in fans]
    heat, fastest = ctx.series.lowest("temp", 60), ctx.series.highest("fan", 60)
    if temp and heat is not None and heat >= 80 and fastest == 0:
        return result(CRIT, "The fan isn't turning while the processor is hot",
                      "The fan may be stuck, unplugged or dead. If you can hear it, only its speed sensor is missing.",
                      [*speeds, ("Processor", fmt.temp(temp))],
                      [Step("Shut down and check that the fan turns freely"), Step("Check the fan's cable, then replace the fan")])
    return result(OK, "Fans are responding" if any(f.rpm for f in fans) else "Fans are standing still, and the processor is cool enough"
                  if temp and temp < 80 else "Fans are standing still", evidence=speeds)


# Memory

@rule("memory", "Memory", "memory")
def memory(ctx: Context) -> Finding:
    mem, average = ctx.snap.memory, ctx.series.mean("mem", 30)
    if average is None:
        return result(UNKNOWN, "Memory use", "Needs 30 seconds of readings.")
    evidence = [("Available", f"{fmt.mem(mem.available)} of {fmt.mem(mem.total)}"), *largest(ctx)]
    steps = [Step("Close the largest programs and unused browser tabs"),
             Step("If this happens on ordinary days, more memory is the real fix")]
    if average >= max(96, ctx.config.memory_warn):
        return result(CRIT, f"Memory is nearly full at {average:.0f}%",
                      "Linux may freeze or start closing programs to survive.", evidence, steps)
    if average >= ctx.config.memory_warn:
        return result(WARN, f"Memory is {average:.0f}% full", "Opening anything large may cause stutter.", evidence, steps)
    return result(OK, f"Memory is fine at {average:.0f}%", f"{fmt.mem(mem.available)} is still available.")


@rule("memory_stall", "Memory shortage", "memory")
def memory_stall(ctx: Context) -> Finding:
    pressure, swapping = ctx.snap.pressure, ctx.series.mean("swap_rate", 60)
    if pressure is None:
        return result(UNKNOWN, "Memory shortage", "This kernel doesn't report stalls.")
    if pressure.memory_full >= 10:
        return result(CRIT if pressure.memory_full >= 40 else WARN, "The computer keeps freezing to shuffle memory",
                      "There isn't enough memory for what's open, so data is constantly moved in and out of swap.",
                      [("Time fully stalled, last minute", fmt.pct(pressure.memory_full)),
                       ("Swap traffic", fmt.rate(swapping or 0)), *largest(ctx)],
                      [Step("Close the largest programs"), Step("Consider adding memory")])
    return result(OK, "Programs aren't waiting for memory", f"{pressure.memory:.1f}% of the last minute was spent waiting.")


@rule("leak", "Memory leaks", "processes")
def leak(ctx: Context) -> Finding:
    growing = []
    for key, points in ctx.series.processes.items():
        if len(points) < 60 or points[-1][0] - points[0][0] < 1800:
            continue
        sizes = [p[2] for p in points]
        fifth = max(1, len(sizes) // 5)
        averages = [sum(sizes[i:i + fifth]) / fifth for i in range(0, fifth * 5, fifth)]
        gained = averages[-1] - averages[0]
        steps = [b - a for a, b in zip(averages, averages[1:])]
        if gained > 500 * 1048576 and all(b > a * 1.02 for a, b in zip(averages, averages[1:])) and max(steps) < 0.6 * gained:
            growing.append((ctx.series.names[key], gained, sizes[-1]))
    if growing:
        name = max(growing, key=lambda g: g[1])[0]
        return result(WARN, f"{name} keeps using more memory",
                      "It has grown steadily without giving any back, as a memory leak does. It's normal if you kept opening more in it.",
                      [(n, f"grew by {fmt.mem(gained)}, now {fmt.mem(now)}") for n, gained, now in growing],
                      [Step("Restart the program"), Step("Update it, since leaks are usually fixed in newer versions")])
    return result(OK, "No program looks like it is leaking memory", "Watches every large program for steady growth over 30 minutes.")


@rule("no_swap", "Swap space", "memory")
def no_swap(ctx: Context) -> Finding:
    mem = ctx.snap.memory
    if mem.swap_total == 0 and mem.total < 16 * 1024**3:
        return result(INFO, "There is no swap space",
                      "When memory runs out, programs are killed at once instead of slowing down first.",
                      [("Memory", fmt.mem(mem.total))], [Step("Set up zram, which compresses memory instead of using the disk")])
    if mem.swap_total and mem.swap_used / mem.swap_total >= 0.9:
        return result(WARN if mem.percent >= 75 else INFO, "Swap space is nearly full",
                      "Once it's full, programs will be closed when memory runs out." if mem.percent >= 75
                      else "There is plenty of free memory, so this does no harm now.",
                      [("Used", f"{fmt.mem(mem.swap_used)} of {fmt.mem(mem.swap_total)}")], [Step("Close large programs or restart")])
    return result(OK, "Swap space is available" if mem.swap_total else "Swap isn't needed with this much memory")


@rule("oom", "Programs closed by the system", "logs")
def oom(ctx: Context) -> Finding:
    return kernel_rule(ctx, "memory", "Linux had to close a program to free memory", "No program was closed for lack of memory", WARN,
                       [Step("Look at the Memory page while you repeat what you were doing")],
                       "If a program vanished without an error, this is why.")


# Storage

@rule("space", "Free space", "storage")
def space(ctx: Context) -> Finding:
    volumes = [v for v in ctx.snap.volumes if not v.image and v.total]
    if not volumes:
        return result(UNKNOWN, "Free space", "No drives could be read.")
    worst, severity = None, OK
    for volume in volumes:
        level = OK
        external = volume.mounts[0].startswith(("/run/media/", "/media/", "/mnt/"))
        if (volume.percent >= 97 and volume.free < 5 * GB) or (volume.total > 20 * GB and volume.free < 1 * GB):
            level = CRIT if volume.total > 20 * GB and not external else WARN
        elif volume.percent >= ctx.config.disk_warn and volume.free < 50 * GB:
            level = WARN
        if level > severity or worst is None or (level == severity and volume.percent > worst.percent):
            worst, severity = volume, level
    evidence = [(v.mounts[0], f"{fmt.size(v.free)} free of {fmt.size(v.total)}") for v in volumes]
    if severity == OK:
        return result(OK, "There is enough free space", f"The fullest drive is {worst.name} at {worst.percent:.0f}%.", evidence)
    return result(severity, f"{worst.name} is {worst.percent:.0f}% full",
                  "Updates fail and programs lose data when a drive fills up completely." if severity == CRIT
                  else "Still usable, but updates and large downloads may not fit.", evidence,
                  [Step("Use “What's taking space” on the Storage page to find the biggest folders"),
                   Step("Clear old system logs", "sudo journalctl --vacuum-size=100M")])


@rule("inodes", "File count limit", "storage")
def inodes(ctx: Context) -> Finding:
    full = [v for v in ctx.snap.volumes if not v.image and (v.inodes_percent or 0) >= 90]
    if full:
        return result(WARN, f"{full[0].name} has almost run out of room for new files",
                      "There is free space, but too many small files exist, so new ones will be refused.",
                      [(v.mounts[0], f"{v.inodes_percent:.0f}% of the file limit") for v in full],
                      [Step("Look for a folder with a huge number of small files, such as a cache")])
    real = [v for v in ctx.snap.volumes if not v.image]
    if not real:
        return result(UNKNOWN, "File count limit", "No drives could be read.")
    if all(v.inodes_percent is None for v in real):
        return result(OK, "These drives have no fixed limit on the number of files")
    return result(OK, "There is room for new files")


@rule("smart", "Drive health", "storage")
def smart(ctx: Context) -> Finding:
    drives = ctx.snap.smart
    if not drives:
        return result(UNKNOWN, "Drive health (SMART)", "No health data. It comes from the udisks2 service.")
    models = {d.name: d.model for d in ctx.snap.disks}
    severity, title, evidence = OK, "", []
    for name, drive in drives.items():
        label = models.get(name, name)
        bad = max(drive.pending or 0, drive.uncorrectable or 0)  # the same sector is often in both
        problems: list[tuple[Severity, str]] = []
        if drive.failing:
            problems.append((CRIT, f"{label} says it is failing"))
        elif "temperature" in drive.warnings:
            problems.append((WARN, f"{label} says it is too hot"))
        elif drive.warnings:
            problems.append((WARN, f"{label} reports a problem: {drive.warnings[0]}"))
        if bad:
            problems.append((CRIT if bad >= 20 else WARN, f"{label} has {fmt.plural(bad, 'unreadable sector')}"))
        if drive.media_errors:
            problems.append((WARN, f"{label} has {fmt.plural(drive.media_errors, 'unrecovered error')}"))
        if (drive.reallocated or 0) >= 10:
            problems.append((WARN, f"{label} has replaced {drive.reallocated:,} bad sectors"))
        if (drive.wear_percent or 0) >= 90:
            problems.append((WARN, f"{label} has used {drive.wear_percent:.0f}% of its rated life"))
        for level, text in problems:
            if level > severity:
                severity, title = level, text
        for caption, value in (("unreadable or unstable sectors", drive.pending), ("unrecoverable sectors", drive.uncorrectable),
                               ("replaced sectors", drive.reallocated), ("unrecovered errors", drive.media_errors)):
            if value is not None and (value or caption == "replaced sectors"):
                evidence.append((f"{name}, {caption}", f"{value:,}"))
        if drive.wear_percent is not None:
            evidence.append((f"{name}, rated life left", f"{100 - drive.wear_percent:.0f}%"))
        if drive.power_on_hours:
            evidence.append((f"{name}, running time", f"{drive.power_on_hours:,} hours"))
    if severity == OK:
        return result(OK, "Drives report good health", "Their own self-monitoring shows no damage.", evidence)
    detail = ("Copy anything you can't lose to another drive before doing anything else." if severity == CRIT else
              "A small, steady number can be harmless. A growing one means the drive is wearing out, so keep a backup and watch it.")
    return result(severity, title, detail, evidence,
                  [Step("Back up your files today"), Step("Run the drive test and check whether the number grows"),
                   Step("Replace the drive if it does")])


@rule("cable", "Drive connection", "storage")
def cable(ctx: Context) -> Finding:
    counted = {n: s.crc_errors for n, s in ctx.snap.smart.items() if s.crc_errors is not None}
    if not counted:
        return result(UNKNOWN, "Drive connection", "The drive doesn't count transfer errors.")
    name = max(counted, key=lambda n: counted[n])
    evidence = [(n, f"{c:,} garbled transfers over the drive's life") for n, c in counted.items()]
    rising = [n for n in counted if ctx.series.growth(f"crc:{n}", 3600) > 0]
    if rising:
        return result(WARN, "Data is getting garbled on the way to the drive", "This nearly always means a loose or bad cable or connector.",
                      evidence, [Step("Shut down and reseat the drive"), Step("On a desktop, swap the SATA cable")])
    if counted[name]:
        return result(INFO, f"The drive has seen {fmt.plural(counted[name], 'garbled transfer')}",
                      "They were resent, so no data was lost. The count never resets, so it only matters if it rises.", evidence,
                      [Step("Note the number and compare it in a week. If it rises, reseat the drive or swap its cable")])
    return result(OK, "The drive's connection is clean")


@rule("disk_errors", "Drive errors", "logs")
def disk_errors(ctx: Context) -> Finding:
    named = [re.search(r"\bdev (\w+)", line) for line in (ctx.logs.kernel_hits.get("disk", []) if ctx.logs else [])]
    here = tuple(d.name for d in ctx.snap.disks) + ("dm-", "md")
    gone = bool(named) and all(found and not found.group(1).startswith(here) for found in named)
    if gone:
        return kernel_rule(ctx, "disk", "A drive that is no longer connected had errors", "", WARN,
                           [Step("If you pulled it out while it was in use, check its files"), Step("Otherwise back it up, it may be failing")])
    return kernel_rule(ctx, "disk", "The system log contains drive errors", "No drive errors in the system log", CRIT,
                       [Step("Back up your files now"), Step("Check Drive health on the Storage page"),
                        Step("Reseat the drive or its cable")],
                       "The drive failed to answer or returned an error. This is a common cause of freezes.")


@rule("filesystem", "Damaged files", "storage")
def filesystem(ctx: Context) -> Finding:
    damaged = {name: count for name, count in ctx.snap.fs_errors.items() if count}
    steps = [Step("Back up your files"), Step("On btrfs, verify everything on the drive", "sudo btrfs scrub start -B /"),
             Step("On ext4, check the drive from a live USB with fsck")]
    if damaged:
        return result(CRIT, "The file system has recorded errors", "Some data was written or read back wrongly. The count stays until it is reset, so it can be old.",
                      [(name, fmt.plural(count, "error")) for name, count in damaged.items()], steps)
    return kernel_rule(ctx, "filesystem", "The system log reports file system damage", "No file system damage recorded", CRIT, steps)


@rule("readonly", "Read-only drives", "storage")
def readonly(ctx: Context) -> Finding:
    locked = [v for v in ctx.snap.volumes if v.readonly and not v.image]
    if locked:
        main = any("/" in v.mounts for v in locked)
        return result(CRIT if main else WARN, f"{locked[0].name} can't be written to",
                      "Linux switches a drive to read-only when it finds damage, to protect what's left. It's fine if you mounted it that way.",
                      [(v.mounts[0], f"{v.fstype} on {v.device}") for v in locked],
                      [Step("Look for drive errors on the Logs page"), Step("Back up before restarting")])
    if not any(not v.image for v in ctx.snap.volumes):
        return result(UNKNOWN, "Read-only drives", "No drives could be read.")
    return result(OK, "Every drive can be written to")


@rule("disk_busy", "Drive speed", "storage")
def disk_busy(ctx: Context) -> Finding:
    disks = ctx.snap.disks
    averages = {d.name: ctx.series.mean(f"disk:{d.name}:busy", 60) for d in disks}
    known = {n: a for n, a in averages.items() if a is not None}
    if not known:
        return result(UNKNOWN, "Drive load over a minute", "Needs a minute of readings.")
    name = max(known, key=lambda n: known[n])
    if known[name] >= 90:
        disk = next(d for d in disks if d.name == name)
        evidence = [("Busy, last minute", fmt.pct(known[name])), ("Reading", fmt.rate(disk.read_rate)), ("Writing", fmt.rate(disk.write_rate))]
        if disk.latency_ms is not None:
            evidence.append(("Wait per request", f"{disk.latency_ms:.1f} ms"))
        moved = sum(ctx.series.mean(f"disk:{name}:{way}", 60) or 0 for way in ("read", "write"))
        slow = moved < 5e6
        if ctx.snap.pressure and ctx.snap.pressure.io < 20:
            return result(INFO, f"{disk.model} has been active for a whole minute", "Programs barely had to wait for it, so it is keeping up.", evidence)
        return result(WARN, f"{disk.model} has been fully busy for a minute",
                      "It is busy while moving very little data. Many small files do that on a hard disk, but it can also be an early sign of a failing drive." if slow
                      else "Programs wait whenever they open or save something.", evidence,
                      [Step("Wait for updates, backups or large copies to finish"), Step("Run the drive test when the computer is idle")])
    return result(OK, "Drives are keeping up", f"The busiest was active {known[name]:.0f}% of the last minute.")


# Battery

@rule("battery_wear", "Battery wear", "battery")
def battery_wear(ctx: Context) -> Finding:
    battery = ctx.snap.battery
    if battery is None:
        return result(OK, "This computer has no battery")
    health = battery.health
    if health is None:
        return result(UNKNOWN, "Battery wear", "The battery doesn't report its original capacity.")
    several = [p for p in battery.packs if p.health is not None]
    if several:  # a dead battery must not hide behind a good one
        battery = min(several, key=lambda p: p.health)
        health = battery.health
    evidence = [("Holds now", f"{battery.full:,.0f} {battery.unit}"), ("Held when new", f"{battery.design:,.0f} {battery.unit}")]
    if several:
        evidence.insert(0, ("Weakest of", f"{len(ctx.snap.battery.packs)} batteries"))
    if battery.cycles:
        evidence.append(("Full charge cycles", f"{battery.cycles:,}"))
    if health < ctx.config.battery_warn:
        return result(WARN, f"The battery holds {health:.0f}% of its original charge",
                      "It is worn out. Expect short running time and possibly sudden shutdowns when unplugged.", evidence,
                      [Step("Replace the battery. Look for the part number on the battery itself"),
                       Step("Until then, stay plugged in for anything important"),
                       Step("If the case is bulging, stop using the battery straight away")])
    if health < 80:
        return result(INFO, f"The battery holds {health:.0f}% of its original charge", "Normal ageing. It isn't urgent.", evidence)
    return result(OK, f"The battery holds {health:.0f}% of its original charge", evidence=evidence)


@rule("battery_low", "Battery charge", "battery")
def battery_low(ctx: Context) -> Finding:
    battery = ctx.snap.battery
    if battery is None:
        return result(OK, "Runs on mains power")
    if ctx.series.lowest("drain", 60) == 1 and battery.percent < 95 and (battery.watts is None or battery.watts >= 1):
        return result(WARN, "The battery is draining while plugged in", "The charger may be too weak or faulty.",
                      [("Charge", fmt.pct(battery.percent)), ("Draining at", f"{battery.watts or 0:.1f} W")],
                      [Step("Try another charger of the same wattage"), Step("Check the charging port for dirt or wobble")])
    if battery.status == "Discharging" and not battery.on_ac and battery.percent <= 15:
        left = [("Time left", fmt.duration(battery.seconds_left))] if battery.seconds_left else []
        return result(CRIT if battery.percent <= 6 else WARN, f"Battery at {battery.percent:.0f}%", "Plug in soon to avoid losing work.", left,
                      [Step("Plug in the charger")])
    return result(OK, f"Battery charge is {battery.percent:.0f}%", battery.status)


# Graphics

@rule("gpu_heat", "Graphics temperature", "gpu")
def gpu_heat(ctx: Context) -> Finding:
    hot = [g for g in ctx.snap.gpus if g.temp is not None]
    if not hot:
        return result(UNKNOWN, "Graphics temperature", "Built-in graphics share the processor's sensor." if ctx.snap.gpus else "No graphics chip found.")
    gpu = max(hot, key=lambda g: g.temp)
    average = ctx.series.mean(f"gpu_temp{ctx.snap.gpus.index(gpu)}", 30)
    if average is None:
        return result(UNKNOWN, "Graphics temperature", f"{gpu.temp:.0f} °C now. Needs 30 seconds of readings.")
    if average >= 90:
        return result(CRIT if average >= 100 else WARN, f"{gpu.name} is at {average:.0f} °C", "Games may stutter, crash or show glitches.",
                      [("Load", fmt.pct(gpu.busy))], [Step("Clean its fans and improve airflow"), Step("Cap the frame rate in games")])
    return result(OK, f"Graphics temperature is fine at {average:.0f} °C")


@rule("gpu_hang", "Graphics crashes", "logs")
def gpu_hang(ctx: Context) -> Finding:
    return kernel_rule(ctx, "graphics", "The graphics chip or its driver has failed", "No graphics crashes", WARN,
                       [Step("Update the system, including the kernel and mesa"), Step("Remove any overclock"),
                        Step("If it only happens under load, test with another graphics card")],
                       "It stopped responding or reported an error. This can show up as a black screen, a freeze or glitches.")


# Network

@rule("network", "Network connection", "network")
def network(ctx: Context) -> Finding:
    nic = ctx.snap.main_nic
    if ctx.snap.gateway is None:
        lately = ctx.series.mean("online", 20)
        if lately is None or lately > 0:  # waking up and changing networks take a moment
            return result(UNKNOWN, "Network connection", "Not connected at the moment. Waiting to see whether it comes back.")
        return result(WARN, "Not connected to a network", "There is no route to a router.",
                      [(n.name, "on" if n.up else "off") for n in ctx.snap.nics if n.kind != "virtual"],
                      [Step("Check that Wi-Fi is on or the cable clicks into place"), Step("Restart the router"),
                       Step("Restart networking", "sudo systemctl restart NetworkManager")])
    return result(OK, f"Connected through {nic.name if nic else ctx.snap.gateway[0]}", evidence=[("Router", ctx.snap.gateway[1])])


@rule("wifi", "Wi-Fi signal", "network")
def wifi(ctx: Context) -> Finding:
    nic = ctx.snap.wifi_nic
    if nic is None:
        return result(OK, "Not using Wi-Fi")
    recent = [v for _, v in ctx.series.points("signal", 60)] or [v for v in (nic.signal_dbm,) if v is not None]
    if not recent:
        return result(UNKNOWN, "Wi-Fi signal", "The adapter doesn't report its signal.")
    level = sum(recent) / len(recent)
    if level <= -75:
        return result(WARN, "The Wi-Fi signal is weak", "Expect slow downloads and dropped calls.",
                      [("Signal", f"{level:.0f} dBm"), ("Good is above", "-67 dBm")],
                      [Step("Move closer to the router or remove what's in between"), Step("Use the 5 GHz network nearby, 2.4 GHz further away")])
    return result(OK, "The Wi-Fi signal is strong" if level > -60 else "The Wi-Fi signal is good", f"{level:.0f} dBm")


@rule("net_errors", "Network errors", "network")
def net_errors(ctx: Context) -> Finding:
    nic = ctx.snap.main_nic
    if nic is None:
        return result(UNKNOWN, "Network errors", "Not connected.")
    errors, packets = (ctx.series.growth(f"nic:{nic.name}:{name}", 600) for name in ("errors", "packets"))
    if errors >= 20 and packets and errors / packets > 0.01:
        return result(WARN, "Data is getting damaged on the network", "Usually a bad cable, a bad port or interference.",
                      [("Damaged, last 10 minutes", f"{errors:,.0f} of {packets:,.0f} packets")],
                      [Step("Swap the network cable"), Step("Try another port on the router")])
    return result(OK, "Network data arrives intact")


# System

@rule("crashes", "Crashing programs", "logs")
def crashes(ctx: Context) -> Finding:
    if ctx.logs is None:
        return result(UNKNOWN, "Crashing programs", "Crash records haven't been read yet.")
    own = [c for c in ctx.logs.crashes if not c.container]
    if not own and not ctx.logs.crashes_known:
        return result(UNKNOWN, "Crashing programs", "This system doesn't keep crash records that Triage can read.")
    if not own:
        return result(OK, "No program crashed this week")
    total = sum(c.count for c in own)
    evidence = [(c.name, f"{fmt.plural(c.count, 'crash', 'crashes')}, last {fmt.clock(c.last)}") for c in own[:5]]
    if len(own) >= 5 and total >= 10:
        return result(WARN, f"{len(own)} different programs crashed this week",
                      "When unrelated programs crash, faulty memory or a damaged drive is more likely than bad software.", evidence,
                      [Step("Run the memory test"), Step("Run memtest86+ overnight from a USB stick")])
    if own[0].count >= 3:
        return result(WARN, f"{own[0].name} keeps crashing", "One program crashing again and again is usually a bug in that program.", evidence,
                      [Step("Update or reinstall it"), Step("See the details of its last crash", f"coredumpctl info {shlex.quote(own[0].exe)}")])
    return result(INFO, f"{own[0].name} crashed this week" if len(own) == 1 else f"{len(own)} programs crashed this week",
                  "Isolated crashes are usually harmless.", evidence)


@rule("shutdown", "Sudden shutdowns", "logs")
def shutdown(ctx: Context) -> Finding:
    if ctx.logs is None or ctx.logs.last_shutdown_clean is None:
        return result(UNKNOWN, "Sudden shutdowns", "The log no longer covers the previous session.")
    if not ctx.logs.last_shutdown_clean:
        return result(WARN, "The computer didn't shut down properly last time",
                      "It lost power, froze or was forced off. Once is usually nothing. Repeatedly means a power, heat or hardware fault.",
                      steps=[Step("If you didn't hold the power button, check heat and the battery"),
                             Step("Read the end of the previous session", "journalctl -b -1 -e")])
    return result(OK, "The last shutdown was normal")


@rule("hardware", "Hardware errors", "logs")
def hardware(ctx: Context) -> Finding:
    return kernel_rule(ctx, "hardware", "The hardware has reported errors", "No hardware errors reported", CRIT,
                       [Step("Remove any overclock and memory profile (XMP or EXPO) in the BIOS"), Step("Run the memory and processor tests"),
                        Step("Reseat the memory modules")],
                       "The processor, memory or an expansion slot reported a fault. These rarely come from software.")


@rule("lockup", "System freezes", "logs")
def lockup(ctx: Context) -> Finding:
    return kernel_rule(ctx, "lockup", "Part of the system froze for a while", "No system freezes recorded", WARN,
                       [Step("Check Drive health, since a drive that stops answering is the usual cause"), Step("Update the system")])


@rule("usb", "USB devices", "logs")
def usb(ctx: Context) -> Finding:
    return kernel_rule(ctx, "usb", "A USB device isn't responding properly", "USB devices are responding", INFO,
                       [Step("Unplug it and try another port and cable, without a hub")])


@rule("services", "Background services", "logs")
def services(ctx: Context) -> Finding:
    if ctx.logs is None:
        return result(UNKNOWN, "Background services", "Services haven't been read yet.")
    if not ctx.logs.services_known:
        return result(UNKNOWN, "Background services", "This system doesn't use systemd, or it didn't answer.")
    failed = [u for u in ctx.logs.failed_units if not u.transient]
    if failed:
        unit = failed[0]
        user = "--user " if unit.user else ""
        return result(WARN, f"{fmt.plural(len(failed), 'background service')} failed", "Something that should be running isn't.",
                      [(u.name, u.description) for u in failed[:6]],
                      [Step("See why it failed", f"systemctl {user}status {unit.name}"), Step("Try starting it again", f"systemctl {user}restart {unit.name}")])
    return result(OK, "All background services are running")


@rule("restart", "Pending restart", "overview")
def restart(ctx: Context) -> Finding:
    host = ctx.snap.host
    if not host.kernel_modules_present:
        return result(WARN, "Restart to finish an update",
                      "The running kernel's files were replaced, so newly connected devices may not work until you restart.",
                      [("Running kernel", host.kernel)], [Step("Restart the computer")])
    if host.restart_requested:
        return result(INFO, "Restart to finish an update", "An update asked for a restart.", steps=[Step("Restart the computer")])
    return result(OK, "No restart is pending")


@rule("clock", "Clock", "overview")
def clock(ctx: Context) -> Finding:
    synced = ctx.logs.clock_synced if ctx.logs else None
    if synced is None:
        return result(UNKNOWN, "Clock", "Couldn't tell whether the clock is set from the network.")
    if not synced:
        return result(INFO, "The clock isn't synchronised",
                      "A wrong clock breaks secure websites. If it resets after unplugging, the small battery on the motherboard is flat.",
                      steps=[Step("Turn on network time", "sudo timedatectl set-ntp true")])
    return result(OK, "The clock is set from the network")


TEST_NAMES = {"cpu": "processor", "memory": "memory", "disk": "drive", "network": "network",
              "display": "screen", "keyboard": "keyboard", "sound": "speaker"}


@rule("tests", "Hardware tests", "tests")
def tests(ctx: Context) -> Finding:
    # A bad connection last week says nothing about today.
    results = [t for t in ctx.tests.values() if t.id != "network" or ctx.snap.ts - t.ts < 86400]
    failed = [t for t in results if t.severity >= WARN]
    if failed:
        worst = max(failed, key=lambda t: t.severity)
        return result(worst.severity, worst.headline, f"From the {TEST_NAMES.get(worst.id, worst.id)} test you ran {fmt.ago(worst.ts, ctx.snap.ts)}.",
                      worst.details, [Step("Run the test again to confirm")])
    passed = [t for t in results if t.severity != UNKNOWN]
    if not passed:
        return result(UNKNOWN, "Hardware tests", "None have finished yet." if results else "None have been run yet.")
    return result(OK, "Hardware tests passed", evidence=[(TEST_NAMES.get(t.id, t.id).capitalize(), t.headline) for t in passed])
