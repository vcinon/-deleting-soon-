from __future__ import annotations

from PySide6.QtWidgets import QWidget

from ... import fmt
from ...model import Process, Sensor
from ..base import ChartPage
from ..charts import Chart
from ..widgets import Columns, Facts, Panel, Table, Tiles, column, dim, line, text

CHIPS = {
    "coretemp": "Processor", "k10temp": "Processor", "zenpower": "Processor", "cpu_thermal": "Processor", "acpitz": "Motherboard",
    "pch": "Chipset", "iwlwifi": "Wi-Fi", "nvme": "SSD", "drivetemp": "Drive", "amdgpu": "Graphics", "nouveau": "Graphics",
    "i915": "Graphics", "xe": "Graphics", "BAT": "Battery",
}


def sensor_rows(sensors: list[Sensor]) -> list[tuple[str, Sensor]]:
    """Names each sensor in plain words. Two equal drives report equal names, so those get a number."""
    rows, used = [], {}
    for sensor in sensors:
        chip = next((words for prefix, words in CHIPS.items() if sensor.chip.startswith(prefix)), sensor.chip)
        name = f"{chip}, {sensor.label[0].lower()}{sensor.label[1:]}" if sensor.label else chip
        used[name] = used.get(name, 0) + 1
        rows.append((name if used[name] == 1 else f"{name} ({used[name]})", sensor))
    return rows


def sensor_tone(row: tuple[str, Sensor], index: int) -> str | None:
    sensor = row[1]
    if sensor.problem:
        return "dim"
    if index != 1:
        return None
    if sensor.crit and sensor.value >= sensor.crit > 30:
        return "crit"
    return "warn" if sensor.high and sensor.value >= sensor.high > 30 else None


def busiest(processes: list[Process], count: int = 6) -> list[tuple[str, float, int]]:
    totals: dict[str, list] = {}
    for process in processes:
        entry = totals.setdefault(process.name, [0.0, 0])
        entry[0] += process.cpu
        entry[1] += 1
    return [(name, cpu, number) for name, (cpu, number) in sorted(totals.items(), key=lambda i: -i[1][0])[:count]]


class CpuPage(ChartPage):
    id, title, group, subtitle = "cpu", "Processor", "Monitor", "Taking the first reading"

    def build(self) -> None:
        self.range_choice()
        self._load = Chart(warn=90, name="Processor load")
        self._temp = Chart(show=fmt.temp, warn=self.engine.config.temp_warn, crit=96, name="Temperature")
        self._facts, self._heat = Facts(), Facts()
        self.body.addWidget(Columns(Panel("Load", "", self._load, self._facts), Panel("Temperature", "", self._temp, self._heat)))
        self._cores: list[tuple[Chart, QWidget]] = []
        self._middle = column(spacing=0)
        self.body.addLayout(self._middle)
        self._busiest = Table([
            ("Program", lambda r: r[0], lambda r: r[0].lower(), False),
            ("Processes", lambda r: f"{r[2]}", lambda r: r[2], True),
            ("Processor", lambda r: f"{r[1]:.1f}%", lambda r: r[1], True),
        ], key=lambda r: r[0], widths={1: 90, 2: 90}, sort=(2, True), fit=True, tone=lambda r, c: "warn" if c == 2 and r[1] >= 50 else None)
        self._sensors = Table([
            ("Sensor", lambda r: r[0], lambda r: r[0], False),
            ("Reading", lambda r: fmt.temp(r[1].value), lambda r: r[1].value, True),
            ("Limit", lambda r: fmt.temp(r[1].crit), lambda r: r[1].crit or 0, True),
            ("Trusted", lambda r: r[1].problem or "Yes", lambda r: r[1].problem, False),
        ], key=lambda r: r[0], stretch=3, widths={0: 190, 1: 76, 2: 72}, fit=True, tone=sensor_tone)
        self._sensor_panel = Panel("All temperature sensors", "Readings that can't be real are shown but never used for diagnosis.", self._sensors)
        self.body.addWidget(self._sensor_panel)

    def _build_cores(self, count: int) -> None:
        if self._cores:
            self._busiest.setParent(None)
        while self._middle.count():
            self._middle.takeAt(0).widget().deleteLater()
        self._cores, tiles = [], []
        for index in range(count):
            chart = Chart(height=44, axis=False, warn=90, name=f"Thread {index + 1}")
            value = text("", wrap=False, digits=True)
            tile = QWidget()
            tile.setLayout(column(line(dim(f"Thread {index + 1}", wrap=False), None, value), chart, spacing=2))
            self._cores.append((chart, value))
            tiles.append(tile)
        programs = Panel("Busiest programs", "Share of the whole processor.", self._busiest)
        # Many threads need the full width to stay readable.
        self._middle.addWidget(Columns(Panel("Each thread", "", Tiles(tiles, 170)), programs, breakpoint=700 if count <= 8 else 100_000))

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        cpu = snap.cpu
        self.set_sub(f"{cpu.model}, {fmt.plural(cpu.cores, 'core')} and {fmt.plural(cpu.threads, 'thread')}" if cpu.cores
                     else f"{cpu.model}, {fmt.plural(cpu.threads, 'thread')}")
        self._temp.warn = self.engine.config.temp_warn
        self.plot(self._load, "cpu")
        self.plot(self._temp, "temp")
        self._temp.setVisible(cpu.temp is not None)
        speed = f"{fmt.freq(cpu.freq)} of {fmt.freq(cpu.freq_max)}" if cpu.freq and cpu.freq_max else fmt.freq(cpu.freq) if cpu.freq else "Not reported"
        rows = [("Now", fmt.pct(cpu.percent)), ("Speed", speed)]
        if cpu.load:
            rows.append(("Waiting or running", f"{cpu.load[0]:.1f}, {cpu.load[1]:.1f}, {cpu.load[2]:.1f} tasks over 1, 5 and 15 min"))
        if snap.pressure:
            rows.append(("Time programs waited", f"{snap.pressure.cpu:.0f}% of the last minute"))
        self._facts.set(rows)
        heat = [("Now", fmt.temp(cpu.temp) if cpu.temp is not None else "No sensor found")]
        if cpu.temp_crit:
            heat.append(("Limit", fmt.temp(cpu.temp_crit)))
        heat.append(("Slowed down by heat", "Not reported" if cpu.throttle_events is None else
                     f"{fmt.plural(cpu.throttle_events, 'time')} since startup" if cpu.throttle_events else "Not since startup"))
        names = [f.label for f in snap.fans]
        heat += [(f.label if names.count(f.label) == 1 else f"{f.label} {i}", f"{f.rpm:,} rpm" if f.rpm else "Not turning")
                 for i, f in enumerate(snap.fans, 1)] or [("Fan", "Speed not reported")]
        self._heat.set(heat)
        if len(self._cores) != len(cpu.per_core):
            self._build_cores(len(cpu.per_core))
        for index, (chart, value) in enumerate(self._cores):
            self.plot(chart, f"core{index}")
            value.setText(fmt.pct(cpu.per_core[index]))
        self._busiest.set_rows(busiest(snap.processes))
        self._sensor_panel.setVisible(bool(snap.sensors))
        self._sensors.set_rows(sensor_rows(snap.sensors))
