from __future__ import annotations


from ... import fmt
from ..base import ChartPage
from ..charts import Chart
from ..widgets import Bar, Facts, Panel, dim


class GpuPage(ChartPage):
    id, title, group = "gpu", "Graphics", "Monitor"

    def build(self) -> None:
        self.range_choice()
        self._cards: list[tuple[Chart, Facts, Bar, Panel]] = []
        self._empty = dim("No graphics chip was found.", 13)
        self.body.addWidget(self._empty)

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        self._empty.setVisible(not snap.gpus)
        while len(self._cards) < len(snap.gpus):
            chart, facts, bar = Chart(name="Graphics use"), Facts(), Bar()
            panel = Panel(" ", "", chart, bar, facts)
            self._cards.append((chart, facts, bar, panel))
            self.body.addWidget(panel)
        for index, (gpu, (chart, facts, bar, panel)) in enumerate(zip(snap.gpus, self._cards)):
            panel.title.setText(gpu.name)
            panel.set_note(gpu.note)
            self.plot(chart, f"gpu{index}")
            rows = [("In use", fmt.pct(gpu.busy) if gpu.busy is not None else "Not reported"),
                    ("Temperature", fmt.temp(gpu.temp) if gpu.temp is not None else "No separate sensor")]
            if gpu.freq:
                rows.append(("Speed", f"{fmt.freq(gpu.freq)} of {fmt.freq(gpu.freq_max)}"))
            bar.setVisible(bool(gpu.vram_total))
            if gpu.vram_total:
                bar.set(100 * gpu.vram_used / gpu.vram_total)
                rows.append(("Video memory", f"{fmt.mem(gpu.vram_used)} of {fmt.mem(gpu.vram_total)}"))
            else:
                rows.append(("Video memory", "Shares the computer's memory"))
            facts.set([*rows, ("Driver", gpu.driver or "Unknown")])
