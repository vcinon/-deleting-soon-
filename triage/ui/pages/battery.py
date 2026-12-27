from __future__ import annotations

import time


from ... import fmt
from ..base import ChartPage, battery_state
from ..charts import Chart, Trace
from ..widgets import Bar, Columns, Facts, Panel, dim, text


class BatteryPage(ChartPage):
    id, title, group = "battery", "Battery", "Monitor"

    def build(self) -> None:
        self.range_choice()
        self._health, self._bar, self._explain = text("", 16, 600), Bar(14), dim("", 13)
        self._charge = Chart(name="Battery charge")
        self._power = Chart(show=lambda v: f"{v:.0f} W", top=30, name="Power use")
        self._facts = Facts()
        self._wear, self._wear_note = Chart(name="Battery health"), dim("")
        self._wear_panel = Panel("Wear over time", "", self._wear, self._wear_note)
        self._parts = [Panel("Health", "", self._health, self._bar, self._explain),
                       Columns(Panel("Charge", "", self._charge), Panel("Power use", "", self._power)),
                       Panel("Details", "", self._facts), self._wear_panel]
        self._none = dim("This computer has no battery.", 13)
        for item in (self._none, *self._parts):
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
        self._none.setVisible(battery is None)
        for part in self._parts:
            part.setVisible(battery is not None)
        if battery is None:
            return
        self.set_sub(battery_state(battery))
        health = battery.health
        if health is None:
            self._health.setText("Wear isn't reported")
            self._explain.setText("This battery doesn't say how much it held when new.")
        else:
            self._health.setText(f"Holds {health:.0f}% of what it held when new")
            self._bar.set(health, "crit" if health < 40 else "warn" if health < self.engine.config.battery_warn else "ok")
            self._explain.setText("Replacing it is worth it below about 60%." if health < self.engine.config.battery_warn
                                  else "Keeping the charge between 20% and 80% slows ageing.")
        self._bar.setVisible(health is not None)
        self.plot(self._charge, "battery")
        self.plot(self._power, "watts")
        rows = [("Charge", fmt.pct(battery.percent)), ("Status", battery.status), ("Charger", "Connected" if battery.on_ac else "Not connected")]
        if battery.watts is not None:
            rows.append(("Power", f"{battery.watts:.1f} W"))
        if battery.full and battery.design:
            rows.append(("Capacity", f"{battery.full:,.0f} of {battery.design:,.0f} {battery.unit}"))
        if battery.cycles:
            rows.append(("Full charge cycles", f"{battery.cycles:,}"))
        if battery.voltage:
            rows.append(("Voltage", f"{battery.voltage:.1f} V"))
        self._facts.set([*rows, ("Model", battery.model or "Unknown")])
