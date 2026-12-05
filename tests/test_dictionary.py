import pytest

from wortfang.dictionary import Dictionary, build

TEI = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body>
<entry><form><orth>Korb</orth></form><gramGrp><pos>n</pos><gen>masc</gen></gramGrp>
 <sense><cit type="trans"><quote>корзина</quote><quote>корзинка</quote></cit></sense></entry>
<entry><form><orth>Essen</orth></form><gramGrp><pos>n</pos><gen>neut</gen></gramGrp>
 <sense><cit type="trans"><quote>еда</quote></cit></sense></entry>
<entry><form><orth>essen</orth></form><gramGrp><pos>v</pos></gramGrp>
 <sense><cit type="trans"><quote>есть</quote></cit></sense></entry>
<entry><form><orth>pflücken</orth></form><gramGrp><pos>v</pos></gramGrp>
 <sense><sense><cit type="trans"><quote>собирать</quote></cit></sense>
 <cit type="trans"><quote>срывать</quote><quote>собирать</quote></cit></sense></entry>
<entry><form><orth>leer</orth></form><gramGrp><pos>adj</pos></gramGrp><sense/></entry>
</body></text></TEI>"""


@pytest.fixture
def d(tmp_path):
    tei = tmp_path / "t.tei"
    tei.write_text(TEI, encoding="utf-8")
    out = tmp_path / "d.sqlite"
    assert build(tei, out) == 4          # the entry without any translation is skipped
    dic = Dictionary(out)
    yield dic
    dic.close()


def test_lookup_gender_article_and_meanings(d):
    e = d.lookup("Korb")
    assert (e.gender, e.article, e.ru, e.gender_source) == ("m", "der", "корзина; корзинка", "dictionary")


def test_capitalised_lemma_is_the_noun(d):
    assert d.lookup("Essen").ru == "еда"
    assert d.lookup("essen").ru == "есть" and d.lookup("essen").gender == ""


def test_lowercase_lemma_falls_back_to_any_case(d):
    assert d.lookup("korb").gender == "m"
    assert d.lookup("Pflücken") is None or d.lookup("Pflücken").ru  # capitalised must not crash


def test_meanings_deduplicated_and_ordered(d):
    assert d.lookup("pflücken").ru == "собирать; срывать"


def test_unknown_word(d):
    assert d.lookup("Zzyzx") is None and d.resolve("zzyzx") is None


def test_compound_gender_from_last_part(d):
    assert d.guess_gender("Obstkorb") == ("m", "compound")
    e = d.resolve("Obstkorb")
    assert e.gender == "m" and e.ru == "" and e.gender_source == "compound"


def test_suffix_gender_guess(d):
    assert d.guess_gender("Abmahnung") == ("f", "suffix")
    assert d.guess_gender("Mädchen") == ("n", "suffix")
    assert d.guess_gender("Xyz") == ("", "")


def test_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        Dictionary(tmp_path / "nope.sqlite")
