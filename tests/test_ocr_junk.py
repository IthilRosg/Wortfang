"""The detector runs on the crop as it is (max 960): the blinking "next" arrow then shows up as a stray "O"."""
from __future__ import annotations

import numpy as np

from wortfang.ocr import Line, RapidEngine, read_dialog

NAME = Line("Mobai", 1.0, (162, 21, 256, 61))
BODY = Line("Diese Flasche mit Luca hat sich gefüllt, hast.", 1.0, (168, 91, 607, 121))


class Fixed:
    def __init__(self, *lines):
        self.lines = list(lines)

    def read(self, img):
        return self.lines


def read(*lines):
    return read_dialog(Fixed(*lines), np.zeros((246, 870, 3), np.uint8))


def test_the_arrow_read_as_a_few_round_letters_is_not_part_of_the_text():
    for junk in ("O", "0", "ooo", ".."):
        r = read(NAME, BODY, Line(junk, 0.6, (421, 223, 450, 245)))
        assert r and r.speaker == "Mobai" and r.text == BODY.text


def test_a_sure_reading_of_the_same_shape_is_kept():  # (away from the arrow)
    r = read(NAME, BODY, Line("O", 0.95, (60, 223, 90, 245)))
    assert r and r.text.endswith(" O")


def test_ordinary_short_words_are_not_junk():
    r = read(NAME, Line("Oh", 0.6, (168, 91, 222, 121)))
    assert r and r.text == "Oh"


def test_only_junk_is_nothing_to_read():
    assert read(Line("O", 0.5, (421, 223, 450, 245))) is None


def test_the_detector_limits_the_longest_side_not_the_shortest(monkeypatch):
    seen = {}

    class Fake:
        def __init__(self, params):
            seen.update(params)

        def __call__(self, img):
            return None

    import rapidocr
    monkeypatch.setattr(rapidocr, "RapidOCR", Fake)
    assert RapidEngine().read(np.zeros((8, 8, 3), np.uint8)) == []
    assert seen["Det.limit_type"] == "max" and seen["Det.limit_side_len"] == 960


def test_the_arrow_is_dropped_by_its_place_even_when_the_recogniser_is_sure_of_it():
    r = read(NAME, BODY, Line("0", 0.94, (424, 229, 446, 245)))        # live: up to 0.94 on some frames of the blink
    assert r and r.text == BODY.text


def test_a_sure_junk_shaped_line_elsewhere_stays():
    r = read(NAME, BODY, Line("O", 0.95, (60, 130, 90, 160)))
    assert r and r.text.endswith(" O")


def test_a_line_that_has_only_just_started_typing_still_has_its_name_plate_split_off():
    r = read(Line("Yunguo", 1.0, (166, 23, 271, 62)), Line("Sie hat mich gebe", 1.0, (168, 73, 420, 101)))
    assert r and r.speaker == "Yunguo" and r.text == "Sie hat mich gebe"


def test_chinese_glyphs_are_never_german_a_lone_one_is_dropped_and_a_glued_one_cut_out():
    # live (16:9): the "next" arrow was read as "一" and ended up in the notebook and the translation
    r = read(NAME, BODY, Line("一", 0.7, (424, 229, 446, 245)))
    assert r and r.text == BODY.text
    r = read(NAME, Line("福 Hallo, wie geht es dir heute?", 0.95, (168, 91, 607, 121)))
    assert r and r.text == "Hallo, wie geht es dir heute?"
    assert read(Line("茶", 0.9, (300, 100, 340, 140))) is None
