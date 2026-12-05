"""Lines the capture used to lose (reported from live play): short replies, lines that differ by one word,
the same words said by two characters, and a line the player clicked past while OCR was still running."""
from __future__ import annotations

import pytest
from test_stage2 import Eng, make, noise, step

from wortfang.dedupe import Stabilizer, related
from wortfang.quality import assess

A = "Willkommen in Petit Planet, Glenn! Schön, dass du da bist."
B = "Heute sammeln wir Sterne im Garten, weil es so schön sonnig ist."


@pytest.mark.parametrize("reply", ["Ja, gerne!", "Wirklich?", "Alles klar.", "Danke schön!", "Komm mit mir!"])
def test_short_replies_are_dialogue(reply):
    assert assess(reply, confidence=0.95).ok, reply


def test_short_text_still_needs_known_words_and_a_confident_reading():
    assert not assess("Wirklich?", confidence=0.7).ok            # unsure about so little text
    for junk in ("Ok", "x", "Xqz", "Menu", "Inventar", "Xqzkw!", "Ill iiiii lil"):
        assert not assess(junk, confidence=0.99).ok, junk


@pytest.mark.parametrize("a,b", [
    ("Willkommen in Petit Planet, Glenn!", "Willkommen in Petit Planet, Anna!"),
    ("Danke, das war sehr nett von dir.", "Danke, das war sehr lieb von dir."),
])
def test_lines_that_differ_by_a_whole_word_are_different_lines(a, b):
    assert not related(a, b)


def test_ocr_noise_inside_a_word_is_still_the_same_line():
    assert related("Danke, das war sehr nett von dir.", "Danke, das war sehr netl von dir.")
    assert related("Willkommen in Petit Planet, Glenn!", "Wiilkommen in Petit Planet, Glenn!")


def test_same_words_said_by_another_character_are_a_new_line():
    s = Stabilizer(confirmations=1)
    line = "Vielen Dank für deine Hilfe!"
    assert s.feed(line, "Anna") == line
    assert s.feed(line, "Anna") is None                          # the same box read again
    assert s.feed(line, "Glenn") == line                         # somebody else says it


def test_line_clicked_past_during_ocr_is_not_lost():
    p = make()

    class Skipping(Eng):
        def read(self, img):
            out = super().read(img)
            if self.calls == 1:
                self.body = B                                    # the player clicked on while OCR was running
                p.source.image = noise(7)
            return out

    p.engine = Skipping(body=A)
    step(p, 0)
    got = [step(p), step(p, 0), step(p), step(p), step(p)]
    texts = [e.de for e in got if e]
    assert texts == [A, B] and p.status.recorded == 2


class _ChangesDuringOcr(Eng):
    """The picture changes while the first OCR runs and then keeps moving (animated scene behind the bubble)."""
    def __init__(self, pipe, **kw):
        super().__init__(**kw)
        self.pipe = pipe

    def read(self, img):
        out = super().read(img)
        if self.calls == 1:
            self.pipe.source.image = noise(7)
        return out


def test_a_picture_that_changed_during_ocr_does_not_slow_the_next_look():
    p = make()
    p.engine = _ChangesDuringOcr(p, body=A)
    base = p.still.max_wait
    step(p, 0)
    step(p)
    assert p._stale == 1 and p.still.max_wait == base           # live run: it used to double (6 -> 12 -> 24 s)


def test_held_line_is_stored_when_nothing_follows_it():
    p = make()
    p.engine = _ChangesDuringOcr(p, body=A)
    step(p, 0)
    assert step(p) is None and p._held is not None              # read, but the picture moved: held back
    assert step(p, 1.0) is None                                 # a moment later it is still waiting
    ev = step(p, 4.0)                                           # nobody replaced it: it was a line of its own
    assert ev and ev.de == A and p.status.recorded == 1


def test_name_plate_is_split_off_even_when_the_text_has_only_just_started():
    from wortfang.ocr import Line, split_speaker
    name, body = split_speaker([Line("Mobai", .99, (175, 30, 245, 58)), Line("IthilR", .98, (175, 78, 230, 98))])
    assert name == "Mobai" and [l.text for l in body] == ["IthilR"]
    # two short lines of a title card (nothing wider below) must not both be taken apart wrongly: long text stays text
    name, _ = split_speaker([Line("Kapitel", .99, (0, 0, 70, 20)), Line("Der Anfang einer langen Reise", .98, (0, 24, 300, 44))])
    assert name == "Kapitel"                                    # unchanged rule: narrower than half of the text


def test_last_line_of_a_scene_is_kept_when_the_box_closes_during_ocr():
    p = make()

    class Closing(Eng):
        def read(self, img):
            out = super().read(img)
            if self.calls == 1:
                p.source.image = noise(8)
                self.read = lambda img: []                       # the bubble is gone on the next look
            return out

    p.engine = Closing(body=A)
    step(p, 0)
    got = [step(p), step(p, 0), step(p), step(p)]
    assert [e.de for e in got if e] == [A] and p.status.recorded == 1


def test_a_line_typed_out_during_ocr_is_stored_once():
    p = make()
    part = "Heute sammeln wir Sterne im Garten, weil"

    class Typing(Eng):
        def read(self, img):
            out = super().read(img)
            if self.calls == 1:
                self.body = B
                p.source.image = noise(9)
            return out

    p.engine = Typing(body=part)
    step(p, 0)
    got = [step(p), step(p, 0), step(p), step(p)]
    assert [e.de for e in got if e] == [B] and p.status.recorded == 1
