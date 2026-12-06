"""Runs capture on a background thread for the window (plan 3.1) and reads one region on request.

The UI never touches the pipeline directly: it calls start/stop/pause/record_now and polls `messages`
(`("status", Status)`, `("event", Event)`, `("note", str)`). The notebook for the capture thread is
opened inside that thread (SQLite connections are per thread; WAL lets the UI read at the same time).
"""
from __future__ import annotations

import dataclasses
import functools
import logging
import queue
import threading
import time
from dataclasses import dataclass

import numpy as np

from . import capture, paths
from .bubble import plate_for
from .buttons import buttons_for
from .hotkeys import Hotkeys
from .ocr import Engine, RapidEngine, read_dialog
from .pipeline import Event, Pipeline, Status
from .quality import assess
from .region import PRESETS, Profiles, Region, answers_region, region_fit
from .settings import Settings
from .textutil import clean, repair_text

log = logging.getLogger(__name__)
HOTKEYS = {"ctrl+alt+f9": "pause", "ctrl+alt+f10": "now"}


@dataclass(frozen=True)
class Probe:
    """What one reading of a region found (the 'check region' button)."""
    crop: np.ndarray
    speaker: str
    text: str
    conf: float
    ok: bool
    reason: str


def read_region(engine: Engine, image: np.ndarray, region: Region, min_confidence: float = 0.6) -> Probe:
    crop = region.crop(image)
    reading = read_dialog(engine, crop)
    if reading is None:
        return Probe(crop, "", "", 0.0, False, "В этой области текст не найден")
    text = repair_text(clean(reading.text))
    q = assess(text, confidence=reading.conf, min_confidence=min_confidence)
    return Probe(crop, reading.speaker, text, reading.conf, q.ok,
                 "" if q.ok else f"Не похоже на реплику: {q.reason}")


def client_view(hwnd: int, img: np.ndarray) -> np.ndarray:
    x0, y0, x1, y1 = capture.client_box(hwnd, img.shape[1], img.shape[0])
    return img[y0:y1, x0:x1]


def saved_region(window: capture.Window, profiles: Profiles | None = None) -> Region:
    """Region for a window: the saved profile, else the preset for its exe, else the generic default."""
    key = window.exe or window.title
    profiles = profiles or Profiles(paths.profiles_path())
    preset = PRESETS.get(key.casefold())
    return profiles.get(key) or (Region(*preset) if preset else Region())


def grab_frame(window: capture.Window, timeout: float = 4.0) -> np.ndarray | None:
    """One picture of the game window (client area), from a short-lived capture. None if none arrives."""
    if capture.user32 and capture.user32.IsIconic(window.hwnd):
        return None
    source = capture.WindowCapture(window.hwnd)
    source.start()
    try:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            snap = source.latest()
            if snap is not None:
                return client_view(window.hwnd, snap.image)
            time.sleep(0.1)
        return None
    finally:
        source.stop()


class Capture:
    def __init__(self, settings: Settings, engine: Engine | None = None):
        self.settings = settings
        self._engine = engine
        self._engine_lock = threading.Lock()
        self.messages: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._pipe: Pipeline | None = None
        self._source: capture.WindowCapture | None = None
        self._hwnd = 0
        self._window: capture.Window | None = None
        self.hotkeys_busy: list[str] = []

    @property
    def engine(self) -> Engine:
        with self._engine_lock:
            if self._engine is None:
                self._engine = RapidEngine()
            return self._engine

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, window: capture.Window, region: Region, game: str) -> None:
        if self.running:
            return
        self._stop = threading.Event()
        self._hwnd = window.hwnd
        self._window = window
        self._thread = threading.Thread(target=self._run, args=(window, region, game), name="capture", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(5)
        self._thread = None

    # --- controls ---------------------------------------------------------------
    def toggle_pause(self) -> None:
        if self._pipe:
            self._pipe.toggle_pause()

    def record_now(self) -> None:
        if self._pipe:
            self._pipe.record_now()

    @property
    def window(self) -> capture.Window | None:
        """The window being captured right now (None when idle)."""
        return self._window if self.running else None

    def picker_target(self, selected: capture.Window | None) -> capture.Window | None:
        """The window whose picture and profile the region picker must use: the captured one while capturing."""
        return self.window or selected

    def set_region(self, region: Region, hwnd: int | None = None) -> None:
        """Apply a new region to the running capture (only when it is the window the region was picked for)."""
        if self._pipe and (hwnd is None or hwnd == self._hwnd):
            self._pipe.region = region
            self._pipe.fit = None                 # the player's own area wins over the per-shape presets
            self._pipe.still.reset()

    def frame(self) -> np.ndarray | None:
        """Latest picture of the game window while capturing."""
        source = self._source
        snap = source.latest() if source else None
        return client_view(self._hwnd, snap.image) if snap else None

    # --- the capture thread ---------------------------------------------------------
    def _post(self, kind: str, payload) -> None:
        self.messages.put((kind, payload))

    def _run(self, window: capture.Window, region: Region, game: str) -> None:
        from .db import Notebook
        from .dictionary import Dictionary
        from .translate import Local
        notebook = keys = None
        failed = False
        try:
            self._post("note", "Загружаю словарь и модель перевода…")
            dictionary = Dictionary(paths.dictionary_path()) if paths.dictionary_path().exists() else None
            translator = None
            if self.settings.translate:
                local = Local(paths.model_dir())
                translator = local if local.available() else None
                if translator is None:
                    self._post("note", "Модель перевода не найдена: реплики сохраняются без перевода "
                                      "(кнопка «Модель перевода…» во вкладке «Захват»)")
            notebook = Notebook(paths.notebook_path())
            self._source = capture.WindowCapture(window.hwnd)
            self._pipe = pipe = Pipeline(
                source=self._source, engine=self.engine, notebook=notebook, game=game, region=region,
                dictionary=dictionary, translator=translator,
                answers=answers_region(window.exe or window.title),
                plate=plate_for(window.exe or window.title), buttons=buttons_for(window.exe or window.title),
                fit=region_fit(window.exe or window.title, Profiles(paths.profiles_path())),
                client=functools.partial(capture.client_box, window.hwnd),
                on_event=lambda e: self._post("event", e),
                on_status=lambda s: self._post("status", dataclasses.replace(s)))
            actions = {"pause": self.toggle_pause, "now": self.record_now}
            keys = Hotkeys({combo: actions[name] for combo, name in HOTKEYS.items()})
            self.hotkeys_busy = keys.start()
            self._source.start()
            self._post("status", dataclasses.replace(pipe.status))
            pipe.run(self._stop)
        except Exception as e:
            log.exception("capture thread failed")
            failed = True
            self._post("status", Status("error", f"Захват остановлен: {e}"))
        finally:
            self._stop.set()
            if keys:
                keys.stop()
            if self._source:
                self._source.stop()
            if notebook:
                notebook.close()
            self._pipe = self._source = None
            if not failed:                        # on a failure the reason stays on screen
                self._post("note", "Захват остановлен")
            self._post("stopped", None)
