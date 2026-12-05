"""Where Wortfang keeps its files. Override the root with WORTFANG_HOME (tests, portable use)."""
from __future__ import annotations

import os
from pathlib import Path


def data_dir() -> Path:
    root = os.environ.get("WORTFANG_HOME")
    base = Path(root) if root else Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Wortfang"
    base.mkdir(parents=True, exist_ok=True)
    return base


def notebook_path() -> Path:
    return data_dir() / "notebook.sqlite"


def dictionary_path() -> Path:
    return data_dir() / "dictionary.sqlite"


def model_dir() -> Path:
    return data_dir() / "models" / "tcbig"


def profiles_path() -> Path:
    return data_dir() / "profiles.json"


def log_dir() -> Path:
    d = data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d
