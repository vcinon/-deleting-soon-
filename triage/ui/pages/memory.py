from __future__ import annotations


from ... import fmt
from ..base import ChartPage, level_tone
from ..charts import Chart
from ..widgets import Bar, Columns, Facts, Panel, Table, dim, text


class MemoryPage(ChartPage):
    id, title, group = "memory", "Memory", "Monitor"

    def build(self) -> None:
        self.range_choice()
        self._chart = Chart(warn=self.engine.config.memory_warn, crit=96, name="Memory use")
        self._bar, self._legend = Bar(14), dim("")
        self._facts, self._swap, self._swap_chart = Facts(), Facts(), Chart(height=110, name="Swap use")
        self.body.addWidget(Panel("In use", "", self._chart, self._bar, self._legend))
        self._users = Table([
            ("Program", lambda r: r[0], lambda r: r[0].lower(), False),
            ("Processes", lambda r: f"{r[2]}", lambda r: r[2], True),
            ("Memory", lambda r: fmt.mem(r[1]), lambda r: r[1], True),
        ], key=lambda r: r[0], widths={1: 90, 2: 100}, sort=(2, True), fit=True)
        self.body.addWidget(Columns(
            Panel("Biggest users", "Processes of the same program are added up. Shared memory is counted more than once.", self._users),
            Panel("Details", "", self._facts, text("Swap", 14, 600), self._swap_chart, self._swap)))

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        mem = snap.memory
        self.set_sub(f"{fmt.mem(mem.total)} installed and usable")
        self.plot(self._chart, "mem")
        self.plot(self._swap_chart, "swap")
        cached = max(0, mem.available - mem.free)
        self._bar.set_parts([(mem.percent, level_tone(mem.percent, self.engine.config.memory_warn, 96) or "accent"), (100 * cached / max(1, mem.total), "soft")])
        self._legend.setText(f"{fmt.mem(mem.used)} used by programs, {fmt.mem(cached)} holding files for speed and released when needed, {fmt.mem(mem.free)} empty.")
        rows = [("Available", fmt.mem(mem.available)), ("Used", f"{fmt.mem(mem.used)} ({mem.percent:.0f}%)")]
        if snap.pressure:
            rows.append(("Time programs waited", f"{snap.pressure.memory:.1f}% of the last minute"))
        self._facts.set(rows)
        self._swap.set([("Used", f"{fmt.mem(mem.swap_used)} of {fmt.mem(mem.swap_total)}"), ("Moving now", fmt.rate(mem.swap_rate)),
                        ("Kept on", "Drive" if mem.swap_on_disk else "Compressed memory")] if mem.swap_total else [("Swap", "None")])
        totals: dict[str, list[int]] = {}
        for process in snap.processes:
            entry = totals.setdefault(process.name, [0, 0])
            entry[0] += process.rss
            entry[1] += 1
        self._users.set_rows([(n, m, c) for n, (m, c) in sorted(totals.items(), key=lambda i: -i[1][0])[:10]])
