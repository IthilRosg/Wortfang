"""Screenshots for the README: the real window filled with invented sample data (no game, no private windows).

    uv run python tools/make_screenshots.py            ->  docs/img/*.png

Run it on an otherwise quiet desktop: the pictures are cut out of the screen, so the window must be on top.
"""
from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "img"

LINES = [
    ("Mira", "Guten Morgen! Heute ist ein schöner Tag, um Äpfel zu pflücken.", "Доброе утро! Сегодня прекрасный день, чтобы собирать яблоки.",
     [("Apfel", "яблоко", "m"), ("pflücken", "собирать, срывать", ""), ("schön", "красивый", "")]),
    ("Bruno", "Kannst du mir bitte helfen? Mein Zaun ist kaputt.", "Не мог бы ты мне помочь? Мой забор сломан.",
     [("Zaun", "забор", "m"), ("kaputt", "сломанный", ""), ("helfen", "помогать", "")]),
    ("Mira", "Natürlich! Ich hole schnell das Werkzeug aus dem Schuppen.", "Конечно! Я быстро принесу инструменты из сарая.",
     [("Werkzeug", "инструмент", "n"), ("Schuppen", "сарай", "m"), ("holen", "приносить", "")]),
    ("Bruno", "Vielen Dank, du bist wirklich eine große Hilfe!", "Большое спасибо, ты правда большая помощь!",
     [("Hilfe", "помощь", "f"), ("Dank", "благодарность", "m")]),
]


def main() -> int:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    home = tempfile.mkdtemp(prefix="wf_shots_")
    os.environ["WORTFANG_HOME"] = home
    sys.path.insert(0, str(ROOT / "src"))
    from PIL import ImageGrab

    from wortfang import capture, speech
    from wortfang.analyze import Candidate
    from wortfang.db import Notebook
    from wortfang.pipeline import Event
    from wortfang.settings import Settings
    from wortfang.ui.app import App

    capture.list_windows = lambda: [capture.Window(1, "Heartopia", "xdt.exe"), capture.Window(2, "Блокнот", "notepad.exe")]
    speech.german_voices = lambda: []
    nb = Notebook(Path(home) / "notebook.sqlite")
    for speaker, de, ru, words in LINES:
        nb.add_dialog("Heartopia", de, ru, [(Candidate(w, w, "verb" if w[0].islower() and g == "" and w.endswith("en") else "word", w, 3.0), r, g)
                                            for w, r, g in words], speaker=speaker)
    OUT.mkdir(parents=True, exist_ok=True)
    app = App(Settings(check_updates=False, overlay=False, window="Heartopia"), nb, offer_models=False)
    app.geometry("980x720+60+40")
    app.attributes("-topmost", True)

    def shot(name: str) -> None:
        app.update()
        time.sleep(0.4)
        app.update()
        hwnd = ctypes.windll.user32.GetParent(app.winfo_id()) or app.winfo_id()
        r = wintypes.RECT()
        # the visible frame without the invisible resize border/shadow (which would show other windows of the desktop)
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
        ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom)).save(OUT / name)
        print("saved", name)

    for i, (speaker, de, ru, _words) in enumerate(LINES):
        app.capture_tab._event(Event(i, True, speaker, de, ru, ()))
    app.capture_tab.state_label.configure(text=f"Слежу за окном  ·  записано новых: {len(LINES)}")
    app.tabs.select(app.capture_tab)
    shot("capture.png")
    app.tabs.select(app.dictionary_tab)
    app.dictionary_tab.reload()
    shot("dictionary.png")
    app.tabs.select(app.review_tab)
    app.review_tab.refresh()
    app.review_tab.start()
    app.review_tab.reveal()
    shot("review.png")
    app.attributes("-topmost", False)
    app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
