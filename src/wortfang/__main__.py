"""`python -m wortfang` opens the app window. For scripting: `windows` lists windows, `run --window TITLE` captures."""
from __future__ import annotations

import argparse
import functools
import logging
import sys
import threading
import time

from . import __version__, paths
from .region import DEFAULT, PRESETS, Profiles, Region

HOTKEYS = {"ctrl+alt+f9": "pause", "ctrl+alt+f10": "now"}


def _region(text: str) -> Region:
    try:
        x, y, w, h = (float(p) for p in text.split(","))
        return Region(x, y, w, h)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"expected 'x,y,w,h' as fractions 0..1 ({e})") from None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="wortfang", description="Wortfang: German game dialogue -> vocabulary notebook")
    p.add_argument("--version", action="version", version=f"Wortfang {__version__}")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="open the app window (the default)")
    sub.add_parser("windows", help="list capturable windows")
    st = sub.add_parser("selftest", help="check that OCR, dictionary and native modules work; write a JSON report")
    st.add_argument("report", nargs="?", help="where to write the report (default: print it)")
    r = sub.add_parser("run", help="watch a game window and record its dialogue")
    r.add_argument("--window", required=True, help="part of the window title or the exe name")
    r.add_argument("--game", default="Heartopia", help="name stored with each dialogue line")
    r.add_argument("--region", type=_region, help=f"dialogue area as x,y,w,h fractions (default {','.join(map(str, DEFAULT))})")
    r.add_argument("--save-region", action="store_true", help="remember --region for this window")
    r.add_argument("--no-translate", action="store_true", help="skip translation (no model needed)")
    r.add_argument("--seconds", type=float, default=0, help="stop after this long (0 = until Ctrl+C)")
    r.add_argument("--verbose", action="store_true")
    return p


def cmd_windows() -> int:
    from .capture import list_windows
    for w in list_windows():
        print(f"{w.hwnd:>10}  {w.exe:<24} {w.title}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from . import capture, logsetup
    from .db import Notebook
    from .dictionary import Dictionary
    from .hotkeys import Hotkeys
    from .ocr import RapidEngine
    from .pipeline import Pipeline
    from .translate import Local

    logsetup.setup(level=logging.DEBUG if args.verbose else logging.INFO, console=args.verbose)
    log = logging.getLogger("wortfang")
    win = capture.find_window(args.window)
    if win is None:
        print(f"No window matching {args.window!r}. Run `wortfang windows` to see the list.", file=sys.stderr)
        return 2
    key = win.exe or win.title
    profiles = Profiles(paths.profiles_path())
    if args.region and args.save_region:
        profiles.save(key, args.region)
    preset = PRESETS.get(key.casefold())
    region = args.region or profiles.get(key) or (Region(*preset) if preset else Region())

    dictionary = Dictionary(paths.dictionary_path()) if paths.dictionary_path().exists() else None
    translator = None
    if not args.no_translate:
        local = Local(paths.model_dir())
        translator = local if local.available() else None
        if translator is None:
            print("Translation model not found: lines are stored without a translation.", file=sys.stderr)

    source = capture.WindowCapture(win.hwnd)
    pipe = Pipeline(source=source, engine=RapidEngine(), notebook=Notebook(paths.notebook_path()), game=args.game,
                    region=region, dictionary=dictionary, translator=translator,
                    client=functools.partial(capture.client_box, win.hwnd),
                    on_event=lambda e: print(f"[{'new' if e.is_new else 'seen'}] {e.speaker or '-'}: {e.de}"
                                             + (f"\n      {e.ru}" if e.ru else "")),
                    on_status=lambda s: s.message and print(f"* {s.message}"))
    actions = {"pause": lambda: print("* пауза" if pipe.toggle_pause() else "* продолжаю"),
               "now": lambda: (pipe.record_now(), print("* читаю текущую реплику"))[0]}
    keys = Hotkeys({combo: actions[name] for combo, name in HOTKEYS.items()})
    busy = keys.start()
    if busy:
        print("Hotkeys already used by another program: " + ", ".join(busy), file=sys.stderr)
    print(f"Capturing {win.title!r} ({win.exe}). Ctrl+Alt+F9 pause, Ctrl+Alt+F10 record now, Ctrl+C quit.")
    stop = threading.Event()
    if args.seconds > 0:
        threading.Timer(args.seconds, stop.set).start()
    wall0, cpu0 = time.monotonic(), time.process_time()
    source.start()
    try:
        pipe.run(stop)
    except KeyboardInterrupt:
        log.info("stopped by the user")
    finally:
        stop.set()
        keys.stop()
        source.stop()
        pipe.notebook.close()
    wall = max(time.monotonic() - wall0, 1e-6)
    print(f"Recorded {pipe.status.recorded} new lines; CPU {100 * (time.process_time() - cpu0) / wall:.1f}% of one core.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "windows":
        return cmd_windows()
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "selftest":
        from .selftest import run
        return run(args.report)
    from .ui.app import main as gui
    return gui()


if __name__ == "__main__":
    raise SystemExit(main())
