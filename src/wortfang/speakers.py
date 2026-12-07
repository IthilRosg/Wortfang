"""Put the name plate right with the names the notebook already knows.

OCR reads a name plate now whole, now garbled, now not as a plate at all (live, 16:9: "Elsasani G Ups, ..." recorded
without a speaker, the name being the first word of the text). The cast of a game is small and the notebook has seen
it, so a reading is compared with that cast instead of being taken as it is.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from difflib import SequenceMatcher

SNAP = 0.8            # how alike a garbled plate must be to a known name to be taken for it
MIN_NAME = 4          # shorter names ("Ed", "Zoe") are too easily met inside a word to be told from noise


def plausible_name(name: str) -> bool:
    """A name plate is one to three words that all begin with a capital ("Mobai", "Frau Müller"). "Auf zum
    Galaktischen" is the end of a sentence that ran into the plate: kept in the cast it would be guarded as a name by
    the translator and spoil every line it occurs in (live: "Auf zum Galaktischen Базар")."""
    words = name.split()
    return 1 <= len(words) <= 3 and all(w[:1].isupper() for w in words) and not re.search(r"[.!?…,;:]", name)


def nearest(word: str, known: Iterable[str]) -> str | None:
    """The known name `word` is a misreading of, if there is exactly one such."""
    w = word.casefold()
    best: list[str] = []
    for name in known:
        if len(name) < MIN_NAME or len(w) < MIN_NAME:
            continue
        if SequenceMatcher(None, w, name.casefold(), autojunk=False).ratio() >= SNAP:
            best.append(name)
    return best[0] if len(set(best)) == 1 else None


def snap_speaker(speaker: str, text: str, known: Iterable[str]) -> tuple[str, str]:
    """(speaker, text) put right.

    * a plate read a little wrong ("Elsasanl") becomes the known name it resembles;
    * no plate, but the text begins with a known name and then a capital ("Elsasani G Ups, ..."): the plate ran into
      the text. It is split off, with the stray letter OCR made of the plate's corner.
    The text is left alone otherwise: a name followed by a comma is somebody being addressed, not the one speaking."""
    names = [n for n in dict.fromkeys(known) if n and plausible_name(n)]
    if speaker and not plausible_name(speaker):
        return "", f"{speaker} {text}".strip()      # no name plate after all: the first line of the speech
    if speaker:
        if speaker in names:
            return speaker, text
        return (nearest(speaker, names) or speaker), text
    for name in sorted(names, key=len, reverse=True):
        if len(name) < MIN_NAME:
            continue
        m = re.match(rf"{re.escape(name)}\s+(?=[A-ZÄÖÜ])", text)
        if m is None:
            continue
        rest = text[m.end():]
        rest = re.sub(r"^[A-ZÄÖÜ]\s+(?=[A-ZÄÖÜ])", "", rest)       # the lone letter: "G Ups" -> "Ups"
        if rest:
            return name, rest
    return speaker, text
