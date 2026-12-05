"""Where Wortfang keeps its files. Override the root with WORTFANG_HOME (tests, portable use)."""
from __future__ import annotations

import os
from pathlib import Path


def data_dir() -> Path:
    root = os.environ.get("WORTFANG_HOME")
    base = Path(root) if root else Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Wortfang"
    base.mkdir(parents=True, exist_ok=True)
    return base


def legacy_notebook_path() -> Path | None:
    """Where DialogDE 0.1 kept its vocabulary (None when WORTFANG_HOME says this is not a normal install)."""
    local = os.environ.get("LOCALAPPDATA")
    if os.environ.get("WORTFANG_HOME") or not local:
        return None
    return Path(local) / "DialogDE" / "vocabulary.sqlite3"


def notebook_path() -> Path:
    """The notebook; on the first start after 0.1 its words are copied over (the old file stays untouched)."""
    path = data_dir() / "notebook.sqlite"
    old = legacy_notebook_path()
    if not path.exists() and old is not None and old.is_file():
        try:
            import sqlite3
            src = sqlite3.connect(old.as_uri() + "?mode=ro", uri=True)
            dst = sqlite3.connect(path.with_suffix(".importing"))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            path.with_suffix(".importing").replace(path)      # Notebook() upgrades it to the current schema
        except Exception:
            import logging
            logging.getLogger(__name__).exception("could not import the DialogDE 0.1 vocabulary")
            path.with_suffix(".importing").unlink(missing_ok=True)
    return path


BUNDLED = Path(__file__).resolve().parent / "data"


def dictionary_path() -> Path:
    """The user's own dictionary if there is one, otherwise the one shipped with the program."""
    own = data_dir() / "dictionary.sqlite"
    return own if own.exists() else BUNDLED / "dictionary.sqlite"


def model_dir() -> Path:
    return data_dir() / "models" / "tcbig"


def profiles_path() -> Path:
    return data_dir() / "profiles.json"


def log_dir() -> Path:
    d = data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d
