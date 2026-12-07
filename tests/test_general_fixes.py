"""Faults of the first live run, mended at their cause: menu cards, name plates, the translation's own symbols."""
from __future__ import annotations

import numpy as np
from test_ocr_junk import BODY, NAME, Fixed
from test_stage2 import Src, make, noise, step

from wortfang import polish
from wortfang.ocr import Line, looks_like_card, read_dialog
from wortfang.speakers import nearest, plausible_name, snap_speaker
from wortfang.textutil import clean

CAST = {"Elsasani", "Mobai", "Glenn"}


# --- menu cards are not speech ---------------------------------------------------------------------------------------
def tutorial_page():
    """Live: a list of topics on the left, the page on the right, "Zurück 1/2" at the bottom; no name plate."""
    left = [Line(t, .98, (40, y, 300, y + 28)) for t, y in (("Wie man sich bewegt", 40), ("Wie man Objekte aufhebt", 90),
                                                             ("Wie man mehrere Objekte aufhebt", 140))]
    right = [Line(t, .98, (560, y, 1000, y + 28)) for t, y in (("Bewege dich mit den Tasten", 40),
                                                                ("und klicke mit der Maus.", 90))]
    return left + right + [Line("Zurück", .98, (40, 220, 140, 248)), Line("1/2", .98, (900, 220, 960, 248))]


def test_a_tutorial_page_with_columns_is_not_a_line():
    assert looks_like_card(tutorial_page())
    assert read_dialog(Fixed(*tutorial_page()), np.zeros((300, 1000, 3), np.uint8)) is None


def test_a_page_counter_alone_makes_a_card():
    lines = [Line("Wie man sich bewegt", .98, (40, 40, 400, 68)), Line("Klicke mit der Maus, um zu sammeln.", .98, (40, 90, 600, 118)),
             Line("Zurück 1/2", .98, (40, 220, 300, 248))]
    assert looks_like_card(lines)


def test_speech_in_one_block_is_no_card():
    one = [Line("Das ist eine lange Rede, die in der", .98, (170, 91, 607, 121)),
           Line("Sprechblase über zwei Zeilen geht.", .98, (170, 131, 500, 161)),
           Line("Und noch ein Satz.", .98, (170, 171, 400, 201))]
    assert not looks_like_card(one)
    assert read_dialog(Fixed(NAME, *one), np.zeros((246, 870, 3), np.uint8)).speaker == "Mobai"
    assert read_dialog(Fixed(*one), np.zeros((246, 870, 3), np.uint8)) is not None       # subtitles: no plate, still speech


# --- name plates -----------------------------------------------------------------------------------------------------
def test_a_name_that_ran_into_the_text_is_split_off():
    assert snap_speaker("", "Elsasani G Ups, das hatte ich ganz vergessen ...", CAST) == \
        ("Elsasani", "Ups, das hatte ich ganz vergessen ...")
    assert snap_speaker("", "Elsasani Also .. sollen wir los?", CAST) == ("Elsasani", "Also .. sollen wir los?")


def test_somebody_addressed_by_name_is_not_the_speaker():
    assert snap_speaker("", "Elsasani, komm mal her!", CAST) == ("", "Elsasani, komm mal her!")
    assert snap_speaker("", "Elsasani kommt gleich.", CAST) == ("", "Elsasani kommt gleich.")
    assert snap_speaker("", "Glenn Hallo", {"Gle"}) == ("", "Glenn Hallo")


def test_a_garbled_plate_becomes_the_name_it_resembles():
    assert snap_speaker("Elsasanl", "Hallo!", CAST) == ("Elsasani", "Hallo!")
    assert snap_speaker("Mobai", "Hallo!", CAST) == ("Mobai", "Hallo!")
    assert snap_speaker("Xyzzy", "Hallo!", CAST) == ("Xyzzy", "Hallo!")        # nobody known: taken as it is
    assert nearest("Mob", CAST) is None                                       # too short to be sure


def test_a_piece_of_a_sentence_is_no_name():
    assert not plausible_name("Auf zum Galaktischen") and not plausible_name("Ups, das")
    assert plausible_name("Mobai") and plausible_name("Frau Müller")
    assert snap_speaker("Auf zum Galaktischen", "Basar, los geht's!", CAST) == ("", "Auf zum Galaktischen Basar, los geht's!")


def test_the_pipeline_does_not_trust_a_sentence_stored_as_a_speaker():
    p = make()
    p.notebook.add_dialog("Heartopia", "Hallo.", "", [], "Auf zum Galaktischen")
    p.notebook.add_dialog("Heartopia", "Guten Morgen, ihr beiden!", "", [], "Mobai")
    assert p._cast() == {"Mobai"}


def test_the_pipeline_gives_a_line_its_speaker_back():
    eng = Fixed(Line("Elsasani G Ups, das hatte ich ganz vergessen ...", .98, (168, 91, 607, 121)))
    eng.calls = 0
    p = make(eng=eng, names=frozenset(CAST))
    seen = []
    p.on_event = seen.append
    step(p, 0)
    for _ in range(4):
        step(p)
    assert seen and seen[0].speaker == "Elsasani" and seen[0].de.startswith("Ups")


# --- the translator's own symbols --------------------------------------------------------------------------------------
class Says:
    def __init__(self, *outs):
        self.outs, self.asked = list(outs), []

    def translate(self, text):
        self.asked.append(text)
        return self.outs.pop(0)


def test_the_unknown_symbol_stands_for_a_dash():
    assert polish.tidy("Переход к Базару ⁇  это первый шаг") == "Переход к Базару — это первый шаг"
    assert polish.tidy("Информационная панель 3 H⁇x.") == "Информационная панель 3 Hx."


def test_a_translation_with_german_left_in_it_is_done_again_in_pieces():
    tr = Says("Auf zum Galaktischen Базар, поехали!", "На галактический базар,", "поехали!")
    de = "Auf zum Galaktischen Basar, los geht's!"
    assert polish.translate_line(tr, de) == "На галактический базар, поехали!"
    assert len(tr.asked) == 3


def test_names_and_loan_words_are_no_left_overs():
    assert not polish.left_over("Gib das Loomix Co. und Glenn.", "Отдай это Loomix Co. и Glenn.", {"Glenn"})
    tr = Says("Привет, Mobai!")
    assert polish.translate_line(tr, "Hallo, Mobai!", {"Mobai"}) == "Привет, Mobai!" and len(tr.asked) == 1


def test_letters_that_are_never_german_are_put_right():
    assert clean("Dies ist die Tafel von 3 Həx.") == "Dies ist die Tafel von 3 Hex."
    assert clean("Café und Größe") == "Café und Größe"
