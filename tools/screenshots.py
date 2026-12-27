"""Renders pages of the simulated computer to images, without opening a window."""

import argparse
import os
import sys
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).parents[1]))

from PySide6.QtWidgets import QApplication

from triage import demo
from triage.config import Config
from triage.history import History
from triage.symptoms import SYMPTOMS
from triage.ui import theme
from triage.ui.engine import Engine
from triage.ui.window import Window

parser = argparse.ArgumentParser()
parser.add_argument("folder", type=Path)
parser.add_argument("pages", nargs="+", help="page ids, symptom:<id>, or all")
parser.add_argument("--demo", default="old-laptop", choices=demo.SCENARIOS)
parser.add_argument("--theme", default="amoled")
parser.add_argument("--size", default="1160x720")
options = parser.parse_args()

app = QApplication([])
theme.apply(app, theme.choose(options.theme))
sampler = demo.DemoSampler(options.demo)
engine = Engine(Config(theme=options.theme), sampler, sampler.logs, History(None), options.demo)
engine.seed_demo()
window = Window(engine)
window.resize(*map(int, options.size.split("x")))
window.show()
engine.take_logs(sampler.logs())
engine.take(sampler.sample(time.time()))
engine.take(sampler.sample(time.time() + 1))
options.folder.mkdir(parents=True, exist_ok=True)
for name in window._pages if options.pages == ["all"] else options.pages:
    page, _, symptom = name.partition(":")
    window.open_page(page if not symptom else "checkup")
    if symptom:
        window._pages["checkup"].choose(next(s for s in SYMPTOMS if s.id == symptom))
    for _ in range(6):
        app.processEvents()
    window.grab().save(str(options.folder / f"{name.replace(':', '-')}.png"))
