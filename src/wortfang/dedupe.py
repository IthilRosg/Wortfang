"""Near-duplicate detection and the 'frame settled' stabiliser (plan 1.7, bug B5)."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .quality import assess
from .textutil import clean, fold, key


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
    return ratio >= _threshold(min(len(fa), len(fb))) and not _word_swapped(a, b)


def _word_swapped(a: str, b: str) -> bool:
    """True if the lines differ by a whole word replaced by another ('...Glenn!' / '...Anna!'): OCR noise garbles
    a few glyphs of a word, it does not turn it into a different word. Templated game lines would merge otherwise.
    Compared on the plain words: the OCR-confusion folding turns a trailing '!' into an 'i' glued to the word."""
    wa, wb = key(a).split(), key(b).split()
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
        if tag == "replace" and i2 - i1 == 1 and j2 - j1 == 1:
            x, y = wa[i1], wb[j1]
            if max(len(x), len(y)) >= 4 and SequenceMatcher(None, x, y, autojunk=False).ratio() < 0.5:
                return True
    return False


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
        self.emitted_speaker = ""

    def reset(self) -> None:
        self.last, self.count = "", 0

    def forget(self) -> None:
        """The thing on screen is gone: the same words next time are a new appearance, not a re-read."""
        self.reset()
        self.emitted = self.emitted_speaker = ""

    def feed(self, raw: str, speaker: str = "", *, choice: bool = False) -> str | None:
        """`speaker`: a line under a name plate may be a single short word ("Ja."); `choice`: the answer buttons, each
        of them was judged on its own already."""
        line = clean(raw)
        if not assess(line, plated=bool(speaker), choice=choice).ok:
            self.reset()
            return None
        if self.last and related(self.last, line) and not grows(self.last, line):
            self.count += 1
            self.last = better(self.last, line)
        else:
            self.last, self.count = line, 1
        if self.count < self.need:
            return None
        # The same words said by somebody else are a new line, not a re-read of the one still on screen.
        other_voice = bool(speaker and self.emitted_speaker and speaker != self.emitted_speaker)
        if (self.emitted and not other_voice and related(self.emitted, self.last)
                and not grows(self.emitted, self.last)):
            return None
        self.emitted, self.emitted_speaker = self.last, speaker
        return self.last
