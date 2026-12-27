import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from triage import demo
from triage.config import Config
from triage.history import History
from triage.model import Finding, Severity, Snapshot
from triage.ui import theme
from triage.ui.engine import Engine
from triage.ui.pages import PAGES


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def no_silent_errors(monkeypatch):
    """Qt swallows exceptions raised in slots, so collect them."""
    import sys
    caught = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, error, trace: caught.append(error))
    yield
    assert not caught


@pytest.mark.parametrize("colors", ["amoled", "light", "desktop"])
@pytest.mark.parametrize("scenario", demo.SCENARIOS)
def test_every_page_opens(app, scenario, colors):
    from triage.ui.window import Window
    theme.apply(app, theme.choose(colors))
    sampler = demo.DemoSampler(scenario)
    engine = Engine(Config(theme=colors), sampler, sampler.logs, History(None), scenario)
    window = Window(engine)
    window.show()
    for page in PAGES:  # before the first reading
        window.open_page(page.id)
    now = time.time()
    for index in range(40):
        engine.series.push(sampler.sample(now - 80 + index * 2))
    engine.take_logs(sampler.logs())
    engine.take(sampler.sample(now))
    for page in PAGES:
        window.open_page(page.id)
        app.processEvents()
        assert not window.grab().isNull()
    window.shut_down()
    window.deleteLater()


def test_problems_open_and_close_in_history(app):
    engine = Engine(Config(), demo.DemoSampler("healthy"), None, History(None))
    bad, fine = Finding("x", Severity.WARN, "Bad"), Finding("x", Severity.OK, "Fine")
    started = []
    engine.problem_started.connect(started.append)
    for ts in range(1, 30):
        engine.snap = Snapshot(float(ts))
        engine.findings = [bad if ts <= 5 else fine]
        engine._track()
    assert len(started) == 1
    assert [(e.started, e.ended) for e in engine.history.events(0)] == [(2, 5)]
