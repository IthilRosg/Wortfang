"""SQLite storage v2 with migrations (plan 1.8, bugs B4, B12, B13).

One `Notebook` object = one connection; use one per thread (WAL lets them coexist).
Schema versioning is `PRAGMA user_version`; v0.1 databases (user_version 0 with
`dialogs(norm,de,ru,seen)` + `vocab`) are migrated in place. v3 adds `lemmas.ru_auto`
(1 = the meaning is a machine translation, not from the dictionary) and `gender_guess`.
v4 gives every lemma a review card (databases imported from 0.1 had none).
v5 adds `dialogs.kind`: 'speech' (a character with a name plate), 'answer' (a button offered to the player) or
'system' (no name plate: a toast, a cut-scene subtitle, text of a menu). Old rows are sorted by their speaker.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import srs
from .dedupe import grows, related
from .textutil import key

SCHEMA_VERSION = 5
PLAYER = "Игрок"        # speaker label of the answer buttons offered to the player
KINDS = ("speech", "answer", "system")
COMPLETE_WINDOW = timedelta(minutes=3)   # a half-typed line is completed within moments, not scenes later
ARTICLE = {"m": "der", "f": "die", "n": "das"}
SESSION_GAP = timedelta(minutes=30)     # a pause this long ends a play session


def kind_for(speaker: str) -> str:
    """What sort of line this is, told by who speaks it: a name plate means a character is talking."""
    if speaker == PLAYER:
        return "answer"
    return "speech" if speaker else "system"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _utc(ts: str | datetime) -> str:
    """Sortable UTC text (the `due` column compares as a string)."""
    dt = datetime.fromisoformat(ts) if isinstance(ts, str) else ts
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


@dataclass(frozen=True)
class Entry:
    """One vocabulary item with everything a card or an export needs."""
    lemma: str
    display: str
    kind: str
    gender: str          # 'm' | 'f' | 'n' | ''
    gender_guess: bool
    ru: str
    ru_manual: bool
    ru_auto: bool
    known: bool
    encounters: int
    surface: str         # the form as it appeared in the latest example
    example_de: str
    example_ru: str
    game: str
    due: str | None
    reps: int

    @property
    def article(self) -> str:
        return ARTICLE.get(self.gender, "")

    @property
    def title(self) -> str:
        """'der Hund' for nouns with a known gender, else the display form."""
        return f"{self.article} {self.display}".strip()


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
                if version < 4:
                    self.db.execute("INSERT OR IGNORE INTO cards(lemma_id) SELECT id FROM lemmas")
                if version < 5:
                    if "kind" not in {r[1] for r in self.db.execute("PRAGMA table_info(dialogs)")}:
                        self.db.execute("ALTER TABLE dialogs ADD COLUMN kind TEXT NOT NULL DEFAULT 'speech'")
                    self.db.execute("UPDATE dialogs SET kind='answer' WHERE speaker=?", (PLAYER,))
                    self.db.execute("UPDATE dialogs SET kind='system' WHERE speaker=''")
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

    def find_dialog(self, game: str, de: str, speaker: str = "", ts: str | None = None) -> int | None:
        """Id of a stored dialogue that is the same line as `de` (exact key, then fuzzy).

        A stored line that `de` merely extends counts as the same line only while it can still be a half-typed
        copy: seen moments ago and not spoken by somebody else. Otherwise 'Ich komme morgen.' and a later
        'Ich komme morgen nicht.' (another scene, maybe another speaker) would overwrite each other.
        """
        gid, norm = self.game_id(game), key(de)
        row = self.db.execute("SELECT id FROM dialogs WHERE game_id=? AND norm=?", (gid, norm)).fetchone()
        if row:
            return row[0]
        span = max(6, len(norm) // 4)
        # Similar length, or one text is the start of the other (a line caught half-typed).
        for did, old, old_speaker, last_seen in self.db.execute(
                "SELECT id, de, speaker, last_seen FROM dialogs WHERE game_id=? AND (ABS(length(norm)-?)<=? "
                "OR (length(norm)>=15 AND ? LIKE norm || '%') OR (?>=15 AND norm LIKE ? || '%')) "
                "ORDER BY id DESC LIMIT 300",
                (gid, len(norm), span, norm, len(norm), norm)).fetchall():
            if not related(old, de):
                continue
            if grows(old, de) and not self._still_typing(old_speaker, last_seen, speaker, ts or self.now()):
                continue
            return did
        return None

    @staticmethod
    def _still_typing(old_speaker: str, last_seen: str, speaker: str, ts: str) -> bool:
        if old_speaker and speaker and old_speaker != speaker:
            return False
        try:
            return datetime.fromisoformat(ts) - datetime.fromisoformat(last_seen) <= COMPLETE_WINDOW
        except ValueError:
            return False

    def _complete(self, did: int, de: str, ru: str, speaker: str) -> None:
        """A line first caught half-typed is replaced by its full text when that is seen later."""
        old, = self.db.execute("SELECT de FROM dialogs WHERE id=?", (did,)).fetchone()
        if not grows(old, de):
            return
        gid = self.db.execute("SELECT game_id FROM dialogs WHERE id=?", (did,)).fetchone()[0]
        if self.db.execute("SELECT 1 FROM dialogs WHERE game_id=? AND norm=? AND id<>?", (gid, key(de), did)).fetchone():
            return
        self.db.execute("UPDATE dialogs SET norm=?, de=?, ru=CASE WHEN ?<>'' THEN ? ELSE ru END, "
                        "speaker=CASE WHEN speaker='' THEN ? ELSE speaker END, "
                        "kind=CASE WHEN speaker='' THEN ? ELSE kind END WHERE id=?",
                        (key(de), de, ru, ru, speaker, kind_for(speaker), did))

    def add_dialog(self, game: str, de: str, ru: str, entries: Iterable[tuple], speaker: str = "") -> tuple[int, bool]:
        """Store a dialogue line and its vocabulary.

        `entries` are (candidate, ru[, gender[, auto[, gender_guess]]]) tuples; `candidate` needs
        .lemma .display .kind .surface. `auto` marks a machine-translated meaning.
        Returns (dialog_id, is_new). A repeat bumps the counter and only adds missing links.
        """
        ts = self.now()
        with self.db:
            did = self.find_dialog(game, de, speaker, ts)
            is_new = did is None
            if is_new:
                did = self.db.execute(
                    "INSERT INTO dialogs(game_id,norm,de,ru,speaker,kind,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?)",
                    (self.game_id(game), key(de), de, ru, speaker, kind_for(speaker), ts, ts)).lastrowid
            else:
                self.db.execute("UPDATE dialogs SET times_seen=times_seen+1, last_seen=?, "
                                "ru=CASE WHEN ru='' THEN ? ELSE ru END WHERE id=?", (ts, ru, did))   # a model installed since
                self.db.execute("UPDATE occurrences SET seen=? WHERE dialog_id=?", (ts, did))        # met again: still today's word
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

    def speakers(self, game: str) -> frozenset[str]:
        """Names on the name plates seen in this game so far (the player's answers excluded): these are people, not words."""
        rows = self.db.execute("SELECT DISTINCT d.speaker FROM dialogs d JOIN games g ON g.id=d.game_id "
                               "WHERE g.name=? AND d.kind='speech'", (game,))
        return frozenset(r[0] for r in rows)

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

    # --- entries, cards, review (stage 3) ----------------------------------
    @staticmethod
    def _entry_sql(game: str = "", since: str | None = None) -> tuple[str, list]:
        """SELECT of one entry; the example is the latest occurrence that fits the game and period being asked for."""
        join, cond, args = "", "", []
        if game:
            join = " JOIN dialogs d3 ON d3.id=o3.dialog_id JOIN games g3 ON g3.id=d3.game_id"
            cond += " AND g3.name=?"
            args.append(game)
        if since:
            cond += " AND o3.seen>=?"
            args.append(since)
        sql = f"""SELECT l.lemma, l.display, l.kind, l.gender, l.gender_guess, l.ru, l.ru_manual, l.ru_auto,
                   l.known,
                   (SELECT COUNT(*) FROM occurrences o2 WHERE o2.lemma_id=l.id),
                   COALESCE(o.surface, l.display), COALESCE(d.de, ''), COALESCE(d.ru, ''),
                   COALESCE(g.name, ''), c.due, COALESCE(c.reps, 0)
                 FROM lemmas l
                 LEFT JOIN occurrences o ON o.id=(SELECT MAX(o3.id) FROM occurrences o3{join}
                                                  WHERE o3.lemma_id=l.id{cond})
                 LEFT JOIN dialogs d ON d.id=o.dialog_id
                 LEFT JOIN games g ON g.id=d.game_id
                 LEFT JOIN cards c ON c.lemma_id=l.id"""
        return sql, args

    @staticmethod
    def _entry(r) -> Entry:
        return Entry(r[0], r[1], r[2], r[3], bool(r[4]), r[5], bool(r[6]), bool(r[7]), bool(r[8]),
                     r[9], r[10], r[11], r[12], r[13], r[14], r[15])

    def entry(self, lemma: str) -> Entry | None:
        sql, _ = self._entry_sql()
        row = self.db.execute(sql + " WHERE l.lemma=?", (lemma,)).fetchone()
        return self._entry(row) if row else None

    def entries(self, *, search: str = "", show: str = "new", game: str = "",
                since: str | None = None, limit: int | None = None) -> list[Entry]:
        """Filtered list for the dictionary screen and for exports. Nothing is capped unless `limit` is given.

        show: 'new' (not known), 'known', 'all', 'manual' (edited by hand), 'auto' (machine-translated),
        'untranslated' (no meaning yet). `since` keeps lemmas seen at or after that time.
        """
        conds = {"new": "l.known=0", "known": "l.known=1", "all": "1", "manual": "l.ru_manual=1",
                 "auto": "l.ru_auto=1", "untranslated": "l.ru=''"}
        sql, lead = self._entry_sql(game, since)
        where, args = [conds[show]], []
        if search.strip():
            like = f"%{search.strip()}%"
            where.append("(l.display LIKE ? OR l.ru LIKE ? OR l.lemma LIKE ?)")
            args += [like, like, like]
        if game:
            where.append("EXISTS (SELECT 1 FROM occurrences x JOIN dialogs xd ON xd.id=x.dialog_id "
                         "JOIN games xg ON xg.id=xd.game_id WHERE x.lemma_id=l.id AND xg.name=?)")
            args.append(game)
        if since:
            where.append("EXISTS (SELECT 1 FROM occurrences s WHERE s.lemma_id=l.id AND s.seen>=?)")
            args.append(since)
        sql += " WHERE " + " AND ".join(where) + " ORDER BY l.id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            args.append(limit)
        return [self._entry(r) for r in self.db.execute(sql, [*lead, *args])]

    def games(self) -> list[str]:
        return [r[0] for r in self.db.execute("SELECT name FROM games ORDER BY name")]

    def update_entry(self, lemma: str, *, ru: str | None = None, gender: str | None = None,
                     display: str | None = None) -> None:
        """Manual edit: a changed translation is remembered as manual and is never overwritten again."""
        if gender is not None and gender not in ("", "m", "f", "n"):
            raise ValueError(f"gender must be m, f, n or empty, not {gender!r}")
        with self.db:
            if ru is not None:
                self.db.execute("UPDATE lemmas SET ru=?, ru_manual=1, ru_auto=0 WHERE lemma=?", (ru.strip(), lemma))
            if gender is not None:
                self.db.execute("UPDATE lemmas SET gender=?, gender_guess=0 WHERE lemma=?", (gender, lemma))
            if display is not None and display.strip():
                self.db.execute("UPDATE lemmas SET display=? WHERE lemma=?", (display.strip(), lemma))

    def stats(self) -> dict[str, int]:
        def one(sql: str, *a) -> int:
            return self.db.execute(sql, a).fetchone()[0]
        ready = "FROM cards c JOIN lemmas l ON l.id=c.lemma_id WHERE l.known=0 AND l.ru<>'' AND "
        return {
            "lemmas": one("SELECT COUNT(*) FROM lemmas"),
            "known": one("SELECT COUNT(*) FROM lemmas WHERE known=1"),
            "dialogs": one("SELECT COUNT(*) FROM dialogs"),
            "due": one("SELECT COUNT(*) " + ready + "c.due IS NOT NULL AND c.due<=?", _utc(self.now())),
            "new": one("SELECT COUNT(*) " + ready + "c.due IS NULL"),
        }

    # --- spaced repetition --------------------------------------------------
    def last_session_start(self) -> str | None:
        """When the latest play session began: the start of the last run of lines with no 30-minute gap."""
        rows = [datetime.fromisoformat(r[0]) for r in self.db.execute("SELECT seen FROM occurrences")]
        if not rows:
            return None
        rows.sort(reverse=True)
        start = rows[0]
        for t in rows[1:]:
            if start - t > SESSION_GAP:
                break
            start = t
        return start.isoformat(timespec="seconds")

    def due_cards(self, *, limit: int = 50, new_limit: int = 20, since: str | None = None) -> list[Entry]:
        """Cards to review now: overdue first (oldest first), then new ones (newest words first).

        Only words that have a meaning and are not marked known. `since` restricts to a session's words.
        """
        base = "SELECT l.lemma FROM cards c JOIN lemmas l ON l.id=c.lemma_id WHERE l.known=0 AND l.ru<>'' AND "
        extra, args = "", []
        if since:
            extra = " AND EXISTS (SELECT 1 FROM occurrences s WHERE s.lemma_id=l.id AND s.seen>=?)"
            args = [since]
        due = [r[0] for r in self.db.execute(
            base + "c.due IS NOT NULL AND c.due<=?" + extra + " ORDER BY c.due LIMIT ?",
            [_utc(self.now()), *args, limit])]
        room = min(new_limit, max(0, limit - len(due)))
        fresh = [r[0] for r in self.db.execute(
            base + "c.due IS NULL" + extra + " ORDER BY l.id DESC LIMIT ?", [*args, room])]
        return [e for e in (self.entry(x) for x in due + fresh) if e]

    def card_state(self, lemma: str) -> srs.State:
        row = self.db.execute("SELECT c.interval_days, c.ease, c.reps, c.lapses FROM cards c "
                              "JOIN lemmas l ON l.id=c.lemma_id WHERE l.lemma=?", (lemma,)).fetchone()
        return srs.State(*row) if row else srs.State()

    def review(self, lemma: str, grade: int) -> srs.State:
        """Record an answer; returns the new card state."""
        state, delay = srs.schedule(self.card_state(lemma), grade)
        due = _utc(datetime.fromisoformat(self.now()) + delay)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO cards(lemma_id) SELECT id FROM lemmas WHERE lemma=?", (lemma,))
            self.db.execute(
                "UPDATE cards SET due=?, interval_days=?, ease=?, reps=?, lapses=? "
                "WHERE lemma_id=(SELECT id FROM lemmas WHERE lemma=?)",
                (due, state.interval_days, state.ease, state.reps, state.lapses, lemma))
        return state

    def reset_card(self, lemma: str) -> None:
        with self.db:
            self.db.execute("UPDATE cards SET due=NULL, interval_days=0, ease=2.5, reps=0, lapses=0 "
                            "WHERE lemma_id=(SELECT id FROM lemmas WHERE lemma=?)", (lemma,))
