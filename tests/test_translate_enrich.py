import os
from pathlib import Path

import pytest

from wortfang.analyze import Candidate
from wortfang.db import Notebook
from wortfang.dictionary import Dictionary, build
from wortfang.enrich import enrich
from wortfang.translate import Local, Online, split_sentences
from test_dictionary import TEI

LINE = "Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum und halte Ausschau, was da so wild los ist! Ähm, nein, ich meine, ich beseitige alle Gefahren!"


def test_split_sentences():
    assert split_sentences(LINE) == [
        "Ach, egal!",
        "Während ich Obst pflücke, düse ich einfach in der Gegend herum und halte Ausschau, was da so wild los ist!",
        "Ähm, nein, ich meine, ich beseitige alle Gefahren!"]
    assert split_sentences("  ") == []
    assert split_sentences("Es war 3.5 Meter hoch. Ja") == ["Es war 3.5 Meter hoch.", "Ja"]
    assert split_sentences("Hallo...  wirklich?") == ["Hallo... wirklich?"]


class Fake:
    name = "fake"
    def __init__(self): self.words = []
    def translate(self, text): return "T:" + text
    def translate_word(self, word): self.words.append(word); return "авто"


@pytest.fixture
def dic(tmp_path):
    (tmp_path / "t.tei").write_text(TEI, encoding="utf-8")
    build(tmp_path / "t.tei", tmp_path / "d.sqlite")
    d = Dictionary(tmp_path / "d.sqlite")
    yield d
    d.close()


C = lambda lemma, kind="word", hint="": Candidate(lemma, lemma, kind, lemma, 3.0, hint)


def test_enrich_order(dic):
    t = Fake()
    assert enrich(C("x", "phrase", "подсказка"), dic, t).ru == "подсказка"           # idiom list first
    e = enrich(C("Korb"), dic, t)
    assert (e.ru, e.gender, e.auto, t.words) == ("корзина; корзинка", "m", False, [])  # then dictionary
    e = enrich(C("Obstkorb"), dic, t)                                                  # gender guess + MT
    assert (e.ru, e.gender, e.gender_guess, e.auto) == ("авто", "m", True, True)
    assert enrich(C("Zzyzx"), dic, t).auto
    assert enrich(C("herumdüsen", "verb"), dic, t).ru == ""                           # no wrong guesses for verbs


def test_enrich_without_translator_or_failing_one(dic):
    assert enrich(C("Zzyzx"), dic, None).ru == ""
    class Broken(Fake):
        def translate_word(self, w): raise RuntimeError("no model")
    assert enrich(C("Zzyzx"), dic, Broken()).ru == ""


def test_enriched_stored_with_flags():
    nb = Notebook(":memory:")
    cand = C("Obstkorb")
    nb.add_dialog("Heartopia", "Der Obstkorb ist voll.", "x", [(cand, "авто", "m", True, True)])
    row = nb.db.execute("SELECT ru, gender, ru_auto, gender_guess FROM lemmas").fetchone()
    assert row == ("авто", "m", 1, 1)
    nb.set_translation("Obstkorb", "корзина для фруктов")
    assert nb.db.execute("SELECT ru_auto, ru_manual FROM lemmas").fetchone() == (0, 1)


def test_v2_database_migrates_to_v3(tmp_path):
    p = tmp_path / "n.db"
    nb = Notebook(p)
    nb.add_dialog("Heartopia", "Der Korb ist voll.", "x", [(C("Korb"), "корзина")])
    nb.db.execute("ALTER TABLE lemmas DROP COLUMN ru_auto")
    nb.db.execute("ALTER TABLE lemmas DROP COLUMN gender_guess")
    nb.db.execute("PRAGMA user_version=2"); nb.db.commit(); nb.close()
    nb = Notebook(p)
    assert nb.db.execute("SELECT ru, ru_auto, gender_guess FROM lemmas").fetchone() == ("корзина", 0, 0)


def test_online_uses_deepl_and_falls_back():
    calls = []
    def post(url, headers, body):
        calls.append((url, headers, body))
        return {"translations": [{"text": "привет"}]}
    o = Online("key:fx", post=post)
    assert o.translate("Hallo") == "привет"
    url, headers, body = calls[0]
    assert url == "https://api-free.deepl.com/v2/translate"
    assert headers["Authorization"] == "DeepL-Auth-Key key:fx"
    assert body["source_lang"] == "DE" and body["target_lang"] == "RU"
    assert Online("key", post=post).url == "https://api.deepl.com/v2/translate"

    def boom(*a): raise OSError("offline")
    fb = Fake()
    assert Online("k", post=boom, fallback=fb).translate("Hallo") == "T:Hallo"
    assert Online("k", post=boom, fallback=fb).translate_word("Korb") == "авто"
    with pytest.raises(OSError):
        Online("k", post=boom).translate("Hallo")


def test_local_without_model_raises(tmp_path):
    t = Local(tmp_path)
    assert not t.available()
    with pytest.raises(FileNotFoundError):
        t.translate("Hallo Welt")


MODEL = Path(os.environ.get("WORTFANG_MODEL", "models/tcbig"))


@pytest.mark.skipif(not (MODEL / "model.bin").exists(), reason="converted model not available")
def test_local_real_model_keeps_all_sentences():
    ru = Local(MODEL).translate(LINE)
    assert ru.count("!") >= 3 and "Gefahr" not in ru and "опасност" in ru.lower()
