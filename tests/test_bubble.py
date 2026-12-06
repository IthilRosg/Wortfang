"""The speech bubble is a cream plate: settle is judged inside it, a moving scene behind it is ignored."""
from __future__ import annotations

import numpy as np
from test_stage2 import Eng, Src, make, noise, step

from wortfang.bubble import CREAM, plate_for

CREAM_RGB = (245, 235, 205)


def backdrop(seed: int) -> np.ndarray:
    """A busy scene that changes with the seed: coloured patches 24 px wide (grass and fur have no letter-like edges)."""
    cells = np.random.default_rng(seed).integers(0, 220, (13, 17, 3), dtype=np.uint8)
    return np.kron(cells, np.ones((24, 24, 1), np.uint8))[:300, :400].copy()


def scene(seed: int, bubble: bool = True, text: int = 0) -> np.ndarray:
    """Busy background on the 400x300 test picture; a cream bubble over the dialogue box (crop x 64..336, y 225..297)."""
    img = backdrop(seed)
    if bubble:
        img[232:290, 80:320] = CREAM_RGB
        img[250:262, 100:100 + 20 * text] = (90, 60, 40)        # the typed text: `text` blocks of dark brown
    return img


class MovingSubs(Src):
    def __init__(self):
        super().__init__(subtitles(1))

    def latest(self):
        self.image = subtitles(self.seq + 2)
        return super().latest()


class Moving(Src):
    """The scene behind the bubble changes on every look, the bubble does not."""
    def __init__(self, **kw):
        super().__init__(scene(1, **kw))
        self.kw = kw

    def latest(self):
        self.image = scene(self.seq + 2, **self.kw)
        return super().latest()


def crop(img):
    return img[225:297, 64:336]


def test_a_bubble_is_found_and_the_plain_scene_is_not():
    assert CREAM.thumb(crop(scene(1)))[1]
    assert not CREAM.thumb(crop(scene(1, bubble=False)))[1]


def test_a_cream_menu_panel_off_to_the_side_is_no_bubble():
    # live 16:9: crafting list and cards are cream too (15-18% of the crop) and were read as lines without a speaker
    img = backdrop(1)
    img[226:296, 64:150] = CREAM_RGB                      # 32% of the crop, none of it in the middle columns
    assert CREAM.mask(crop(img)).mean() > CREAM.present
    assert not CREAM.thumb(crop(img))[1]


def subtitles(seed: int = 1) -> np.ndarray:
    """No bubble: a line of white letters (bars 2 px wide) straight on the scene, low in the dialogue box."""
    img = backdrop(seed)
    for x in range(90, 310, 5):
        img[270:282, x:x + 2] = 255
        img[270:282, x + 2:x + 3] = 0
    return img


def test_cut_scene_subtitles_count_as_something_to_read_a_bare_scene_does_not():
    _, found = CREAM.thumb(crop(subtitles()))
    assert found
    assert not CREAM.thumb(crop(scene(1, bubble=False)))[1]


def test_subtitles_are_judged_by_the_text_rows_not_the_moving_scene_behind():
    a, b = (CREAM.thumb(crop(subtitles(s)))[0] for s in (1, 2))
    assert int((np.abs(a - b) > 40).sum()) < 6


def test_a_bare_scene_is_never_read_and_costs_no_ocr():
    p = make(src=Moving(bubble=False), plate=CREAM)
    for _ in range(80):
        step(p)
    assert p.engine.calls == 0 and p.status.recorded == 0


def test_subtitles_over_a_moving_scene_are_read_and_recorded():
    p = make(src=MovingSubs(), plate=CREAM)
    got = [ev for ev in (step(p) for _ in range(5)) if ev]
    assert got and got[0].is_new and p.engine.calls == 1


def test_the_scene_behind_the_bubble_does_not_change_the_thumbnail():
    a, b = (CREAM.thumb(crop(scene(s)))[0] for s in (1, 2))
    assert int((np.abs(a - b) > 40).sum()) < 6
    c = CREAM.thumb(crop(scene(1, text=6)))[0]
    assert int((np.abs(a - c) > 40).sum()) >= 6                   # but typing inside it does


def test_only_petit_planet_has_a_plate():
    assert plate_for("PetitPlanet.exe") is CREAM
    assert plate_for("xdt.exe") is None


def test_a_bubble_over_a_moving_scene_is_read_when_it_settles_not_when_the_wait_runs_out():
    p = make(src=Moving(), plate=CREAM)
    step(p, 0)
    ev = step(p)
    assert ev and ev.is_new and p.engine.calls == 1               # one second later, not after max_wait (6 s)


def test_without_a_plate_the_same_scene_waits_for_max_wait():
    p = make(src=Moving())
    step(p, 0)
    for _ in range(4):
        step(p)
    assert p.engine.calls == 0                                    # the moving scene never settles...
    for _ in range(4):
        step(p)
    assert p.engine.calls >= 1                                    # ...so only max_wait gets it read


class Maybe(Eng):
    """Reads nothing while `empty` is set."""
    empty = False

    def read(self, img):
        return [] if self.empty else super().read(img)


def test_a_bubble_appearing_after_a_bare_scene_is_read_within_a_few_seconds():
    eng = Maybe()
    src = Moving(bubble=False)
    p = make(src=src, eng=eng, plate=CREAM)
    for _ in range(12):                                           # nothing but scene: no reading at all
        step(p)
    assert eng.calls == 0
    src.kw = {"bubble": True}
    got = [ev for ev in (step(p) for _ in range(4)) if ev]
    assert got and got[0].de                                      # read within a few seconds, not after a minute


def test_the_line_held_back_is_stored_when_the_bubble_goes():
    eng = Eng(body="Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum")
    src = Moving()
    p = make(src=src, eng=eng, plate=CREAM)
    step(p, 0)
    step(p)                                                       # unfinished line: held for a recheck
    assert p.status.recorded == 0
    src.kw = {"bubble": False}
    got = [ev for ev in (step(p, 0.5) for _ in range(6)) if ev]
    assert len(got) == 1 and p.status.recorded == 1


ARROW_RGB = (255, 234, 119)


class Typing(Src):
    """The text of the bubble grows by a block on every look (the picture never settles); `arrow` shows the "next" arrow."""
    arrow = False

    def __init__(self):
        super().__init__(scene(1))
        self.k = 0

    def latest(self):
        self.k += 0 if self.arrow else 1                          # typing is over once the arrow shows
        img = scene(1, text=min(self.k, 11))
        if self.arrow:
            img[280:287, 195:205] = ARROW_RGB
        self.image = img
        return super().latest()


def test_the_next_arrow_is_seen_only_in_its_colour_and_place():
    img = scene(1)
    assert not CREAM.cue(crop(img))
    img[280:287, 195:205] = ARROW_RGB
    assert CREAM.cue(crop(img))
    other = scene(1)
    other[280:287, 195:205] = (200, 160, 60)                      # a golden object, not the arrow
    assert not CREAM.cue(crop(other))


def test_a_line_is_read_the_moment_the_arrow_shows_not_after_the_settle_wait():
    src = Typing()
    p = make(src=src, plate=CREAM)
    for _ in range(5):                                            # typing: no settle, no reading
        step(p, 0.25)
    assert p.engine.calls == 0
    src.arrow = True
    ev = step(p, 0.25)
    assert ev and ev.is_new and p.engine.calls == 1               # the line is complete: read at once, once
    for _ in range(3):
        step(p, 0.25)
    assert p.engine.calls == 1


def bubble_with_arrow(on: bool, text: int = 4) -> np.ndarray:
    """The bubble runs down to the bottom of the crop and the arrow blinks there: yellow, then a dark outline."""
    img = scene(1, text=text)
    img[232:297, 80:320] = CREAM_RGB
    img[250:262, 100:100 + 20 * text] = (90, 60, 40)
    img[289:296, 195:206] = ARROW_RGB if on else (90, 60, 40)
    return img


def test_the_blinking_arrow_does_not_change_the_settle_picture():
    from dataclasses import replace
    on, off = bubble_with_arrow(True), bubble_with_arrow(False)
    a, b = (CREAM.thumb(crop(x))[0] for x in (on, off))
    assert int((np.abs(a - b) > 40).sum()) < 6                    # the blink is out of the picture...
    bare = replace(CREAM, arrow_zone=None)
    c, d = (bare.thumb(crop(x))[0] for x in (on, off))
    assert int((np.abs(c - d) > 40).sum()) >= 6                   # ...(and it is the mask that does it)
    e = CREAM.thumb(crop(bubble_with_arrow(True, text=8)))[0]
    assert int((np.abs(a - e) > 40).sum()) >= 6                   # typing in the bubble still counts


class Blinking(Src):
    """A finished line with the arrow blinking on every look."""
    def __init__(self):
        super().__init__(bubble_with_arrow(True))
        self.k = 0

    def latest(self):
        self.k += 1
        self.image = bubble_with_arrow(self.k % 2 == 0)
        return super().latest()


def test_a_bubble_left_open_is_read_once_not_again_every_max_wait():
    p = make(src=Blinking(), plate=CREAM)
    for _ in range(4):
        step(p, 0.25)
    calls = p.engine.calls
    assert calls >= 1
    for _ in range(400):                                          # 100 s of an unchanged bubble with a blinking arrow
        step(p, 0.25)
    assert p.engine.calls == calls
