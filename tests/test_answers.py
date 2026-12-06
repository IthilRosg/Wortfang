"""The player's answer buttons (white text on dark plates next to the character) are recorded as lines of the player."""
from __future__ import annotations

import numpy as np
from test_stage2 import Eng, Src, make, noise, step

from wortfang.ocr import Line, group_buttons, read_dialog
from wortfang.region import Region, answers_region

ANSWERS = Region(0.5, 0.3, 0.4, 0.4)             # on the 400x300 test picture: x 200..360, y 90..210 (crop 160x120)
OPTIONS = ["Klar, machen wir!", "Du kennst mich doch!", "Ich bin wirklich glücklich, hier mit euch", "allen zu sein"]
# the third button wraps onto two rows that touch; the gaps between buttons are clear
BOXES = [(10, 8, 120, 28), (10, 48, 140, 68), (10, 88, 150, 108)]
WRAPPED = (10, 106, 100, 126)


def picture(seed: int = 1, dark: bool = True) -> np.ndarray:
    img = noise(seed)
    if dark:
        img[90:210, 200:360] = 40
    return img


class Buttons:
    """The dialogue crop reads as the usual line, the answers crop as the buttons."""
    def __init__(self, texts=OPTIONS):
        self.texts, self.main = texts, Eng()
        self.calls = 0

    @staticmethod
    def is_answers(img):
        return img.shape[1] / img.shape[0] < 2         # 160x120 at any scale; the dialogue crop is wide and flat

    def read(self, img):
        if not self.is_answers(img):
            return self.main.read(img)
        self.calls += 1
        boxes = BOXES + [WRAPPED]
        return [Line(t, .98, b) for t, b in zip(self.texts, boxes)]


def pipe(eng=None, **kw):
    seen: list = []
    p = make(src=Src(picture()), eng=eng or Buttons(), answers=ANSWERS, on_event=seen.append, **kw)
    p.seen = seen
    return p


def run(p, n=8):
    """Poll for a while; the events of both looks reach on_event (poll() returns only one of them)."""
    start = len(p.seen)
    step(p, 0)
    for _ in range(n):
        step(p)
    return p.seen[start:]


def test_every_button_is_a_line_of_the_player():
    p = pipe()
    evs = run(p)
    answers = [e for e in evs if e.speaker == "Игрок"]
    assert [e.de for e in answers] == ["Klar, machen wir!", "Du kennst mich doch!",
                                      "Ich bin wirklich glücklich, hier mit euch allen zu sein"]
    assert all(e.is_new for e in answers)
    assert any(e.speaker == "Elsasani" for e in evs)                 # the dialogue itself is still recorded
    assert p.status.recorded == 4


def test_the_same_buttons_are_not_stored_twice():
    p = pipe()
    run(p)
    p.source.image = picture(2)                                       # the scene moves, the buttons stay
    run(p)
    assert p.status.recorded == 4


def test_dark_plates_only():
    img = picture(dark=False)                                         # same text on a busy bright scene
    assert read_dialog(Buttons(), img[90:210, 200:360], answers=True) is None
    r = read_dialog(Buttons(), picture()[90:210, 200:360], answers=True)
    assert r and r.text.split("\n")[-1].endswith("allen zu sein") and r.speaker == ""


def test_buttons_are_split_by_the_gaps_between_them():
    lines = [Line("a", .9, b) for b in BOXES + [WRAPPED]]
    assert [len(g) for g in group_buttons(lines)] == [1, 1, 2]


def test_junk_on_a_dark_plate_is_dropped_but_real_answers_stay():
    p = pipe(Buttons(["Klar, machen wir!", "Xqzkw", "Ill iiiii", "lil"]))
    texts = [e.de for e in run(p) if e.speaker == "Игрок"]
    assert texts == ["Klar, machen wir!"]


def test_the_answer_look_never_breaks_the_dialogue_capture():
    class Broken(Buttons):
        def read(self, img):
            if self.is_answers(img):
                raise RuntimeError("boom")
            return super().read(img)

    p = pipe(Broken())
    evs = run(p)
    assert any(e.speaker == "Elsasani" for e in evs)


def test_pause_stops_both_looks():
    p = pipe()
    p.pause()
    assert run(p) == []
    assert p._answers._paused


def test_only_games_with_a_preset_look_for_answers():
    assert answers_region("PetitPlanet.exe") is not None
    assert answers_region("xdt.exe") is None


def test_an_answer_menu_that_is_up_for_a_second_or_so_is_read_in_time():
    # live (16:9): the player picked an answer within 1.4 s; plates are looked for every 0.5 s and the shape had to
    # stay put for 0.8 s more, so the reading never even started. The answer look settles sooner than the dialogue.
    p = pipe()
    assert p._answers.still.still_for < p.still.still_for
    step(p, 0)
    for _ in range(4):                                                # 1.0 s of 0.25 s looks
        step(p, 0.25)
    assert [e.de for e in p.seen if e.speaker == "Игрок"][:1] == ["Klar, machen wir!"]


class Plates:
    """Finds a dark plate wherever it is asked to (the shape test is not what is tested here)."""
    def __init__(self):
        self.looks = 0

    def find(self, crop):
        self.looks += 1
        return [(0, 0, crop.shape[1], crop.shape[0])]


def with_plates(bubble: bool):
    from test_bubble import scene

    from wortfang.bubble import CREAM
    img = scene(1, bubble=bubble, text=3)
    img[90:210, 200:360] = 40
    plates = Plates()
    p = make(src=Src(img), eng=Buttons(), answers=ANSWERS, plate=CREAM, buttons=plates, on_event=lambda e: None)
    seen: list = []
    p.on_event = seen.append
    p.seen, p.plates = seen, plates
    return p


def test_dark_plates_count_as_answers_only_while_a_speech_bubble_is_up():
    # live (16:9): "F Aufheben" and the dark header of a discovery card are plates too: 47 of 58 plate frames were
    # such prompts, while every real menu (83 + 11 frames) was shown together with a bubble
    p = with_plates(bubble=False)
    assert [e for e in run(p, 12) if e.speaker == "Игрок"] == []
    assert p.plates.looks == 0                      # and nothing is even looked for
    p = with_plates(bubble=True)
    assert [e.de for e in run(p, 12) if e.speaker == "Игрок"][:1] == ["Klar, machen wir!"]
