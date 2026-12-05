"""Region picker (plan 3.1): draw a frame over a picture of the game, check what it reads, save it.

The game picture is a captured frame shown inside this dialog, so nothing is drawn over the game itself
and it works even when the game is covered by other windows.
"""
from __future__ import annotations

import threading
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

import numpy as np
from PIL import Image, ImageTk

from ..controller import Probe
from ..region import Region
from .common import FONT, WrapLabel

MIN_SIDE = 8     # px on screen; a smaller drag is a stray click


def canvas_to_region(box: tuple[float, float, float, float], origin: tuple[float, float], scale: float,
                     size: tuple[int, int]) -> Region | None:
    """A rectangle dragged on the canvas -> fractions of the picture, clamped to it. None if too small."""
    (ax, ay, bx, by), (ox, oy), (w, h) = box, origin, size
    x0, x1 = sorted(((ax - ox) / scale, (bx - ox) / scale))
    y0, y1 = sorted(((ay - oy) / scale, (by - oy) / scale))
    x0, x1 = max(0.0, x0), min(float(w), x1)
    y0, y1 = max(0.0, y0), min(float(h), y1)
    if (x1 - x0) * scale < MIN_SIDE or (y1 - y0) * scale < MIN_SIDE:
        return None
    return Region.from_pixels((round(x0), round(y0), round(x1), round(y1)), w, h)


def region_to_canvas(region: Region, origin: tuple[float, float], scale: float,
                     size: tuple[int, int]) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = region.pixels(*size)
    ox, oy = origin
    return ox + x0 * scale, oy + y0 * scale, ox + x1 * scale, oy + y1 * scale


class RegionPicker(tk.Toplevel):
    def __init__(self, master, image: np.ndarray, region: Region, default: Region,
                 check: Callable[[np.ndarray, Region], Probe], on_save: Callable[[Region], None]):
        super().__init__(master)
        self.title("Область диалога: обведите рамкой строки реплики вместе с именем говорящего")
        self.geometry("1000x700")
        self.minsize(560, 420)
        self.transient(master)
        self.image, self.region, self.default = image, region, default
        self._check, self._on_save = check, on_save
        self._pil = Image.fromarray(image)
        self._scale, self._origin = 1.0, (0.0, 0.0)
        self._drag_from: tuple[float, float] | None = None
        self._photo = None
        self._resize_job = None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, background="#202020", highlightthickness=0, cursor="crosshair")
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.result = WrapLabel(self, text="Нажмите «Прочитать область», чтобы увидеть, что распознаётся.",
                                font=FONT, padding=(8, 6))
        self.result.grid(row=1, column=0, sticky="ew")
        bar = ttk.Frame(self, padding=(8, 0, 8, 8))
        bar.grid(row=2, column=0, sticky="ew")
        self.read_btn = ttk.Button(bar, text="Прочитать область", command=self._read)
        self.read_btn.pack(side="left")
        ttk.Button(bar, text="Стандартная", command=self._reset).pack(side="left", padx=6)
        ttk.Button(bar, text="Отмена", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Сохранить", command=self._save).pack(side="right", padx=6)

        self.canvas.bind("<Configure>", lambda e: self._later())
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self._render)

    # --- drawing -----------------------------------------------------------------
    def _later(self) -> None:
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(60, self._render)

    def _render(self) -> None:
        self._resize_job = None
        cw, ch = max(self.canvas.winfo_width(), 50), max(self.canvas.winfo_height(), 50)
        iw, ih = self._pil.size
        self._scale = min(cw / iw, ch / ih)
        w, h = max(1, int(iw * self._scale)), max(1, int(ih * self._scale))
        self._origin = ((cw - w) / 2, (ch - h) / 2)
        self._photo = ImageTk.PhotoImage(self._pil.resize((w, h), Image.BILINEAR))
        self.canvas.delete("all")
        self.canvas.create_image(*self._origin, anchor="nw", image=self._photo)
        self._draw_frame()

    def _draw_frame(self) -> None:
        self.canvas.delete("frame")
        x0, y0, x1, y1 = region_to_canvas(self.region, self._origin, self._scale, self._pil.size)
        self.canvas.create_rectangle(x0, y0, x1, y1, outline="#ff3b30", width=2, tags="frame")
        self.canvas.create_rectangle(x0 - 1, y0 - 1, x1 + 1, y1 + 1, outline="white", dash=(4, 4), tags="frame")

    # --- dragging ---------------------------------------------------------------------
    def _press(self, e) -> None:
        self._drag_from = (e.x, e.y)

    def _motion(self, e) -> None:
        if self._drag_from:
            region = canvas_to_region((*self._drag_from, e.x, e.y), self._origin, self._scale, self._pil.size)
            if region:
                self.region = region
                self._draw_frame()

    def _release(self, e) -> None:
        self._motion(e)
        self._drag_from = None

    # --- buttons ---------------------------------------------------------------------------
    def _reset(self) -> None:
        self.region = self.default
        self._draw_frame()

    def _read(self) -> None:
        self.read_btn.configure(state="disabled")
        self.result.configure(text="Читаю…")
        region = self.region

        def work() -> None:
            try:
                probe = self._check(self.image, region)
                text = self._describe(probe)
            except Exception as e:      # the dialog must not die because OCR failed
                text = f"Не удалось прочитать: {e}"
            self.after(0, lambda: self._show(text))

        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _describe(p: Probe) -> str:
        if not p.text:
            return p.reason
        who = f"Говорящий: {p.speaker}.  " if p.speaker else "Имя говорящего не найдено.  "
        verdict = "Распознано как реплика" if p.ok else p.reason
        return f"{who}{verdict} (уверенность {p.conf:.0%}):\n{p.text}"

    def _show(self, text: str) -> None:
        if self.winfo_exists():
            self.result.configure(text=text)
            self.read_btn.configure(state="normal")

    def _save(self) -> None:
        self._on_save(self.region)
        self.destroy()
