from wortfang.polish import apply_glossary, collapse_stutter, find_names, protect, restore, translate_line


def test_a_stutter_is_cut_only_when_the_next_word_starts_with_it():
    assert collapse_stutter("Ui! H... Hallo, Anna.") == "Ui! Hallo, Anna."
    assert collapse_stutter("We... Wenn du Zeit hast") == "Wenn du Zeit hast"
    assert collapse_stutter("I... Ich würde niemals") == "Ich würde niemals"
    assert collapse_stutter("A... Also, ich ...") == "Also, ich ..."
    assert collapse_stutter("Und dann ... habe ich eins gefangen") == "Und dann ... habe ich eins gefangen"
    assert collapse_stutter("Hmm... Vielleicht") == "Hmm... Vielleicht"


def test_names_are_the_known_ones_and_words_with_a_capital_inside():
    found = find_names("IthilRosg, komm! Mobai wartet, Mobaiko nicht.", {"Mobai", "Glenn"})
    assert found == ["Mobai", "IthilRosg"]
    assert find_names("Der Tag ist schön, Frau Mors.", {"Mors"}) == ["Mors"]
    assert find_names("Ein Ökohaus am Meer.", {"Mors"}) == []


def test_protect_and_restore_round_trip_with_any_case_ending():
    text, back = protect("IthilRosg, Mobai wartet.", ["IthilRosg", "Mobai"])
    assert "IthilRosg" not in text and "Mobai" not in text
    ru = "Анна, Борис ждёт. Я видел Анну и Бориса, дал Борису, говорил с Борисом."
    assert restore(ru, back) == ("IthilRosg, Mobai ждёт. Я видел IthilRosg и Mobai, дал Mobai, говорил с Mobai.")
    assert restore("Аннотация и Борисов", back) == "Аннотация и Борисов"      # other words are left alone


def test_glossary_only_fires_when_the_german_term_is_in_the_line():
    assert apply_glossary("an der Werkbank", "на рабочем столе") == "на верстаке"
    assert apply_glossary("im Büro", "на рабочем столе") == "на рабочем столе"


class Echo:
    name = "echo"

    def __init__(self, reply=None):
        self.seen = []
        self.reply = reply

    def translate(self, text):
        self.seen.append(text)
        return self.reply(text) if self.reply else text

    def translate_word(self, word):
        return word


def test_translate_line_hides_stutter_and_names_from_the_translator():
    tr = Echo(lambda t: t.replace("Anna", "Анна").replace("Hallo", "Привет"))
    out = translate_line(tr, "Ui! H... Hallo, IthilRosg.", names=set())
    assert tr.seen == ["Ui! Hallo, Anna."]
    assert out == "Ui! Привет, IthilRosg."


def test_translate_line_without_names_passes_the_text_through():
    tr = Echo()
    assert translate_line(tr, "Guten Morgen, wie geht es dir?") == "Guten Morgen, wie geht es dir?"
