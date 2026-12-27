from __future__ import annotations

from dataclasses import dataclass, replace

from ... import fmt, rules
from ...model import Disk, Severity, Smart, SmartAttribute, Volume
from ..base import ChartPage
from ..charts import Chart
from ..space import SpaceView
from ..widgets import Bar, Columns, Facts, Mark, Panel, Table, button, clear, column, dim, line, text

MEANINGS = {
    "Reallocated sector count": "Bad sectors replaced with spares",
    "Reallocated event count": "Times a bad sector was replaced",
    "Current pending sector": "Unstable sectors being watched",
    "Offline uncorrectable": "Sectors that couldn't be read at all",
    "Reported uncorrect": "Errors the drive couldn't repair",
    "Udma crc error count": "Garbled transfers, often a bad cable",
    "Power on hours": "Time switched on in total",
    "Power cycle count": "Times switched on",
    "Power cycles": "Times switched on",
    "Power off retract count": "Times the power was cut abruptly",
    "Start stop count": "Times the disk was spun up",
    "Spin retry count": "Failed attempts to spin up",
    "Load cycle count": "Times the heads were parked",
    "Endurance remaining": "Rated writing life left",
    "Ssd life left": "Rated writing life left",
    "Rated life used": "Share of its rated writing life",
    "Spare blocks left": "Reserve for replacing bad blocks",
    "Unrecovered read or write errors": "Data the drive couldn't get back",
    "Unsafe shutdowns": "Times the power was cut abruptly",
    "Logged errors": "Often harmless, only matters if it grows fast",
}
WORRYING = {"Current pending sector": 1, "Offline uncorrectable": 1, "Unrecovered read or write errors": 1, "Reallocated sector count": 10}


def understood(attribute: SmartAttribute) -> bool:
    return attribute.name in MEANINGS or bool(attribute.note) or attribute.name.startswith(("Temperature", "Airflow"))


def meaning(attribute: SmartAttribute) -> str:
    return MEANINGS.get(attribute.name, attribute.note) if understood(attribute) else "Maker's own format, not a plain count"


def counter_tone(attribute: SmartAttribute, index: int) -> str | None:
    if not understood(attribute):
        return "dim"
    value = attribute.value.replace(",", "")
    return "warn" if index == 1 and value.isdigit() and int(value) >= WORRYING.get(attribute.name, 1 << 62) else None


def space_tone(volume: Volume, warn: float) -> str:
    """Agrees with the free space check, which accepts a large drive that is nearly full."""
    if volume.percent >= 97 or (volume.total > 20e9 and volume.free < 1e9):
        return "crit"
    return "warn" if volume.percent >= warn and volume.free < 50e9 else "accent"


@dataclass
class Drive:
    panel: Panel
    mark: Mark
    health: object
    help: object
    chart: Chart
    live: Facts
    about: Facts
    table: Table
    more: object
    all: bool = False


class StoragePage(ChartPage):
    id, title, group, subtitle = "storage", "Storage", "Monitor", "Taking the first reading"

    def build(self) -> None:
        self.range_choice()
        self._volumes = column(spacing=14)
        self._volume_rows: dict[str, tuple] = {}
        self._images = dim("")
        self._images.hide()
        self.body.addWidget(Panel("Free space", "", self._volumes, self._images))
        self._drives: dict[str, Drive] = {}
        self._drive_box = column(spacing=16)
        self.body.addLayout(self._drive_box)
        self.body.addWidget(Panel("What's taking space", "Pick a folder to measure. Nothing is changed or deleted.", SpaceView(self.engine)))

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        self.set_sub(f"{fmt.plural(len(snap.disks), 'drive')}, {fmt.size(sum(d.size for d in snap.disks))} in total" if snap.disks else "No drives were found")
        self._show_volumes(snap.volumes)
        for name in [n for n in self._drives if n not in {d.name for d in snap.disks}]:
            self._drives.pop(name).panel.deleteLater()
        for disk in snap.disks:
            if disk.name not in self._drives:
                self._add_drive(disk.name)
            self._show_drive(self._drives[disk.name], disk, snap.smart.get(disk.name))

    def _show_volumes(self, volumes: list[Volume]) -> None:
        real = [v for v in volumes if not v.image]
        if list(self._volume_rows) != [v.device for v in real]:
            clear(self._volumes)
            self._volume_rows = {}
            for volume in real:
                name, free, bar, where = text("", 13, 600), text("", wrap=False, digits=True), Bar(), dim("")
                self._volumes.addLayout(column(line(name, free), bar, where, spacing=5))
                self._volume_rows[volume.device] = (name, free, bar, where)
        for volume in real:
            name, free, bar, where = self._volume_rows[volume.device]
            name.setText(volume.name)
            free.setText(f"{fmt.size(volume.free)} free of {fmt.size(volume.total)}, {volume.percent:.0f}% full")
            bar.set(volume.percent, space_tone(volume, self.engine.config.disk_warn))
            words = f"{', '.join(volume.mounts)}. {volume.fstype} on {volume.device}" + (", read-only" if volume.readonly else "")
            where.setText(words + (f". {volume.inodes_percent:.0f}% of the file count limit used" if (volume.inodes_percent or 0) >= 90 else ""))
        images = [v.mounts[0] for v in volumes if v.image]
        self._images.setVisible(bool(images))
        self._images.setText(f"Read-only disk images, always full by design: {', '.join(images)}")

    def _add_drive(self, name: str) -> None:
        mark, health = Mark(), text("")
        help_ = button("See what to do", lambda: self.window_.open_page("findings"), "link")
        chart = Chart(show=fmt.rate, top=None, name="Drive traffic")
        live, about = Facts(), Facts()
        table = Table([
            ("Drive's own counters", lambda a: a.name, lambda a: a.name, False),
            ("Value", lambda a: a.value, lambda a: a.value, True),
            ("Meaning", meaning, meaning, False),
        ], key=lambda a: a.name, stretch=2, widths={0: 210, 1: 100}, fit=True, tone=counter_tone)
        more = button("", lambda: self._toggle(name), "link")
        panel = Panel(" ", "", line(mark, health, help_, spacing=8), chart, Columns(live, about, breakpoint=640), table, line(more, None))
        self._drives[name] = Drive(panel, mark, health, help_, chart, live, about, table, more)
        self._drive_box.addWidget(panel)

    def _toggle(self, name: str) -> None:
        self._drives[name].all = not self._drives[name].all
        self.refresh()

    def _show_drive(self, drive: Drive, disk: Disk, smart: Smart | None) -> None:
        drive.panel.title.setText(disk.model)
        finding = rules.smart(rules.Context(replace(self.engine.snap, disks=[disk], smart={disk.name: smart}))) if smart else None
        bad = finding is not None and finding.severity >= Severity.WARN
        drive.mark.set(finding.severity if finding else Severity.UNKNOWN)
        drive.health.setText(finding.title if bad else "The drive reports good health" if smart else "The drive doesn't share health data")
        drive.help.setVisible(bad)
        self.plot(drive.chart, f"disk:{disk.name}:read", f"disk:{disk.name}:write", titles=("Reading", "Writing"))
        drive.live.set([("Reading", fmt.rate(disk.read_rate)), ("Writing", fmt.rate(disk.write_rate)), ("Busy", fmt.pct(disk.busy)),
                        ("Wait per request", f"{disk.latency_ms:.1f} ms" if disk.latency_ms is not None else "Idle")])
        about = [("Type", f"{'Hard disk' if disk.rotational else 'SSD'}, {fmt.size(disk.size)}"), ("Device", f"/dev/{disk.name}")]
        if smart and smart.temperature:
            about.append(("Temperature", fmt.temp(smart.temperature)))
        if smart and smart.power_on_hours:
            about.append(("Running time", fmt.plural(smart.power_on_hours, "hour")))
        drive.about.set(about)
        known = [a for a in smart.attributes if understood(a)] if smart else []
        raw = [a for a in smart.attributes if not understood(a)] if smart else []
        drive.table.set_rows([*known, *(raw if drive.all else [])])
        drive.table.setVisible(bool(known) or drive.all)
        drive.more.setVisible(bool(raw))
        drive.more.setText("Show fewer counters" if drive.all else f"Show {fmt.plural(len(raw), 'more counter')}")
