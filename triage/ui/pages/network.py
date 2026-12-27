from __future__ import annotations


from ... import fmt
from ..base import ChartPage
from ..charts import Chart
from ..widgets import Columns, Facts, Panel, Table, button, line


class NetworkPage(ChartPage):
    id, title, group = "network", "Network", "Monitor"

    def build(self) -> None:
        self.range_choice()
        self._down = Chart(show=fmt.rate, top=None, name="Download")
        self._up = Chart(show=fmt.rate, top=None, name="Upload")
        self.body.addWidget(Columns(Panel("Download", "", self._down), Panel("Upload", "", self._up)))
        self._facts = Facts()
        test = button("Test the connection", lambda: self.window_.run_test("network"))
        self.body.addWidget(Panel("Connection", "", self._facts, line(test, None)))
        self._table = Table([
            ("Adapter", lambda n: n.name, lambda n: n.name, False),
            ("Type", lambda n: {"wifi": "Wi-Fi", "wired": "Wired", "virtual": "Virtual"}[n.kind], lambda n: n.kind, False),
            ("State", lambda n: "On" if n.up else "Off", lambda n: n.up, False),
            ("Address", lambda n: n.address or "None", lambda n: n.address, False),
            ("Received", lambda n: fmt.size(n.rx_total), lambda n: n.rx_total, True),
            ("Sent", lambda n: fmt.size(n.tx_total), lambda n: n.tx_total, True),
        ], key=lambda n: n.name, stretch=3, widths={0: 120, 1: 70, 2: 60, 4: 90, 5: 90}, fit=True)
        self.body.addWidget(Panel("Adapters", "", self._table))

    def refresh(self) -> None:
        snap = self.engine.snap
        if not snap:
            return
        self.plot(self._down, "rx")
        self.plot(self._up, "tx")
        nic = snap.main_nic
        if snap.gateway is None or nic is None:
            self._facts.set([("Status", "Not connected")])
        else:
            rows = [("Connected through", f"{nic.name} ({'Wi-Fi' if nic.kind == 'wifi' else 'cable' if nic.kind == 'wired' else 'virtual'})"),
                    ("Router", snap.gateway[1]), ("This computer", nic.address or "No address"),
                    ("Download", fmt.rate(nic.rx_rate)), ("Upload", fmt.rate(nic.tx_rate))]
            if nic.signal_dbm is not None:
                words = "strong" if nic.signal_dbm > -60 else "good" if nic.signal_dbm > -70 else "fair" if nic.signal_dbm > -75 else "weak"
                rows.append(("Signal", f"{words.capitalize()}, {nic.signal_dbm:.0f} dBm"))
            if nic.speed:
                rows.append(("Link speed", f"{nic.speed:,} Mbit/s"))
            self._facts.set([*rows, ("Damaged packets", f"{nic.errors:,}")])
        self._table.set_rows(snap.nics)
