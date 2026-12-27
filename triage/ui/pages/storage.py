from __future__ import annotations


from ... import fmt
from ...model import Severity
from ..base import ChartPage, level_tone
from ..charts import Chart
from ..space import SpaceView
from ..widgets import Bar, Facts, Mark, Panel, Table, clear, column, dim, line, text


class StoragePage(ChartPage):
    id, title, group = "storage", "Storage", "Monitor"

    def build(self) -> None:
        self.range_choice()
        self._volumes = column(spacing=14)
        self._volume_rows: dict[str, tuple] = {}
        self._images = dim("")
        self.body.addWidget(Panel("Free space", "", self._volumes, self._images))
        self._drives: dict[str, tuple] = {}
        self._drive_box = column(spacing=16)
        self.body.addLayout(self._drive_box)
        self.body.addWidget(Panel("What's taking space", "Pick a folder to measure. Nothing is changed or deleted.", SpaceView(self.engine)))

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        real = [v for v in snap.volumes if not v.image]
        if set(self._volume_rows) != {v.device for v in real}:
            clear(self._volumes)
            self._volume_rows = {}
            for volume in real:
                name, free, bar, where = text("", 13, 600), text("", wrap=False), Bar(), dim("")
                self._volumes.addLayout(column(line(name, free), bar, where, spacing=5))
                self._volume_rows[volume.device] = (name, free, bar, where)
        for volume in real:
            name, free, bar, where = self._volume_rows[volume.device]
            name.setText(volume.name)
            free.setText(f"{fmt.size(volume.free)} free of {fmt.size(volume.total)}")
            bar.set(volume.percent, level_tone(volume.percent, self.engine.config.disk_warn, 97) or "accent")
            where.setText(f"{', '.join(volume.mounts)}. {volume.fstype} on {volume.device}" + (", read-only" if volume.readonly else ""))
        images = [v.mounts[0] for v in snap.volumes if v.image]
        self._images.setVisible(bool(images))
        self._images.setText(f"Read-only disk images, always full by design: {', '.join(images)}")
        for disk in snap.disks:
            if disk.name not in self._drives:
                self._add_drive(disk.name)
            panel, mark, health, chart, facts, table = self._drives[disk.name]
            panel.title.setText(disk.model)
            smart = snap.smart.get(disk.name)
            finding = next((f for f in self.engine.findings if f.id == "smart"), None)
            bad = bool(smart and finding and finding.severity >= Severity.WARN and disk.model in finding.title)
            mark.set(finding.severity if bad else Severity.OK if smart else Severity.UNKNOWN)
            health.setText(finding.title if bad else "The drive reports good health" if smart else "The drive doesn't share health data")
            self.plot(chart, f"disk:{disk.name}:read", f"disk:{disk.name}:write", titles=("Reading", "Writing"))
            rows = [("Reading", fmt.rate(disk.read_rate)), ("Writing", fmt.rate(disk.write_rate)), ("Busy", fmt.pct(disk.busy)),
                    ("Wait per request", f"{disk.latency_ms:.1f} ms" if disk.latency_ms is not None else "Idle"),
                    ("Type", f"{'Hard disk' if disk.rotational else 'SSD'}, {fmt.size(disk.size)}")]
            if smart:
                if smart.temperature:
                    rows.append(("Temperature", fmt.temp(smart.temperature)))
                if smart.power_on_hours:
                    rows.append(("Running time", f"{smart.power_on_hours:,} hours"))
                table.set_rows(smart.attributes)
            table.setVisible(bool(smart and smart.attributes))
            facts.set(rows)

    def _add_drive(self, name: str) -> None:
        mark, health = Mark(), text("")
        chart = Chart(show=fmt.rate, top=None, name="Drive traffic")
        facts = Facts()
        table = Table([
            ("Drive's own counters", lambda a: a.name, lambda a: a.name, False),
            ("Value", lambda a: a.value, lambda a: a.value, True),
            ("Meaning", lambda a: a.note, lambda a: a.note, False),
        ], key=lambda a: a.name, stretch=2, widths={0: 210, 1: 110}, fit=True)
        panel = Panel(" ", "", line(mark, health, spacing=8), chart, facts, table)
        self._drives[name] = (panel, mark, health, chart, facts, table)
        self._drive_box.addWidget(panel)
