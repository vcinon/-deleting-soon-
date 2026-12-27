# Triage

Triage watches a PC's health and helps work out what is wrong with it. It shows live readings, checks them against a list of known faults, and suggests what to do next. You can also start from a symptom ("it's slow", "it switches off") and get likely causes, ranked by what was measured.

![Overview page](docs/overview.png)

Linux is the only tested platform. Triage doesn't need root.

## Install

Arch:

    sudo pacman -S python-psutil pyside6

Other distributions, with Python 3.11 or newer:

    python3 -m venv .venv
    .venv/bin/pip install psutil PySide6-Essentials

Then run it from this folder with `python3 -m triage` (or `.venv/bin/python -m triage`).

To add it to the app launcher for your user, run `./install.sh`. It copies the program to `~/.local/share/triage/app`. If you use a venv, keep that folder. `./install.sh --uninstall` removes the program and keeps your history and settings.

Drive health needs the `udisks2` service. The log, crash and service checks need systemd, and your user must be allowed to read the system log. NVIDIA readings need `nvidia-smi`. Whatever is missing is listed as not checked.

## Options

| Option | Effect |
| --- | --- |
| `--check` | Diagnose in the terminal. Exits 0 when nothing needs attention, 1 when something does, 2 on failure |
| `--seconds N` | With `--check`, how long to take readings (default 65). Some checks need a minute |
| `--json` | With `--check`, print JSON |
| `--show-names` | With `--check`, keep computer and user names |
| `--demo FAULT` | Simulate a computer: `healthy`, `overheating`, `failing-drive`, `low-memory`, `old-laptop`, `unstable` |
| `--version` | Print the version |

Shortcuts: Ctrl+1 to Ctrl+9 open pages, Ctrl+K searches pages and commands, Ctrl+P pauses, F5 checks again, Ctrl+S saves a report, Ctrl+Q quits.

## What it checks

- **Processor**: load over a minute, programs that hold a core for 5 minutes, temperature, heat slowdowns, a stopped fan
- **Memory**: use, time lost waiting for memory, steady growth over 30 minutes, swap, programs closed by the system
- **Storage**: free space, file count limit, SMART health, garbled transfers, drive and file system errors, read-only drives, drives that stay busy
- **Battery**: wear, low charge, draining while plugged in
- **Graphics**: temperature, failures in the log
- **Network**: connection, Wi-Fi signal, damaged packets
- **System**: crashing programs, sudden shutdowns, hardware errors, freezes, USB faults, failed services, pending restart, clock

The hardware tests cover processor, memory, drive, network, screen, keyboard and speakers.

## What it can't do

- Prove that hardware is good. The memory test only reaches free memory; use memtest86+ for the rest.
- See faults that leave no reading or log entry.
- Read sensors the firmware or driver doesn't expose. Impossible readings, such as 0 or 127 °C, are shown but not used.
- Repair anything. It suggests steps and commands, and you decide.

## Privacy

Everything stays on your computer. Only the network test, when you run it, goes online: it pings your router, connects to 1.1.1.1 and looks up example.com, wikipedia.org and archlinux.org.

Reports leave out the computer's name, your user name, and MAC and IP addresses unless you turn that off. Read a report before you share it, since log lines can contain other details.

## Tests

    python3 -m pytest
