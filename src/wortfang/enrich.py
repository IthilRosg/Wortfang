"""Fill in Russian meaning and gender for analyzer candidates (plan 1.4).

Order for each candidate: curated idiom hint -> dictionary -> machine translation of the word.
A machine translation is marked with `auto=True` so the UI can show it as "unverified".
"""
from __future__ import annotations

from dataclasses import dataclass

from .analyze import Candidate
from .dictionary import Dictionary
from .translate import Translator


@dataclass(frozen=True)
class Enriched:
    candidate: Candidate
    ru: str
    gender: str = ""          # 'm' | 'f' | 'n' | ''
    gender_guess: bool = False
    auto: bool = False        # True when `ru` came from machine translation


def enrich(cand: Candidate, dictionary: Dictionary | None, translator: Translator | None) -> Enriched:
    if cand.hint_ru:
        return Enriched(cand, cand.hint_ru)
    entry = dictionary.resolve(cand.lemma) if dictionary and cand.kind == "word" else None
    if entry is None and dictionary and cand.kind == "verb":
        entry = dictionary.lookup(cand.lemma)
    gender = entry.gender if entry else ""
    guess = bool(entry and entry.gender_source in ("compound", "suffix"))
    if entry and entry.ru:
        return Enriched(cand, entry.ru, gender, guess)
    # A separable verb the dictionary lacks ("herumdüsen") is mistranslated out of context
    # ("сопла вокруг"): better an empty meaning the learner can fill in than a wrong one.
    if translator is not None and cand.kind != "verb":
        try:
            return Enriched(cand, translator.translate_word(cand.display), gender, guess, auto=True)
        except Exception:      # model missing / network down: keep the word without a meaning
            pass
    return Enriched(cand, "", gender, guess)
