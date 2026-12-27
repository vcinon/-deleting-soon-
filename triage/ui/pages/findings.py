from __future__ import annotations


from ... import fmt
from ...model import Severity
from ...rules import RULES
from ..base import Page
from ..widgets import FindingList, Panel, button


class FindingsPage(Page):
    id, title, group = "findings", "All checks", "Diagnose"

    def build(self) -> None:
        self.actions.addWidget(button("Check again", self.engine.refresh))
        self._lists = {}
        for key, title, empty in (("bad", "Needs a look", "Nothing needs a look."), ("unknown", "Couldn't be checked", ""), ("ok", "Checked and fine", "")):
            found = FindingList(self.window_.page_names, empty)
            found.go.connect(self.window_.open_page)
            found.ignore.connect(lambda i: self.engine.set_ignored(i, True))
            panel = Panel(title, "", found)
            panel.body.setContentsMargins(8, 14, 8, 10)
            panel.title.setContentsMargins(8, 0, 0, 0)
            self._lists[key] = (panel, found)
            self.body.addWidget(panel)

    def refresh(self) -> None:
        groups = {"bad": self.engine.problems, "unknown": [], "ok": []}
        for finding in self.engine.visible:
            if finding.severity == Severity.UNKNOWN:
                groups["unknown"].append(finding)
            elif finding.severity == Severity.OK:
                groups["ok"].append(finding)
        for key, (panel, found) in self._lists.items():
            found.set(groups[key])
            panel.setVisible(bool(groups[key]) or key == "bad")
        self.set_sub(f"{len(RULES)} checks run with every reading. {fmt.plural(len(self.engine.config.ignored), 'is', 'are')} ignored, see Settings."
                     if self.engine.config.ignored else f"{len(RULES)} checks run with every reading. Open one to see what it measured.")
