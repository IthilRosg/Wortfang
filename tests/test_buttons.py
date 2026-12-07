"""Answer buttons are found by their plates (one dark colour, light letters) before any OCR is started."""
from __future__ import annotations

import numpy as np
from test_answers import ANSWERS, BOXES, OPTIONS, Buttons as Reader
from test_stage2 import Src, make, noise, step

from wortfang.buttons import BUTTONS, Buttons, buttons_for

PLATE = (53, 46, 42)


def plate_picture(h: int = 300, w: int = 400, box=(40, 60, 240, 130), text: bool = True, seed: int = 1) -> np.ndarray:
    """A meadow with one answer plate in it: the plate's colour, letters as light bars."""
    img = np.full((h, w, 3), (120, 140, 90), np.uint8)               # a meadow
    x0, y0, x1, y1 = box
    img[y0:y1, x0:x1] = PLATE
    if text:
        for x in range(x0 + 12, x1 - 12, 9):
            img[y0 + 22:y0 + 48, x:x + 4] = 240
    return img


def test_a_plate_with_letters_is_found_where_it_is():
    (x0, y0, x1, y1), = Buttons().find(plate_picture())
    assert abs(x0 - 40) <= 6 and abs(y0 - 60) <= 6 and abs(x1 - 240) <= 6 and abs(y1 - 130) <= 6


def test_a_busy_scene_an_empty_plate_and_a_small_one_are_not_answers():
    b = Buttons()
    assert b.find(noise(1)) == []
    assert b.find(plate_picture(text=False)) == []                    # a dark panel with nothing written on it
    assert b.find(plate_picture(box=(40, 60, 70, 90))) == []          # too small for a button
    dark = noise(1)
    dark[60:130, 40:240] = 40                                         # a dark popup of another colour
    assert b.find(dark) == []


def test_a_one_line_prompt_with_a_key_cap_is_not_an_answer():
    img = noise(1)
    img[100:178, 80:140] = (20, 20, 20)                               # plain dark square that is no plate
    img[120:160, 100:110] = 250                                       # ...with a white "F"
    img[100:178, 140:380] = PLATE                                     # the prompt plate, right of the key cap
    for x in range(160, 360, 9):
        img[125:155, x:x + 4] = 240
    assert Buttons().find(img) == []


def test_stacked_buttons_of_different_width_are_found_one_by_one():
    """A narrow "Ja!" over a wide button closer than the closing reaches is one blob: cut it into the two plates. The
    dark character beside the stack must not make the upper (one-line) plate pass for a key-cap prompt."""
    img = np.full((300, 400, 3), (120, 140, 90), np.uint8)
    img[66:102, 75:92] = (20, 20, 20)                                 # the character's dark shoulder just left of it
    for (x0, y0, x1, y1) in ((100, 60, 160, 108), (100, 120, 280, 168)):      # a 12 px gap between the plates
        img[y0:y1, x0:x1] = PLATE
        for x in range(x0 + 10, x1 - 10, 9):
            img[y0 + 12:y0 + 36, x:x + 4] = 240
    found = Buttons().find(img)
    assert len(found) == 2
    (a0, _, a1, _), (b0, _, b1, _) = sorted(found, key=lambda f: f[1])
    assert abs((a1 - a0) - 60) <= 8 and abs((b1 - b0) - 180) <= 8     # each one to the extent of its own plate


def test_the_second_look_reads_only_the_part_that_holds_the_plates():
    p, _ = pipe(True)
    p = p._answers                                                    # the second look, the one with the plate finder
    img = answers_picture(True)
    crop = p._plates_crop(img)
    assert crop.shape[0] < img.shape[0] and crop.shape[1] < img.shape[1]
    assert crop.shape[0] >= 100 and crop.shape[1] >= 140              # all the plates are inside it
    empty = answers_picture(False)
    assert p._plates_crop(empty) is empty                             # nothing found: the whole area, as before


def test_only_petit_planet_has_buttons():
    assert buttons_for("PetitPlanet.exe") is BUTTONS["petitplanet.exe"]
    assert buttons_for("xdt.exe") is None


# --- in the pipeline: no plate on screen, no reading of the answers ----------------------------------------------------
def answers_picture(plates: bool, seed: int = 1) -> np.ndarray:
    img = noise(seed)
    img[90:210, 200:360] = PLATE if plates else 40
    if plates:
        for x0, y0, x1, y1 in BOXES:
            for x in range(x0 + 6, x1 - 6, 9):
                img[90 + y0 + 4:90 + y1 - 4, 200 + x:200 + x + 4] = 240
    return img


def pipe(plates: bool):
    eng, seen = Reader(), []
    p = make(src=Src(answers_picture(plates)), eng=eng, answers=ANSWERS, on_event=seen.append,
             buttons=Buttons(min_h=4, pill_h=0))
    p.seen = seen
    return p, eng


def test_answers_are_read_when_the_plates_are_there():
    p, eng = pipe(True)
    step(p, 0)
    for _ in range(8):
        step(p)
    assert eng.calls >= 1
    assert [e.de for e in p.seen if e.speaker == "Игрок"][:2] == OPTIONS[:2]


def test_a_dark_area_without_plates_costs_no_answer_reading():
    p, eng = pipe(False)
    step(p, 0)
    for _ in range(30):
        step(p)
    assert eng.calls == 0 and all(e.speaker != "Игрок" for e in p.seen)


def test_the_dialogue_read_does_not_see_the_answer_plates():
    p, _ = pipe(True)                                                 # the first pipeline owns the second look
    img = answers_picture(True)
    out = p._unplated(img)
    assert out is not img and (out[90:210, 200:360] == 255).mean() > 0.9      # painted over, the original is intact
    assert (img[90:210, 200:360] != 255).any()
    plain = answers_picture(False)
    assert p._unplated(plain) is plain                                # no plates: untouched
