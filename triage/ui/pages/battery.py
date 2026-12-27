from __future__ import annotations

import time

from ... import fmt
from ..base import ChartPage, battery_state
from ..charts import Chart, Trace
from ..widgets import Bar, Columns, Facts, Panel, dim, text


class BatteryPage(ChartPage):
    id, title, group, subtitle = "battery", "Battery", "Monitor", "Taking the first reading"

    def build(self) -> None:
        self._range = self.range_choice()
        self._health, self._bar, self._explain = text("", 16, 600), Bar(14), dim("", 13)
        self._charge = Chart(name="Battery charge")
        self._power = Chart(show=lambda v: f"{v:.0f} W", top=30, name="Battery power")
        self._now, self._build = Facts(), Facts()
        self._wear, self._wear_note = Chart(name="Battery health"), dim("")
        self._wear_panel = Panel("Wear over time", "", self._wear, self._wear_note)
        self._parts = [Panel("Health", "", self._health, self._bar, self._explain),
                       Columns(Panel("Charge", "", self._charge, self._now), Panel("Power in or out of the battery", "", self._power, self._build)),
                       self._wear_panel]
        for item in self._parts:
            self.body.addWidget(item)

    def shown(self) -> None:
        points = self.engine.history.battery_health()
        enough = len(points) > 1
        self._wear.setVisible(enough)
        self._wear_note.setText(
            f"From {points[0][1]:.0f}% to {points[-1][1]:.0f}% since {time.strftime('%d %b %Y', time.localtime(points[0][0]))}." if enough
            else "Triage notes the capacity once a day. A trend will show here from tomorrow.")
        if enough:
            self._wear.set([Trace("Health", points)], points[0][0], points[-1][0])

    def refresh(self) -> None:
        snap = self.engine.snap
        battery = snap.battery if snap else None
        self._range.setVisible(battery is not None or snap is None)
        for part in self._parts:
            part.setVisible(battery is not None)
        if battery is None:
            if snap:
                self.set_sub("This computer has no battery")
            return
        self.set_sub(battery_state(battery))
        health = battery.health
        if health is None:
            self._health.setText("Wear isn't reported")
            self._explain.setText("This battery doesn't say how much it held when new.")
        else:
            worn = health < self.engine.config.battery_warn
            self._health.setText(f"Holds {health:.0f}% of what it held when new")
            self._bar.set(health, "warn" if worn else "ok")
            self._explain.setText("It is worn out. Expect short running time, and consider replacing it." if worn
                                  else "Keeping the charge between 20% and 80% slows ageing.")
        self._bar.setVisible(health is not None)
        self._wear_panel.setVisible(health is not None)
        self.plot(self._charge, "battery")
        peak = max((v for _, v in self.engine.series.points("watts", self.span)), default=0)
        self._power._top = next((t for t in (30, 60, 120, 240) if peak <= t), 500)
        self.plot(self._power, "watts")
        self._power.setVisible(battery.watts is not None)
        rows = [("Charge", fmt.pct(battery.percent)), ("Status", battery.status), ("Charger", "Connected" if battery.on_ac else "Not connected")]
        if battery.watts is None:
            rows.append(("Power", "Not reported"))
        elif battery.watts < 0.05:
            rows.append(("Power", "None, running from the charger" if battery.on_ac else "None"))
        else:
            rows.append(("Power", f"{battery.watts:.1f} W"))
        self._now.set(rows)
        build = []
        if battery.full and battery.design:
            digits = 0 if battery.unit == "mAh" else 1
            build.append(("Capacity", f"{battery.full:,.{digits}f} of {battery.design:,.{digits}f} {battery.unit}"))
        if battery.cycles:
            build.append(("Full charge cycles", f"{battery.cycles:,}"))
        if battery.voltage:
            build.append(("Voltage", f"{battery.voltage:.1f} V"))
        self._build.set([*build, ("Model", battery.model or "Unknown")])
