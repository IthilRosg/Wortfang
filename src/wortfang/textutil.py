"""Text helpers: normalisation, tokenisation, OCR-confusion repair (plan 1.7)."""
from __future__ import annotations

import re
import unicodedata
from itertools import product

from wordfreq import zipf_frequency

TOKEN = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*", re.UNICODE)

# Glyphs OCR engines routinely swap in Latin text with this kind of font.
_I_LIKE = "lI1!|i"
_FOLD = str.maketrans({c: "i" for c in "lI1!|"} | {"0": "o"})


# Letters of other alphabets that OCR puts in for a German one ("Həx" for "Hex"); none of them occurs in German.
_NOT_GERMAN = str.maketrans({"ə": "e", "Ə": "E", "ı": "i", "İ": "I", "ĸ": "k", "ſ": "s"})


def clean(text: str) -> str:
    """NFKC, letters that are never German put right, glue words hyphenated across a line break, collapse whitespace."""
    text = unicodedata.normalize("NFKC", text).translate(_NOT_GERMAN)
    text = re.sub(r"(?<=\w)[-‐‑]\s*\n\s*(?=\w)", "", text)
    return re.sub(r"\s+", " ", text).strip()


def fold(text: str) -> str:
    """Comparison key that is blind to typical OCR confusions (l/I/1/!, rn/m, 0/O)."""
    text = unicodedata.normalize("NFKC", text).casefold().translate(_FOLD)
    text = text.replace("rn", "m")
    return " ".join(re.findall(r"[^\W_]+", text))


def key(text: str) -> str:
    """Strict normalised key (case and punctuation insensitive only)."""
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def tokens(text: str) -> list[str]:
    return TOKEN.findall(text)


def zipf(word: str) -> float:
    return zipf_frequency(word, "de")


def is_known(word: str) -> bool:
    """Real German word? The frequency list is polluted with OCR-like junk ("lch", "ee"),
    so short tokens need a much higher frequency to count."""
    n = len(word)
    return zipf(word) >= (4.0 if n <= 3 else 2.5 if n == 4 else 1.5)


def _variants(word: str, limit: int = 64):
    """Candidate re-readings of `word`: swap i-like glyphs, optionally drop a trailing one."""
    slots = [i for i, c in enumerate(word) if c in _I_LIKE][:5]
    seen = {word}
    for combo in product("ilI", repeat=len(slots)):
        chars = list(word)
        for pos, ch in zip(slots, combo):
            chars[pos] = ch
        cand = "".join(chars)
        if cand not in seen:
            seen.add(cand)
            yield cand
        if len(seen) > limit:
            break
    if len(word) > 3 and word[-1] in _I_LIKE:  # '!' read as a letter: "egall" -> "egal"
        yield word[:-1]
        for cand in list(_variants(word[:-1], limit // 2)):
            yield cand


def repair_word(word: str) -> str:
    """Fix an OCR-garbled word when a clearly better dictionary word exists."""
    if len(word) < 3 or is_known(word):
        return word
    best, best_score = word, zipf(word)
    for cand in _variants(word):
        score = zipf(cand)
        if score > best_score and is_known(cand):
            best, best_score = cand, score
    if best != word and word[:1].isupper() and not best[:1].isupper():
        best = best[:1].upper() + best[1:]
    return best


def split_glued(word: str) -> str:
    """'derStadt' -> 'der Stadt': OCR lost the space before a capital. Only when the whole token is not a
    word and both halves are ('McDonald', 'iPhone', 'YouTube' stay untouched)."""
    if len(word) < 5 or is_known(word):
        return word
    for i in range(2, len(word) - 2):
        left, right = word[:i], word[i:]
        if left.islower() and right[0].isupper() and is_known(left) and is_known(right):
            return f"{left} {right}"
    return word


def repair_text(text: str) -> str:
    """Apply `repair_word` and `split_glued` to each token, keeping everything else intact."""
    return TOKEN.sub(lambda m: split_glued(repair_word(m.group(0))), text)


def split_highlight(text: str, word: str) -> list[tuple[str, bool]]:
    """Cut `text` into (piece, is_the_word) so the UI/export can emphasise `word` (whole-word, case-insensitive).

    All occurrences are marked; when the word is absent the text comes back as one plain piece.
    """
    if not word.strip() or not text:
        return [(text, False)] if text else []
    pattern = re.compile(rf"(?<![^\W\d_]){re.escape(word.strip())}(?![^\W\d_])", re.IGNORECASE)
    out, pos = [], 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m.group(0), True))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], False))
    return out or [(text, False)]
