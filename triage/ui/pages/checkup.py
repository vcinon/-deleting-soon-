from __future__ import annotations


from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QGridLayout, QPushButton, QWidget

from ...model import Finding, Severity, Step
from ...symptoms import SYMPTOMS, TEST_NAMES, Likelihood, Match, Symptom, rank
from ..base import Page
from ..icons import Icon
from ..widgets import (
    Chevron, Choice, Columns, Expander, Facts, Mark, Panel, Row, Tiles, button, clear, column, dim, line, rule_line, steps_view, text,
)

ASK = "What is this computer doing wrong? Pick what fits best, and Triage compares it with what it can measure."


def tile(icon: str, title: str, hint: str, action) -> Row:
    result = Row("tile")
    result.setAccessibleName(f"{title}. {hint}")
    layout = line(Icon(icon, 24, "text"), column(text(title, 14, 600), dim(hint), spacing=2), spacing=14)
    layout.setContentsMargins(15, 15, 12, 15)
    result.setLayout(layout)
    result.clicked.connect(action)
    return result


def tab_order(*widgets: QWidget) -> None:
    """Rows that were added or moved later stay last for the Tab key until told otherwise."""
    stops = [w for widget in widgets for w in [widget, *widget.findChildren(QWidget)] if w.focusPolicy() & Qt.FocusPolicy.TabFocus]
    for before, after in zip(stops, stops[1:]):
        QWidget.setTabOrder(before, after)


def steps_for(match: Match) -> list[Step]:
    """What the measurements call for, without saying the same thing twice; otherwise general advice."""
    steps: dict[str, Step] = {}
    for finding in match.findings:
        for step in finding.steps:
            steps.setdefault(step.command or " ".join(step.text.lower().split()[:3]), step)
    return list(steps.values()) or list(match.cause.steps)


class CauseView(Expander):
    MARKS = {Likelihood.FOUND: Severity.WARN, Likelihood.SUSPECTED: Severity.INFO, Likelihood.POSSIBLE: Severity.UNKNOWN,
             Likelihood.RULED_OUT: Severity.OK}

    def __init__(self, page: "CheckupPage") -> None:
        super().__init__()
        self._page, self._key = page, None
        self._live: dict[str, tuple] = {}
        self._mark, self._title, self._reason, self._word = Mark(), text("", 13, 600), dim(""), dim("", wrap=False)
        self.build_head(self._mark, column(self._title, self._reason, spacing=1), self._word)

    def set(self, match: Match) -> None:
        worst = max((f.severity for f in match.findings), default=None)
        self._mark.set(worst or self.MARKS[match.likelihood])
        self._title.setText(match.cause.title)
        self._reason.setText(match.reason)
        self._word.setText(match.likelihood.word)
        self.head.setAccessibleName(f"{match.cause.title}. {match.likelihood.word}. {match.reason}")
        steps = steps_for(match)
        others = [*match.hints, *match.fine, *match.unchecked]
        key = (tuple(f.id for f in match.findings), tuple((f.id, f.severity) for f in others), tuple((s.text, s.command) for s in steps), match.tested is None)
        if key != self._key:
            self._key = key
            self._rebuild(match, others, steps)
        for finding in [*match.findings, *others]:
            title, detail, facts = self._live[finding.id]
            title.setText(finding.title)
            detail.setText(finding.detail)
            detail.setVisible(bool(finding.detail) and finding.severity != Severity.OK)
            if facts:
                facts.set(finding.evidence)

    def _rebuild(self, match: Match, others: list[Finding], steps: list[Step]) -> None:
        inside = self.inner.isAncestorOf(QApplication.focusWidget()) if QApplication.focusWidget() else False
        clear(self.content)
        self._live = {}
        if match.cause.why.rstrip(".") != match.reason:
            self.content.addWidget(text(match.cause.why))
        for finding in match.findings:
            title, detail, facts = text("", 13, 600), text(""), Facts(finding.evidence)
            self._live[finding.id] = (title, detail, facts)
            self.content.addWidget(rule_line())
            title.setVisible(len(match.findings) > 1)  # otherwise the heading row already says it
            self.content.addLayout(column(title, detail, *([facts] if finding.evidence else []), spacing=6))
        self.content.addWidget(rule_line())
        self.content.addWidget(text("What to do", 13, 600))
        self.content.addWidget(steps_view(steps))
        if match.cause.test:
            again = "" if match.tested is None else " again"
            go = button(f"Run the {TEST_NAMES[match.cause.test]} test{again}", lambda t=match.cause.test: self._page.window_.run_test(t))
            self.content.addLayout(line(go, None))
        if others:
            self.content.addWidget(rule_line())
            self.content.addWidget(text("Also measured" if match.findings else "What was measured", 13, 600))
            grid = QGridLayout()
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(8)
            grid.setColumnStretch(1, 1)
            for row, finding in enumerate(others):
                title, detail = text(""), dim("")
                self._live[finding.id] = (title, detail, None)
                grid.addWidget(Mark(finding.severity, 16), row, 0, Qt.AlignmentFlag.AlignTop)
                grid.addLayout(column(title, detail, spacing=1), row, 1)
            self.content.addLayout(grid)
        if inside:
            self.head.setFocus()
        self._page.reorder_tabs()


class CheckupPage(Page):
    id, title, group = "checkup", "Check-up", ""

    def build(self) -> None:
        self._symptom: Symptom | None = None
        self._answers: dict[int, int] = {}
        self._causes: dict[str, CauseView] = {}
        self._order: list[str] = []
        self._followed = ""
        self.set_sub(ASK)
        self._tiles = {s.id: tile(s.id, s.title, s.hint, lambda s=s: self.choose(s)) for s in SYMPTOMS}
        self._tiles["fine"] = tile("fine", "Nothing's wrong", "Just show me how it's doing", lambda: self.window_.open_page("overview"))
        self._noticed = Row("tile")
        self._noticed_mark, self._noticed_title, self._noticed_list = Mark(size=24), text("", 14, 600), dim("")
        layout = line(self._noticed_mark, column(self._noticed_title, self._noticed_list, spacing=2), Chevron(), spacing=14)
        layout.setContentsMargins(15, 15, 16, 15)
        self._noticed.setLayout(layout)
        self._noticed.clicked.connect(lambda: self.window_.open_page("overview"))
        self._noticed.hide()
        self._start = QWidget()
        self._start.setLayout(column(Tiles(list(self._tiles.values()), 250), self._noticed, spacing=10))
        self.body.addWidget(self._start)

        self._questions = column(spacing=22)
        asked = QWidget()
        asked.setLayout(self._questions)
        self._cause_box = column(spacing=2)
        self._cause_panel = Panel("Likely causes", " ")
        self._cause_panel.body.setContentsMargins(8, 14, 8, 10)
        self._cause_panel.title.setContentsMargins(8, 0, 0, 0)
        self._cause_panel.note.setContentsMargins(8, 0, 0, 0)
        self._cause_panel.body.addLayout(self._cause_box)
        self._result = Columns(asked, self._cause_panel, breakpoint=840, stretch=(1, 2))
        self._result.hide()
        self.body.addWidget(self._result)
        self._back = button("Choose something else", self.restart)
        self._back.hide()
        self.actions.addWidget(self._back)

    def restart(self) -> None:
        if self._symptom is None:
            return
        came_from, self._symptom = self._tiles[self._symptom.id], None
        keyboard = self._by_keyboard()
        self.heading.setText(self.title)
        self.set_sub(ASK)
        self._result.hide()
        self._back.hide()
        self._start.show()
        self.area.verticalScrollBar().setValue(0)
        self._focus(came_from, keyboard)
        self.refresh()

    def choose(self, symptom: Symptom) -> None:
        keyboard = self._by_keyboard()
        self._symptom, self._answers = symptom, {}
        self.heading.setText(symptom.title)
        self.set_sub("Answer what you can. The causes are sorted again as you go.")
        clear(self._questions)
        clear(self._cause_box)
        self._causes, self._order, self._followed = {}, [], ""
        for index, question in enumerate(symptom.questions):
            choice = Choice([(title, i) for i, (title, _) in enumerate(question.options)])
            choice.setAccessibleName(question.text)
            choice.chosen.connect(lambda option, i=index: self._answer(i, option))
            self._questions.addLayout(column(text(question.text, 14, 600), choice, spacing=9))
        self._cause_panel.set_note("This is a guide, not a measurement. Start at the top." if symptom.other_pc
                                   else "Most likely first. What was measured counts for more than your answers.")
        self._start.hide()
        self._back.show()
        self._result.show()
        self.area.verticalScrollBar().setValue(0)
        self.refresh()
        self._follow()
        self._focus(self._questions.itemAt(0).layout().itemAt(1).widget().findChild(QPushButton), keyboard)

    def _by_keyboard(self) -> bool:
        focused = QApplication.focusWidget()
        return focused is not None and bool(focused.property("keyboard"))

    def _focus(self, wanted: QWidget, keyboard: bool) -> None:
        wanted.setFocus(Qt.FocusReason.TabFocusReason) if keyboard else self.setFocus()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and self._symptom:
            self.restart()
        else:
            super().keyPressEvent(event)

    def _answer(self, question: int, option: int) -> None:
        self._answers[question] = option
        self._rank(True)
        if self._followed:
            self._follow()

    def _follow(self) -> None:
        """Keeps the first cause open, until the user opens or closes one."""
        first = self._order[0]
        if first != self._followed:
            if self._followed in self._causes:
                self._causes[self._followed].set_open(False)
            self._causes[first].set_open(True)
            self._followed = first

    def _taken_over(self) -> None:
        self._followed = ""

    def reorder_tabs(self) -> None:
        if self._order:
            tab_order(*(self._causes[i] for i in self._order))

    def refresh(self) -> None:
        if self._symptom:
            self._rank(not self._cause_panel.underMouse())
        else:
            serious = [f for f in self.engine.problems if f.severity >= Severity.WARN]
            self._noticed.setVisible(bool(serious))
            if serious:
                names = ". ".join(f.title for f in serious) + "."
                self._noticed_mark.set(max(f.severity for f in serious))
                self._noticed_title.setText("Triage already noticed something")
                self._noticed_list.setText(names)
                self._noticed.setAccessibleName(f"Triage already noticed something. {names}")

    def _rank(self, move: bool) -> None:
        """Updates every cause. Rows only change places when `move` is set, so none slips away from under the pointer."""
        matches = rank(self._symptom, self._answers, self.engine.visible, self.engine.tests)
        for match in matches:
            if match.cause.id not in self._causes:
                self._causes[match.cause.id] = view = CauseView(self)
                view.head.clicked.connect(self._taken_over)
            self._causes[match.cause.id].set(match)
        order = [m.cause.id for m in matches]
        if order != self._order and (move or not self._order):
            for index, cause_id in enumerate(order):
                self._cause_box.insertWidget(index, self._causes[cause_id])
            self._order = order
            self.reorder_tabs()
