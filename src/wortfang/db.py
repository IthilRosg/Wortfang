"""SQLite storage v2 with migrations (plan 1.8, bugs B4, B12, B13).

One `Notebook` object = one connection; use one per thread (WAL lets them coexist).
Schema versioning is `PRAGMA user_version`; v0.1 databases (user_version 0 with
`dialogs(norm,de,ru,seen)` + `vocab`) are migrated in place. v3 adds `lemmas.ru_auto`
(1 = the meaning is a machine translation, not from the dictionary) and `gender_guess`.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path

from .dedupe import grows, related
from .textutil import key

SCHEMA_VERSION = 3


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


_V2 = """
CREATE TABLE games(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE dialogs(
  id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL REFERENCES games(id),
  norm TEXT NOT NULL, de TEXT NOT NULL, ru TEXT NOT NULL DEFAULT '',
  speaker TEXT NOT NULL DEFAULT '',
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, times_seen INTEGER NOT NULL DEFAULT 1,
  UNIQUE(game_id, norm));
CREATE TABLE lemmas(
  id INTEGER PRIMARY KEY, lemma TEXT NOT NULL UNIQUE, display TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'word', gender TEXT NOT NULL DEFAULT '',
  ru TEXT NOT NULL DEFAULT '', ru_manual INTEGER NOT NULL DEFAULT 0,
  known INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
CREATE TABLE occurrences(
  id INTEGER PRIMARY KEY, lemma_id INTEGER NOT NULL REFERENCES lemmas(id) ON DELETE CASCADE,
  dialog_id INTEGER NOT NULL REFERENCES dialogs(id) ON DELETE CASCADE,
  surface TEXT NOT NULL, seen TEXT NOT NULL, UNIQUE(lemma_id, dialog_id));
CREATE TABLE cards(
  lemma_id INTEGER PRIMARY KEY REFERENCES lemmas(id) ON DELETE CASCADE,
  due TEXT, interval_days REAL NOT NULL DEFAULT 0, ease REAL NOT NULL DEFAULT 2.5,
  reps INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0);
CREATE INDEX occurrences_dialog ON occurrences(dialog_id);
CREATE INDEX dialogs_norm_len ON dialogs(game_id, length(norm));
"""


def _create_v2(db: sqlite3.Connection) -> None:
    for stmt in _V2.split(";"):
        if stmt.strip():
            db.execute(stmt)


def _columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in db.execute(f"PRAGMA table_info({table})")}


def _migrate_v0(db: sqlite3.Connection, legacy_game: str) -> None:
    """Fresh file, or a v0.1 file (tables without versioning) -> v2."""
    legacy = "norm" in _columns(db, "dialogs") and "game_id" not in _columns(db, "dialogs")
    if legacy:
        db.execute("ALTER TABLE dialogs RENAME TO legacy_dialogs")
        db.execute("ALTER TABLE vocab RENAME TO legacy_vocab")
    _create_v2(db)
    if not legacy:
        return
    game = db.execute("INSERT INTO games(name) VALUES(?)", (legacy_game,)).lastrowid
    old_ids = {}
    for oid, norm, de, ru, seen in db.execute("SELECT id,norm,de,ru,seen FROM legacy_dialogs ORDER BY id").fetchall():
        old_ids[oid] = db.execute(
            "INSERT OR IGNORE INTO dialogs(game_id,norm,de,ru,first_seen,last_seen) VALUES(?,?,?,?,?,?)",
            (game, norm, de, ru, seen, seen)).lastrowid or db.execute(
            "SELECT id FROM dialogs WHERE game_id=? AND norm=?", (game, norm)).fetchone()[0]
    for norm, de, ru, dialog_id in db.execute("SELECT norm,de,ru,dialog_id FROM legacy_vocab").fetchall():
        seen = db.execute("SELECT first_seen FROM dialogs WHERE id=?", (old_ids[dialog_id],)).fetchone()[0]
        db.execute("INSERT OR IGNORE INTO lemmas(lemma,display,ru,created) VALUES(?,?,?,?)", (norm, de, ru, seen))
        lid = db.execute("SELECT id FROM lemmas WHERE lemma=?", (norm,)).fetchone()[0]
        db.execute("INSERT OR IGNORE INTO occurrences(lemma_id,dialog_id,surface,seen) VALUES(?,?,?,?)",
                   (lid, old_ids[dialog_id], de, seen))
    db.execute("DROP TABLE legacy_vocab")
    db.execute("DROP TABLE legacy_dialogs")


class Notebook:
    def __init__(self, path: str | Path, *, now: Callable[[], str] = _now, legacy_game: str = "Heartopia"):
        self.now = now
        self.db = sqlite3.connect(str(path), timeout=10)
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.execute("PRAGMA foreign_keys=ON")
        if str(path) != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")
        self._migrate(legacy_game)

    def _migrate(self, legacy_game: str) -> None:
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(f"database is newer (v{version}) than this program (v{SCHEMA_VERSION})")
        if version == SCHEMA_VERSION:
            return
        self.db.execute("PRAGMA foreign_keys=OFF")
        try:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                if version < 2:
                    _migrate_v0(self.db, legacy_game)
                if version < 3:
                    self.db.execute("ALTER TABLE lemmas ADD COLUMN ru_auto INTEGER NOT NULL DEFAULT 0")
                    self.db.execute("ALTER TABLE lemmas ADD COLUMN gender_guess INTEGER NOT NULL DEFAULT 0")
                self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
        finally:
            self.db.execute("PRAGMA foreign_keys=ON")

    def close(self) -> None:
        self.db.close()

    # --- games / dialogs -------------------------------------------------
    def game_id(self, name: str) -> int:
        self.db.execute("INSERT OR IGNORE INTO games(name) VALUES(?)", (name,))
        return self.db.execute("SELECT id FROM games WHERE name=?", (name,)).fetchone()[0]

    def find_dialog(self, game: str, de: str) -> int | None:
        """Id of a stored dialogue that is the same line as `de` (exact key, then fuzzy)."""
        gid, norm = self.game_id(game), key(de)
        row = self.db.execute("SELECT id FROM dialogs WHERE game_id=? AND norm=?", (gid, norm)).fetchone()
        if row:
            return row[0]
        span = max(6, len(norm) // 4)
        # Similar length, or one text is the start of the other (a line caught half-typed).
        for did, old in self.db.execute(
                "SELECT id, de FROM dialogs WHERE game_id=? AND (ABS(length(norm)-?)<=? "
                "OR (length(norm)>=15 AND ? LIKE norm || '%') OR (?>=15 AND norm LIKE ? || '%')) "
                "ORDER BY id DESC LIMIT 300",
                (gid, len(norm), span, norm, len(norm), norm)):
            if related(old, de):
                return did
        return None

    def _complete(self, did: int, de: str, ru: str, speaker: str) -> None:
        """A line first caught half-typed is replaced by its full text when that is seen later."""
        old, = self.db.execute("SELECT de FROM dialogs WHERE id=?", (did,)).fetchone()
        if not grows(old, de):
            return
        gid = self.db.execute("SELECT game_id FROM dialogs WHERE id=?", (did,)).fetchone()[0]
        if self.db.execute("SELECT 1 FROM dialogs WHERE game_id=? AND norm=? AND id<>?", (gid, key(de), did)).fetchone():
            return
        self.db.execute("UPDATE dialogs SET norm=?, de=?, ru=CASE WHEN ?<>'' THEN ? ELSE ru END, "
                        "speaker=CASE WHEN speaker='' THEN ? ELSE speaker END WHERE id=?",
                        (key(de), de, ru, ru, speaker, did))

    def add_dialog(self, game: str, de: str, ru: str, entries: Iterable[tuple], speaker: str = "") -> tuple[int, bool]:
        """Store a dialogue line and its vocabulary.

        `entries` are (candidate, ru[, gender[, auto[, gender_guess]]]) tuples; `candidate` needs
        .lemma .display .kind .surface. `auto` marks a machine-translated meaning.
        Returns (dialog_id, is_new). A repeat bumps the counter and only adds missing links.
        """
        ts = self.now()
        with self.db:
            did = self.find_dialog(game, de)
            is_new = did is None
            if is_new:
                did = self.db.execute(
                    "INSERT INTO dialogs(game_id,norm,de,ru,speaker,first_seen,last_seen) VALUES(?,?,?,?,?,?,?)",
                    (self.game_id(game), key(de), de, ru, speaker, ts, ts)).lastrowid
            else:
                self.db.execute("UPDATE dialogs SET times_seen=times_seen+1, last_seen=? WHERE id=?", (ts, did))
                self._complete(did, de, ru, speaker)
            for cand, cand_ru, *extra in entries:
                gender, auto, guess = (extra + ["", False, False])[:3]
                self.db.execute(
                    "INSERT OR IGNORE INTO lemmas(lemma,display,kind,ru,created) VALUES(?,?,?,?,?)",
                    (cand.lemma, cand.display, cand.kind, "", ts))
                lid = self.db.execute("SELECT id FROM lemmas WHERE lemma=?", (cand.lemma,)).fetchone()[0]
                # Fill an empty translation, but never overwrite one (esp. a manual edit).
                self.db.execute("UPDATE lemmas SET ru=?, ru_auto=? WHERE id=? AND ru='' AND ru_manual=0",
                                (cand_ru, int(bool(auto and cand_ru)), lid))
                self.db.execute("UPDATE lemmas SET gender=?, gender_guess=? WHERE id=? AND gender=''",
                                (gender, int(bool(gender and guess)), lid))
                self.db.execute("INSERT OR IGNORE INTO occurrences(lemma_id,dialog_id,surface,seen) VALUES(?,?,?,?)",
                                (lid, did, cand.surface, ts))
                self.db.execute("INSERT OR IGNORE INTO cards(lemma_id) VALUES(?)", (lid,))
        return did, is_new

    # --- vocabulary management (B13) --------------------------------------
    def known_lemmas(self) -> set[str]:
        return {r[0] for r in self.db.execute("SELECT lemma FROM lemmas WHERE known=1")}

    def mark_known(self, lemma: str, known: bool = True) -> None:
        with self.db:
            self.db.execute("UPDATE lemmas SET known=? WHERE lemma=?", (int(known), lemma))

    def set_translation(self, lemma: str, ru: str) -> None:
        with self.db:
            self.db.execute("UPDATE lemmas SET ru=?, ru_manual=1, ru_auto=0 WHERE lemma=?", (ru, lemma))

    def delete_lemma(self, lemma: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM lemmas WHERE lemma=?", (lemma,))

    def vocabulary(self, *, search: str = "", include_known: bool = False, limit: int | None = None):
        """Rows: (lemma, display, kind, ru, known, encounters, example_de, example_ru). No hidden cap."""
        sql = """SELECT l.lemma, l.display, l.kind, l.ru, l.known,
                   (SELECT COUNT(*) FROM occurrences o WHERE o.lemma_id=l.id) AS n,
                   d.de, d.ru
                 FROM lemmas l
                 LEFT JOIN dialogs d ON d.id=(SELECT dialog_id FROM occurrences WHERE lemma_id=l.id
                                              ORDER BY id DESC LIMIT 1)
                 WHERE (?=1 OR l.known=0) AND (l.display LIKE ? OR l.ru LIKE ?)
                 ORDER BY n DESC, l.id DESC"""
        like = f"%{search}%"
        args: list = [int(include_known), like, like]
        if limit is not None:
            sql += " LIMIT ?"
            args.append(limit)
        return self.db.execute(sql, args).fetchall()
