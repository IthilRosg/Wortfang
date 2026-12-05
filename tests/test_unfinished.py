"""A line that stops mid-sentence is read once more: the game may pause while typing (live run: «…einzurichten. Ru»)."""
from __future__ import annotations

from test_stage2 import make, step

FULL = "Hoho! Ich mache mich sofort daran, die Informationstafel des Planeten einzurichten. Ruht euch aus."
CUT = "Hoho! Ich mache mich sofort daran, die Informationstafel des Planeten einzurichten. Ru"


def events(p, n=10):
    got = []
    step(p, 0)
    for _ in range(n):
        ev = step(p, 0.5)
        if ev:
            got.append(ev)
    return got


def test_a_cut_off_line_is_replaced_by_the_full_one():
    p = make()
    p.engine.body = CUT
    step(p, 0)
    step(p)                                        # read: the text stops at «Ru», it is held back
    assert p.status.recorded == 0
    p.engine.body = FULL                           # the game went on typing, too few pixels to notice
    got = [ev for ev in (step(p, 0.5) for _ in range(8)) if ev]
    assert [e.de for e in got] == [FULL]


def test_an_unfinished_line_that_stays_the_same_is_stored_once():
    p = make()
    p.engine.body = "Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum"
    got = events(p)
    assert len(got) == 1 and p.status.recorded == 1
    assert p.engine.calls == 2                     # the first look and the one recheck
