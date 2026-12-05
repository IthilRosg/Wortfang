"""Stage 3 data layer: spaced repetition, entries/filters, manual edits, exports, speech parsing."""
import sqlite3
import zipfile
from datetime import datetime, timedelta

import pytest

from wortfang import export, srs
from wortfang.analyze import Candidate
from wortfang.db import Notebook
from wortfang.speech import Speaker, parse_voices
from wortfang.textutil import split_highlight

C = lambda lemma, surface=None, kind="word": Candidate(lemma, lemma, kind, surface or lemma, 3.0)
T0 = datetime.fromisoformat("2026-12-05T12:00:00+03:00")


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t.isoformat(timespec="seconds")

    def advance(self, **kw):
        self.t += timedelta(**kw)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def nb(clock):
    n = Notebook(":memory:", now=clock)
    n.add_dialog("Heartopia", "Der Hund bellt laut im Garten.", "Собака громко лает в саду.",
                 [(C("Hund", "Hund"), "собака", "m"), (C("bellen", "bellt"), "лаять"), (C("Garten", "Garten"), "", "m")])
    yield n
    n.close()


# --- SM-2 ---------------------------------------------------------------
def test_sm2_progression_and_lapse():
    s = srs.State()
    s, d = srs.schedule(s, srs.GOOD)
    assert (s.reps, d) == (1, timedelta(days=1))
    s, d = srs.schedule(s, srs.GOOD)
    assert d == timedelta(days=3)
    s, d = srs.schedule(s, srs.GOOD)
    assert d.days == 7 and s.ease == 2.5
    s2, d2 = srs.schedule(s, srs.AGAIN)
    assert (s2.reps, s2.lapses, d2) == (0, 1, srs.RELEARN) and s2.ease == 2.3
    assert srs.schedule(s, srs.EASY)[0].ease == 2.65 and srs.schedule(s, srs.HARD)[0].ease == 2.35


def test_sm2_bounds():
    s = srs.State(interval_days=300, ease=1.3, reps=5)
    assert srs.schedule(s, srs.EASY)[0].interval_days == srs.MAX_INTERVAL
    assert srs.schedule(s, srs.AGAIN)[0].ease == srs.MIN_EASE
    with pytest.raises(ValueError):
        srs.schedule(s, 9)
    assert srs.preview(srs.State())[srs.GOOD] == "1 дн" and srs.preview(srs.State())[srs.AGAIN] == "10 мин"


# --- cards in the notebook ------------------------------------------------
def test_only_translated_unknown_words_are_due_and_new_limited(nb):
    assert [e.lemma for e in nb.due_cards()] == ["bellen", "Hund"]      # Garten has no meaning yet
    assert [e.lemma for e in nb.due_cards(new_limit=1)] == ["bellen"]
    nb.mark_known("Hund")
    assert [e.lemma for e in nb.due_cards()] == ["bellen"]
    assert nb.stats()["new"] == 1


def test_review_schedules_and_reappears_when_due(nb, clock):
    nb.review("Hund", srs.GOOD)
    assert "Hund" not in [e.lemma for e in nb.due_cards()]
    clock.advance(hours=23)
    assert "Hund" not in [e.lemma for e in nb.due_cards()]
    clock.advance(hours=2)
    assert "Hund" in [e.lemma for e in nb.due_cards()]
    nb.review("Hund", srs.AGAIN)
    clock.advance(minutes=11)
    assert nb.card_state("Hund").reps == 0 and "Hund" in [e.lemma for e in nb.due_cards()]
    nb.reset_card("Hund")
    assert nb.card_state("Hund") == srs.State() and nb.entry("Hund").due is None


def test_last_session_is_the_run_without_a_long_gap(clock):
    nb = Notebook(":memory:", now=clock)
    nb.add_dialog("G", "Das ist ein altes Haus am See.", "", [(C("Haus"), "дом")])
    clock.advance(hours=5)
    start = clock()
    nb.add_dialog("G", "Wir gehen morgen zum Markt hinunter.", "", [(C("Markt"), "рынок")])
    clock.advance(minutes=20)
    nb.add_dialog("G", "Der Fischer wartet am Hafen schon lange.", "", [(C("Fischer"), "рыбак")])
    since = nb.last_session_start()
    assert since == start
    assert {e.lemma for e in nb.due_cards(since=since)} == {"Markt", "Fischer"}
    assert {e.lemma for e in nb.entries(show="all", since=since)} == {"Markt", "Fischer"}
    assert Notebook(":memory:").last_session_start() is None


# --- entries and manual edits -------------------------------------------------
def test_entry_fields_and_filters(nb):
    e = nb.entry("Hund")
    assert (e.title, e.surface, e.game, e.encounters) == ("der Hund", "Hund", "Heartopia", 1)
    assert e.example_de.startswith("Der Hund") and e.example_ru.startswith("Собака")
    assert [x.lemma for x in nb.entries(search="лаять")] == ["bellen"]
    assert [x.lemma for x in nb.entries(show="untranslated")] == ["Garten"]
    assert nb.entries(game="Nope") == [] and len(nb.entries(game="Heartopia")) == 3
    assert nb.games() == ["Heartopia"]


def test_dictionary_is_not_capped():
    n = Notebook(":memory:")
    for i in range(350):
        n.add_dialog("G", f"Satz Nummer {i} mit Wort{i} dabei.", "", [(C(f"wort{i}"), "x")])
    assert len(n.entries(show="all")) == 350          # B13: no hidden 300-row limit


def test_manual_edit_is_remembered_and_not_overwritten(nb):
    nb.update_entry("Garten", ru="сад", gender="m")
    e = nb.entry("Garten")
    assert (e.ru, e.ru_manual, e.gender, e.gender_guess) == ("сад", True, "m", False)
    nb.add_dialog("Heartopia", "Der Garten ist heute sehr schön.", "", [(C("Garten"), "огород", "f")])
    e = nb.entry("Garten")
    assert (e.ru, e.gender) == ("сад", "m")
    assert [x.lemma for x in nb.entries(show="manual")] == ["Garten"]
    with pytest.raises(ValueError):
        nb.update_entry("Garten", gender="x")


# --- highlight ---------------------------------------------------------------------
def test_split_highlight_whole_word_case_insensitive():
    assert split_highlight("Der Hund und die Hunde.", "hund") == [("Der ", False), ("Hund", True), (" und die Hunde.", False)]
    assert split_highlight("nichts", "Hund") == [("nichts", False)]
    assert split_highlight("", "x") == [] and split_highlight("abc", "") == [("abc", False)]
    assert split_highlight("Ä-Wort und Wort", "Wort")[-1] == ("Wort", True)


# --- export ---------------------------------------------------------------------------
def test_text_export_has_no_apostrophe_and_guards_formulas(nb, tmp_path):
    nb.add_dialog("Heartopia", "Das Zeichen = ist ein Test mit Hund.", "", [(C("=cmd"), "+1\tтест\nстрока")])
    path = tmp_path / "out.txt"
    n = export.write_text(nb.entries(show="all"), path)
    text = path.read_text(encoding="utf-8")
    assert n == 4 and text.startswith("#separator:tab")
    rows = [ln.split("\t") for ln in text.splitlines() if not ln.startswith("#")]
    assert "#columns:Wort	Lemma	Artikel" in text and rows[0][0] != "Wort" and all(len(r) == 8 for r in rows)
    bad = next(r for r in rows if r[1].strip() == "=cmd")
    assert bad[0].startswith(" =") and bad[3] == " +1 тест строка"      # protected without an apostrophe
    assert "'" not in "".join(r[0] + r[3] for r in rows)
    hund = next(r for r in rows if r[1] == "Hund")
    assert hund[0] == "der Hund" and "<b>Hund</b>" in hund[4] and hund[7] == "Heartopia"


def test_apkg_is_a_real_anki_package(nb, tmp_path):
    path = tmp_path / "wortfang.apkg"
    assert export.write_apkg(nb.entries(show="all"), path, "Wortfang Heartopia") == 3
    with zipfile.ZipFile(path) as z:
        assert "collection.anki2" in z.namelist()
        z.extract("collection.anki2", tmp_path)
    db = sqlite3.connect(tmp_path / "collection.anki2")
    notes = db.execute("select flds, tags from notes order by id").fetchall()
    assert len(notes) == 3
    flds = next(f for f, _ in notes if f.startswith("der Hund")).split("\x1f")
    assert flds[1:4] == ["Hund", "der", "собака"] and "<b>Hund</b>" in flds[4]
    assert all("Wortfang" in t and "Heartopia" in t for _, t in notes)
    assert db.execute("select count(*) from cards").fetchone()[0] == 5          # two per note; no RU->DE card when the meaning is empty
    # Same lemma -> same guid: exporting again updates the note in Anki instead of duplicating it.
    again = export.build_package(nb.entries(show="all")).decks[0].notes
    assert {n.guid for n in again} == {r[0] for r in db.execute("select guid from notes")}


# --- speech ------------------------------------------------------------------------------
def test_voice_listing_keeps_german_only():
    listing = "Microsoft Hedda Desktop|de-DE\nMicrosoft Zira Desktop|en-US\nMicrosoft Irina Desktop|ru-RU\nX|de\n\nY|dea"
    assert parse_voices(listing) == ["Microsoft Hedda Desktop", "X"]


def test_speaker_is_silent_without_a_voice():
    s = Speaker(voices=[])
    assert not s.available and s.speak("Hallo") is False
    s.stop()
