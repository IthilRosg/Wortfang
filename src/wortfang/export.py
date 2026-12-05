"""Export to Anki (plan 3.4, bug B14): a real `.apkg` via genanki, and a tab-separated text file.

`.apkg` notes carry a stable GUID per lemma, so exporting again updates the cards instead of duplicating
them. The text file has no apostrophe tricks: tabs and line breaks inside a field become spaces, and a field
that a spreadsheet could read as a formula (starts with = + - @) gets a leading space.
"""
from __future__ import annotations

import contextlib
import csv
import html
import os
import re
from collections.abc import Sequence
from pathlib import Path

from .db import Entry
from .textutil import split_highlight

MODEL_ID = 1_729_405_113          # fixed forever: Anki matches notes by model + guid
DECK_ID_BASE = 1_729_405_200
FIELDS = ["Wort", "Lemma", "Artikel", "Uebersetzung", "Beispiel", "BeispielRU", "Quelle"]
HEADER = ["Wort", "Lemma", "Artikel", "Übersetzung", "Beispiel", "Beispiel (RU)", "Quelle", "Tags"]
_FORMULA = ("=", "+", "-", "@")
CSS = """.card{font-family:Segoe UI,Arial,sans-serif;font-size:22px;text-align:center;color:#222;background:#fff}
.lemma{font-size:30px;font-weight:600}.ru{color:#1a5fb4;margin-top:.4em}
.ex{font-size:17px;color:#444;margin-top:1em}.ex b{color:#c01c28}.src{font-size:12px;color:#999;margin-top:1em}"""


def tag(name: str) -> str:
    """Anki tags cannot contain spaces."""
    return re.sub(r"\s+", "_", name.strip()) or "Wortfang"


def _flat(text: str) -> str:
    return re.sub(r"[\t\r\n]+", " ", text).strip()


def safe_cell(text: str) -> str:
    text = _flat(text)
    return " " + text if text.startswith(_FORMULA) else text


def example_html(e: Entry) -> str:
    if not e.example_de:
        return ""
    return "".join(f"<b>{html.escape(p)}</b>" if hit else html.escape(p)
                   for p, hit in split_highlight(e.example_de, e.surface))


@contextlib.contextmanager
def _replacing(path: str | Path):
    """Yield a temporary sibling of `path`; it replaces `path` only after the write has succeeded."""
    dest = Path(path)
    tmp = dest.with_name(dest.name + ".part")
    try:
        yield tmp
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def write_text(entries: Sequence[Entry], path: str | Path) -> int:
    """Tab-separated UTF-8 file with Anki's `#` directives (column names are a directive, not a data row)."""
    with _replacing(path) as tmp:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write("#separator:tab\n#html:true\n#tags column:8\n#columns:" + "\t".join(HEADER) + "\n")
            w = csv.writer(f, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
            for e in entries:
                esc = lambda s: safe_cell(html.escape(s))      # the file says #html:true, so text must be escaped
                w.writerow([esc(e.title), esc(e.lemma), e.article, esc(e.ru), safe_cell(example_html(e)),
                            esc(e.example_ru), esc(e.game), safe_cell(tag(e.game)) if e.game else "Wortfang"])
    return len(entries)


def build_package(entries: Sequence[Entry], deck_name: str = "Wortfang"):
    import genanki
    model = genanki.Model(
        MODEL_ID, "Wortfang", fields=[{"name": n} for n in FIELDS], css=CSS,
        templates=[
            {"name": "DE → RU",
             "qfmt": '<div class="lemma">{{Wort}}</div><div class="ex">{{Beispiel}}</div>',
             "afmt": '{{FrontSide}}<hr id=answer><div class="ru">{{Uebersetzung}}</div>'
                     '<div class="ex">{{BeispielRU}}</div><div class="src">{{Quelle}}</div>'},
            {"name": "RU → DE",
             "qfmt": '<div class="ru">{{Uebersetzung}}</div>',
             "afmt": '{{FrontSide}}<hr id=answer><div class="lemma">{{Wort}}</div>'
                     '<div class="ex">{{Beispiel}}</div><div class="src">{{Quelle}}</div>'}])
    deck = genanki.Deck(DECK_ID_BASE + (sum(map(ord, deck_name)) % 100_000), deck_name)
    for e in entries:
        deck.add_note(genanki.Note(
            model=model, guid=genanki.guid_for("wortfang", e.lemma),
            fields=[html.escape(e.title), html.escape(e.lemma), e.article, html.escape(e.ru),
                    example_html(e), html.escape(e.example_ru), html.escape(e.game)],
            tags=["Wortfang"] + ([tag(e.game)] if e.game else [])))
    return genanki.Package(deck)


def write_apkg(entries: Sequence[Entry], path: str | Path, deck_name: str = "Wortfang") -> int:
    with _replacing(path) as tmp:
        build_package(entries, deck_name).write_to_file(str(tmp))
    return len(entries)
