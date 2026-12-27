from __future__ import annotations

import json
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

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        path = path or config_dir() / "config.json"
        try:
            stored = json.loads(path.read_text())
        except (OSError, ValueError):
            stored = {}
        defaults, accepted = cls(), {}
        for item in fields(cls):
            default = getattr(defaults, item.name)
            value = stored.get(item.name) if isinstance(stored, dict) else None
            if item.name == "path" or value is None:
                continue
            if isinstance(value, type(default)) or (isinstance(default, float) and isinstance(value, int)):
                accepted[item.name] = value
        return cls(**accepted, path=path)

    def save(self) -> None:
        if self.path is None:
            return
        stored = asdict(self)
        stored.pop("path")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_suffix(".tmp")
        partial.write_text(json.dumps(stored, indent=2) + "\n")
        partial.replace(self.path)
