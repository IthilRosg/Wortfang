"""Small shared widgets and helpers for the Tkinter screens."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ..textutil import split_highlight

FONT = ("Segoe UI", 10)
FONT_BIG = ("Segoe UI", 24, "bold")
FONT_MID = ("Segoe UI", 13)
HIT = "#c01c28"
GENDER_TO_ARTICLE = {"m": "der", "f": "die", "n": "das", "": ""}
ARTICLE_TO_GENDER = {v: k for k, v in GENDER_TO_ARTICLE.items()}


class WrapLabel(ttk.Label):
    """A label whose text wraps to the current width, so it follows the window when it is resized."""

    def __init__(self, master, **kw):
        super().__init__(master, **kw)
        self.bind("<Configure>", lambda e: self.configure(wraplength=max(120, e.width - 6)))


def make_text(master, height: int = 3, **kw) -> tk.Text:
    """Read-only, word-wrapping text box with a 'hit' tag for the highlighted word."""
    t = tk.Text(master, height=height, wrap="word", relief="flat", font=kw.pop("font", FONT_MID),
                borderwidth=0, highlightthickness=0, background=kw.pop("background", "#f6f6f6"), **kw)
    t.tag_configure("hit", foreground=HIT, underline=True)
    t.tag_configure("dim", foreground="#777777")
    t.configure(state="disabled")
    return t


def show_example(widget: tk.Text, text: str, word: str = "", dim: bool = False) -> None:
    """Put `text` into a read-only Text widget with every occurrence of `word` highlighted."""
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    for piece, hit in split_highlight(text, word):
        widget.insert("end", piece, ("hit",) if hit else (("dim",) if dim else ()))
    widget.configure(state="disabled")
    lines = max(1, min(6, len(text) // 55 + 1))
    widget.configure(height=lines)


def plural_ru(n: int, one: str, few: str, many: str) -> str:
    """'1 слово', '2 слова', '5 слов'."""
    if 11 <= n % 100 <= 14:
        return f"{n} {many}"
    return f"{n} " + (one if n % 10 == 1 else few if 2 <= n % 10 <= 4 else many)
