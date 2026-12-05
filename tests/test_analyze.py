from wortfang.analyze import analyze

REF = ("Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum und halte Ausschau, "
       "was da so wild los ist! Ähm, nein, ich meine, ich beseitige alle Gefahren!")


def disp(res):
    return [c.display for c in res.candidates]


def test_reference_line_general_mechanism():
    res = analyze(REF, speaker="Elsasani")
    d = disp(res)
    assert "Ausschau halten" in d                  # idiom, found by lemma co-occurrence, not regex on the line
    assert "herumdüsen" in d                        # separable verb split by "und halte Ausschau"
    assert "pflücken" in d and "beseitigen" in d and "Gefahr" in d
    assert "Elsasani" not in d
    assert "ich" not in d and "einfach" not in d  # too common
    # words covered by a phrase are not repeated on their own
    assert "halten" not in d and "Ausschau" not in d
    assert len(d) <= 9


def test_separable_verb_found_by_rule():
    d = disp(analyze("Ich fange morgen früh mit der Arbeit an."))
    assert "anfangen" in d
    d = disp(analyze("Heute stehe ich schon um sechs Uhr auf."))
    assert "aufstehen" in d


def test_rare_directional_particle_accepted():
    d = disp(analyze("Wir düsen einfach herum."))
    assert "herumdüsen" in d


def test_auxiliary_and_zu_do_not_form_phrases():
    d = disp(analyze("Es ist Zeit, das zu sein."))
    assert not any(x in d for x in ("zusein",))


def test_names_known_and_noise_filtered():
    res = analyze("Elsasani trifft Ludmilla im Garten.", names={"Ludmilla"})
    assert "Elsasani" in res.skipped or "Ludmilla" in res.skipped
    assert all(c.display not in ("Ludmilla",) for c in res.candidates)
    res = analyze(REF, known={"pflücken"})
    assert "pflücken" not in disp(res) and res.skipped["pflücke"] == "known"


def test_level_threshold():
    easy = disp(analyze(REF, max_zipf=7.0, limit=50))
    hard = disp(analyze(REF, max_zipf=4.0, limit=50))
    assert len(easy) >= len(hard)
    assert "Gefahr" in easy and "Gefahr" not in hard


def test_known_phrase_is_not_suggested_again():
    assert "Ausschau halten" not in disp(analyze(REF, known={"Ausschau halten"}))


def test_rare_words_first():
    words = [c for c in analyze(REF).candidates if c.kind == "word"]
    assert [c.zipf for c in words] == sorted(c.zipf for c in words)
