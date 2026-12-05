"""German->Russian dictionary (plan 1.4): lemma, part of speech, gender, Russian meanings.

Source: FreeDict/WikDict deu-rus (TEI, CC-BY-SA 4.0, see THIRD_PARTY.txt). The TEI file is imported
once into a small SQLite file (`build`); the program only ever opens that file read-only.

For nouns the dictionary lacks, `guess_gender` offers a flagged guess: first by the last part of a
compound ("Obstkorb" -> "Korb" -> der), then by suffix rules ("-ung" -> die). A guess is never
presented as fact: `Entry.gender_source` says where the value came from.
"""
from __future__ import annotations

import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

_TEI = "{http://www.tei-c.org/ns/1.0}"
_GENDER = {"masc": "m", "fem": "f", "neut": "n"}
ARTICLE = {"m": "der", "f": "die", "n": "das"}
_SCHEMA = """
CREATE TABLE entries(
  id INTEGER PRIMARY KEY, headword TEXT NOT NULL, pos TEXT NOT NULL DEFAULT '',
  gender TEXT NOT NULL DEFAULT '', ru TEXT NOT NULL);
CREATE INDEX entries_head ON entries(headword);
CREATE INDEX entries_fold ON entries(lower(headword));
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# Suffix -> gender. Only (nearly) exceptionless endings; each is a guess, not a fact.
_SUFFIX_GENDER = (
    ("ung", "f"), ("heit", "f"), ("keit", "f"), ("schaft", "f"), ("tion", "f"), ("tät", "f"),
    ("ie", "f"), ("ik", "f"), ("ur", "f"), ("ei", "f"),
    ("chen", "n"), ("lein", "n"), ("ment", "n"), ("tum", "n"),
    ("ismus", "m"), ("ling", "m"), ("ig", "m"),
)
_MAX_MEANINGS = 4


@dataclass(frozen=True)
class Entry:
    headword: str
    pos: str            # 'n' | 'v' | 'adj' | ... as in FreeDict
    gender: str         # 'm' | 'f' | 'n' | ''
    ru: str             # meanings joined by "; "
    gender_source: str = "dictionary"   # 'dictionary' | 'compound' | 'suffix' | ''

    @property
    def article(self) -> str:
        return ARTICLE.get(self.gender, "")


def _parse(path: Path):
    for _, el in ET.iterparse(str(path)):
        if el.tag != _TEI + "entry":
            continue
        orth = el.findtext(f"{_TEI}form/{_TEI}orth")
        if orth:
            pos = el.findtext(f"{_TEI}gramGrp/{_TEI}pos") or ""
            gen = _GENDER.get(el.findtext(f"{_TEI}gramGrp/{_TEI}gen") or "", "")
            meanings: list[str] = []
            for q in el.iterfind(f".//{_TEI}cit/{_TEI}quote"):
                text = (q.text or "").replace("́", "").strip()   # drop stress marks
                if text and text not in meanings:
                    meanings.append(text)
            if meanings:
                yield orth.strip(), pos, gen, "; ".join(meanings[:_MAX_MEANINGS])
        el.clear()


def build(tei_path: str | Path, out_path: str | Path) -> int:
    """Import a FreeDict TEI file into a fresh SQLite dictionary. Returns the number of entries."""
    tei_path, out_path = Path(tei_path), Path(out_path)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(str(tmp))
    try:
        for stmt in _SCHEMA.split(";"):
            if stmt.strip():
                db.execute(stmt)
        db.executemany("INSERT INTO entries(headword,pos,gender,ru) VALUES(?,?,?,?)", _parse(tei_path))
        n = db.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        db.execute("INSERT INTO meta VALUES('source', ?)", (tei_path.name,))
        db.commit()
    finally:
        db.close()
    out_path.unlink(missing_ok=True)
    tmp.replace(out_path)
    return n


class Dictionary:
    def __init__(self, path: str | Path):
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"dictionary not found: {path} (build it with tools/build_dictionary.py)")
        # as_uri() escapes '#', '%', '?' and spaces; a raw path would open another file or none at all
        self.db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)

    def close(self) -> None:
        self.db.close()

    def _rows(self, word: str, exact: bool):
        sql = "SELECT headword,pos,gender,ru FROM entries WHERE " + ("headword=?" if exact else "lower(headword)=?")
        return self.db.execute(sql + " ORDER BY id", (word if exact else word.casefold(),)).fetchall()

    def lookup(self, lemma: str) -> Entry | None:
        """Best entry for a lemma. A capitalised lemma is a noun and must match case exactly
        ("Essen" the noun is not "essen" the verb); a lowercase one falls back to any case."""
        lemma = lemma.strip()
        rows = self._rows(lemma, True)
        if not rows and not lemma[:1].isupper():
            rows = self._rows(lemma, False)
        if not rows:
            return None
        # Prefer a row that knows its gender (nouns), then the first one.
        head, pos, gen, ru = next((r for r in rows if r[2]), rows[0])
        merged = "; ".join(dict.fromkeys(m for r in rows if r[1] == pos for m in r[3].split("; ")))
        return Entry(head, pos, gen, merged or ru, "dictionary" if gen else "")

    def guess_gender(self, noun: str) -> tuple[str, str]:
        """(gender, source) for a noun missing from the dictionary, or ('', '')."""
        noun = noun.strip()
        low = noun.casefold()
        # Compound: the last component decides the gender. Longest known tail first.
        for i in range(1, len(low) - 3):
            tail = low[i:]
            if len(tail) < 4:
                break
            for row in self.db.execute(
                    "SELECT gender FROM entries WHERE pos='n' AND gender!='' AND lower(headword)=? "
                    "AND headword GLOB '[A-ZÄÖÜ]*'", (tail,)):
                return row[0], "compound"
        for suffix, gender in _SUFFIX_GENDER:
            if low.endswith(suffix) and len(low) > len(suffix) + 2:
                return gender, "suffix"
        return "", ""

    def resolve(self, lemma: str) -> Entry | None:
        """Dictionary entry, or for an unknown capitalised word a gender-only guess."""
        entry = self.lookup(lemma)
        if entry or not lemma[:1].isupper():
            return entry
        gender, source = self.guess_gender(lemma)
        return Entry(lemma, "n", gender, "", source) if gender else None
