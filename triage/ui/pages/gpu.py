from __future__ import annotations

from dataclasses import dataclass

from ... import fmt
from ..base import ChartPage
from ..charts import Chart
from ..widgets import Bar, Columns, Facts, Panel, dim


@dataclass
class Card:
    panel: Panel
    busy: Chart
    facts: Facts
    memory: Bar
    memory_label: Facts
    heat: Panel
    temp: Chart


class GpuPage(ChartPage):
    id, title, group, subtitle = "gpu", "Graphics", "Monitor", "Taking the first reading"

    def build(self) -> None:
        self.range_choice()
        self._cards: list[Card] = []

    def _add_card(self, heat: bool) -> None:
        busy, facts, memory, label, temp = Chart(name="Graphics use"), Facts(), Bar(), Facts(), Chart(show=fmt.temp, name="Graphics temperature")
        panel, hot = Panel(" ", "", busy, facts, label, memory), Panel("Temperature", "", temp)
        self._cards.append(Card(panel, busy, facts, memory, label, hot, temp))
        self.body.addWidget(Columns(panel, hot, stretch=(3, 2)) if heat else panel)

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        self.set_sub("" if snap.gpus else "No graphics chip was found")
        while len(self._cards) < len(snap.gpus):
            self._add_card(snap.gpus[len(self._cards)].temp is not None)
        for index, card in enumerate(self._cards):
            card.panel.setVisible(index < len(snap.gpus))
        for index, (gpu, card) in enumerate(zip(snap.gpus, self._cards)):
            card.panel.title.setText(gpu.name)
            card.panel.set_note(gpu.note)
            card.busy.setVisible(gpu.busy is not None)
            self.plot(card.busy, f"gpu{index}")
            self.plot(card.temp, f"gpu_temp{index}")
            rows = [("In use", fmt.pct(gpu.busy) if gpu.busy is not None else "Not reported"),
                    ("Temperature", fmt.temp(gpu.temp) if gpu.temp is not None else "No separate sensor")]
            if gpu.freq is not None:
                top = f" of {fmt.freq(gpu.freq_max)}" if gpu.freq_max else ""
                rows.append(("Speed", f"{fmt.freq(gpu.freq)}{top}" if gpu.freq else "Asleep"))
            rows.append(("Driver", gpu.driver or "Unknown"))
            has_own = gpu.vram_total and gpu.vram_used is not None
            card.facts.set(rows)
            card.memory.setVisible(bool(has_own))
            if has_own:
                card.memory.set(100 * gpu.vram_used / gpu.vram_total)
            card.memory_label.set([("Video memory", f"{fmt.mem(gpu.vram_used)} of {fmt.mem(gpu.vram_total)}" if has_own else "Shares the computer's memory"
                                    if gpu.driver in ("i915", "xe") else "Not reported")])
