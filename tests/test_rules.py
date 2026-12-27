import pytest

from triage import demo
from triage.config import Config
from triage.model import (
    Battery, Cpu, Disk, Fan, Host, LogScan, Memory, Nic, Process, Severity, Smart, Snapshot, TestResult, Volume,
)
from triage.rules import RULES, Context, diagnose
from triage.series import Series
from triage.symptoms import SYMPTOMS, Likelihood, rank

NOW, GB, MB = 1_800_000_000.0, 1000**3, 1024**2
WARN, CRIT, INFO, OK, UNKNOWN = Severity.WARN, Severity.CRIT, Severity.INFO, Severity.OK, Severity.UNKNOWN
EXPECTED = {
    "healthy": set(),
    "overheating": {"runaway", "heat", "throttle"},
    "failing-drive": {"smart", "disk_errors", "filesystem", "disk_busy"},
    "low-memory": {"memory", "memory_stall", "leak", "oom"},
    "old-laptop": {"space", "battery_wear", "wifi"},
    "unstable": {"hardware", "crashes", "shutdown", "services"},
}


def simulate(scenario):
    sampler, series = demo.DemoSampler(scenario, NOW), Series()
    for index in range(1800):
        snap = sampler.sample(NOW - 3600 + index * 2)
        series.push(snap)
    return diagnose(Context(snap, series, sampler.logs(NOW)))


@pytest.mark.parametrize("scenario", demo.SCENARIOS)
def test_scenarios_give_exactly_their_faults(scenario):
    findings = simulate(scenario)
    assert {f.id for f in findings if f.severity >= WARN} == EXPECTED[scenario]
    assert len(findings) == len(RULES)
    assert not [f.title for f in findings if f.title.startswith("Could not check")]


def find(rule, seconds=120, step=2, logs=None, tests=None, **parts):
    """One rule's answer after a steady stretch; a part may be a function of the time since the start."""
    series = Series()
    for offset in range(0, seconds + 1, step):
        snap = Snapshot(NOW + offset, **{k: v(offset) if callable(v) else v for k, v in parts.items()})
        series.push(snap)
    return next(f for f in diagnose(Context(snap, series, logs, Config(), tests or {})) if f.id == rule)


def volume(total, free, mount="/", **more):
    return [Volume("v", "/dev/x", "ext4", [mount], int(total * GB), int((total - free) * GB), int(free * GB), **more)]


def worker(share, rss=1):
    return lambda t: [Process(7, "job", "u", share / 4, share, int((rss(t) if callable(rss) else rss) * MB), 1, "running", 1.0)]


wifi = [Nic("wlan0", "wifi", True, "192.0.2.2", signal_dbm=-80.0)]
quiet_wifi = [Nic("wlan0", "wifi", True, "192.0.2.2")]
CASES = [
    ("cpu_load", WARN, dict(cpu=Cpu(percent=97))),
    ("cpu_load", UNKNOWN, dict(cpu=Cpu(percent=97), seconds=20)),
    ("heat", CRIT, dict(cpu=Cpu(temp=98, temp_crit=100))),
    ("heat", UNKNOWN, {}),
    ("fan", CRIT, dict(cpu=Cpu(temp=90), fans=[Fan("cpu", 0)])),
    ("fan", OK, dict(cpu=Cpu(temp=90), fans=[Fan("amdgpu", 0)])),
    ("fan", OK, dict(cpu=lambda t: Cpu(temp=90 if t > 110 else 45), fans=[Fan("cpu", 0)])),
    ("throttle", INFO, dict(cpu=lambda t: Cpu(throttle_events=2 if t > 60 else 0))),
    ("throttle", WARN, dict(cpu=lambda t: Cpu(throttle_events=t))),
    ("runaway", WARN, dict(processes=worker(99), seconds=400)),
    ("runaway", INFO, dict(processes=worker(350), seconds=400)),
    ("runaway", OK, dict(processes=worker(99), seconds=200)),
    ("leak", WARN, dict(processes=worker(1, lambda t: 500 + t), seconds=2400, step=10)),
    ("leak", OK, dict(processes=worker(1, lambda t: 500 if t < 1200 else 3000), seconds=2400, step=10)),
    ("no_swap", INFO, dict(memory=Memory(16 * GB, 12 * GB, swap_total=100, swap_used=95))),
    ("no_swap", WARN, dict(memory=Memory(16 * GB, 2 * GB, swap_total=100, swap_used=95))),
    ("space", CRIT, dict(volumes=volume(100, 2))),
    ("space", WARN, dict(volumes=volume(100, 8))),
    ("space", OK, dict(volumes=volume(8000, 200))),
    ("space", WARN, dict(volumes=volume(1, 0.02, "/boot"))),
    ("space", WARN, dict(volumes=volume(64, 0.5, "/run/media/u/stick"))),
    ("inodes", WARN, dict(volumes=volume(100, 50, inodes_percent=95.0))),
    ("readonly", CRIT, dict(volumes=volume(100, 50, readonly=True))),
    ("readonly", UNKNOWN, {}),
    ("smart", WARN, dict(smart={"sda": Smart("sda", pending=1, uncorrectable=1)})),
    ("smart", WARN, dict(smart={"n": Smart("n", warnings=["temperature"])})),
    ("smart", UNKNOWN, {}),
    ("cable", INFO, dict(smart={"sda": Smart("sda", crc_errors=5000)})),
    ("cable", WARN, dict(smart=lambda t: {"sda": Smart("sda", crc_errors=5 + t // 60)})),
    ("battery_low", WARN, dict(battery=Battery(50, "Discharging", True, watts=9))),
    ("battery_low", OK, dict(battery=lambda t: Battery(50, "Discharging", t > 114, watts=9))),
    ("battery_wear", WARN, dict(battery=Battery(50, "Full", True, 75, 100, packs=[
        Battery(50, "Full", True, 48, 50), Battery(50, "Full", True, 20, 50)]))),
    ("network", WARN, {}),
    ("network", UNKNOWN, dict(gateway=lambda t: ("wlan0", "192.0.2.1") if t < 110 else None)),
    ("wifi", WARN, dict(nics=wifi, gateway=("wlan0", "192.0.2.1"))),
    ("wifi", WARN, dict(nics=[Nic("tun0", "virtual", True), *wifi], gateway=("tun0", ""))),
    ("wifi", UNKNOWN, dict(nics=quiet_wifi, gateway=("wlan0", "192.0.2.1"))),
    ("restart", WARN, dict(host=Host(kernel_modules_present=False))),
    ("disk_errors", UNKNOWN, dict(logs=LogScan(NOW, readable=False))),
    ("disk_errors", CRIT, dict(disks=[Disk("sda", "D", 1, False)], logs=LogScan(NOW, True, kernel_hits={"disk": ["I/O error, dev sda, x"]}))),
    ("disk_errors", WARN, dict(disks=[Disk("sda", "D", 1, False)], logs=LogScan(NOW, True, kernel_hits={"disk": ["I/O error, dev sdb, x"]}))),
    ("crashes", UNKNOWN, dict(logs=LogScan(NOW, True, crashes_known=False))),
    ("services", UNKNOWN, dict(logs=LogScan(NOW, True, services_known=False))),
    ("tests", UNKNOWN, dict(tests={"disk": TestResult("disk", UNKNOWN, "Not enough space", ts=NOW)})),
    ("tests", UNKNOWN, dict(tests={"network": TestResult("network", CRIT, "Down", ts=NOW - 3 * 86400)})),
    ("tests", CRIT, dict(tests={"memory": TestResult("memory", CRIT, "Damaged", ts=NOW)})),
]


@pytest.mark.parametrize("rule,severity,parts", CASES, ids=[f"{r}-{s.name}-{i}" for i, (r, s, _) in enumerate(CASES)])
def test_rule(rule, severity, parts):
    assert find(rule, **parts).severity == severity


def test_series_survives_sleep_and_clock_changes():
    series = Series()
    for ts in range(0, 100, 2):
        series.push(Snapshot(NOW + ts, cpu=Cpu(percent=50, throttle_events=ts)))
    assert series.mean("cpu", 60) == 50
    assert series.growth("throttle", 20) == 20
    series.push(Snapshot(NOW + 150, cpu=Cpu(percent=50, throttle_events=0)))
    assert series.mean("cpu", 60) is None and series.growth("throttle", 600) == 98
    series.push(Snapshot(NOW + 10, cpu=Cpu(percent=50)))
    assert [ts for ts, _ in series.points("cpu")][-2:] == [NOW + 8, NOW + 10]


def test_symptoms_put_measured_evidence_first():
    shuts_off = next(s for s in SYMPTOMS if s.id == "shuts_off")
    matches = rank(shuts_off, {}, simulate("overheating"))
    assert matches[0].cause.id == "heat" and matches[0].likelihood == Likelihood.FOUND
    assert all(m.likelihood != Likelihood.FOUND for m in rank(shuts_off, {}, simulate("healthy")))
