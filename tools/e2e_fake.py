"""End-to-end check of stage 2 on the synthetic game: real WGC capture + real RapidOCR.

Phases: normal -> another window covers the game -> the game window is resized.
Run: uv run python tools/e2e_fake.py [--phase 30]
Success: dialogue events keep arriving in every phase, nothing crashes, CPU stays low.
"""
import argparse
import difflib
import ctypes
import ctypes.wintypes
import functools
import subprocess
import sys
import time
import tkinter as tk
from pathlib import Path

from wortfang import capture
from wortfang.db import Notebook
from wortfang.ocr import RapidEngine
from wortfang.pipeline import Pipeline
from fake_game import LINES

ROOT = Path(__file__).resolve().parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", type=float, default=30, help="seconds per phase")
    ap.add_argument("--phases", default="normal,covered,resized,back", help="comma separated subset")
    a = ap.parse_args()
    known = ("normal", "covered", "resized", "back")
    asked = [p for p in a.phases.split(",") if p]
    if not asked or any(p not in known for p in asked):      # an empty or misspelled plan must not "pass"
        print(f"--phases must be a non-empty subset of {','.join(known)}")
        return 2
    game = subprocess.Popen([sys.executable, str(ROOT / "fake_game.py"), "--hold", "2.5", "--cps", "40"])
    try:
        win = None
        for _ in range(50):
            win = capture.find_window("FakeHeartopia")
            if win:
                break
            time.sleep(0.2)
        if not win:
            print("fake game window not found")
            return 2
        events: list[tuple[str, str]] = []
        phase = ["normal"]
        src = capture.WindowCapture(win.hwnd)
        pipe = Pipeline(source=src, engine=RapidEngine(), notebook=Notebook(":memory:"), game="Fake",
                        client=functools.partial(capture.client_box, win.hwnd),
                        on_event=lambda e: events.append((phase[0], e.de[:40])))
        src.start()
        cover = tk.Tk()
        cover.withdraw()
        cover.overrideredirect(True)
        cover.attributes("-topmost", True)
        cover.configure(bg="black")
        t0, cpu0 = time.monotonic(), time.process_time()
        plan = [("normal", None), ("covered", "cover"), ("resized", "resize"), ("back", "uncover")]
        plan = [p for p in plan if p[0] in a.phases.split(",")]
        for i, (name, action) in enumerate(plan):
            phase[0] = name
            if action == "cover":
                r = ctypes.wintypes.RECT()      # cover only the fake game, never the rest of the screen
                ctypes.windll.user32.GetWindowRect(win.hwnd, ctypes.byref(r))
                cover.geometry(f"{r.right - r.left}x{r.bottom - r.top}+{r.left}+{r.top}")
                cover.deiconify()
            elif action == "resize":
                cover.withdraw()
                ctypes.windll.user32.MoveWindow(win.hwnd, 100, 100, 1000, 640, True)
            elif action == "uncover":
                ctypes.windll.user32.MoveWindow(win.hwnd, 60, 60, 1300, 780, True)
            end = time.monotonic() + a.phase
            while time.monotonic() < end:
                pipe.poll()
                cover.update()
                time.sleep(0.25)
            print(f"{name:8} events so far: {sum(1 for p, _ in events if p == name):2}  state={pipe.status.state}")
        wall, cpu = time.monotonic() - t0, time.process_time() - cpu0
        src.stop()
        per = {n: sum(1 for p, _ in events if p == n) for n, _ in plan}
        print(f"events per phase: {per}; distinct stored: {pipe.status.recorded}; errors: {pipe.status.errors}")
        print(f"CPU of this process: {cpu / wall * 100:.1f}% of one core over {wall:.0f} s (includes OCR bursts)")
        for p, text in events[:12]:
            print(" ", p, "|", text)
        for (de,) in pipe.notebook.db.execute("SELECT de FROM dialogs ORDER BY id"):
            print("  stored:", de)
        stored = [de for (de,) in pipe.notebook.db.execute("SELECT de FROM dialogs")]
        phrases = [text for _, text in LINES]
        best = lambda de: max(difflib.SequenceMatcher(None, de, t).ratio() for t in phrases)
        wrong = [de for de in stored if best(de) < 0.9]          # garbage or a badly cut line
        found = {i for i, t in enumerate(phrases) if any(difflib.SequenceMatcher(None, de, t).ratio() >= 0.9 for de in stored)}
        print(f"phrases of the fake game found: {len(found)} of {len(phrases)}; not matching any: {len(wrong)}")
        ok = (plan and all(v > 0 for v in per.values()) and pipe.status.errors == 0
              and not wrong and len(found) >= min(3, len(phrases)))
        print("RESULT:", "PASS" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        game.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
