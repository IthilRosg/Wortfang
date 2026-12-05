"""User settings: one small JSON file next to the notebook. Unknown keys are kept, bad values fall back to defaults."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import paths


@dataclass
class Settings:
    window: str = "Heartopia"          # part of the game window's title or exe name
    game: str = "Heartopia"            # name stored with each line and used as an Anki tag
    translate: bool = True
    check_updates: bool = True
    last_update_check: str = ""
    overlay: bool = True               # small status dot over the game while capturing
    speak: bool = True                 # read German aloud when a German voice exists
    new_per_session: int = 20          # new cards offered per review session
    ask_models: bool = True            # offer to download the translation model at start-up while it is missing
    geometry: str = ""               # main window size/position

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Settings":
        path = Path(path) if path else paths.data_dir() / "settings.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        out = cls()
        for f in fields(cls):
            value = raw.get(f.name) if isinstance(raw, dict) else None
            if isinstance(value, type(getattr(out, f.name))) and not (isinstance(value, bool) != isinstance(getattr(out, f.name), bool)):
                setattr(out, f.name, value)
        out.new_per_session = min(500, max(1, out.new_per_session))
        return out

    def save(self, path: str | Path | None = None) -> None:
        path = Path(path) if path else paths.data_dir() / "settings.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
