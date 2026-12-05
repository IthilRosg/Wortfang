"""'Save diagnostics' (plan 2.7, bug B15): one zip the user can send when something goes wrong.

Contains versions, which components are present, notebook *counts*, settings and the rotating logs.
Never the notebook itself and never dialogue text (the logs do not hold any either).
"""
from __future__ import annotations

import json
import os
import platform
import re
import sys
import zipfile
from dataclasses import asdict
from datetime import datetime
from importlib import metadata
from pathlib import Path

from . import __version__, paths
from .settings import Settings

PACKAGES = ("numpy", "Pillow", "ctranslate2", "rapidocr", "onnxruntime", "windows-capture", "genanki", "wordfreq")


def _version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "not installed"


SAFE_SETTINGS = ("translate", "check_updates", "overlay", "speak", "new_per_session", "ask_models")


def _safe_settings(settings: Settings) -> dict:
    """Allowlist: on/off switches and numbers only; the window title, game name and geometry stay with the user."""
    data = asdict(settings)
    out = {k: data[k] for k in SAFE_SETTINGS}
    for k in ("window", "game"):
        out[k] = "default" if data[k] == getattr(Settings(), k) else "custom"
    return out


def mask_private(text: str) -> str:
    """Replace the user's profile and account name, which paths in logs would otherwise reveal."""
    names = {os.environ.get("USERNAME", ""), os.environ.get("USER", ""), Path.home().name}
    for home in {str(Path.home()), os.environ.get("USERPROFILE", ""), os.environ.get("LOCALAPPDATA", ""),
                 os.environ.get("APPDATA", "")}:
        if home:
            text = re.sub(re.escape(home), "<profile>", text, flags=re.I)
            text = re.sub(re.escape(home.replace("\\", "/")), "<profile>", text, flags=re.I)
    for name in sorted(filter(None, names), key=len, reverse=True):
        if len(name) >= 3:
            text = re.sub(re.escape(name), "<user>", text, flags=re.I)
    return text


def report(settings: Settings | None = None, stats: dict | None = None, voices: list[str] | None = None) -> str:
    lines = [f"Wortfang {__version__}", f"Python {sys.version.split()[0]}  {platform.platform()}",
             f"created {datetime.now().astimezone().isoformat(timespec='seconds')}", ""]
    lines += [f"{n}: {_version(n)}" for n in PACKAGES]
    lines += ["", f"translation model: {'present' if paths.model_dir().exists() else 'missing'}",
              f"dictionary: {'present' if paths.dictionary_path().exists() else 'missing'}",
              f"German voices: {', '.join(voices) if voices else 'none'}"]
    if stats:
        lines += ["", "notebook counts: " + json.dumps(stats)]
    if settings:
        lines += ["", "settings: " + json.dumps(_safe_settings(settings), ensure_ascii=False)]
    return "\n".join(lines) + "\n"


def save(dest: str | Path, settings: Settings | None = None, stats: dict | None = None,
         voices: list[str] | None = None, log_dir: str | Path | None = None) -> Path:
    dest = Path(dest)
    logs = Path(log_dir) if log_dir else paths.log_dir()
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.txt", report(settings, stats, voices))
        for f in sorted(logs.glob("wortfang.log*")):
            z.writestr(f"logs/{f.name}", mask_private(f.read_text(encoding="utf-8", errors="replace")))
    return dest
