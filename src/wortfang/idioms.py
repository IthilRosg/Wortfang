"""Seed list of fixed expressions. Matching is by lemmas in one sentence (see analyze.py).

`parts` are casefolded lemmas that must all appear within a short window; the order
does not matter because German verb position moves around. Extend freely; this is data.
"""
from __future__ import annotations

from typing import NamedTuple


class Idiom(NamedTuple):
    parts: tuple[str, ...]
    display: str
    ru: str = ""


IDIOMS: tuple[Idiom, ...] = (
    Idiom(("ausschau", "halten"), "Ausschau halten", "высматривать, следить за появлением"),
    Idiom(("durch", "gegend", "düsen"), "durch die Gegend düsen", "носиться по округе"),
    Idiom(("was", "los", "sein"), "Was ist los?", "Что происходит? / В чём дело?"),
    Idiom(("sich", "sorgen", "machen"), "sich Sorgen machen", "беспокоиться"),
    Idiom(("bescheid", "sagen"), "Bescheid sagen", "сообщить, дать знать"),
    Idiom(("zu", "ende", "gehen"), "zu Ende gehen", "подходить к концу"),
    Idiom(("in", "ordnung", "sein"), "in Ordnung sein", "быть в порядке"),
    Idiom(("spaß", "machen"), "Spaß machen", "доставлять удовольствие"),
    Idiom(("lust", "haben"), "Lust haben", "иметь желание"),
    Idiom(("zeit", "nehmen"), "sich Zeit nehmen", "не торопиться, найти время"),
)
