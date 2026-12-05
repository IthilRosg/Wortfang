"""Stage 4: the translation model is fetched on first run (hashes, resume, cancel, offline import)."""
import hashlib
import io
import json
import sqlite3
import threading
import time
import tkinter as tk

import pytest

from wortfang import models, paths
from wortfang.models import Asset, Manifest

BLOBS = {"a.bin": b"A" * 3000 + b"tail", "b.json": b'{"x": 1}'}
MANIFEST = Manifest("https://github.com/x/y/releases/download/m/",
                    tuple(Asset(n, len(b), hashlib.sha256(b).hexdigest()) for n, b in BLOBS.items()))


class Resp(io.BytesIO):
    def __init__(self, data, status=200):
        super().__init__(data)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def make_opener(blobs=BLOBS, honour_range=True, fail_times=0, log=None):
    state = {"fails": fail_times}

    def opener(url, start=0):
        if log is not None:
            log.append((url, start))
        if state["fails"]:
            state["fails"] -= 1
            raise ConnectionResetError("boom")
        data = blobs[url.rsplit("/", 1)[1]]
        if start and honour_range:
            return Resp(data[start:], 206)
        return Resp(data, 200)
    return opener


# --- manifest and bundled files ------------------------------------------------------------------
def test_shipped_manifest_is_sane():
    m = models.load_manifest()
    names = {a.name for a in m.files}
    assert {"model.bin", "source.spm", "target.spm", "shared_vocabulary.json", "config.json"} <= names
    assert m.base_url.startswith("https://github.com/") and m.base_url.endswith("/")
    assert all(len(a.sha256) == 64 and a.size > 0 for a in m.files)
    assert 200 << 20 < m.total < 300 << 20


def test_bundled_dictionary_opens():
    p = paths.BUNDLED / "dictionary.sqlite"
    assert p.is_file()
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        assert con.execute("select count(*) from sqlite_master").fetchone()[0] > 0
    finally:
        con.close()


def test_missing_and_installed(tmp_path):
    assert [a.name for a in models.missing(MANIFEST, tmp_path)] == ["a.bin", "b.json"]
    assert not models.installed(MANIFEST, tmp_path)
    for n, b in BLOBS.items():
        (tmp_path / n).write_bytes(b)
    assert models.installed(MANIFEST, tmp_path)
    (tmp_path / "a.bin").write_bytes(b"short")                        # wrong size counts as missing
    assert [a.name for a in models.missing(MANIFEST, tmp_path)] == ["a.bin"]


# --- download ----------------------------------------------------------------------------------------
def test_download_ok_with_progress(tmp_path):
    seen = []
    models.download(lambda d, t, n: seen.append((d, t, n)), manifest=MANIFEST, dest=tmp_path, opener=make_opener())
    assert models.installed(MANIFEST, tmp_path)
    assert not list(tmp_path.glob("*.part"))
    assert seen[-1][0] == seen[-1][1] == MANIFEST.total
    assert [s[0] for s in seen] == sorted(s[0] for s in seen)


def test_download_resumes_with_range(tmp_path):
    (tmp_path / "a.bin.part").write_bytes(BLOBS["a.bin"][:1000])
    log = []
    models.download(manifest=MANIFEST, dest=tmp_path, opener=make_opener(log=log))
    assert (tmp_path / "a.bin").read_bytes() == BLOBS["a.bin"]
    assert log[0][1] == 1000


def test_download_server_ignores_range(tmp_path):
    (tmp_path / "a.bin.part").write_bytes(BLOBS["a.bin"][:1000])
    models.download(manifest=MANIFEST, dest=tmp_path, opener=make_opener(honour_range=False))
    assert (tmp_path / "a.bin").read_bytes() == BLOBS["a.bin"]


def test_download_hash_mismatch_is_discarded(tmp_path):
    bad = dict(BLOBS, **{"a.bin": b"X" * len(BLOBS["a.bin"])})
    with pytest.raises(models.ModelError, match="checksum"):
        models.download(manifest=MANIFEST, dest=tmp_path, opener=make_opener(bad))
    assert not (tmp_path / "a.bin").exists() and not (tmp_path / "a.bin.part").exists()


def test_download_retries_then_succeeds(tmp_path):
    models.download(manifest=MANIFEST, dest=tmp_path, opener=make_opener(fail_times=2), retry_wait=0)
    assert models.installed(MANIFEST, tmp_path)


def test_download_gives_up_offline(tmp_path):
    with pytest.raises(OSError):
        models.download(manifest=MANIFEST, dest=tmp_path, opener=make_opener(fail_times=99), retry_wait=0)


def test_download_cancel_keeps_partial(tmp_path):
    cancel = threading.Event()

    class Big(Resp):
        def read(self, n=-1):
            cancel.set()
            return super().read(10)

    def opener(url, start=0):
        return Big(BLOBS[url.rsplit("/", 1)[1]])
    with pytest.raises(models.Cancelled):
        models.download(manifest=MANIFEST, dest=tmp_path, opener=opener, cancel=cancel)
    assert not (tmp_path / "a.bin").exists()


def test_skips_files_that_are_already_good(tmp_path):
    (tmp_path / "a.bin").write_bytes(BLOBS["a.bin"])
    log = []
    models.download(manifest=MANIFEST, dest=tmp_path, opener=make_opener(log=log))
    assert [u.rsplit("/", 1)[1] for u, _ in log] == ["b.json"]


def test_open_refuses_foreign_hosts():
    for url in ("http://github.com/x", "https://evil.example/x", "file:///c:/x"):
        with pytest.raises(models.ModelError):
            models._open(url)


# --- import from a folder -------------------------------------------------------------------------
def test_import_folder(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    for n, b in BLOBS.items():
        (src / n).write_bytes(b)
    models.import_folder(src, manifest=MANIFEST, dest=dst)
    assert models.installed(MANIFEST, dst)


def test_import_folder_missing_file_and_bad_hash(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    (src / "a.bin").write_bytes(BLOBS["a.bin"])
    with pytest.raises(models.ModelError, match="b.json"):
        models.import_folder(src, manifest=MANIFEST, dest=dst)
    (src / "b.json").write_bytes(b'{"x": 2}')                          # same size, other content
    with pytest.raises(models.ModelError, match="контрольная"):
        models.import_folder(src, manifest=MANIFEST, dest=dst)
    assert not (dst / "b.json").exists()


# --- settings and dialog -------------------------------------------------------------------------------
def test_ask_models_setting_roundtrip(tmp_path):
    from wortfang.settings import Settings
    p = tmp_path / "s.json"
    assert Settings().ask_models is True
    Settings(ask_models=False).save(p)
    assert Settings.load(p).ask_models is False
    p.write_text(json.dumps({"ask_models": "no"}), encoding="utf-8")
    assert Settings.load(p).ask_models is True


def test_dialog_downloads_through_fake_opener(tmp_path, monkeypatch):
    monkeypatch.setenv("WORTFANG_HOME", str(tmp_path))
    monkeypatch.setattr(models, "_target", lambda dest: tmp_path / "m")
    from wortfang.ui.models_dialog import ModelsDialog
    try:
        root = tk.Tk()
    except tk.TclError as e:
        pytest.skip(f"no display: {e}")
    root.withdraw()
    results = []
    dlg = ModelsDialog(root, results.append, manifest=MANIFEST, opener=make_opener())
    try:
        dlg.start()
        deadline = time.monotonic() + 10
        while not dlg.ok and time.monotonic() < deadline:
            root.update()
            time.sleep(0.02)
        assert dlg.ok and models.installed(MANIFEST, tmp_path / "m")
        dlg.close()
        assert results == [True]
    finally:
        root.destroy()


def test_selftest_passes_from_source(tmp_path, monkeypatch):
    monkeypatch.setenv("WORTFANG_HOME", str(tmp_path))
    from wortfang import selftest
    report = tmp_path / "r.json"
    code = selftest.run(str(report))
    data = json.loads(report.read_text(encoding="utf-8"))
    assert code == 0 and data["ok"], data
    assert set(data["checks"]) == {"tk", "natives", "dictionary", "analysis", "ocr", "model"}
