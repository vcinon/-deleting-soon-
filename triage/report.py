"""Turns the current state into a report to save, print or send to someone."""

from __future__ import annotations

import getpass
import ipaddress
import json
import os
import re
import time
from dataclasses import asdict, replace
from html import escape
from pathlib import Path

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


def own_names() -> set[str]:
    """Every name the current user goes by, except those shared by everyone."""
    names = {os.environ.get("USER", ""), os.environ.get("LOGNAME", ""), os.environ.get("SUDO_USER", "")}
    try:
        names |= {getpass.getuser(), Path.home().name}
    except (KeyError, OSError, RuntimeError):
        pass
    return {name for name in names if len(name) > 1} - {"root", "user", "home"}


def _is_ip(text: str) -> bool:
    try:
        address = ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return False
    return not (address.is_loopback or address.is_unspecified)


def redactor(snap: Snapshot):
    """Removes the computer's name, user names and network addresses. Versions stay as they are."""
    host = snap.host
    kept = [re.escape(v) for v in sorted({host.kernel, host.bios, host.os, *(g.driver for g in snap.gpus)}, key=len, reverse=True) if len(v) > 2]
    names = {name: "user" for name in own_names()}
    names |= {name: "this-pc" for name in (host.hostname, host.hostname.split(".")[0]) if len(name) > 1 and name != "localhost"}
    known = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    pattern = re.compile("|".join(filter(None, (
        rf"(?P<kept>{'|'.join(kept)})" if kept else "",
        r"(?P<folder>/(?:var/)?home/|/run/media/|/media/|/Users/)(?P<owner>[^/\s:\"'<>.][^/\s:\"'<>]*)",
        rf"(?<![A-Za-z0-9])(?P<name>{known})(?![A-Za-z0-9])" if known else "",
        r"(?P<mac>(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5,}[0-9A-Fa-f]{2}(?![0-9A-Fa-f]))",
        r"(?P<adapter>\b(?:enx|wlx)[0-9a-f]{12}\b)",
        r"(?P<four>(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w]|\.\d))",
        r"(?P<six>(?<![\w:.])(?=[0-9A-Fa-f]*:[0-9A-Fa-f]*:)[0-9A-Fa-f:]+[0-9A-Fa-f](?:%\w+)?|(?<![\w:.])[0-9A-Fa-f:]+::(?![\w:]))",
    ))))

    def swap(found: re.Match) -> str:
        text, kind = found.group(), found.lastgroup
        if found.group("folder"):
            return found.group("folder") + "user"
        if kind == "name":
            return names[text]
        if kind == "adapter":
            return text[:3] + "[address]"
        if kind == "mac" or (kind in ("four", "six") and _is_ip(text)):
            return "[address]"
        return text
    return lambda text: pattern.sub(swap, text)


def prepare(snap: Snapshot, findings: list[Finding], tests: dict[str, TestResult], private: bool):
    """Facts, findings and tests, cleaned one by one so a user called "will" doesn't rewrite Triage's own sentences."""
    if not private:
        return facts(snap), findings, list(tests.values())
    clean = redactor(snap)
    nobody = redactor(replace(snap, host=replace(snap.host, hostname="")))

    def pairs(rows) -> list[tuple[str, str]]:
        return [(clean(str(key)), clean(str(value))) for key, value in rows]
    return (
        [(key, clean(value)) for key, value in facts(snap)],
        [replace(f, title=clean(f.title), detail=nobody(f.detail), evidence=pairs(f.evidence),
                 steps=[replace(s, command=clean(s.command)) for s in f.steps]) for f in findings],
        [replace(t, headline=nobody(t.headline), details=pairs(t.details)) for t in tests.values()],
    )


def as_text(snap: Snapshot, findings: list[Finding], tests: dict[str, TestResult], private: bool = True) -> str:
    about, findings, results = prepare(snap, findings, tests, private)
    lines = [f"Triage report, {time.strftime('%d %B %Y %H:%M', time.localtime(snap.ts))}", ""]
    lines += [f"{key}: {value}" for key, value in about]
    problems = [f for f in findings if f.severity >= Severity.INFO]
    lines += ["", "FINDINGS" if problems else "No problems found."]
    for finding in problems:
        lines += ["", f"[{finding.severity.word}] {finding.title}"]
        if finding.detail:
            lines.append(f"  {finding.detail}")
        lines += [f"  - {key}: {value}" for key, value in finding.evidence]
        lines += [f"  {number}. {step.text}" + (f"\n     $ {step.command}" if step.command else "")
                  for number, step in enumerate(finding.steps, 1)]
    if results:
        lines += ["", "HARDWARE TESTS"]
        lines += [f"{TEST_NAMES.get(t.id, t.id).capitalize()}: {t.headline} ({fmt.clock(t.ts)})" for t in results]
    lines += ["", "CHECKED AND FINE"] + [f"- {f.title}" for f in findings if f.severity == Severity.OK]
    lines += ["", "NOT CHECKED"] + [f"- {f.title}: {f.detail}" for f in findings if f.severity == Severity.UNKNOWN]
    return "\n".join(lines) + "\n"


def as_json(snap: Snapshot, findings: list[Finding], tests: dict[str, TestResult], private: bool = True) -> str:
    about, findings, results = prepare(snap, findings, tests, private)
    data = {
        "triage": __version__, "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(snap.ts)),
        "computer": dict(about),
        "findings": [{**asdict(f), "severity": f.severity.name.lower()} for f in findings],
        "tests": [{**asdict(t), "severity": t.severity.name.lower()} for t in results],
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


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

    about, findings, results = prepare(snap, findings, tests, private)
    problems = [f for f in findings if f.severity >= Severity.INFO]
    urgent = sum(f.severity >= Severity.WARN for f in problems)
    verdict = f"{fmt.plural(urgent, 'problem')} found" if urgent else "No problems found"
    parts = [f"<h1>{verdict}</h1><p class=dim>Triage report, {time.strftime('%d %B %Y %H:%M', time.localtime(snap.ts))}</p>"]
    for finding in problems:
        kind = finding.severity.name.lower()
        steps = "".join(f"<li>{escape(s.text)}{f'<br><code>{escape(s.command)}</code>' if s.command else ''}</li>" for s in finding.steps)
        parts.append(f"<section><p class={kind}><b>{finding.severity.word}</b></p><h3>{escape(finding.title)}</h3>"
                     f"<p>{escape(finding.detail)}</p>{table(finding.evidence)}{f'<ol>{steps}</ol>' if steps else ''}</section>")
    parts.append("<h2>This computer</h2>" + table(about))
    if results:
        parts.append("<h2>Hardware tests</h2>" + table((TEST_NAMES.get(t.id, t.id).capitalize(), t.headline) for t in results))
    parts.append("<h2>Checked and fine</h2><ul>" + "".join(f"<li>{escape(f.title)}</li>" for f in findings if f.severity == Severity.OK) + "</ul>")
    unknown = [f for f in findings if f.severity == Severity.UNKNOWN]
    if unknown:
        parts.append("<h2>Not checked</h2>" + table((f.title, f.detail) for f in unknown))
    body = "\n".join(parts)
    return (f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            f"<title>Triage report</title><style>{STYLE}</style><body>{body}</body></html>\n")
