"""Regressions for the findings of the independent Codex audit (see docs/Wortfang-PLAN.md, stage 5)."""
from __future__ import annotations

import time

from test_stage2 import BODY, Eng, make, noise, step


def test_line_survives_a_database_hiccup():
    """Audit 1: the stabiliser had already 'seen' the line, so a failed write lost it for good on a still picture."""
    p = make()
    real = p.notebook.add_dialog
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database is locked")
        return real(*a, **k)

    p.notebook.add_dialog = flaky
    step(p, 0)
    try:
        step(p)
    except RuntimeError:
        pass
    else:
        raise AssertionError("the failure should reach run() so that it is logged and retried")
    ev = step(p)                                       # the picture did not change: the stored line is retried
    assert ev is not None and ev.is_new and ev.de == BODY and p.status.recorded == 1
    assert step(p) is None and p.notebook.db.execute("SELECT count(*) FROM dialogs").fetchone()[0] == 1


def test_ocr_slower_than_the_timeout_still_records():
    """Audit 2: with every recognition longer than ocr_timeout the finished result used to be thrown away."""
    p = make(ocr_timeout=0.05)
    p.engine.delay = 0.3                               # always slower than the timeout
    step(p, 0)
    assert step(p) is None and "замедлилось" in p.status.message
    time.sleep(0.5)
    ev = step(p)                                       # collects the finished call instead of starting a new one
    assert ev is not None and p.status.recorded == 1
    assert p.engine.calls == 1


def test_record_now_on_a_new_picture_reads_it_immediately():
    """Audit 7: the forced read used to restart the settle timer, so a line gone within a second was missed."""
    p = make()
    step(p, 0); step(p)
    p.engine.body = "Heute pflücke ich Äpfel im Garten, weil es so schön sonnig ist."
    p.source.image = noise(9)                          # a brand-new picture, not yet seen by the detector
    p.record_now()
    ev = step(p, 0.0)
    assert ev is not None and ev.is_new and p.status.recorded == 2
    assert step(p, 0.0) is None                        # and no second reading of the same picture afterwards


def test_pause_during_ocr_discards_the_reading():
    """Audit 6: a click on 'Pause' while the OCR ran still stored the line and flipped the state back to 'watching'."""
    p = make()

    class Pausing(Eng):
        def read(self, img):
            p.pause()
            return super().read(img)

    p.engine = Pausing()
    step(p, 0)
    assert step(p) is None
    assert p.status.state == "paused" and p.status.recorded == 0


# --- notebook ------------------------------------------------------------------------------------------------
from datetime import datetime, timedelta  # noqa: E402

from test_db import C, make_v01  # noqa: E402
from wortfang.db import Notebook  # noqa: E402


class Clock:
    def __init__(self, start="2026-12-05T12:00:00+03:00"):
        self.t = datetime.fromisoformat(start)

    def __call__(self):
        return self.t.isoformat(timespec="seconds")

    def advance(self, **kw):
        self.t += timedelta(**kw)


def test_audit3_later_longer_line_does_not_overwrite_a_finished_one():
    clock = Clock()
    nb = Notebook(":memory:", now=clock)
    a, new_a = nb.add_dialog("H", "Ich komme morgen.", "Я приду завтра.", [], "Anna")
    clock.advance(hours=1)
    b, new_b = nb.add_dialog("H", "Ich komme morgen nicht.", "Я не приду завтра.", [], "Bruno")
    assert new_a and new_b and a != b
    assert [r[0] for r in nb.db.execute("SELECT de FROM dialogs ORDER BY id")] == ["Ich komme morgen.",
                                                                                   "Ich komme morgen nicht."]


def test_audit3_half_typed_line_is_still_completed():
    clock = Clock()
    nb = Notebook(":memory:", now=clock)
    a, _ = nb.add_dialog("H", "Ich komme morgen abend", "", [], "Anna")
    clock.advance(seconds=4)
    b, new = nb.add_dialog("H", "Ich komme morgen abend nicht mehr.", "Я не приду завтра вечером.", [], "Anna")
    assert a == b and not new
    assert nb.db.execute("SELECT de, ru FROM dialogs").fetchall() == [("Ich komme morgen abend nicht mehr.", "Я не приду завтра вечером.")]


def test_audit4_imported_v01_words_get_review_cards(tmp_path):
    p = tmp_path / "old.db"
    make_v01(p)
    nb = Notebook(p)
    assert nb.db.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == 2
    assert {e.lemma for e in nb.due_cards()} == {"ausschau halten", "welt"}
    nb.close()


def test_audit4_already_migrated_v3_database_gets_its_missing_cards(tmp_path):
    p = tmp_path / "v3.db"
    make_v01(p)
    nb = Notebook(p)
    nb.db.execute("DELETE FROM cards")
    nb.db.execute("PRAGMA user_version=3")
    nb.db.commit()
    nb.close()
    nb = Notebook(p)
    assert nb.db.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == 2
    nb.close()


def test_audit4_first_start_imports_the_01_notebook_and_keeps_the_original(tmp_path, monkeypatch):
    from wortfang import paths
    monkeypatch.delenv("WORTFANG_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    old = tmp_path / "DialogDE" / "vocabulary.sqlite3"
    old.parent.mkdir()
    make_v01(old)
    before = old.read_bytes()
    path = paths.notebook_path()
    assert path == tmp_path / "Wortfang" / "notebook.sqlite" and path.is_file()
    nb = Notebook(path)
    assert {r[0] for r in nb.vocabulary()} == {"welt", "ausschau halten"}
    nb.close()
    assert old.read_bytes() == before
    nb = Notebook(paths.notebook_path())                  # the second start does not import again over the live file
    nb.add_dialog("H", "Eine ganz neue Zeile im Märchenwald.", "", [(C("Wald"), "лес")])
    nb.close()
    nb = Notebook(paths.notebook_path())
    assert "Wald" in {r[1] for r in nb.vocabulary()}
    nb.close()


def test_audit9_a_word_met_again_today_belongs_to_todays_session():
    clock = Clock()
    nb = Notebook(":memory:", now=clock)
    nb.add_dialog("H", LINE, "", [(C("Obst"), "фрукты")])
    clock.advance(days=1)
    since = clock()
    nb.add_dialog("H", LINE, "", [(C("Obst"), "")])                           # the same line again
    nb.add_dialog("H", "Heute gibt es frische Äpfel auf dem Markt.", "", [(C("Apfel"), "яблоко")])
    assert {e.lemma for e in nb.entries(since=since)} == {"Obst", "Apfel"}
    assert {e.lemma for e in nb.due_cards(since=since)} == {"Obst", "Apfel"}


def test_audit10_export_example_comes_from_the_chosen_game():
    clock = Clock()
    nb = Notebook(":memory:", now=clock)
    nb.add_dialog("A", "Der Hund läuft schnell durch den Garten.", "", [(C("Hund"), "собака")])
    clock.advance(minutes=5)
    nb.add_dialog("B", "Mein Hund schläft den ganzen Tag im Korb.", "", [(C("Hund"), "")])
    (a,) = nb.entries(game="A")
    (b,) = nb.entries(game="B")
    assert a.game == "A" and a.example_de.startswith("Der Hund")
    assert b.game == "B" and b.example_de.startswith("Mein Hund")
    assert nb.entry("Hund").game == "B"                                         # unfiltered: the latest overall


def test_audit11_translation_missing_at_first_is_filled_in_on_a_repeat():
    nb = Notebook(":memory:", now=Clock())
    nb.add_dialog("H", LINE, "", [(C("Obst"), "")])
    nb.add_dialog("H", LINE, "Ах, ладно! Пока я собираю фрукты…", [(C("Obst"), "")])
    assert nb.db.execute("SELECT ru FROM dialogs").fetchone()[0].startswith("Ах, ладно")
    nb.add_dialog("H", LINE, "другой перевод", [])                              # an existing translation stays
    assert nb.db.execute("SELECT ru FROM dialogs").fetchone()[0].startswith("Ах, ладно")


LINE = "Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum."


def test_audit14_failed_export_keeps_the_previous_file(tmp_path, monkeypatch):
    """Audit 14: the old export is replaced only after the new one was written completely."""
    from wortfang import export
    out = tmp_path / "w.txt"
    out.write_text("old export", encoding="utf-8")
    nb = Notebook(":memory:", now=Clock())
    nb.add_dialog("H", LINE, "x", [(C("Obst"), "фрукты")])

    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(export.csv, "writer", broken)
    try:
        export.write_text(nb.entries(show="all"), out)
    except OSError:
        pass
    assert out.read_text(encoding="utf-8") == "old export" and not list(tmp_path.glob("*.part"))
    monkeypatch.undo()
    export.write_text(nb.entries(show="all"), out)
    assert out.read_text(encoding="utf-8").startswith("#separator:tab") and not list(tmp_path.glob("*.part"))


def test_audit15_anki_text_has_no_header_data_row(tmp_path):
    from wortfang import export
    nb = Notebook(":memory:", now=Clock())
    nb.add_dialog("H", LINE, "x", [(C("Obst"), "фрукты")])
    out = tmp_path / "w.txt"
    export.write_text(nb.entries(show="all"), out)
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[3].startswith("#columns:") and len(lines) == 5 and not lines[4].startswith("Wort	")


def test_audit8_region_picker_follows_the_captured_window(monkeypatch):
    """Audit 8: with window A captured and window B selected in the list the picker took A's picture but saved it as B."""
    import threading
    from wortfang import capture, controller
    from wortfang.settings import Settings
    a, b = capture.Window(1, "A", "a.exe"), capture.Window(2, "B", "b.exe")
    cap = controller.Capture(Settings(translate=False))
    assert cap.picker_target(b) is b                                 # idle: whatever is selected
    cap._window, cap._hwnd = a, a.hwnd
    cap._thread = threading.Thread(target=threading.Event().wait, args=(5,), daemon=True)
    cap._thread.start()
    assert cap.picker_target(b) is a
    cap._pipe = type("P", (), {"region": None, "still": type("S", (), {"reset": lambda self: None})()})()
    cap.set_region("R", b.hwnd)                                      # a result for another window is not applied
    assert cap._pipe.region is None
    cap.set_region("R", a.hwnd)
    assert cap._pipe.region == "R"


# --- downloads ---------------------------------------------------------------------------------------------
import hashlib  # noqa: E402
import io  # noqa: E402
import threading  # noqa: E402
import urllib.request  # noqa: E402

import pytest  # noqa: E402

from wortfang import models  # noqa: E402
from wortfang.models import Asset, Manifest, ModelError  # noqa: E402


class _R(io.BytesIO):
    def __init__(self, data, status=200, headers=None):
        super().__init__(data)
        self.status, self.headers = status, headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _manifest(blob: bytes, name="a.bin"):
    return Manifest("https://github.com/x/y/releases/download/m/", (Asset(name, len(blob), hashlib.sha256(blob).hexdigest()),))


def test_audit16_oversized_response_is_never_written_whole(tmp_path):
    blob = b"A" * 100
    big = blob + b"B" * 5_000_000
    with pytest.raises(ModelError):
        models.download(manifest=_manifest(blob), dest=tmp_path, opener=lambda u, s=0: _R(big), retry_wait=0)
    part = tmp_path / "a.bin.part"
    assert not part.exists() or part.stat().st_size <= len(blob)
    assert not (tmp_path / "a.bin").exists()


def test_audit16_connection_cut_short_keeps_the_prefix_and_resumes(tmp_path):
    blob = bytes(range(256)) * 20
    calls = []

    def opener(url, start=0):
        calls.append(start)
        if not start:
            return _R(blob[:1000])                                # ends early without an error
        return _R(blob[start:], 206, {"Content-Range": f"bytes {start}-{len(blob) - 1}/{len(blob)}"})

    models.download(manifest=_manifest(blob), dest=tmp_path, opener=opener, retry_wait=0)
    assert calls == [0, 1000] and (tmp_path / "a.bin").read_bytes() == blob


def test_audit16_partial_response_from_the_wrong_offset_is_not_appended(tmp_path):
    blob = bytes(range(256)) * 20
    (tmp_path / "a.bin.part").write_bytes(blob[:1000])

    def opener(url, start=0):
        return _R(blob[500:], 206, {"Content-Range": f"bytes 500-{len(blob) - 1}/{len(blob)}"}) if start else _R(blob)

    models.download(manifest=_manifest(blob), dest=tmp_path, opener=opener, retry_wait=0)
    assert (tmp_path / "a.bin").read_bytes() == blob


def test_audit17_redirect_to_a_foreign_host_or_http_is_refused():
    h = models._SameHosts(models.ALLOWED_HOSTS)
    req = urllib.request.Request("https://github.com/x")
    for bad in ("https://evil.example/x", "http://github.com/x", "file:///C:/x"):
        with pytest.raises(ModelError):
            h.redirect_request(req, None, 302, "Found", {}, bad)
    assert h.redirect_request(req, None, 302, "Found", {}, "https://objects.githubusercontent.com/x") is not None


def test_audit17_release_page_is_built_from_the_repo_not_the_response():
    from wortfang.update import check
    data = {"tag_name": "v9.0.0", "html_url": "https://evil.example/phish",
            "assets": [{"name": "Wortfang-9.0.0-win64.zip", "digest": "sha256:" + "a" * 64,
                        "browser_download_url": "https://github.com/IthilRosg/Wortfang/releases/download/v9.0.0/Wortfang-9.0.0-win64.zip"}]}
    r = check("0.2.0", get_json=lambda u: data)
    assert r.page_url == "https://github.com/IthilRosg/Wortfang/releases/tag/v9.0.0"


def test_audit18_import_checks_the_installed_copy(tmp_path, monkeypatch):
    blob = b"model" * 100
    src, dest = tmp_path / "src", tmp_path / "dest"
    src.mkdir()
    (src / "a.bin").write_bytes(blob)
    real = models.shutil.copyfile

    def flipping(a, b):                                     # the file changes between the check and the copy
        real(a, b)
        with open(b, "r+b") as f:
            f.write(b"X")
        return b

    monkeypatch.setattr(models.shutil, "copyfile", flipping)
    with pytest.raises(ModelError):
        models.import_folder(src, manifest=_manifest(blob), dest=dest)
    assert not (dest / "a.bin").exists() and not list(dest.glob("*.part"))
    monkeypatch.undo()
    models.import_folder(src, manifest=_manifest(blob), dest=dest)
    assert (dest / "a.bin").read_bytes() == blob


def test_audit19_diagnostics_hide_window_title_game_and_profile_paths(tmp_path, monkeypatch):
    import zipfile
    from pathlib import Path
    from wortfang import diagnostics
    from wortfang.settings import Settings
    home = tmp_path / "Users" / "IvanPetrov"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("USERNAME", "IvanPetrov")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "wortfang.log").write_text(f"INFO model in {home}/AppData/Local/Wortfang/models by IvanPetrov"+chr(10), encoding="utf-8")
    dest = diagnostics.save(tmp_path / "d.zip", Settings(window="Мой секретный клиент", game="Тайная игра", geometry="1x1+5+5"),
                            {"lemmas": 1}, [], logs)
    with zipfile.ZipFile(dest) as z:
        blob = "\n".join(z.read(n).decode("utf-8") for n in z.namelist())
    for secret in ("секретный", "Тайная", "IvanPetrov", "1x1+5+5"):
        assert secret not in blob, secret
    assert '"window": "custom"' in blob and '"translate": true' in blob


def test_audit24_unsaved_translation_survives_a_tab_switch(tmp_path, monkeypatch):
    from conftest import make_tk
    from test_stage3_app import C
    from wortfang.settings import Settings
    monkeypatch.setenv("WORTFANG_HOME", str(tmp_path))
    monkeypatch.setattr("wortfang.speech.german_voices", lambda: [])
    from wortfang.ui.app import App
    n = Notebook(tmp_path / "n.sqlite")
    n.add_dialog("H", "Satz mit Hund und noch mehr Text dazu.", "", [(C("Hund"), "собака")])
    app = make_tk(lambda: App(Settings(check_updates=False, overlay=False), n, offer_models=False))
    try:
        app.withdraw()
        d = app.dictionary_tab
        d.reload()
        d.tree.selection_set(next(iter(d.rows)))
        app.update()                                    # let the selection event run before typing
        d.ru_var.set("недописанная правка")
        app.tabs.select(app.review_tab)
        app.update()
        app.tabs.select(d)
        app.update()
        assert d.ru_var.get() == "недописанная правка"
    finally:
        app.close()
