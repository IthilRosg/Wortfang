"""Make a dialogue line easier for the translator, and put right what it reliably gets wrong.

Measured on live Petit Planet lines (see PLAN §7): the model turns "IthilRosg" into "ИтильРосг"/"ИтхильРосг"
(three spellings in one conversation), reads "H... Hallo" as "Х... Привет", and calls a Werkbank a "рабочий стол".
So, around the translator and not inside it (it works the same for the local model and for DeepL):

* a stutter ("H... Hallo", "We... Wenn") is cut from the text the translator sees;
* names (the speakers the notebook has seen, a name with a capital inside like "IthilRosg", and the ones the
  caller passes in) are swapped for common first names the model translates cleanly, and the original spelling is
  put back afterwards, so a name stays one string the player can recognise in the game;
* a small glossary swaps a few known wrong renderings for the game's own term.

Nothing here touches the stored German text.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from .textutil import is_known

# "H... Hallo", "We… Wenn", "I... Ich": a fragment of 1-3 letters, an ellipsis, then a word that starts with it.
_STUTTER = re.compile(r"\b([A-Za-zÄÖÜäöüß]{1,3})(?:\s?\.{2,}|\s?…)\s*(?=\1\w)", re.IGNORECASE)
# a capital in the middle of a word is never German ("IthilRosg"); hyphenated compounds keep theirs after the hyphen
_CAMEL = re.compile(r"\b[A-ZÄÖÜ][a-zäöüß]+[A-ZÄÖÜ][A-Za-zÄÖÜäöüß]*\b")

# (Latin stand-in, its Russian stem as the model writes it). Distinct, short, common, no gender-neutral surprises.
_STAND_INS = (("Anna", "Анн"), ("Boris", "Борис"), ("Viktor", "Виктор"), ("Nina", "Нин"), ("Oleg", "Олег"),
              )
_ENDING = r"(?:а|ы|е|у|ой|ою|ом|ем|и)?(?!\w)"       # the case endings of the stand-ins; no other word may match

# German term -> [(wrong Russian, right Russian)], one pair per case. Only for terms the model gets wrong every time.
GLOSSARY: dict[str, tuple[tuple[str, str], ...]] = {
    "werkbank": (("рабочий стол", "верстак"), ("рабочего стола", "верстака"), ("рабочему столу", "верстаку"),
                 ("рабочем столе", "верстаке"), ("рабочим столом", "верстаком"), ("рабочие столы", "верстаки")),
}


def collapse_stutter(text: str) -> str:
    """Drop the stuttered fragment: 'Ui! H... Hallo, X.' -> 'Ui! Hallo, X.' Only when the next word really starts with it."""
    return _STUTTER.sub("", text)


def find_names(text: str, known: Iterable[str] = ()) -> list[str]:
    """Names to protect in `text`: the known ones that occur as whole words, plus words with a capital inside."""
    found: list[str] = []
    for name in sorted({n for n in known if n}, key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            found.append(name)
    for m in _CAMEL.finditer(text):
        if m.group(0) not in found:
            found.append(m.group(0))
    return found


def protect(text: str, names: list[str]) -> tuple[str, dict[str, str]]:
    """Swap each name for a stand-in. Returns the new text and {Russian stem of the stand-in: original name}."""
    back: dict[str, str] = {}
    for name, (stand, stem) in zip(names, _STAND_INS):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", stand, text)
        back[stem] = name
    return text, back


def restore(ru: str, back: dict[str, str]) -> str:
    """Put the names back where the stand-ins came out (in any case ending the model gave them)."""
    for stem, name in back.items():
        ru = re.sub(rf"(?<!\w){stem}{_ENDING}", name, ru)
    return ru


def apply_glossary(de: str, ru: str) -> str:
    low = de.casefold()
    for term, pairs in GLOSSARY.items():
        if term in low:
            for wrong, right in pairs:
                ru = re.sub(wrong, right, ru, flags=re.IGNORECASE)
    return ru


_UNK = re.compile(r"(\s)?⁇(\s)?")      # the model's "unknown symbol": in the middle of a sentence it stands for a dash
_LATIN = re.compile(r"[A-Za-zÄÖÜäöüß]+")
_CLAUSES = re.compile(r"(?<=[.!?…,;:])\s+")


def tidy(ru: str) -> str:
    """The target vocabulary has no long dash: the model writes "⁇" (and sometimes a doubled space) for it."""
    ru = _UNK.sub(lambda m: " — " if m.group(1) and m.group(2) else (m.group(1) or ""), ru)
    return re.sub(r"(?<=\S) {2,}", " ", ru)


def left_over(de: str, ru: str, names: Iterable[str] = ()) -> bool:
    """True when the translation still holds German: two or more words of the source, real German words, standing
    in the Russian as they are ("Auf zum Galaktischen Базар"). Names and loan words stay Latin on purpose."""
    skip = {w.casefold() for n in names for w in n.split()}
    source = {w.casefold() for w in _LATIN.findall(de)}
    stayed = [w for w in _LATIN.findall(ru) if w.casefold() in source and w.casefold() not in skip and is_known(w)]
    return len(stayed) >= 2


def _once(translator, text: str, names: Iterable[str]) -> str:
    text = collapse_stutter(text)
    mine = find_names(text, names)[:len(_STAND_INS)]
    text, back = protect(text, mine)
    return tidy(restore(translator.translate(text), back))


def translate_line(translator, line: str, names: Iterable[str] = ()) -> str:
    """`translator.translate(line)` with the clean-up above around it. A reading that still has German in it is
    translated again in pieces (the model leaves a whole phrase alone now and then, and does better on the parts)."""
    ru = _once(translator, line, names)
    if left_over(line, ru, names):
        pieces = [p for p in _CLAUSES.split(line) if p]
        if len(pieces) > 1:
            again = " ".join(_once(translator, p, names) for p in pieces)
            if not left_over(line, again, names):
                ru = again
    return apply_glossary(line, ru)
