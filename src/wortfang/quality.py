"""OCR garbage filter (plan 1.6, bug B2): is this line plausibly German dialogue?"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .textutil import is_known, tokens

MIN_LETTERS = 9
MIN_WORDS = 2
SHORT_LETTERS = 4          # shortest reading that can be a reply at all
_SENTENCE_END = re.compile(r"[.!?…]['\"»«“”]?$")
SHORT_CONFIDENCE = 0.85    # ...and how sure the OCR must be about a text shorter than MIN_LETTERS / MIN_WORDS


@dataclass(frozen=True)
class Quality:
    letters: int
    words: int
    known_ratio: float  # share of words found in the German frequency list
    ok: bool
    reason: str = ""


def assess(text: str, *, confidence: float | None = None, min_confidence: float = 0.6,
           min_known: float = 0.6) -> Quality:
    words = [w for w in tokens(text) if len(w) >= 2 or w.lower() in {"a", "o"}]
    letters = sum(len(w) for w in tokens(text))
    if letters < SHORT_LETTERS or not words:
        return Quality(letters, len(words), 0.0, False, "too short")
    known = sum(1 for w in words if is_known(w))
    ratio = known / len(words)
    if letters < MIN_LETTERS or len(words) < MIN_WORDS:
        # A brief reply ("Wirklich?", "Ja, gerne!") is real dialogue, but a stray HUD label ("Menü") is not: with so
        # little text to go on every word must be German, it must end like a sentence and the reading be confident.
        if (ratio < 1.0 or not _SENTENCE_END.search(text.strip())
                or (confidence is not None and confidence < SHORT_CONFIDENCE)):
            return Quality(letters, len(words), ratio, False, "too short")
    # A line of one repeated glyph family ("Ill iiiii lil") is never dialogue.
    if sum(1 for c in text if c in "lIi1|!") > 0.6 * max(1, sum(1 for c in text if c.isalnum())):
        return Quality(letters, len(words), ratio, False, "glyph noise")
    if confidence is not None and confidence < min_confidence:
        return Quality(letters, len(words), ratio, False, "low OCR confidence")
    # Short lines may be mostly names; demand a lower bar when there is little evidence.
    need = min_known if len(words) >= 4 else min_known - 0.2
    if ratio < need:
        return Quality(letters, len(words), ratio, False, "not German")
    return Quality(letters, len(words), ratio, True)


def is_dialog(text: str, **kw) -> bool:
    return assess(text, **kw).ok
