from __future__ import annotations


from ...model import Severity
from ...rules import RULES
from ..base import Page
from ..widgets import Columns, FindingList, FindingView, Panel, button
from .checkup import tab_order

MIDDLE = "battery_wear"  # the first check in the right half of the ones that are fine


def in_order(*lists: FindingList) -> list[FindingView]:
    return [view for found in lists for view in sorted(found.findChildren(FindingView), key=found.layout().indexOf)]


class FindingsPage(Page):
    id, title, group = "findings", "All checks", "Diagnose"

    def build(self) -> None:
        self._ignored = button("", lambda: self.window_.open_page("settings"), "link")
        self._ignored.hide()
        self.actions.addWidget(self._ignored)
        self._check = button("Check again", self._again)
        self.actions.addWidget(self._check)
        self._shown: list[str] = []
        ids = [r.id for r in RULES]
        self._right = set(ids[ids.index(MIDDLE):])
        self._bad, self._unknown = self._list("Nothing needs a look."), self._list()
        self._left_fine, self._right_fine = self._list(), self._list()
        fine = Columns(self._left_fine, self._right_fine, breakpoint=760)
        self._panels = {}
        for key, title, content in (("bad", "Needs a look", self._bad), ("unknown", "Couldn't be checked", self._unknown),
                                    ("fine", "Checked and fine", fine)):
            panel = Panel(title, "", content)
            panel.body.setContentsMargins(8, 14, 8, 10)
            panel.title.setContentsMargins(8, 0, 0, 0)
            self._panels[key] = panel
            self.body.addWidget(panel)
            panel.hide()

    def _list(self, empty: str = "") -> FindingList:
        found = FindingList(self.window_.page_names, empty)
        found.go.connect(self.window_.open_page)
        found.ignore.connect(self._ignore)
        return found

    def _ignore(self, finding_id: str) -> None:
        self.engine.set_ignored(finding_id, True)
        self.window_.say("Ignored. You can bring it back in Settings.")

    def _again(self) -> None:
        self.engine.refresh()
        self.window_.say("Readings are paused. Press Ctrl+P to resume." if self.engine.paused else "Checking everything again.")

    def refresh(self) -> None:
        if self.engine.snap is None:
            self.set_sub("Waiting for the first readings.")
            return
        unknown = [f for f in self.engine.visible if f.severity == Severity.UNKNOWN]
        fine = [f for f in self.engine.visible if f.severity == Severity.OK]
        self._bad.set(self.engine.problems)
        self._unknown.set(unknown)
        self._left_fine.set([f for f in fine if f.id not in self._right])
        self._right_fine.set([f for f in fine if f.id in self._right])
        self._panels["bad"].show()
        self._panels["unknown"].setVisible(bool(unknown))
        self._panels["fine"].setVisible(bool(fine))
        self.set_sub(f"{len(RULES)} checks run with every reading. Open one to see what it measured.")
        ignored = len(self.engine.config.ignored)
        self._ignored.setText(f"{ignored} ignored")
        self._ignored.setVisible(bool(ignored))
        shown = [f.id for f in (*self.engine.problems, *unknown, *fine)]
        if shown != self._shown:
            self._shown = shown
            tab_order(self._check, *in_order(self._bad, self._unknown, self._left_fine, self._right_fine))
