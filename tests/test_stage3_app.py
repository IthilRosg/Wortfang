"""Stage 3 around the data layer: settings, diagnostics, review session, region reading/picking, a headless UI smoke."""
import json
import tkinter as tk
import zipfile
from datetime import datetime, timedelta

import numpy as np
import pytest

from conftest import make_tk
from wortfang import controller, diagnostics, srs
from wortfang.analyze import Candidate
from wortfang.db import Notebook
from wortfang.ocr import Line
from wortfang.region import Region
from wortfang.review import Session
from wortfang.settings import Settings
from wortfang.ui.picker import canvas_to_region, region_to_canvas
from wortfang.ui.common import plural_ru

C = lambda lemma, surface=None: Candidate(lemma, lemma, "word", surface or lemma, 3.0)


@pytest.fixture
def nb():
    n = Notebook(":memory:")
    for i, (lemma, ru) in enumerate([("Hund", "собака"), ("Katze", "кошка"), ("Haus", "дом")]):
        n.add_dialog("G", f"Satz {i} mit {lemma} und noch mehr Text.", f"Предложение {i}", [(C(lemma), ru, "m")])
    yield n
    n.close()


# --- settings --------------------------------------------------------------
def test_settings_roundtrip_and_bad_values(tmp_path):
    p = tmp_path / "s.json"
    s = Settings(game="Foo", speak=False, new_per_session=5)
    s.save(p)
    assert Settings.load(p) == s
    p.write_text(json.dumps({"game": 3, "translate": "yes", "new_per_session": 99999, "speak": 0}), encoding="utf-8")
    bad = Settings.load(p)
    assert bad.game == "Heartopia" and bad.translate is True and bad.speak is True
    assert bad.new_per_session == 500
    p.write_text("{not json", encoding="utf-8")
    assert Settings.load(p) == Settings()
    assert Settings.load(tmp_path / "missing.json") == Settings()


# --- diagnostics ---------------------------------------------------------------
def test_diagnostics_zip_has_counts_but_no_text(tmp_path, nb):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "wortfang.log").write_text("INFO started\n", encoding="utf-8")
    dest = diagnostics.save(tmp_path / "d.zip", Settings(), nb.stats(), [], logs)
    with zipfile.ZipFile(dest) as z:
        names = z.namelist()
        report = z.read("report.txt").decode("utf-8")
    assert "report.txt" in names and "logs/wortfang.log" in names
    assert "notebook counts" in report and "German voices: none" in report
    assert "Hund" not in report and "Satz" not in report


# --- review session ---------------------------------------------------------------
def test_review_session_flow(nb):
    clock = Clock()
    nb.now = clock
    s = Session(nb, new_limit=2)
    assert s.total == 2 and s.current is not None
    assert set(s.intervals()) == set(srs.GRADES.values())
    first = s.current.lemma
    s.answer(srs.AGAIN)                       # forgotten: comes back, not counted as done
    assert s.remaining == 2 and s.done == 0 and s.current.lemma != first
    s.answer(srs.GOOD)
    assert s.done == 1 and s.current is None  # the forgotten card waits its 10 minutes, it is not shown at once
    clock.advance(minutes=11)
    assert s.current.lemma == first
    s.know()
    assert s.done == 2 and s.current is None and nb.stats()["known"] == 1


class Clock:
    def __init__(self, start="2026-12-05T12:00:00+03:00"):
        self.t = datetime.fromisoformat(start)

    def __call__(self):
        return self.t.isoformat(timespec="seconds")

    def advance(self, **kw):
        self.t += timedelta(**kw)


def test_again_with_a_single_card_does_not_return_at_once(nb):
    """Audit 12: 'Снова — 10 мин' used to put the only card straight back on the screen."""
    clock = Clock()
    nb.now = clock
    s = Session(nb, new_limit=1)
    s.answer(srs.AGAIN)
    assert s.current is None and s.done == 0
    clock.advance(minutes=9)
    assert s.current is None
    clock.advance(minutes=2)
    assert s.current is not None


def test_card_deleted_or_known_during_the_session_drops_out(nb):
    """Audit 13: a word removed in the dictionary stayed in the running review and was counted as answered."""
    s = Session(nb, new_limit=3)
    gone, known, last = (e.lemma for e in s.queue)
    nb.delete_lemma(gone)
    assert s.current.lemma != gone and s.remaining == 2
    nb.mark_known(s.current.lemma)
    assert s.remaining == 1
    s.answer(srs.GOOD)
    assert s.done == 1 and s.current is None and nb.stats()["lemmas"] == 2


def test_review_refresh_after_edit(nb):
    s = Session(nb)
    lemma = s.current.lemma
    nb.update_entry(lemma, ru="правка")
    s.refresh_current()
    assert s.current.ru == "правка" and s.current.ru_manual


# --- reading a region ---------------------------------------------------------------
class Fake:
    def __init__(self, lines):
        self.lines = lines

    def read(self, img):
        return self.lines


def test_read_region_nothing_found():
    p = controller.read_region(Fake([]), np.zeros((100, 200, 3), np.uint8), Region())
    assert not p.ok and not p.text and "не найден" in p.reason


def test_read_region_reads_text():
    h, w = 120, 400
    lines = [Line("Anna", 0.99, (5, 5, 60, 20)),
             Line("Ich gehe heute in den Wald und sammle Pilze.", 0.97, (5, 40, 380, 62))]
    p = controller.read_region(Fake(lines), np.zeros((h, w, 3), np.uint8), Region(0, 0, 1, 1))
    assert p.crop.shape == (h, w, 3)
    assert "Wald" in p.text and p.ok


# --- picker geometry ---------------------------------------------------------------------
def test_picker_coordinates_roundtrip():
    size, origin, scale = (1920, 1080), (40.0, 10.0), 0.5
    region = Region(0.25, 0.8, 0.5, 0.15)
    box = region_to_canvas(region, origin, scale, size)
    back = canvas_to_region(box, origin, scale, size)
    assert back is not None
    for a, b in zip((back.x, back.y, back.w, back.h), (region.x, region.y, region.w, region.h)):
        assert abs(a - b) < 0.002


def test_picker_clamps_and_rejects_stray_clicks():
    size, origin, scale = (1000, 500), (0.0, 0.0), 1.0
    r = canvas_to_region((900, 400, 1200, 700), origin, scale, size)      # dragged outside: clamped to the picture
    assert r is not None and r.x + r.w <= 1.0001 and r.y + r.h <= 1.0001
    assert canvas_to_region((10, 10, 13, 12), origin, scale, size) is None
    r2 = canvas_to_region((300, 200, 100, 50), origin, scale, size)       # dragged right-to-left, bottom-to-top
    assert r2 is not None and r2.w > 0 and r2.h > 0


def test_plural_ru():
    assert [plural_ru(n, "слово", "слова", "слов") for n in (1, 2, 5, 11, 21, 112)] == [
        "1 слово", "2 слова", "5 слов", "11 слов", "21 слово", "112 слов"]


# --- headless UI smoke ------------------------------------------------------------------------
@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("WORTFANG_HOME", str(tmp_path))
    monkeypatch.setattr("wortfang.speech.german_voices", lambda: [])
    from wortfang.ui.app import App
    n = Notebook(tmp_path / "n.sqlite")
    for i, (lemma, ru) in enumerate([("Hund", "собака"), ("Katze", "кошка"), ("Haus", "")]):
        n.add_dialog("Heartopia", f"Satz {i} mit {lemma} und noch mehr Text.", "", [(C(lemma), ru, "m")])
    try:
        a = make_tk(lambda: App(Settings(check_updates=False, overlay=False), n, offer_models=False))
    except BaseException:                     # the skip/fail raised by make_tk: do not leave the database open
        n.close()
        raise
    a.withdraw()
    yield a
    a.close()


def test_ui_dictionary_filters_and_edit(app):
    d = app.dictionary_tab
    d.reload()
    assert len(d.tree.get_children()) == 3
    d.search.set("kat")
    assert len(d.tree.get_children()) == 1
    d.search.set("")
    d.show_var.set("Без перевода")
    d.reload()
    (iid,) = d.tree.get_children()
    d.tree.selection_set(iid)
    d.update_idletasks()
    d.ru_var.set("дом")
    d.save()
    assert app.nb.entry("Haus").ru == "дом" and app.nb.entry("Haus").ru_manual


def test_ui_review_card_cycle(app):
    r = app.review_tab
    r.refresh()
    assert str(r.start_btn["state"]) == "normal"
    r.start()
    assert r.session is not None and r.session.total == 2
    assert not r.revealed and r.title["text"]
    r.reveal()
    assert r.revealed and r.answer["text"]
    r.grade(srs.GOOD)
    r.reveal()
    r.grade(srs.GOOD)
    assert r.session is None or r.session.current is None
    assert "Готово" in r.message["text"]


def test_ui_resizes_without_errors(app):
    app.deiconify()
    for geo in ("640x520", "1400x900", "800x600"):
        app.geometry(geo)
        app.update()
    assert app.winfo_width() > 0


def test_ui_refresh_from_capture_does_not_wipe_a_translation_being_typed(app):
    """Audit M1: new lines from the capture thread refresh the dictionary; an unsaved edit must survive that."""
    d = app.dictionary_tab
    d.reload()
    iid = next(i for i, e in d.rows.items() if e.lemma == "Hund")
    d.tree.selection_set(iid)
    app.update_idletasks()
    d.ru_var.set("моя правка в процессе")
    assert d.editing()
    app.notebook_changed()
    app._poll()
    assert d.ru_var.get() == "моя правка в процессе" and app._dirty       # refresh postponed, not lost
    d.save()
    assert not d.editing()
    app._poll()
    assert not app._dirty
