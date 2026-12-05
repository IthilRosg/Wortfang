"""Regressions found on real Petit Planet screenshots (the images themselves are not in the repository)."""
from __future__ import annotations

from wortfang.ocr import Line, _join
from wortfang.region import DEFAULT, Region


def _line(text: str, y0: float, y1: float, x0: float = 170, x1: float = 690) -> Line:
    return Line(text, 0.99, (x0, y0, x1, y1))


def test_reading_order_survives_a_font_size_change_inside_one_bubble():
    # Measured boxes of a bubble whose first lines are small and the rest larger: dividing y by the height used to
    # put the larger rows first.
    lines = [_line("Ah, es tut mir so leid!", 56, 74), _line("Lagers fertig. Also ...", 80, 100),
             _line("einen kleinen Moment warten?", 103, 133), _line("Kartons wegräumen, dann", 136, 164),
             _line("und die Tische und Stühle", 169, 191), _line("mich...", 200, 223, x1=247)]
    assert _join(list(reversed(lines))) == (
        "Ah, es tut mir so leid! Lagers fertig. Also ... einen kleinen Moment warten? "
        "Kartons wegräumen, dann und die Tische und Stühle mich...")


def test_boxes_on_one_row_go_left_to_right_even_when_a_few_pixels_apart():
    right = _line("Welt", 102, 121, x0=300, x1=360)
    left = _line("Hallo", 100, 120, x0=100, x1=200)
    assert _join([right, left]) == "Hallo Welt"


def test_petit_planet_has_a_region_preset():
    from wortfang.region import PRESETS
    assert Region(*PRESETS["petitplanet.exe"]) == Region(*DEFAULT)


def test_default_region_covers_bubble_and_subtitles_but_not_the_upper_screen():
    r = Region(*DEFAULT)
    assert r.x <= 0.17 and r.x + r.w >= 0.83          # subtitles are centred and wide
    assert r.y <= 0.76 and r.y + r.h >= 0.985          # name plate at 0.76 down to the bottom of the bubble
    assert r.y >= 0.7                                    # quest list and hints stay out
