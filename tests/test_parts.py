import json
import threading

import pytest

from triage import fmt, hwtests, report, sample
from triage.config import Config
from triage.history import History
from triage.logs import group, meaning_of, parse_crashes, plain
from triage.model import Battery, Finding, Host, Severity, Snapshot, Step, TestResult


@pytest.mark.parametrize("line,kind", [
    ("I/O error, dev sda, sector 88 op 0x0:(READ)", "disk"),
    ("nvme nvme0: I/O tag 5 (1005) opcode 0x2 (I/O Cmd) QID 3 timeout, aborting", "disk"),
    ("ata1.00: error: { UNC }", "disk"),
    ("nvme nvme0: Shutdown timeout set to 8 seconds", ""),
    ("Buffer I/O error on dev sr0, logical block 0", ""),
    ("ata2: hard resetting link", ""),
    ("BTRFS warning (device sda2): csum failed root 5 ino 257 off 0", "filesystem"),
    ("BTRFS error (device sda2): unrecognized mount option 'x'", ""),
    ("EDAC MC0: Giving out device to module igen6_edac controller X: DEV 0000 (INTERRUPT)", ""),
    ("EDAC MC0: 1 CE memory read error on CPU_SrcID#0", "hardware"),
    ("Out of memory: Killed process 1 (x)", "memory"),
    ("Memory cgroup out of memory: Killed process 1 (x)", ""),
])
def test_kernel_messages(line, kind):
    assert meaning_of(line)[0] == kind


def test_journal_and_crash_parsing():
    assert plain([104, 105]) == "hi" and plain(["a", "b"]) == "a" and plain(None) == ""
    rows = [{"MESSAGE": f"failed after {n} ms", "SYSLOG_IDENTIFIER": "x", "ts": n} for n in (1, 22)]
    assert [(g.count, g.last) for g in group(rows)] == [(2, 22)]
    text = json.dumps([{"exe": "/usr/bin/a", "sig": 11, "time": 5e6, "uid": 0}, {"exe": "/system/bin/b", "sig": 6, "time": 9e6, "uid": 0}])
    assert [(c.name, c.signal, c.container) for c in parse_crashes(text)] == [("a", "SIGSEGV", False), ("b", "SIGABRT", True)]
    assert parse_crashes("nonsense") == []


def test_sensor_placeholders_are_excluded():
    assert sample.sensor_problem(0, None) and sample.sensor_problem(127, None) and sample.sensor_problem(127, 65261)
    assert not sample.sensor_problem(45, None) and not sample.sensor_problem(101, 100)


def test_proc_parsers():
    stat = b"12 (a (b) c) S 1 1 1 0 -1 0 0 0 0 0 30 12 0 0 20 0 5 0 777 1000 64 0"
    assert sample.parse_stat(stat) == (12, "a (b) c", "sleeping", 42, 5, 777, 64)
    head = "Iface Destination Gateway Flags RefCnt Use Metric Mask\n"
    assert sample.parse_routes(head + "wlan0 00000000 0100000A 0003 0 0 600 00000000\neth0 00000000 0200000A 0003 0 0 100 00000000") == ("eth0", "10.0.0.2")
    assert sample.parse_routes(head + "ppp0 00000000 00000000 0001 0 0 0 00000000")[0] == "ppp0"
    six = f"{'0' * 32} 00 {'0' * 32} 00 fe80{'0' * 27}1 00000400 1 0 00000003 wlan0"
    assert sample.parse_routes(head, six) == ("wlan0", "fe80::1")
    assert sample.parse_routes(head, f"{'0' * 32} 00 {'0' * 32} 00 {'0' * 32} ffffffff 1 0 00200200 lo") is None
    assert sample.parse_wireless("wlan0: 0000   70.  -30.  -256 0\nwlan1: 0000 0. 0. 0") == {"wlan0": -30.0}
    assert sample.parse_pressure("some avg10=1.00 avg60=2.50 avg300=0 total=1", "some") == 2.5


def test_smart_parsers():
    rows = [(5, "reallocated-sector-count", 1, 5, 5, 10, 214, 1), (9, "power-on-hours", 0, 1, 1, 5, 7_200_000, 2)]
    ata = sample.parse_ata_smart("sda", {"SmartTemperature": 313.15}, rows)
    assert ata.reallocated == 214 and round(ata.temperature) == 40 and ata.warnings == ["reallocated sector count"]
    hot = sample.parse_nvme_smart("n", {"SmartCriticalWarning": ["temperature"]}, {"percent_used": 3})
    assert not hot.failing and hot.wear_percent == 3
    assert sample.parse_nvme_smart("n", {"SmartCriticalWarning": ["spare"]}, {}).failing


def test_batteries(tmp_path):
    for name, value in {"type": "Battery", "capacity": 50, "energy_full": 40e6, "energy_full_design": 50e6, "energy_now": 20e6,
                        "power_now": 10e6, "status": "Discharging"}.items():
        (tmp_path / name).write_text(str(int(value)) if not isinstance(value, str) else value)
    pack = sample.read_pack(tmp_path, False)
    assert (pack.health, pack.seconds_left) == (80, 7200)
    both = sample.merge_packs([pack, Battery(100, "Unknown", False, 40, 50, "Wh")])
    assert (both.percent, both.status, both.seconds_left) == (75, "Discharging", 21600)
    (tmp_path / "scope").write_text("Device")
    assert sample.read_pack(tmp_path, False) is None


def test_redaction(monkeypatch):
    monkeypatch.setattr(report, "own_names", lambda: {"will", "bo"})
    host = Host("box", "Example Linux", "6.8.0-51-box", bios="1.2.3.4")
    snap = Snapshot(0, host=host)
    clean = report.redactor(snap)
    assert clean("box box.lan will@box /home/other/x will_2") == "this-pc this-pc.lan user@this-pc /home/user/x user_2"
    assert clean("10.1.2.3:22 fe80::1ff:fe23:4567:890a%wlan0 2001:db8::1: aa:bb:cc:dd:ee:ff enx001122aabbcc") == \
        "[address]:22 [address] [address]: [address] enx[address]"
    same = "kernel 6.8.0-51-box, BIOS 1.2.3.4, driver 550.54.14, at 12:34:56, pci 0000:01:00.0, std::string, 127.0.0.1"
    assert clean(same) == same
    finding = Finding("x", Severity.WARN, "T", "It will fail", [("Path", "/home/bo/f")], [Step("This will help", "ls /home/bo")])
    for maker in (report.as_text, report.as_json, report.as_html):
        text = maker(snap, [finding], {})
        assert "It will fail" in text and "This will help" in text and "/home/bo" not in text
        assert "/home/bo" in maker(snap, [finding], {}, False)


def test_history(tmp_path):
    path, finding = tmp_path / "h.db", Finding("heat", Severity.WARN, "Hot")
    first = History(path)
    first.add_sample(1000, {"cpu": 10})
    first.open_event(finding, 1000)
    second = History(path)  # must leave the first copy's open problem alone
    second.open_event(finding, 1005)
    assert [e.ended for e in second.events(0)] == [None]
    first.close_event("heat", 1010)
    first.save_test(TestResult("cpu", Severity.OK, "Fine", [("a", "b")], 1001))
    first.close()
    second.add_sample(1020, {"cpu": 30})  # and takes over once that one is gone
    assert [(e.started, e.ended) for e in second.events(0)] == [(1005, None), (1000, 1010)]
    assert second.latest_tests()["cpu"].details == [("a", "b")]
    assert second.samples("cpu", 0, now=2000) and not second.problem
    second.prune(1, 1020 + 2 * 86400)
    assert second.samples("cpu", 0, now=2000) == []
    second.close()


def test_history_survives_damage_and_missing_rights(tmp_path):
    path = tmp_path / "h.db"
    path.write_bytes(b"not a database" * 100)
    damaged = History(path)
    assert "damaged" in damaged.problem and (tmp_path / "h.db.damaged").exists()
    damaged.close()
    (tmp_path / "file").write_text("")
    blocked = History(tmp_path / "file" / "h.db")
    blocked.add_sample(1, {"cpu": 5})
    assert blocked.problem and blocked.samples("cpu", 0)


def test_config(tmp_path):
    path = tmp_path / "c.json"
    path.write_text('{"interval": 0, "temp_warn": 5000, "notify": 1, "ignored": ["heat", 3], "theme": 7, "extra": 1}')
    config = Config.load(path)
    assert (config.interval, config.temp_warn, config.notify, config.ignored, config.theme) == (1.0, 100, True, ["heat"], "amoled")
    config.disk_warn = 80
    assert config.save() and Config.load(path).disk_warn == 80
    path.write_text("{broken")
    assert Config.load(path).disk_warn == 90
    (tmp_path / "file").write_text("")
    assert Config(path=tmp_path / "file" / "c.json").save() is False


def test_formatting():
    assert (fmt.size(999_700), fmt.mem(1024**3), fmt.duration(3700), fmt.plural(2, "core")) == ("1.0 MB", "1.0 GB", "1 h 1 min", "2 cores")


def test_small_hardware_tests(tmp_path):
    go, quiet = threading.Event(), lambda *_: None
    assert hwtests.memory(quiet, go, 8 * hwtests.MB).severity == Severity.OK
    result = hwtests.disk(quiet, go, tmp_path, 8)
    assert dict(result.details)["Damaged blocks"] == "0 of 2" and not list(tmp_path.iterdir())
    assert dict(hwtests.cpu(quiet, go, 0.6).details)["Wrong results"] == "0"
    go.set()
    with pytest.raises(hwtests.Cancelled):
        hwtests.memory(quiet, go, 8 * hwtests.MB)
