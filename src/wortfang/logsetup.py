"""Rotating log file in %LOCALAPPDATA%/Wortfang/logs (plan 2.7). Dialogue text is never logged."""
from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

from .paths import log_dir

_FMT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup(directory: str | Path | None = None, level: int = logging.INFO, console: bool = False) -> Path:
    path = Path(directory) / "wortfang.log" if directory else log_dir() / "wortfang.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("wortfang")
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()
    fh = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter(_FMT))
    root.addHandler(fh)
    if console:
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter(_FMT))
        root.addHandler(sh)
    return path
