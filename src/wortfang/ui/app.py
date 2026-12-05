"""The main window: three tabs over one notebook. Capture runs on its own thread; this thread only draws."""
from __future__ import annotations

import logging
import queue
import sys
import threading
import tkinter as tk
from datetime import datetime
from tkinter import ttk

from .. import __version__, logsetup, models, paths, speech, update
from ..controller import Capture
from ..db import Notebook
from ..settings import Settings
from .capture_tab import CaptureTab
from .dictionary_tab import DictionaryTab
from .models_dialog import ModelsDialog
from .overlay import Overlay
from .review_tab import ReviewTab

log = logging.getLogger(__name__)
POLL_MS = 200
DEFAULT_GEOMETRY = "980x720"


class App(tk.Tk):
    def __init__(self, settings: Settings | None = None, notebook: Notebook | None = None, offer_models: bool = True):
        super().__init__()
        self.settings = settings or Settings.load()
        self.nb = notebook or Notebook(paths.notebook_path())
        self.capture = Capture(self.settings)
        self.speaker = speech.Speaker(voices=[])       # filled in by a background probe (PowerShell is slow)
        self.overlay = Overlay(self)
        self._found: queue.Queue = queue.Queue()
        self._dirty = False
        self._models_dialog: ModelsDialog | None = None

        self.title(f"Wortfang {__version__}")
        self.geometry(self.settings.geometry or DEFAULT_GEOMETRY)
        self.minsize(640, 520)
        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True)
        self.capture_tab = CaptureTab(self.tabs, self)
        self.dictionary_tab = DictionaryTab(self.tabs, self)
        self.review_tab = ReviewTab(self.tabs, self)
        self.tabs.add(self.capture_tab, text="Захват")
        self.tabs.add(self.dictionary_tab, text="Словарь")
        self.tabs.add(self.review_tab, text="Повторение")
        self.tabs.bind("<<NotebookTabChanged>>", self._tab_changed)
        self.bind("<Key>", self._key)
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.dictionary_tab.reload()
        self.review_tab.refresh()
        threading.Thread(target=self._probe, name="startup-probe", daemon=True).start()
        self.after(POLL_MS, self._poll)
        if offer_models:
            self.after(700, self._offer_models)

    # --- shared actions ------------------------------------------------------------------------
    def overlay_for(self, hwnd: int) -> None:
        if self.settings.overlay:
            self.overlay.show(hwnd)

    def apply_overlay(self) -> None:
        if not self.settings.overlay:
            self.overlay.hide()
        elif self.capture.running and self.capture._hwnd:
            self.overlay.show(self.capture._hwnd)

    def open_models(self, on_done=None) -> None:
        if self._models_dialog is not None and self._models_dialog.winfo_exists():
            self._models_dialog.lift()
            return

        def done(ok: bool) -> None:
            self.capture_tab.refresh_model_state()
            if on_done:
                on_done(ok)
        self._models_dialog = ModelsDialog(self, done)

    def _offer_models(self) -> None:
        if self.settings.ask_models and self.settings.translate and not models.installed():
            self.open_models()

    def notebook_changed(self) -> None:
        """New words arrived from the capture thread: refresh the visible screens soon (not on every line)."""
        self._dirty = True

    # --- background probes -----------------------------------------------------------------------
    def _probe(self) -> None:
        self._found.put(("voices", speech.german_voices()))
        if self.settings.check_updates and update.should_check(self.settings.last_update_check):
            try:
                release = update.check()
            except Exception as e:           # offline, rate-limited, anything: updates must never get in the way
                log.info("update check skipped: %s", e)
                return
            self._found.put(("checked", datetime.now().astimezone().isoformat(timespec="seconds")))
            if release:
                self._found.put(("release", release))

    def _poll(self) -> None:
        self.capture_tab.poll()
        while True:
            try:
                kind, value = self._found.get_nowait()
            except queue.Empty:
                break
            if kind == "voices":
                self.speaker.voices = value
            elif kind == "checked":
                self.settings.last_update_check = value
                self.settings.save()
            elif kind == "release":
                self.capture_tab.show_update(value)
        if self._dirty and not self.dictionary_tab.editing():     # never wipe a translation being typed
            self._dirty = False
            self.dictionary_tab.reload()
            self.review_tab.refresh()
        self.after(POLL_MS, self._poll)

    # --- window events -------------------------------------------------------------------------------
    def _tab_changed(self, _event=None) -> None:
        current = self.tabs.nametowidget(self.tabs.select())
        if current is self.dictionary_tab:
            if self.dictionary_tab.editing():       # an unsaved translation survives a trip to another tab
                self._dirty = True
            else:
                self.dictionary_tab.reload()
        elif current is self.review_tab:
            self.review_tab.refresh()

    def _key(self, event: tk.Event) -> None:
        if self.tabs.nametowidget(self.tabs.select()) is self.review_tab and \
                not isinstance(event.widget, (tk.Entry, ttk.Entry, ttk.Combobox)):
            self.review_tab.on_key(event)

    def report_callback_exception(self, exc, val, tb) -> None:
        """Tk swallows handler errors (the windowed build has no stderr): put them in the log so diagnostics show them."""
        log.error("unhandled error in a UI handler", exc_info=(exc, val, tb))

    def close(self) -> None:
        if self.state() != "zoomed":          # a maximized window reports the whole screen: restoring that would overflow
            self.settings.geometry = self.geometry()
        self.settings.save()
        self.overlay.hide()
        self.speaker.stop()
        self.capture.stop()
        self.nb.close()
        self.destroy()


def main() -> int:
    logsetup.setup()
    sys.excepthook = lambda *exc: log.error("uncaught exception", exc_info=exc)
    threading.excepthook = lambda a: log.error("uncaught exception in thread %s", a.thread and a.thread.name,
                                                exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    App().mainloop()
    return 0
