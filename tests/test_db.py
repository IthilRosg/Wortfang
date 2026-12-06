import sqlite3

import pytest

from wortfang.analyze import Candidate
from wortfang.db import SCHEMA_VERSION, Notebook

C = lambda lemma, kind="word", surface=None: Candidate(lemma, lemma, kind, surface or lemma, 3.0)
LINE = "Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum."


@pytest.fixture
def nb():
    n = Notebook(":memory:", now=lambda: "2026-12-05T12:00:00+03:00")
    yield n
    n.close()


def test_fresh_db_version(nb):
    assert nb.db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_add_and_encounter_counter(nb):  # bug B4
    did, new = nb.add_dialog("Heartopia", LINE, "перевод", [(C("pflücken"), "собирать")])
    assert new
    did2, new2 = nb.add_dialog("Heartopia", "Ich pflücke gern Äpfel im Garten.", "x", [(C("pflücken"), "")])
    assert new2 and did2 != did
    rows = nb.vocabulary()
    assert len(rows) == 1
    lemma, _, _, ru, known, n, ex_de, _ = rows[0]
    assert (lemma, ru, n) == ("pflücken", "собирать", 2)   # translation kept, two encounters
    assert ex_de.startswith("Ich pflücke")                  # latest context


def test_repeat_dialog_bumps_counter_not_rows(nb):
    nb.add_dialog("Heartopia", LINE, "", [(C("pflücken"), "")])
    _, new = nb.add_dialog("Heartopia", LINE.replace("einfach", "elnfach"), "", [(C("Gegend"), "")])
    assert not new
    assert nb.db.execute("SELECT COUNT(*), MAX(times_seen) FROM dialogs").fetchone() == (1, 2)
    assert {r[0] for r in nb.vocabulary()} == {"pflücken", "Gegend"}   # new link added to old dialog


def test_short_noisy_duplicate(nb):  # bug B5
    nb.add_dialog("Heartopia", "Ich bin müde.", "", [])
    assert not nb.add_dialog("Heartopia", "lch bin müde!", "", [])[1]


def test_dialogs_are_per_game(nb):
    assert nb.add_dialog("A", LINE, "", [])[1] and nb.add_dialog("B", LINE, "", [])[1]


def test_manual_translation_is_never_overwritten(nb):  # B13
    nb.add_dialog("H", LINE, "", [(C("Gegend"), "")])
    nb.set_translation("Gegend", "местность (моя правка)")
    nb.add_dialog("H", "Eine ganz andere Gegend voller Blumen.", "", [(C("Gegend"), "округа (авто)")])
    assert nb.vocabulary()[0][3] == "местность (моя правка)"


def test_known_delete_search_and_no_cap(nb):
    for i in range(400):
        nb.add_dialog("H", f"Dies ist Satz Nummer {i} im großen Märchenwald.", "", [(C(f"wort{i}"), "")])
    assert len(nb.vocabulary()) == 400                        # no 300-row cap
    nb.mark_known("wort1")
    assert "wort1" in nb.known_lemmas() and len(nb.vocabulary()) == 399
    assert len(nb.vocabulary(include_known=True)) == 400
    assert len(nb.vocabulary(search="wort2")) == 111          # wort2, wort20-29, wort200-299
    nb.delete_lemma("wort2")
    assert nb.db.execute("SELECT COUNT(*) FROM occurrences WHERE lemma_id NOT IN (SELECT id FROM lemmas)").fetchone()[0] == 0
    assert nb.db.execute("SELECT COUNT(*) FROM cards WHERE lemma_id NOT IN (SELECT id FROM lemmas)").fetchone()[0] == 0


def make_v01(path):
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE dialogs(id INTEGER PRIMARY KEY, norm TEXT UNIQUE, de TEXT NOT NULL, ru TEXT NOT NULL, seen TEXT NOT NULL);
    CREATE TABLE vocab(norm TEXT PRIMARY KEY, de TEXT NOT NULL, ru TEXT NOT NULL, dialog_id INTEGER NOT NULL REFERENCES dialogs(id));
    INSERT INTO dialogs VALUES(1,'ach egal','Ach, egal!','Ах, ладно!','2026-01-01T10:00:00+03:00');
    INSERT INTO dialogs VALUES(2,'hallo welt','Hallo Welt','Привет, мир','2026-01-02T10:00:00+03:00');
    INSERT INTO vocab VALUES('ausschau halten','Ausschau halten','высматривать',1);
    INSERT INTO vocab VALUES('welt','Welt','мир',2);
    """)
    db.commit(); db.close()


def test_migration_from_v01(tmp_path):  # bug B12
    p = tmp_path / "old.db"
    make_v01(p)
    nb = Notebook(p)
    assert nb.db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert nb.db.execute("SELECT COUNT(*) FROM dialogs").fetchone()[0] == 2
    rows = {r[0]: r for r in nb.vocabulary()}
    assert rows["welt"][3] == "мир" and rows["welt"][5] == 1 and rows["welt"][6] == "Hallo Welt"
    assert rows["ausschau halten"][1] == "Ausschau halten"
    tables = {r[0] for r in nb.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "legacy_vocab" not in tables and "legacy_dialogs" not in tables
    assert nb.db.execute("SELECT name FROM games").fetchall() == [("Heartopia",)]
    nb.close()
    Notebook(p).close()                                       # reopening is a no-op


def test_newer_db_refused(tmp_path):
    p = tmp_path / "future.db"
    db = sqlite3.connect(p); db.execute(f"PRAGMA user_version={SCHEMA_VERSION + 1}"); db.commit(); db.close()
    with pytest.raises(RuntimeError):
        Notebook(p)


def test_wal_and_foreign_keys(tmp_path):
    nb = Notebook(tmp_path / "x.db")
    assert nb.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert nb.db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert nb.db.execute("PRAGMA busy_timeout").fetchone()[0] >= 5000
    nb.close()


def test_half_typed_line_and_its_full_text_are_one_dialog():
    full = "Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum."
    part = "Ach, egal! Während ich Obst pflücke, düse ich ein"
    nb = Notebook(":memory:")
    a, new_a = nb.add_dialog("Heartopia", part, "", [])
    b, new_b = nb.add_dialog("Heartopia", full, "Ах, ладно!", [])
    assert (a, new_a, new_b) == (b, True, False)
    assert nb.db.execute("SELECT de, ru, times_seen FROM dialogs").fetchall() == [(full, "Ах, ладно!", 2)]
    c, new_c = nb.add_dialog("Heartopia", part, "", [])           # the partial seen again later: still one row
    assert (c, new_c) == (a, False)
    assert nb.db.execute("SELECT de FROM dialogs").fetchall() == [(full,)]


def kinds(nb):
    return dict(nb.db.execute("SELECT de, kind FROM dialogs").fetchall())


def test_kind_follows_the_speaker():
    nb = Notebook(":memory:")
    nb.add_dialog("PP", "Ich wollte dir gerade die Werkbank zeigen.", "", [], "Mobai")
    nb.add_dialog("PP", "Hast du kurz Zeit?", "", [], "Игрок")
    nb.add_dialog("PP", "Was für ein Fang! Du hast zum ersten Mal einen Fisch geangelt.", "", [])
    assert set(kinds(nb).values()) == {"speech", "answer", "system"}
    assert kinds(nb)["Hast du kurz Zeit?"] == "answer"


def test_a_line_caught_without_its_name_plate_becomes_speech_once_the_name_is_seen():
    full = "Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum."
    nb = Notebook(":memory:")
    nb.add_dialog("PP", full[:50], "", [])
    assert set(kinds(nb).values()) == {"system"}
    nb.add_dialog("PP", full, "", [], "Mors")
    assert kinds(nb) == {full: "speech"}


def test_speakers_are_the_names_on_plates_and_not_the_player():
    nb = Notebook(":memory:")
    nb.add_dialog("PP", "Willkommen, mein Freund, schön dich zu sehen.", "", [], "Glenn")
    nb.add_dialog("PP", "Ich komme ein andermal wieder.", "", [], "Игрок")
    nb.add_dialog("PP", "Außenbereich auf dem Planeten", "", [])
    nb.add_dialog("Other", "Guten Morgen, wie geht es dir heute?", "", [], "Anna")
    assert nb.speakers("PP") == frozenset({"Glenn"})


def test_migration_to_v5_sorts_old_rows_by_their_speaker(tmp_path):
    p = tmp_path / "v4.db"
    nb = Notebook(p)
    nb.add_dialog("PP", "Hast du kurz Zeit?", "", [], "Игрок")
    nb.add_dialog("PP", "Ich wollte dir gerade die Werkbank zeigen.", "", [], "Mobai")
    nb.add_dialog("PP", "Neues Ökohaus freigeschaltet und bereit", "", [])
    nb.db.execute("ALTER TABLE dialogs DROP COLUMN kind")          # the shape of a v4 file
    nb.db.execute("PRAGMA user_version=4")
    nb.db.commit(); nb.close()
    nb = Notebook(p)
    assert nb.db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert dict(nb.db.execute("SELECT speaker, kind FROM dialogs").fetchall()) == {
        "Игрок": "answer", "Mobai": "speech", "": "system"}
    nb.close()
