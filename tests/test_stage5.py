"""Stage 5 regressions found while running the packaged build against the synthetic game."""
from __future__ import annotations

import io

from wortfang.__main__ import _peak_memory_mb, _tolerate_console


def test_cp1251_console_does_not_crash_on_umlauts():
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1251")
    _tolerate_console([console, None])        # the windowed build has stderr = None
    print("Während ich Obst pflücke, düse ich", file=console)
    console.flush()
    assert b"W" in raw.getvalue() and b"?" in raw.getvalue()


def test_peak_memory_is_reported_on_windows():
    peak = _peak_memory_mb()
    import sys
    assert (peak is not None or sys.platform != "win32") and (peak is None or 10 < peak < 100_000)


# --- findings of the independent audit -----------------------------------------------------------------
def test_half_downloaded_model_is_not_available(tmp_path):
    """M2: model.bin and source.spm alone (a download cut off near the end) must not count as installed."""
    from wortfang.translate import Local
    for name in ("model.bin", "source.spm"):
        (tmp_path / name).write_bytes(b"x")
    assert not Local(tmp_path).available()
    for name in Local.FILES:
        (tmp_path / name).write_bytes(b"x")
    assert Local(tmp_path).available()


def test_failed_model_load_is_retried_not_remembered(tmp_path, monkeypatch):
    """M2: a load that fails halfway must leave nothing half-set, or every later call crashes on None."""
    import sys
    import types
    from wortfang.translate import Local
    for name in Local.FILES:
        (tmp_path / name).write_bytes(b"x")
    broken = [True]
    ct2 = types.SimpleNamespace(Translator=lambda *a, **k: object())

    class Spm:
        def __init__(self, path):
            if path.endswith("target.spm") and broken[0]:
                raise OSError("target.spm is cut off")

    monkeypatch.setitem(sys.modules, "ctranslate2", ct2)
    monkeypatch.setitem(sys.modules, "sentencepiece", types.SimpleNamespace(SentencePieceProcessor=Spm))
    t = Local(tmp_path)
    try:
        t._load()
    except OSError:
        pass
    assert t._tr is None and t._src is None and t._tgt is None
    broken[0] = False
    t._load()                                  # the second attempt really loads
    assert t._tr is not None and t._tgt is not None


def test_dictionary_opens_from_paths_with_uri_characters(tmp_path):
    """M3: '#' and '%' in the install path made SQLite open another file or none."""
    import sqlite3
    from wortfang.dictionary import Dictionary
    for folder in ("a#b", "50%25 x", "a%41b", "plain dir"):
        d = tmp_path / folder
        d.mkdir()
        db = sqlite3.connect(d / "dict.sqlite")
        db.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, headword TEXT, pos TEXT, gender TEXT, ru TEXT)")
        db.execute("INSERT INTO entries (headword, pos, gender, ru) VALUES ('Hund', 'noun', 'm', 'собака')")
        db.commit()
        db.close()
        dic = Dictionary(d / "dict.sqlite")
        assert dic.lookup("Hund") is not None, folder
        dic.close()


def test_capture_failure_keeps_its_reason_on_screen(tmp_path, monkeypatch):
    """M4: the real reason used to be overwritten by 'Захват остановлен' in the same poll."""
    import threading
    from wortfang import capture, controller, paths
    from wortfang.settings import Settings
    monkeypatch.setenv("WORTFANG_HOME", str(tmp_path))
    (tmp_path / "dictionary.sqlite").write_bytes(b"not a database")
    monkeypatch.setattr(paths, "dictionary_path", lambda: tmp_path / "dictionary.sqlite")
    monkeypatch.setattr(paths, "notebook_path", lambda: tmp_path / "n.sqlite")
    monkeypatch.setattr(capture, "WindowCapture", lambda hwnd: (_ for _ in ()).throw(RuntimeError("no WGC here")))
    cap = controller.Capture(Settings(translate=False))
    cap._stop = threading.Event()
    cap._run(capture.Window(1, "t", "x.exe"), controller.Region(), "G")
    messages = []
    while not cap.messages.empty():
        messages.append(cap.messages.get())
    errors = [p for k, p in messages if k == "status" and p.state == "error"]
    assert errors and "Захват остановлен" in errors[0].message
    assert ("note", "Захват остановлен") not in messages     # would overwrite the reason
    assert messages[-1][0] == "stopped"


def test_text_export_escapes_html_and_formulas(tmp_path):
    """L5: the .txt says #html:true, so every field is escaped; formula starters are defused in every column."""
    from wortfang import export
    from wortfang.db import Entry
    e = Entry(lemma="=cmd", display="=cmd", kind="word", gender="", gender_guess=False, ru="<b>x</b> & y", ru_manual=False,
              ru_auto=False, known=False, encounters=1, surface="=cmd", example_de="=HYPERLINK(\"u\")", example_ru="+1",
              game="=Spiel", due=None, reps=0)
    out = tmp_path / "w.txt"
    export.write_text([e], out)
    row = out.read_text(encoding="utf-8").splitlines()[4].split("\t")
    assert row[3] == "&lt;b&gt;x&lt;/b&gt; &amp; y"
    assert all(not cell.startswith(("=", "+", "-", "@")) for cell in row)
