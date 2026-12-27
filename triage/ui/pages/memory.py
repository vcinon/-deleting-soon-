from __future__ import annotations

from PySide6.QtWidgets import QWidget

from ... import fmt
from ..base import ChartPage, level_tone
from ..charts import Chart
from ..widgets import Bar, Columns, Facts, Flow, Panel, Table, line, text


class MemoryPage(ChartPage):
    id, title, group, subtitle = "memory", "Memory", "Monitor", "Taking the first reading"

    def build(self) -> None:
        self.range_choice()
        self._chart = Chart(warn=self.engine.config.memory_warn, crit=96, name="Memory use")
        self._bar, self._keys = Bar(14), []
        legend = Flow(18)
        for _ in range(3):
            swatch, words, item = Bar(10), text("", wrap=False, digits=True), QWidget()
            swatch.setFixedSize(10, 10)
            item.setLayout(line(swatch, words, spacing=8))
            self._keys.append((swatch, words))
            legend.addWidget(item)
        self._facts, self._swap, self._swap_chart = Facts(), Facts(), Chart(height=110, name="Swap use")
        self.body.addWidget(Panel("In use", "", self._chart, self._bar, legend))
        self._users = Table([
            ("Program", lambda r: r[0], lambda r: r[0].lower(), False),
            ("Processes", lambda r: f"{r[2]}", lambda r: r[2], True),
            ("Memory", lambda r: fmt.mem(r[1]), lambda r: float(r[1]), True),
        ], key=lambda r: r[0], widths={1: 90, 2: 90}, sort=(2, True), fit=True)
        self.body.addWidget(Columns(
            Panel("Biggest users", "Processes of the same program are added up. Shared memory is counted more than once.", self._users),
            Panel("Details", "", self._facts, text("Swap", 14, 600), self._swap_chart, self._swap)))

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        mem, warn = snap.memory, self.engine.config.memory_warn
        self.set_sub(f"{fmt.mem(mem.total)} usable")
        self._chart.warn = warn
        self.plot(self._chart, "mem")
        self.plot(self._swap_chart, "swap")
        self._swap_chart.setVisible(bool(mem.swap_total))
        cached = max(0, mem.available - mem.free)
        tone = level_tone(mem.percent, warn, 96) or "accent"
        self._bar.set_parts([(mem.percent, tone), (100 * cached / max(1, mem.total), "soft")])
        for (swatch, words), shade, content in zip(self._keys, (tone, "soft", "line"), (
                f"{fmt.mem(mem.used)} used by programs", f"{fmt.mem(cached)} of files kept for speed, given back when needed", f"{fmt.mem(mem.free)} empty")):
            swatch.set(100, shade)
            words.setText(content)
        rows = [("Available", fmt.mem(mem.available)), ("Used", f"{fmt.mem(mem.used)} ({mem.percent:.0f}%)")]
        if snap.pressure:
            rows.append(("Time programs waited", f"{snap.pressure.memory:.1f}% of the last minute"))
        self._facts.set(rows)
        self._swap.set([("Used", f"{fmt.mem(mem.swap_used)} of {fmt.mem(mem.swap_total)}"), ("Moving now", fmt.rate(mem.swap_rate)),
                        ("Kept on", "Drive" if mem.swap_on_disk else "Compressed memory")] if mem.swap_total else [("Set up", "None")])
        totals: dict[str, list[int]] = {}
        for process in snap.processes:
            entry = totals.setdefault(process.name, [0, 0])
            entry[0] += process.rss
            entry[1] += 1
        self._users.set_rows([(n, m, c) for n, (m, c) in sorted(totals.items(), key=lambda i: -i[1][0])[:10]])
