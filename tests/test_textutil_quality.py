from wortfang.quality import assess, is_dialog
from wortfang.textutil import clean, fold, repair_text, repair_word

REF = ("Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum und halte Ausschau, "
       "was da so wild los ist! Ähm, nein, ich meine, ich beseitige alle Gefahren!")


def test_clean_joins_hyphenated_linebreak():
    assert clean("Gefah-\nren   überall") == "Gefahren überall"


def test_fold_ignores_ocr_confusions():
    assert fold("einfach") == fold("elnfach") == fold("eInfach")
    assert fold("Ich") == fold("lch")
    assert fold("Tom") == fold("Torn")


def test_repair_known_ocr_errors():
    assert repair_word("elnfach") == "einfach"
    assert repair_word("egall") == "egal"
    assert repair_word("lch") == "Ich" or repair_word("lch") == "ich"  # i-like swap, case kept sane
    assert repair_word("Elsasani") == "Elsasani"        # names are left alone
    assert repair_word("Gegend") == "Gegend"


def test_repair_text_keeps_punctuation():
    assert repair_text("Ach, egall! Das ist elnfach.") == "Ach, egal! Das ist einfach."


def test_reference_dialog_accepted():
    q = assess(REF)
    assert q.ok and q.known_ratio > 0.8


def test_garbage_rejected():
    for junk in ("Ill iiiii lil", "leh n s en ee ee hsn", "x", "Ok", "|||| !!!! llll"):
        assert not is_dialog(junk), junk


def test_low_confidence_rejected():
    assert not is_dialog(REF, confidence=0.3)
    assert is_dialog(REF, confidence=0.95)


def test_short_real_line_accepted():
    assert is_dialog("Wo bist du gewesen?")


def test_glued_words_are_split_only_when_both_halves_are_words():
    from wortfang.textutil import repair_text
    assert repair_text("Probleme in derStadt hast") == "Probleme in der Stadt hast"
    for keep in ("McDonald", "iPhone", "YouTube", "Wortfang", "Heartopia"):
        assert repair_text(keep) == keep


def test_names_and_interjections_do_not_count_against_the_language():
    line = "Ui! Hallo, IthilRosg."              # "Ui" is rare, the player's name is made up (a capital inside)
    assert assess(line).ok and assess(line).known_ratio == 1.0
    assert assess("Hoho, Mobai wartet auf dich.", names={"Mobai"}).ok
    assert assess("Mobai Tisch Hallo.", names={"mobai"}).known_ratio == 1.0
    assert not assess("Xqzv Plmk Wrtz.", names={"Mobai"}).ok            # names only excuse names


def test_a_line_under_a_name_plate_may_be_one_short_word():
    assert not assess("Ja.", confidence=0.99).ok                       # alone on screen it is a HUD scrap
    assert assess("Ja.", confidence=0.99, plated=True).ok
    assert assess("Hm?", confidence=0.99, plated=True).ok
    assert not assess("Ja.", confidence=0.6, plated=True).ok           # ...but the reading has to be sure
    assert not assess("Menü", confidence=0.99, plated=True).ok         # no sentence end: still a label
    assert not assess("l", confidence=0.99, plated=True).ok


def test_an_answer_button_may_be_a_lone_noun_or_a_short_word():
    assert assess("Standspiegel", confidence=0.99, choice=True).ok
    assert assess("Ja.", confidence=0.99, choice=True).ok
    assert assess("Nein.", confidence=0.99, choice=True).ok
    assert not assess("Standspiegel", confidence=0.5, choice=True).ok
    assert not assess("Ill il", confidence=0.99, choice=True).ok       # glyph noise stays out
    assert not assess("Standspiegel", confidence=0.99).ok              # a body line is judged as before
