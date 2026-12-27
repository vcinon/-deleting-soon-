from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


def _home(variable: str, fallback: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / fallback) / "triage"


def config_dir() -> Path:
    return _home("XDG_CONFIG_HOME", ".config")


def data_dir() -> Path:
    return _home("XDG_DATA_HOME", ".local/share")


def cache_dir() -> Path:
    return _home("XDG_CACHE_HOME", ".cache")


LIMITS = {"interval": (1.0, 10.0), "history_days": (1, 90), "temp_warn": (60, 100), "disk_warn": (50, 95),
          "memory_warn": (50, 95), "battery_warn": (30, 90)}


@dataclass
class Config:
    theme: str = "amoled"
    interval: float = 2.0
    start_page: str = "checkup"
    hidden_pages: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    notify: bool = True
    keep_running: bool = False
    history_days: int = 14
    temp_warn: int = 88
    disk_warn: int = 90
    memory_warn: int = 90
    battery_warn: int = 60
    path: Path | None = field(default=None, repr=False)
    on_error = None  # called with a message when saving fails

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        path = path or config_dir() / "config.json"
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            stored = {}
        defaults, accepted = cls(), {}
        for item in fields(cls):
            default = getattr(defaults, item.name)
            value = stored.get(item.name) if isinstance(stored, dict) else None
            if item.name == "path" or value is None:
                continue
            if isinstance(value, bool) != isinstance(default, bool):
                continue
            if isinstance(value, type(default)) or (isinstance(default, float) and isinstance(value, int)):
                if isinstance(value, list):
                    value = [entry for entry in value if isinstance(entry, str)]
                if item.name in LIMITS:
                    low, high = LIMITS[item.name]
                    value = min(high, max(low, value)) if math.isfinite(value) else default
                accepted[item.name] = value
        return cls(**accepted, path=path)

    def save(self) -> bool:
        """False when the settings couldn't be written. They still apply until Triage closes."""
        if self.path is None:
            return True
        stored = asdict(self)
        stored.pop("path")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            target = self.path.resolve()  # keeps a link into a dotfiles folder a link
            partial = target.with_suffix(".tmp")
            partial.write_text(json.dumps(stored, indent=2) + "\n", encoding="utf-8")
            partial.replace(target)
        except OSError as error:
            if self.on_error:
                self.on_error(f"Settings couldn't be saved: {error.strerror}")
            return False
        return True
