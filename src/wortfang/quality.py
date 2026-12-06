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


SHORT_LETTERS_PLATED = 2   # under a name plate even "Ja." / "Hm?" is a line (the plate says it is a speech bubble)
# What the characters say besides words: not in the frequency list (or too rare for a 2-3 letter token), still German.
INTERJECTIONS = frozenset({"ui", "oh", "ah", "hm", "hmm", "mhm", "hoho", "hihi", "haha", "hehe", "na", "ach", "ups",
                           "aha", "huch", "puh", "pfui", "juhu", "tja", "äh", "öh", "uff", "hey", "hach", "oje",
                           "ohje", "wow", "pst", "hui", "ei", "nanu"})


def _is_name(word: str, names: frozenset[str] | set[str]) -> bool:
    """A character's name, or a made-up one with a capital inside ("IthilRosg"): it says nothing about the language."""
    return word.casefold() in names or (len(word) > 3 and word[1:] != word[1:].lower() and word[1:] != word[1:].upper())


_VOWELS = "aeiouäöüyAEIOUÄÖÜY"


def _wordlike(word: str) -> bool:
    """Could be a German word the frequency list lacks (a compound like "Standspiegel"): long enough, with the
    vowels of a word and no long run of consonants."""
    if len(word) < 5:
        return False
    if sum(c in _VOWELS for c in word) < 0.25 * len(word):
        return False
    run = 0
    for c in word:
        run = 0 if c in _VOWELS else run + 1
        if run > 5:
            return False
    return True


def _is_german(word: str) -> bool:
    return word.casefold() in INTERJECTIONS or is_known(word)


def assess(text: str, *, confidence: float | None = None, min_confidence: float = 0.6,
           min_known: float = 0.6, names: set[str] | frozenset[str] = frozenset(), plated: bool = False,
           choice: bool = False) -> Quality:
    """`names`: known speakers (any case); `plated`: the line stands under a name plate; `choice`: one answer button
    (it has been found by its dark plate already, so a lone noun like "Standspiegel" is a real answer)."""
    folded = {n.casefold() for n in names}
    words = [w for w in tokens(text) if len(w) >= 2 or w.lower() in {"a", "o"}]
    letters = sum(len(w) for w in tokens(text))
    floor = SHORT_LETTERS_PLATED if (plated or choice) else SHORT_LETTERS
    if letters < floor or not words:
        return Quality(letters, len(words), 0.0, False, "too short")
    judged = [w for w in words if not _is_name(w, folded)]
    known = sum(1 for w in judged if _is_german(w))
    ratio = known / len(judged) if judged else 0.0
    if choice and (letters < MIN_LETTERS or len(words) < MIN_WORDS):
        if not all(_is_german(w) or _wordlike(w) for w in judged):      # "Xqzkw" is no answer
            return Quality(letters, len(words), ratio, False, "not German")
        if confidence is not None and confidence < SHORT_CONFIDENCE:
            return Quality(letters, len(words), ratio, False, "too short")
        if sum(1 for c in text if c in "lIi1|!") > 0.6 * max(1, sum(1 for c in text if c.isalnum())):
            return Quality(letters, len(words), ratio, False, "glyph noise")
        return Quality(letters, len(words), ratio, True)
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
