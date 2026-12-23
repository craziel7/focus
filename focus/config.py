"""Settings, stored as JSON in %APPDATA%\\Focus\\config.json (created on first run)."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


@dataclass
class DimSettings:
    enabled: bool = True
    opacity: int = 70           # % visible for background windows (30–100)
    per_monitor: bool = False   # keep the top window of EVERY monitor bright, not just the active one


@dataclass
class ScrollSettings:
    enabled: bool = False
    step: int = 140             # pixels per wheel notch
    zone: int = 60              # height of the bottom "scroll bar" zone, per monitor


@dataclass
class PortalSettings:
    enabled: bool = False
    horizontal: bool = True
    vertical: bool = True
    while_dragging: bool = False


@dataclass
class Hotkeys:
    toggle_dim: str = "<ctrl>+<alt>+f"
    toggle_scroll: str = "<ctrl>+<alt>+s"
    toggle_portal: str = "<ctrl>+<alt>+w"
    reset: str = "<ctrl>+<alt>+r"
    lock_window: str = "<ctrl>+<alt>+l"


@dataclass
class Settings:
    dim: DimSettings = field(default_factory=DimSettings)
    scroll: ScrollSettings = field(default_factory=ScrollSettings)
    portal: PortalSettings = field(default_factory=PortalSettings)
    hotkeys: Hotkeys = field(default_factory=Hotkeys)


def config_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "Focus" / "config.json"


def _merge(obj, data: dict):
    for f in fields(obj):
        if f.name not in data:
            continue
        cur, new = getattr(obj, f.name), data[f.name]
        if hasattr(cur, "__dataclass_fields__") and isinstance(new, dict):
            _merge(cur, new)
        elif type(cur) is type(new) or (isinstance(cur, float) and isinstance(new, int)):
            setattr(obj, f.name, new)  # ignore values of the wrong type instead of crashing


def load(path: Path | None = None) -> Settings:
    path = path or config_path()
    s = Settings()
    try:
        _merge(s, json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass  # missing or broken file → defaults
    return s


def save(s: Settings, path: Path | None = None) -> None:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    tmp.replace(path)
