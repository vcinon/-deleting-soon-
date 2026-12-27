from __future__ import annotations


from PySide6.QtWidgets import QWidget

from ...model import Severity
from ...symptoms import SYMPTOMS, Likelihood, Match, Symptom, rank
from .. import interactive
from ..base import Page
from ..widgets import Choice, Expander, Facts, Mark, Panel, Row, Tiles, button, clear, column, dim, line, rule_line, steps_view, text


class CauseView(Expander):
    MARKS = {Likelihood.FOUND: Severity.WARN, Likelihood.SUSPECTED: Severity.INFO, Likelihood.POSSIBLE: Severity.UNKNOWN,
             Likelihood.RULED_OUT: Severity.OK}

    def __init__(self, page: "CheckupPage") -> None:
        super().__init__()
        self._page, self._key = page, None
        self._mark, self._title, self._word = Mark(), text("", 13, 600), dim("", wrap=False)
        self.build_head(self._mark, self._title, self._word)

    def set(self, match: Match) -> None:
        worst = max((f.severity for f in match.findings), default=None)
        self._mark.set(worst or self.MARKS[match.likelihood])
        self._title.setText(match.cause.title)
        self._word.setText(match.likelihood.word)
        self.head.setAccessibleName(f"{match.cause.title}. {match.likelihood.word}")
        key = (match.cause.id, tuple((f.id, f.severity) for f in match.findings), tuple(f.id for f in match.unchecked))
        if key == self._key:
            return
        self._key = key
        clear(self.content)
        self.content.addWidget(text(match.cause.why))
        for finding in match.findings:
            self.content.addWidget(rule_line())
            self.content.addLayout(column(text(finding.title, 13, 600), text(finding.detail), Facts(finding.evidence), spacing=6))
            if finding.steps:
                self.content.addWidget(steps_view(finding.steps))
        if match.cause.steps:
            self.content.addWidget(rule_line())
            self.content.addWidget(text("Try this", 13, 600))
            self.content.addWidget(steps_view(match.cause.steps))
        if match.unchecked:
            names = ", ".join(f.area.lower() for f in match.unchecked)
            self.content.addWidget(dim(f"Not measured yet: {names}."))
        if match.cause.test:
            name = interactive.TESTS[match.cause.test].name.lower()
            go = button(f"Run the {name}", lambda t=match.cause.test: self._page.window_.run_test(t), "primary")
            self.content.addLayout(line(go, None))


class CheckupPage(Page):
    id, title, group = "checkup", "Check-up", ""

    def build(self) -> None:
        self._symptom: Symptom | None = None
        self._answers: dict[int, int] = {}
        self.set_sub("What is this computer doing wrong? Pick what fits best, and Triage compares it with what it can measure.")
        tiles = []
        for symptom in SYMPTOMS:
            tile = Row("tile")
            tile.setAccessibleName(f"{symptom.title}. {symptom.hint}")
            tile.setLayout(column(text(symptom.title, 14, 600), dim(symptom.hint), spacing=3, margins=(14, 12, 14, 12)))
            tile.clicked.connect(lambda s=symptom: self.choose(s))
            tiles.append(tile)
        fine = Row("tile")
        fine.setAccessibleName("Nothing's wrong. Show all readings")
        fine.setLayout(column(text("Nothing's wrong", 14, 600), dim("Just show me how it's doing"), spacing=3, margins=(14, 12, 14, 12)))
        fine.clicked.connect(lambda: self.window_.open_page("overview"))
        tiles.append(fine)
        self._start = Tiles(tiles, 220)
        self.body.addWidget(self._start)

        self._result = QWidget()
        self._questions = column(spacing=16)
        self._causes: dict[str, CauseView] = {}
        self._order: list[str] = []
        self._cause_box = column(spacing=2)
        panel = Panel("Likely causes", "Most likely first. Measured evidence counts for more than your answers.")
        panel.body.setContentsMargins(8, 14, 8, 10)
        panel.title.setContentsMargins(8, 0, 0, 0)
        panel.note.setContentsMargins(8, 0, 0, 0)
        panel.body.addLayout(self._cause_box)
        self._cause_panel = panel
        self._result.setLayout(column(self._questions, panel, spacing=20))
        self._result.hide()
        self.body.addWidget(self._result)
        self._back = button("Choose something else", self.restart)
        self._back.hide()
        self.actions.addWidget(self._back)

    def restart(self) -> None:
        self._symptom = None
        self.heading.setText(self.title)
        self.set_sub("What is this computer doing wrong? Pick what fits best, and Triage compares it with what it can measure.")
        self._result.hide()
        self._back.hide()
        self._start.show()

    def choose(self, symptom: Symptom) -> None:
        self._symptom, self._answers = symptom, {}
        self.heading.setText(symptom.title)
        self.set_sub("Answer what you can. The list below changes as you go.")
        clear(self._questions)
        clear(self._cause_box)
        self._causes, self._order = {}, []
        for index, question in enumerate(symptom.questions):
            choice = Choice([(title, i) for i, (title, _) in enumerate(question.options)])
            choice.chosen.connect(lambda option, i=index: self._answer(i, option))
            self._questions.addLayout(column(text(question.text, 14, 600), choice, spacing=8))
        self._cause_panel.set_note("This is a guide, not a measurement. Work through it from the top." if symptom.other_pc
                                   else "Most likely first. Measured evidence counts for more than your answers.")
        self._start.hide()
        self._back.show()
        self._result.show()
        self.refresh()
        if self._order:
            self._causes[self._order[0]].set_open(True)

    def _answer(self, question: int, option: int) -> None:
        self._answers[question] = option
        first = self._order[0] if self._order else ""
        self.refresh()
        if self._order and self._order[0] != first:
            self._causes[first].set_open(False)
            self._causes[self._order[0]].set_open(True)

    def refresh(self) -> None:
        if self._symptom is None:
            return
        matches = rank(self._symptom, self._answers, self.engine.visible, self.engine.tests)
        order = [m.cause.id for m in matches]
        for match in matches:
            if match.cause.id not in self._causes:
                self._causes[match.cause.id] = CauseView(self)
            self._causes[match.cause.id].set(match)
        if order != self._order:
            for index, cause_id in enumerate(order):
                self._cause_box.insertWidget(index, self._causes[cause_id])
            self._order = order
