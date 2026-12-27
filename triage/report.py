"""Turns the current state into a report to save, print or send to someone."""

from __future__ import annotations

import getpass
import json
import re
import time
from dataclasses import asdict
from html import escape

from . import __version__, fmt
from .model import Finding, Severity, Snapshot, TestResult
from .rules import TEST_NAMES


def facts(snap: Snapshot) -> list[tuple[str, str]]:
    cpu, mem, host = snap.cpu, snap.memory, snap.host
    rows = [
        ("Computer", host.machine), ("Name", host.hostname), ("System", f"{host.os}, kernel {host.kernel}"), ("BIOS", host.bios),
        ("Processor", f"{cpu.model}, {fmt.plural(cpu.cores, 'core')}, {fmt.plural(cpu.threads, 'thread')}"),
        ("Memory", f"{fmt.mem(mem.total)}, swap {fmt.mem(mem.swap_total)}"),
        ("Graphics", ", ".join(g.name for g in snap.gpus)),
        ("Drives", ", ".join(f"{d.model} ({fmt.size(d.size)})" for d in snap.disks)),
        ("Running for", fmt.duration(snap.ts - host.boot_time)),
    ]
    if snap.battery and snap.battery.health:
        rows.append(("Battery", f"{snap.battery.health:.0f}% of original capacity, {snap.battery.cycles or '?'} cycles"))
    return [(k, v) for k, v in rows if v]


def redactor(snap: Snapshot):
    """Removes the computer's name, user name and network addresses."""
    names = [(snap.host.hostname, "this-pc")]
    try:
        names.append((getpass.getuser(), "user"))
    except (KeyError, OSError):
        pass

    def clean(text: str) -> str:
        for name, replacement in names:
            if len(name) > 2:
                text = re.sub(rf"(?<![\w-]){re.escape(name)}(?![\w-])", replacement, text)
        text = re.sub(r"\b(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b", "[address]", text)
        return re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[address]", text)
    return clean


def as_text(snap: Snapshot, findings: list[Finding], tests: dict[str, TestResult], private: bool = True) -> str:
    lines = [f"Triage report, {time.strftime('%d %B %Y %H:%M', time.localtime(snap.ts))}", ""]
    lines += [f"{key}: {value}" for key, value in facts(snap)]
    problems = [f for f in findings if f.severity >= Severity.INFO]
    lines += ["", "FINDINGS" if problems else "No problems found."]
    for finding in problems:
        lines += ["", f"[{finding.severity.word}] {finding.title}"]
        if finding.detail:
            lines.append(f"  {finding.detail}")
        lines += [f"  - {key}: {value}" for key, value in finding.evidence]
        lines += [f"  {number}. {step.text}" + (f"\n     $ {step.command}" if step.command else "")
                  for number, step in enumerate(finding.steps, 1)]
    if tests:
        lines += ["", "HARDWARE TESTS"]
        lines += [f"{TEST_NAMES.get(t.id, t.id).capitalize()}: {t.headline} ({fmt.clock(t.ts)})" for t in tests.values()]
    lines += ["", "CHECKED AND FINE"] + [f"- {f.title}" for f in findings if f.severity == Severity.OK]
    lines += ["", "NOT CHECKED"] + [f"- {f.title}: {f.detail}" for f in findings if f.severity == Severity.UNKNOWN]
    text = "\n".join(lines) + "\n"
    return redactor(snap)(text) if private else text


def as_json(snap: Snapshot, findings: list[Finding], tests: dict[str, TestResult], private: bool = True) -> str:
    data = {
        "triage": __version__, "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(snap.ts)),
        "computer": dict(facts(snap)),
        "findings": [{**asdict(f), "severity": f.severity.name.lower()} for f in findings],
        "tests": [{**asdict(t), "severity": t.severity.name.lower()} for t in tests.values()],
    }
    text = json.dumps(data, indent=2, ensure_ascii=False)
    return redactor(snap)(text) + "\n" if private else text + "\n"


STYLE = """
:root{color-scheme:light}*{box-sizing:border-box}
body{font:15px/1.55 system-ui,sans-serif;color:#1c2526;background:#fff;max-width:760px;margin:40px auto;padding:0 24px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:36px 0 12px}h3{font-size:16px;margin:0 0 4px}
p{margin:0 0 8px}.dim{color:#5a6769}table{border-collapse:collapse;width:100%}
td{padding:5px 16px 5px 0;vertical-align:top;border-bottom:1px solid #e4e9e9}td:first-child{color:#5a6769;width:38%}
section{padding:18px 0;border-top:1px solid #cfd8d8;break-inside:avoid}ol{margin:10px 0 0;padding-left:22px}
code{font:13px ui-monospace,monospace;background:#eef2f2;padding:2px 6px;border-radius:4px;overflow-wrap:anywhere}
.crit{color:#b3261e}.warn{color:#855a00}.info{color:#0f6b75}.ok{color:#2c7a3f}li{margin:3px 0}
"""


def as_html(snap: Snapshot, findings: list[Finding], tests: dict[str, TestResult], private: bool = True) -> str:
    def table(rows) -> str:
        return "<table>" + "".join(f"<tr><td>{escape(k)}</td><td>{escape(v)}</td></tr>" for k, v in rows) + "</table>"

    problems = [f for f in findings if f.severity >= Severity.INFO]
    urgent = sum(f.severity >= Severity.WARN for f in problems)
    verdict = f"{fmt.plural(urgent, 'problem')} found" if urgent else "No problems found"
    parts = [f"<h1>{verdict}</h1><p class=dim>Triage report, {time.strftime('%d %B %Y %H:%M', time.localtime(snap.ts))}</p>"]
    for finding in problems:
        kind = finding.severity.name.lower()
        steps = "".join(f"<li>{escape(s.text)}{f'<br><code>{escape(s.command)}</code>' if s.command else ''}</li>" for s in finding.steps)
        parts.append(f"<section><p class={kind}><b>{finding.severity.word}</b></p><h3>{escape(finding.title)}</h3>"
                     f"<p>{escape(finding.detail)}</p>{table(finding.evidence)}{f'<ol>{steps}</ol>' if steps else ''}</section>")
    parts.append("<h2>This computer</h2>" + table(facts(snap)))
    if tests:
        parts.append("<h2>Hardware tests</h2>" + table((TEST_NAMES.get(t.id, t.id).capitalize(), t.headline) for t in tests.values()))
    parts.append("<h2>Checked and fine</h2><ul>" + "".join(f"<li>{escape(f.title)}</li>" for f in findings if f.severity == Severity.OK) + "</ul>")
    unknown = [f for f in findings if f.severity == Severity.UNKNOWN]
    if unknown:
        parts.append("<h2>Not checked</h2>" + table((f.title, f.detail) for f in unknown))
    body = redactor(snap)("\n".join(parts)) if private else "\n".join(parts)
    return (f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            f"<title>Triage report</title><style>{STYLE}</style><body>{body}</body></html>\n")