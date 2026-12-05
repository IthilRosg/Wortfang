"""A small status dot over the game window (setting `overlay`). It never takes focus and clicks pass through it."""
from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from ctypes import wintypes

COLORS = {"watching": "#2ea043", "reading": "#2f81f7", "waiting": "#d29922", "blank": "#d29922",
          "starting": "#d29922", "paused": "#8b949e", "closed": "#8b949e", "error": "#f85149"}
SIZE = 14
MARGIN = 10

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_LAYERED = 0x20, 0x80, 0x08000000, 0x80000


def _rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if sys.platform != "win32":
        return None
    r = wintypes.RECT()
    user32 = ctypes.windll.user32
    if not user32.IsWindow(hwnd) or user32.IsIconic(hwnd) or not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return r.left, r.top, r.right, r.bottom


class Overlay:
    def __init__(self, root: tk.Misc):
        self.root = root
        self.top: tk.Toplevel | None = None
        self.canvas: tk.Canvas | None = None
        self.hwnd = 0
        self.state = "starting"
        self._job = None

    def show(self, game_hwnd: int) -> None:
        self.hwnd = game_hwnd
        if self.top is None:
            top = tk.Toplevel(self.root)
            top.overrideredirect(True)
            top.attributes("-topmost", True)
            top.geometry(f"{SIZE}x{SIZE}+0+0")
            self.canvas = tk.Canvas(top, width=SIZE, height=SIZE, highlightthickness=0, background="black")
            self.canvas.pack()
            self.top = top
            top.update_idletasks()
            self._click_through(top)
            top.attributes("-transparentcolor", "black")
        self.set_state(self.state)
        self._follow()

    def hide(self) -> None:
        if self._job:
            self.root.after_cancel(self._job)
            self._job = None
        if self.top is not None:
            self.top.destroy()
            self.top = self.canvas = None

    def set_state(self, state: str) -> None:
        self.state = state
        if self.canvas is not None:
            self.canvas.delete("all")
            self.canvas.create_oval(1, 1, SIZE - 1, SIZE - 1, fill=COLORS.get(state, "#8b949e"), outline="white")

    @staticmethod
    def _click_through(top: tk.Toplevel) -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(top.winfo_id()) or top.winfo_id()
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                              style | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_LAYERED)

    def _follow(self) -> None:
        """Keep the dot in the game window's top-right corner; hide it while the game is minimised."""
        if self.top is None:
            return
        rect = _rect(self.hwnd)
        if rect is None:
            self.top.withdraw()
        else:
            self.top.deiconify()
            self.top.geometry(f"+{rect[2] - SIZE - MARGIN}+{rect[1] + MARGIN}")
            self.top.attributes("-topmost", True)
        self._job = self.root.after(1000, self._follow)
