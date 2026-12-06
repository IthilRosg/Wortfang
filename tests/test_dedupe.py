from wortfang.dedupe import Stabilizer, grows, related

LINE = "Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum."


def test_related_exact_and_noisy():
    assert related(LINE, LINE.upper())
    assert related(LINE, LINE.replace("einfach", "elnfach"))


def test_short_noisy_lines_match():  # bug B5
    assert related("Ich bin müde.", "lch bin müde!")
    assert related("Wo bist du?", "Wo bist du")


def test_different_lines_not_related():
    assert not related("Ich bin müde.", "Ich bin hungrig.")
    assert not related("Ich habe 3 Äpfel.", "Ich habe 5 Äpfel.")


def test_typing_progress_is_related_but_growth():
    a, b = "Während ich Obst pflücke", "Während ich Obst pflücke, düse ich herum"
    assert related(a, b) and grows(a, b) and not grows(b, a)


def test_stabilizer_emits_once_after_two_agreeing_reads():
    s = Stabilizer()
    assert s.feed(LINE) is None
    assert s.feed(LINE) == LINE
    assert s.feed(LINE) is None            # same line again: no duplicate
    assert s.feed(LINE.replace("einfach", "elnfach")) is None


def test_stabilizer_ignores_typing_in_progress():
    s = Stabilizer()
    words = LINE.split()
    out = [s.feed(" ".join(words[:i])) for i in range(3, len(words) + 1)]
    assert not any(out)                       # still growing every frame
    assert s.feed(LINE) == LINE               # settles


def test_stabilizer_emits_full_line_after_partial_was_emitted():
    s = Stabilizer()
    part = "Während ich Obst pflücke, düse ich"
    s.feed(part); assert s.feed(part) == part
    s.feed(LINE); assert s.feed(LINE) == LINE


def test_stabilizer_resets_on_garbage_and_new_line():
    s = Stabilizer()
    s.feed(LINE); s.feed("Ill iiiii lil")
    assert s.feed(LINE) is None               # count restarted
    assert s.feed("Das ist ein ganz anderer Satz.") is None
    assert s.feed("Das ist ein ganz anderer Satz.") == "Das ist ein ganz anderer Satz."


def test_a_closed_answer_set_shown_again_is_a_new_appearance():
    s = Stabilizer(confirmations=1)
    asked = "Ja, das passt. Nein."
    assert s.feed(asked, "Игрок", choice=True) == asked
    assert s.feed(asked, "Игрок", choice=True) is None        # still on screen: a re-read
    s.forget()                                                # the plates went away
    assert s.feed(asked, "Игрок", choice=True) == asked
    assert s.feed("Ja.", "Игрок", choice=True) == "Ja."       # one short word is a line of its own for a button
