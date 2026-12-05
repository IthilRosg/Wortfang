"""Global hotkeys through RegisterHotKey (plan 2.6): no keyboard hook, no key logging.

Windows delivers WM_HOTKEY only for the exact combinations that were registered, so the program
never sees any other keystroke. Registration and the message loop live on one dedicated thread.
"""
from __future__ import annotations

import ctypes
import logging
import threading
from collections.abc import Callable
from ctypes import wintypes

log = logging.getLogger(__name__)

MOD = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
NOREPEAT = 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012

_NAMED = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
          "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "insert": 0x2D, "delete": 0x2E,
          "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28}


def parse_hotkey(text: str) -> tuple[int, int]:
    """'ctrl+alt+F9' -> (modifiers, virtual key). Needs at least one modifier, so typing is never hijacked."""
    parts = [p.strip().casefold() for p in text.split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError(f"hotkey needs a modifier and a key: {text!r}")
    *mods, key = parts
    flags = 0
    for m in mods:
        if m not in MOD:
            raise ValueError(f"unknown modifier {m!r} in {text!r}")
        flags |= MOD[m]
    if key in _NAMED:
        vk = _NAMED[key]
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    elif len(key) == 1 and key.isascii() and key.isalnum():
        vk = ord(key.upper())
    else:
        raise ValueError(f"unknown key {key!r} in {text!r}")
    return flags, vk


class Hotkeys:
    """Register {combination: callback}; callbacks run on the hotkey thread, so keep them short."""

    def __init__(self, bindings: dict[str, Callable[[], None]]):
        self._parsed = {name: (*parse_hotkey(name), cb) for name, cb in bindings.items()}
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._ready = threading.Event()
        self.failed: list[str] = []          # combinations another program already owns

    def start(self) -> list[str]:
        """Start listening; returns the combinations that could not be registered."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="hotkeys", daemon=True)
            self._thread.start()
            self._ready.wait(5)
        return self.failed

    def stop(self) -> None:
        thread, self._thread = self._thread, None
        if thread is not None and self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            thread.join(2)

    def _loop(self) -> None:
        user32 = ctypes.windll.user32
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        ids: dict[int, Callable[[], None]] = {}
        for i, (name, (mods, vk, cb)) in enumerate(self._parsed.items(), start=1):
            if user32.RegisterHotKey(None, i, mods | NOREPEAT, vk):
                ids[i] = cb
            else:
                self.failed.append(name)
                log.warning("hotkey %s is taken by another program", name)
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in ids:
                try:
                    ids[msg.wParam]()
                except Exception:
                    log.exception("hotkey handler failed")
        for i in ids:
            user32.UnregisterHotKey(None, i)
