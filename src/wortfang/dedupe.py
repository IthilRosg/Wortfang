"""Near-duplicate detection and the 'frame settled' stabiliser (plan 1.7, bug B5)."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .quality import assess
from .textutil import clean, fold


def _threshold(n: int) -> float:
    # Shorter lines tolerate fewer absolute errors, but one wrong glyph in ten must still match.
    if n < 20:
        return 0.88
    if n < 44:
        return 0.90
    return 0.94


def related(a: str, b: str) -> bool:
    """True if two OCR readings are the same line (modulo noise or typing progress)."""
    fa, fb = fold(a), fold(b)
    if fa == fb:
        return True
    if not fa or not fb or re.findall(r"\d+", fa) != re.findall(r"\d+", fb):
        return False
    short, long_ = sorted((fa, fb), key=len)
    if len(short) >= 6 and long_.startswith(short):  # text is being typed out letter by letter
        return True
    ratio = SequenceMatcher(None, fa, fb, autojunk=False).ratio()
    return ratio >= _threshold(min(len(fa), len(fb)))


def grows(old: str, new: str) -> bool:
    """True if `new` is `old` with more text typed after it."""
    fo, fn = fold(old), fold(new)
    return len(fo) >= 6 and len(fn) > len(fo) and fn.startswith(fo)


def better(a: str, b: str) -> str:
    """Pick the better of two related readings: more known words, then longer."""
    return max((a, b), key=lambda s: (assess(s).known_ratio, len(s)))


class Stabilizer:
    """Emit a line once two consecutive readings agree, and only once per dialogue line."""

    def __init__(self, confirmations: int = 2):
        self.need = confirmations
        self.last = ""
        self.count = 0
        self.emitted = ""

    def reset(self) -> None:
        self.last, self.count = "", 0

    def feed(self, raw: str) -> str | None:
        line = clean(raw)
        if not assess(line).ok:
            self.reset()
            return None
        if self.last and related(self.last, line) and not grows(self.last, line):
            self.count += 1
            self.last = better(self.last, line)
        else:
            self.last, self.count = line, 1
        if self.count < self.need:
            return None
        if self.emitted and related(self.emitted, self.last) and not grows(self.emitted, self.last):
            return None
        self.emitted = self.last
        return self.last
