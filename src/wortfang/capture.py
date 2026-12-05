"""Window capture through Windows.Graphics.Capture (plan 2.1, bug B8).

WGC delivers the window's own pixels even when another window covers it, so no fragile visibility
check is needed. It cannot see an exclusive-fullscreen game (black frame): `frames.is_blank` detects
that and the pipeline shows a warning. The game is only observed through window pixels: nothing is
sent to it and its process is not touched.
"""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Protocol

import numpy as np

log = logging.getLogger(__name__)
user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None
kernel32 = ctypes.windll.kernel32 if hasattr(ctypes, "windll") else None


@dataclass(frozen=True)
class Snapshot:
    image: np.ndarray      # H x W x 3, RGB, uint8
    seq: int               # increases with every delivered frame
    at: float              # time.monotonic() when it arrived


class Source(Protocol):
    def latest(self) -> Snapshot | None: ...
    def stop(self) -> None: ...
    @property
    def closed(self) -> bool: ...


@dataclass(frozen=True)
class Window:
    hwnd: int
    title: str
    exe: str


def _exe_of(hwnd: int) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1]
        return ""
    finally:
        kernel32.CloseHandle(handle)


def list_windows() -> list[Window]:
    """Visible top-level windows that have a title."""
    found: list[Window] = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                found.append(Window(int(hwnd), buf.value, _exe_of(hwnd)))
        return True

    user32.EnumWindows(proto(cb), 0)
    return found


def find_window(text: str) -> Window | None:
    """First window whose title or exe name contains `text` (case-insensitive)."""
    needle = text.casefold()
    for w in list_windows():
        if needle in w.title.casefold() or needle in w.exe.casefold():
            return w
    return None


def client_box(hwnd: int, frame_w: int, frame_h: int) -> tuple[int, int, int, int]:
    """Where the client area sits inside a captured frame (frames include title bar and borders).

    Borders are assumed symmetrical on the left, right and bottom; the rest goes to the title bar.
    A borderless or fullscreen window has no non-client area, so the box is the whole frame.
    """
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return 0, 0, frame_w, frame_h
    cw, ch = rect.right - rect.left, rect.bottom - rect.top
    if cw <= 0 or ch <= 0 or cw > frame_w or ch > frame_h:
        return 0, 0, frame_w, frame_h
    border = (frame_w - cw) // 2
    top = frame_h - ch - border
    if top < 0 or border < 0:
        return 0, 0, frame_w, frame_h
    return border, top, border + cw, top + ch


class WindowCapture:
    """Keeps the most recent frame of one window. start() / stop() are idempotent."""

    def __init__(self, hwnd: int, interval_ms: int = 200):
        self.hwnd = hwnd
        self.interval_ms = interval_ms
        self._lock = threading.Lock()
        self._snap: Snapshot | None = None
        self._seq = 0
        self._ctl = None
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def minimized(self) -> bool:
        """A minimised window produces no frames at all (WGC limitation); the user must restore it."""
        return bool(user32 and user32.IsIconic(self.hwnd))

    def start(self) -> None:
        if self._ctl is not None:
            return
        from windows_capture import WindowsCapture   # imported lazily: heavy, and Windows only

        cap = WindowsCapture(cursor_capture=False, draw_border=False, window_hwnd=self.hwnd,
                             minimum_update_interval=self.interval_ms)

        @cap.event
        def on_frame_arrived(frame, control):
            buf = frame.frame_buffer                      # BGRA, reused by the library: copy now
            rgb = np.ascontiguousarray(buf[:, :, 2::-1])  # -> RGB
            with self._lock:
                self._seq += 1
                self._snap = Snapshot(rgb, self._seq, time.monotonic())

        @cap.event
        def on_closed():
            self._closed = True
            log.warning("capture session closed (window gone?)")

        self._ctl = cap.start_free_threaded()
        log.info("capture started for hwnd %s", self.hwnd)

    def latest(self) -> Snapshot | None:
        with self._lock:
            return self._snap

    def stop(self) -> None:
        ctl, self._ctl = self._ctl, None
        if ctl is not None:
            try:
                ctl.stop()
            except Exception:
                log.exception("stopping capture")
