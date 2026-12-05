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
