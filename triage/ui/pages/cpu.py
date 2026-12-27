from __future__ import annotations


from PySide6.QtWidgets import QWidget

from ... import fmt
from ..base import ChartPage
from ..charts import Chart
from ..widgets import Columns, Facts, Panel, Table, Tiles, column, dim, line, text


class CpuPage(ChartPage):
    id, title, group = "cpu", "Processor", "Monitor"

    def build(self) -> None:
        self.range_choice()
        self._load = Chart(warn=90, name="Processor load")
        self._temp = Chart(show=fmt.temp, top=110, warn=self.engine.config.temp_warn, crit=96, name="Temperature")
        self._facts, self._heat = Facts(), Facts()
        self.body.addWidget(Columns(Panel("Load", "", self._load, self._facts), Panel("Temperature", "", self._temp, self._heat)))
        self._cores: list[tuple[Chart, QWidget]] = []
        self._core_panel = Panel("Each thread")
        self.body.addWidget(self._core_panel)
        self._sensors = Table([
            ("Sensor", lambda s: f"{s.chip} {s.label}".strip(), lambda s: s.chip + s.label, False),
            ("Reading", lambda s: fmt.temp(s.value), lambda s: s.value, True),
            ("Limit", lambda s: fmt.temp(s.crit), lambda s: s.crit or 0, True),
            ("Trusted", lambda s: s.problem or "Yes", lambda s: s.problem, False),
        ], key=lambda s: s.chip + s.label, stretch=3, widths={0: 210, 1: 80, 2: 80}, fit=True,
            tone=lambda s, c: "dim" if s.problem else None)
        self.body.addWidget(Panel("All temperature sensors", "Readings that can't be real are shown but never used for diagnosis.", self._sensors))

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        cpu = snap.cpu
        self.set_sub(f"{cpu.model}, {fmt.plural(cpu.cores, 'core')} and {fmt.plural(cpu.threads, 'thread')}")
        self.plot(self._load, "cpu")
        self.plot(self._temp, "temp")
        rows = [("Now", fmt.pct(cpu.percent)), ("Speed", f"{fmt.freq(cpu.freq)} of {fmt.freq(cpu.freq_max)}")]
        if cpu.load:
            rows.append(("Waiting or running", f"{cpu.load[0]:.1f}, {cpu.load[1]:.1f}, {cpu.load[2]:.1f} tasks over 1, 5 and 15 min"))
        if snap.pressure:
            rows.append(("Time programs waited", f"{snap.pressure.cpu:.0f}% of the last minute"))
        self._facts.set(rows)
        heat = [("Now", fmt.temp(cpu.temp)), ("Limit", fmt.temp(cpu.temp_crit))]
        heat.append(("Slowed down by heat", "Not reported" if cpu.throttle_events is None else f"{cpu.throttle_events:,} times since startup"))
        heat += [(f.label, f"{f.rpm:,} rpm") for f in snap.fans] or [("Fan", "Speed not reported")]
        self._heat.set(heat)
        if len(self._cores) != len(cpu.per_core):
            self._cores, tiles = [], []
            for index in range(len(cpu.per_core)):
                chart, value = Chart(height=44, axis=False, warn=90, name=f"Thread {index + 1}"), text("", wrap=False)
                tile = QWidget()
                tile.setLayout(column(line(dim(f"Thread {index + 1}", wrap=False), None, value), chart, spacing=2))
                self._cores.append((chart, value))
                tiles.append(tile)
            self._core_panel.body.addWidget(Tiles(tiles, 170))
        for index, (chart, value) in enumerate(self._cores):
            self.plot(chart, f"core{index}")
            value.setText(fmt.pct(cpu.per_core[index]))
        self._sensors.set_rows(snap.sensors)
