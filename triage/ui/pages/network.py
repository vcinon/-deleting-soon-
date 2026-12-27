from __future__ import annotations

from ... import fmt
from ..base import ChartPage
from ..charts import Chart
from ..widgets import Columns, Facts, Panel, Table, button, line

KINDS = {"wifi": "Wi-Fi", "wired": "Wired", "virtual": "Virtual"}


class NetworkPage(ChartPage):
    id, title, group, subtitle = "network", "Network", "Monitor", "Taking the first reading"

    def build(self) -> None:
        self.range_choice()
        self._down = Chart(show=fmt.rate, top=None, name="Download")
        self._up = Chart(show=fmt.rate, top=None, name="Upload")
        self._down_facts, self._up_facts = Facts(), Facts()
        self.body.addWidget(Columns(Panel("Download", "", self._down, self._down_facts), Panel("Upload", "", self._up, self._up_facts)))
        self._where, self._quality = Facts(), Facts()
        test = button("Test the connection", lambda: self.window_.run_test("network"))
        self.body.addWidget(Panel("Connection", "", Columns(self._where, self._quality, breakpoint=640), line(test, None)))
        self._table = Table([
            ("Adapter", lambda n: n.name, lambda n: n.name, False),
            ("Type", lambda n: KINDS.get(n.kind, n.kind), lambda n: n.kind, False),
            ("State", lambda n: "On" if n.up else "Off", lambda n: n.up, False),
            ("Address", lambda n: n.address or "None", lambda n: n.address, False),
            ("Received", lambda n: fmt.size(n.rx_total), lambda n: float(n.rx_total), True),
            ("Sent", lambda n: fmt.size(n.tx_total), lambda n: float(n.tx_total), True),
        ], key=lambda n: n.name, stretch=3, widths={0: 136, 1: 70, 2: 60, 4: 90, 5: 90}, fit=True, tone=lambda n, c: None if n.up else "dim")
        self._adapters = Panel("Adapters", "", self._table)
        self.body.addWidget(self._adapters)

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        self.plot(self._down, "rx")
        self.plot(self._up, "tx")
        nic = snap.main_nic
        online = snap.gateway is not None and nic is not None
        self._down_facts.set([("Now", fmt.rate(nic.rx_rate) if online else "Not connected")])
        self._up_facts.set([("Now", fmt.rate(nic.tx_rate) if online else "Not connected")])
        if not online:
            local = nic is not None and nic.address
            self.set_sub("Connected, but no router was found" if local else "Not connected")
            self._where.set([("Status", "No router was found" if local else "Not connected"), *([("Adapter", nic.name), ("This computer", nic.address)] if local else [])])
            self._quality.set([])
        else:
            self.set_sub({"wifi": "Connected through Wi-Fi", "wired": "Connected by cable"}.get(nic.kind, "Connected through a VPN or virtual adapter"))
            self._where.set([("Adapter", nic.name), ("Router", snap.gateway[1]), ("This computer", nic.address or "No address")])
            rows = []
            if nic.signal_dbm is not None:
                words = "Strong" if nic.signal_dbm > -60 else "Good" if nic.signal_dbm > -70 else "Fair" if nic.signal_dbm > -75 else "Weak"
                rows.append(("Signal", f"{words}, {nic.signal_dbm:.0f} dBm"))
            elif nic.kind == "wifi":
                rows.append(("Signal", "Not reported"))
            if nic.speed > 0 and nic.kind != "virtual":
                rows.append(("Link speed", f"{nic.speed:,} Mbit/s"))
            self._quality.set([*rows, ("Damaged packets", f"{nic.errors:,} of {nic.packets:,}")])
        self._adapters.set_note("Virtual adapters belong to containers, virtual machines and VPNs." if any(n.kind == "virtual" for n in snap.nics) else "")
        self._table.set_rows(snap.nics)
