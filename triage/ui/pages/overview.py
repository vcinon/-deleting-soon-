from __future__ import annotations


from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from ... import fmt
from ...model import Severity
from ..base import Page, battery_state, level_tone
from ..charts import Chart, Trace
from ..widgets import Columns, FindingList, Mark, Panel, Row, button, column, dim, line, rule_line, set_tone, text
from .checkup import tab_order
from .findings import in_order


class Strip(Row):
    """One line of the overview: name, trace and current value."""

    def __init__(self, title: str, page: str, window, **chart) -> None:
        super().__init__()
        self.setAccessibleName(f"{title}, open details")
        self._sub = dim("", wrap=False)
        left = QWidget()
        left.setFixedWidth(118)
        left.setLayout(column(text(title, 13, 600, wrap=False), self._sub, spacing=1))
        self.chart = Chart(height=46, axis=False, **chart)
        self._value = text("–", 22, 500, wrap=False, digits=True)
        self._value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._value.setFixedWidth(118)
        layout = line(left, self.chart, self._value, spacing=12)
        layout.setContentsMargins(10, 6, 10, 6)
        self.setLayout(layout)
        self.clicked.connect(lambda: window.open_page(page))

    def set(self, value: str, sub: str, tone: str, traces: list[Trace], start: float, end: float) -> None:
        if self._value.text() != value:
            self._value.setText(value)
        set_tone(self._value, tone)
        self._sub.setText(self._sub.fontMetrics().elidedText(sub, Qt.TextElideMode.ElideRight, 116))
        self._sub.setToolTip(sub)
        self.chart.set(traces, start, end)


class Overview(Page):
    id, title, group = "overview", "Overview", ""

    def build(self) -> None:
        self._mark = Mark(size=30)
        self._verdict = text("Taking the first readings", 21, 600)
        self._summary = dim("", 13)
        self.heading.hide()
        self.sub.hide()
        ask = button("Something wrong? Start a check-up", lambda: self.window_.open_page("checkup"), "primary")
        head = line(self._mark, column(self._verdict, self._summary, spacing=2), spacing=14)
        self.body.addLayout(column(head, line(ask, button("Save a report", lambda: self.window_.open_page("report")), None), spacing=14))

        config = self.engine.config
        self._strips = {
            "cpu": Strip("Processor", "cpu", self.window_, warn=90, name="Processor load"),
            "mem": Strip("Memory", "memory", self.window_, warn=config.memory_warn, crit=96, name="Memory use"),
            "temp": Strip("Temperature", "cpu", self.window_, show=fmt.temp, top=110, warn=config.temp_warn, crit=96, name="Processor temperature"),
            "disk": Strip("Drive activity", "storage", self.window_, warn=90, name="Drive activity"),
            "gpu": Strip("Graphics", "gpu", self.window_, name="Graphics use"),
            "net": Strip("Network", "network", self.window_, show=fmt.rate, top=None, name="Network traffic"),
            "battery": Strip("Battery", "battery", self.window_, name="Battery charge"),
        }
        holder = QWidget()
        rows = column(spacing=0)
        for index, strip in enumerate(self._strips.values()):
            if index:
                rows.addWidget(rule_line())
            rows.addWidget(strip)
        holder.setLayout(rows)
        self._waiting = dim("Findings appear here after the first readings.", 13)
        self._waiting.setContentsMargins(8, 0, 8, 6)
        self._findings = FindingList(self.window_.page_names, "Nothing needs your attention.")
        self._findings.hide()
        self._shown: list[str] = []
        self._findings.go.connect(self.window_.open_page)
        self._findings.ignore.connect(self._ignore)
        panel = Panel("What Triage found", "")
        panel.body.setContentsMargins(8, 14, 8, 10)
        panel.title.setContentsMargins(8, 0, 0, 0)
        panel.body.addWidget(self._waiting)
        panel.body.addWidget(self._findings)
        self.body.addWidget(Columns(holder, panel, breakpoint=840, stretch=(3, 2), stack_order=(1, 0)))

    def _ignore(self, finding_id: str) -> None:
        self.engine.set_ignored(finding_id, True)
        self.window_.say("Ignored. You can bring it back in Settings.")

    def refresh(self) -> None:
        engine, snap, series = self.engine, self.engine.snap, self.engine.series
        if snap is None:
            return
        problems = engine.problems
        serious = [f for f in problems if f.severity >= Severity.WARN]
        checked = [f for f in engine.visible if f.severity != Severity.UNKNOWN]
        self._mark.set(max((f.severity for f in serious), default=Severity.OK))
        waiting = engine.logs is None or engine.series.mean("cpu", 60) is None
        if serious:
            self._verdict.setText(f"{fmt.plural(len(serious), 'thing')} {'needs' if len(serious) == 1 else 'need'} your attention")
        else:
            self._verdict.setText("No problems so far" if waiting else "This computer looks healthy")
        left = sum(f.severity == Severity.UNKNOWN and f.id != "tests" for f in engine.visible)
        rest = "" if not left else f", {left} still waiting" if waiting else f", {left} not possible here"
        self._summary.setText(f"{fmt.plural(len(checked), 'check')} done{rest}. Running for {fmt.duration(snap.ts - snap.host.boot_time)}.")
        self._waiting.hide()
        self._findings.show()
        self._findings.set(problems)
        shown = [f.id for f in problems]
        if shown != self._shown:
            self._shown = shown
            tab_order(*self._strips.values(), *in_order(self._findings))

        start, end = snap.ts - 300, snap.ts

        def show(key: str, value: str, sub: str, tone: str, *names: str) -> None:
            traces = [Trace(n, series.points(n, 300), soft=i > 0) for i, n in enumerate(names)]
            self._strips[key].set(value, sub, tone, traces, start, end)
        cpu, mem, config = snap.cpu, snap.memory, engine.config
        show("cpu", fmt.pct(cpu.percent), fmt.freq(cpu.freq), level_tone(cpu.percent, 90, 101), "cpu")
        show("mem", fmt.pct(mem.percent), f"{fmt.mem(mem.available)} free", level_tone(mem.percent, config.memory_warn, 96), "mem")
        slowed = "Slowing down" if series.growth("throttle", 60) > 0 else "Processor"
        show("temp", fmt.temp(cpu.temp), slowed if cpu.temp is not None else "No sensor", level_tone(cpu.temp, config.temp_warn, 96), "temp")
        busiest = max(snap.disks, key=lambda d: d.busy, default=None)
        root = snap.root_volume
        show("disk", fmt.pct(busiest.busy if busiest else None), f"{fmt.size(root.free)} free" if root else "",
             level_tone(busiest.busy if busiest else None, 90, 101), "disk")
        gpu = snap.gpus[0] if snap.gpus else None
        self._strips["gpu"].setVisible(gpu is not None)
        if gpu:
            show("gpu", fmt.pct(gpu.busy), gpu.name, "", "gpu0")
        nic = snap.main_nic
        show("net", fmt.rate(nic.rx_rate) if nic else "Offline", f"Up {fmt.rate(nic.tx_rate)}" if nic else "", "" if snap.gateway else "warn", "rx", "tx")
        battery = snap.battery
        self._strips["battery"].setVisible(battery is not None)
        if battery:
            show("battery", fmt.pct(battery.percent), battery_state(battery), "warn" if battery.percent <= 15 and not battery.on_ac else "", "battery")
