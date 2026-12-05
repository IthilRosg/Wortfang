"""Turn a dialogue line into vocabulary candidates (plan 1.1-1.3, bug B3).

No hard-coded phrases: lemmas come from simplemma, separable verbs are found by a
general rule (finite verb + clause-final particle whose joined form is a real word),
idioms come from the data list in `idioms.py`, and filtering is by word frequency,
speaker name and the user's "already known" set.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import simplemma

from .idioms import IDIOMS
from .textutil import TOKEN, tokens, zipf

# Particles that detach from a verb and end up at the end of a main clause.
# "zu" is deliberately absent (infinitive marker -> false positives).
PARTICLES = frozenset("""ab an auf aus bei ein fest fort her hin los mit nach vor weg weiter zurück zusammen
heraus hinaus herein hinein herum hinunter herunter herauf hinauf hinzu um vorbei dabei dazu danach
empor entgegen nieder voran voraus vorüber wieder""".split())
# Unambiguous directional particles: accept the joined verb even if it is rare ("herumdüsen").
STRONG = frozenset("herum heraus hinaus herein hinein herunter hinunter herauf hinauf zurück zusammen "
                   "weiter vorbei hinzu".split())
AUXILIARY = frozenset("sein haben werden können müssen sollen wollen dürfen mögen".split())

# Punctuation and coordinating conjunctions both end a clause for particle placement.
CLAUSE_END = re.compile(r"[.!?;:…]|,(?=\s)|\s(?:und|oder|aber|denn|sondern)\s", re.IGNORECASE)


@dataclass(frozen=True)
class Candidate:
    lemma: str            # key in the dictionary ("Ausschau halten", "Gefahr", "anfangen")
    display: str          # what the learner sees
    kind: str             # 'word' | 'verb' | 'phrase'
    surface: str          # as it appeared in the dialogue
    zipf: float
    hint_ru: str = ""     # curated translation, if the idiom list has one


@dataclass
class Analysis:
    candidates: list[Candidate] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)  # surface -> reason


def lemma_of(word: str) -> str:
    low = word.casefold()
    lem = simplemma.lemmatize(word, lang="de")
    # simplemma lowercases nouns it does not know; keep the written case for nouns it does.
    if lem.casefold() == low and word[:1].isupper():
        return word
    return lem


def _is_infinitive(lem: str) -> bool:
    return lem.endswith(("en", "ern", "eln")) and len(lem) > 4


def _clauses(text: str) -> list[list[str]]:
    parts, last = [], 0
    for m in CLAUSE_END.finditer(text):
        parts.append(text[last:m.start()])
        last = m.end()
    parts.append(text[last:])
    return [tokens(p) for p in parts if tokens(p)]


def _separable(clause: list[str]) -> list[tuple[int, int, str, str]]:
    """Return (verb_index, particle_index, joined, surface) found in one clause."""
    out = []
    if len(clause) < 2:
        return out
    last = clause[-1].casefold()
    if last not in PARTICLES:
        return out
    pi = len(clause) - 1
    for vi in range(pi):
        word = clause[vi]
        if word[:1].isupper() and vi > 0:   # nouns are not finite verbs
            continue
        lem = simplemma.lemmatize(word.casefold(), lang="de")
        if lem in AUXILIARY or not _is_infinitive(lem):
            continue
        joined = last + lem
        score = zipf(joined)
        if score >= 2.5 or (last in STRONG and zipf(lem) >= 2.0):
            out.append((vi, pi, joined, f"{word} … {clause[pi]}"))
            break
    return out


def _idioms(lemmas: list[str], window: int = 10):
    low = [l.casefold() for l in lemmas]
    for entry in IDIOMS:
        pos = []
        for part in entry.parts:
            try:
                pos.append(low.index(part))
            except ValueError:
                break
        else:
            if max(pos) - min(pos) <= window:
                yield entry


def analyze(text: str, *, speaker: str | None = None, known: frozenset[str] | set[str] = frozenset(),
            names: frozenset[str] | set[str] = frozenset(), max_zipf: float = 5.0, min_zipf: float = 1.5,
            min_len: int = 4, limit: int = 9) -> Analysis:
    """Pick the words and phrases worth learning from one dialogue line."""
    res = Analysis()
    skip_names = {n.casefold() for n in names}
    if speaker:
        skip_names.add(speaker.casefold())
    known_cf = {k.casefold() for k in known}

    used: set[str] = set()   # casefolded tokens already covered by a phrase
    phrases: list[Candidate] = []

    for clause in _clauses(text):
        for vi, pi, joined, surface in _separable(clause):
            if joined.casefold() in known_cf:
                continue
            phrases.append(Candidate(joined, joined, "verb", surface, zipf(joined)))
            used.update({clause[vi].casefold(), clause[pi].casefold()})

    all_tokens = tokens(text)
    lemmas = [lemma_of(t) for t in all_tokens]
    for entry in _idioms(lemmas):
        if entry.display.casefold() in known_cf:
            continue
        phrases.append(Candidate(entry.display, entry.display, "phrase",
                                 " … ".join(entry.parts), 0.0, entry.ru))
        for tok, lem in zip(all_tokens, lemmas):
            if lem.casefold() in entry.parts:
                used.add(tok.casefold())

    words: list[Candidate] = []
    seen: set[str] = set()
    for tok, lem in zip(all_tokens, lemmas):
        low = tok.casefold()
        if low in used:
            continue
        reason = None
        if len(tok) < min_len:
            reason = "short"
        elif low in skip_names or lem.casefold() in skip_names:
            reason = "name"
        elif lem.casefold() in known_cf or low in known_cf:
            reason = "known"
        else:
            score = max(zipf(tok), zipf(lem))
            if score > max_zipf:
                reason = "too common"
            elif score < min_zipf:
                reason = "unknown (name or OCR noise)"
        if reason:
            res.skipped[tok] = reason
            continue
        if lem.casefold() in seen:
            continue
        seen.add(lem.casefold())
        words.append(Candidate(lem, lem, "word", tok, max(zipf(tok), zipf(lem))))

    # Rarer words first: they are the ones the learner is least likely to know.
    words.sort(key=lambda c: c.zipf)
    res.candidates = (phrases + words)[:limit]
    return res
