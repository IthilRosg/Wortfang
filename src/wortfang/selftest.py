"""`Wortfang.exe selftest REPORT.json`: checks that everything a packaged build needs is really inside it.

Used to verify the PyInstaller build on a machine (or VM) without Python: it loads the OCR models, reads a
rendered sentence, opens the bundled dictionary, imports every native module and writes a JSON report.
No game, no network and no translation model are required (the model is checked only if it is installed).
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

SENTENCE = "Guten Morgen, wie geht es dir heute?"


def _ocr() -> str:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    from .ocr import RapidEngine
    img = Image.new("RGB", (900, 120), "white")
    ImageDraw.Draw(img).text((20, 30), SENTENCE, fill="black", font=ImageFont.load_default(size=44))
    lines = RapidEngine().read(np.asarray(img))
    text = " ".join(l.text for l in lines)
    if "Morgen" not in text:
        raise RuntimeError(f"OCR read {text!r}")
    return text


def _dictionary() -> str:
    from . import paths
    from .dictionary import Dictionary
    d = Dictionary(paths.dictionary_path())
    entry = d.resolve("Hund")
    if entry is None:
        raise RuntimeError("no entry for Hund")
    return f"{paths.dictionary_path()} -> {entry.article if hasattr(entry, 'article') else entry}"


def _analysis() -> str:
    import simplemma
    from wordfreq import zipf_frequency
    return f"{simplemma.lemmatize('Häuser', lang='de')} {zipf_frequency('Haus', 'de'):.2f}"


def _natives() -> str:
    import ctranslate2
    import genanki
    import onnxruntime
    import sentencepiece
    import windows_capture
    del genanki, windows_capture, sentencepiece
    return f"ctranslate2 {ctranslate2.__version__}, onnxruntime {onnxruntime.__version__}"


def _tk() -> str:
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    root.destroy()
    return "ok"


def _model() -> str:
    from . import models, paths
    from .translate import Local
    if not models.installed():
        return "not installed (expected on a fresh machine)"
    local = Local(paths.model_dir())
    out = local.translate("Guten Morgen!") if hasattr(local, "translate") else "?"
    return f"installed; 'Guten Morgen!' -> {out!r}"


CHECKS = [("tk", _tk), ("natives", _natives), ("dictionary", _dictionary), ("analysis", _analysis),
          ("ocr", _ocr), ("model", _model)]


def run(report: str | None) -> int:
    from . import __version__
    result: dict = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "checks": {}}
    ok = True
    for name, fn in CHECKS:
        try:
            result["checks"][name] = {"ok": True, "detail": fn()}
        except Exception as e:
            ok = False
            result["checks"][name] = {"ok": False, "detail": f"{type(e).__name__}: {e}",
                                      "trace": traceback.format_exc(limit=6)}
    result["ok"] = ok
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if report:
        Path(report).write_text(text, encoding="utf-8")
    elif sys.stdout:
        print(text)
    return 0 if ok else 1
