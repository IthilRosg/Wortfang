"""First-run window: fetch the translation model with a progress bar, or take it from a folder."""
from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from .. import models
from .common import WrapLabel

log = logging.getLogger(__name__)
MB = 1 << 20

INTRO = ("Чтобы реплики переводились на русский, нужна модель перевода (около {mb} МБ). Она скачивается один раз, "
         "работает на вашем компьютере без интернета и проверяется по контрольной сумме. Если закрыть окно, "
         "захват и словарь работают и без неё: реплики просто сохраняются без перевода.")


class ModelsDialog(tk.Toplevel):
    def __init__(self, master, on_done=None, *, manifest: models.Manifest | None = None, opener=None):
        super().__init__(master)
        self.title("Модель перевода")
        self.transient(master)
        self.resizable(False, False)
        self.on_done = on_done
        self.manifest = manifest or models.load_manifest()
        self._opener = opener or models._open
        self._events: queue.Queue = queue.Queue()
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None
        self.ok = False

        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        self.intro = WrapLabel(body, text=INTRO.format(mb=round(self.manifest.total / MB)), width=60)
        self.intro.pack(fill="x")
        self.bar = ttk.Progressbar(body, length=460, maximum=100)
        self.bar.pack(fill="x", pady=(12, 4))
        self.status = WrapLabel(body, text="", foreground="#555555")
        self.status.pack(fill="x")

        row = ttk.Frame(body)
        row.pack(fill="x", pady=(12, 0))
        self.go = ttk.Button(row, text="Скачать", command=self.start)
        self.go.pack(side="left")
        self.folder_btn = ttk.Button(row, text="Взять из папки…", command=self.from_folder)
        self.folder_btn.pack(side="left", padx=6)
        self.close_btn = ttk.Button(row, text="Не сейчас", command=self.close)
        self.close_btn.pack(side="right")
        self.never = tk.BooleanVar(value=False)
        self.never_box = ttk.Checkbutton(body, text="Больше не спрашивать при запуске", variable=self.never)
        self.never_box.pack(anchor="w", pady=(8, 0))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(150, self._pump)
        self._center(master)
        self.focus_set()

    def _center(self, master) -> None:
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = master.winfo_rootx() + max(0, (master.winfo_width() - w) // 2)
        y = master.winfo_rooty() + max(0, (master.winfo_height() - h) // 3)
        self.geometry(f"+{x}+{y}")

    # --- actions ---------------------------------------------------------------------------------
    @property
    def busy(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def start(self) -> None:
        if self.busy:
            return
        self._cancel.clear()
        self._lock(True)
        self.status.configure(text="Подключаюсь…")
        self._worker = threading.Thread(target=self._download, name="model-download", daemon=True)
        self._worker.start()

    def from_folder(self) -> None:
        if self.busy:
            return
        folder = filedialog.askdirectory(parent=self, title="Папка с файлами модели (model.bin, source.spm …)")
        if not folder:
            return
        self._lock(True)
        self.status.configure(text="Проверяю и копирую файлы…")
        self._worker = threading.Thread(target=self._import, args=(Path(folder),), name="model-import", daemon=True)
        self._worker.start()

    def close(self) -> None:
        if self.busy:
            self._cancel.set()
            self.status.configure(text="Останавливаю… Скачанное сохранится, дальше продолжим с этого места.")
            self.after(200, self._close_when_idle)
            return
        self._finish()

    def _close_when_idle(self) -> None:
        if self.busy:
            self.after(200, self._close_when_idle)
        else:
            self._finish()

    def _finish(self) -> None:
        if self.never.get() and hasattr(self.master, "settings"):
            self.master.settings.ask_models = False
            self.master.settings.save()
        if self.on_done:
            self.on_done(self.ok)
        self.destroy()

    # --- worker threads ------------------------------------------------------------------------------
    def _download(self) -> None:
        try:
            models.download(lambda d, t, n: self._events.put(("progress", (d, t))), self._cancel,
                            manifest=self.manifest, opener=self._opener)
            self._events.put(("done", None))
        except models.Cancelled:
            self._events.put(("cancelled", None))
        except models.ModelError as e:
            log.warning("model download failed: %s", e)
            self._events.put(("error", str(e)))
        except Exception as e:                       # offline, DNS, 404 before the release exists, disk full
            log.warning("model download failed: %s", e)
            self._events.put(("error", "Не удалось скачать модель. Проверьте интернет и повторите — "
                                       f"скачанная часть сохранилась. ({type(e).__name__}: {e})"))

    def _import(self, folder: Path) -> None:
        try:
            models.import_folder(folder, lambda d, t, n: self._events.put(("progress", (d, t))), manifest=self.manifest)
            self._events.put(("done", None))
        except models.ModelError as e:
            self._events.put(("error", str(e)))
        except OSError as e:
            self._events.put(("error", f"Не удалось скопировать: {e}"))

    def _pump(self) -> None:
        try:
            while True:
                kind, value = self._events.get_nowait()
                if kind == "progress":
                    done, total = value
                    self.bar.configure(value=100 * done / max(1, total))
                    self.status.configure(text=f"Скачано {done // MB} из {total // MB} МБ")
                elif kind == "done":
                    self.ok = True
                    self.bar.configure(value=100)
                    self.status.configure(text="Готово: модель перевода установлена.")
                    self.close_btn.configure(text="Закрыть", state="normal")
                    self.go.configure(state="disabled")
                    self.folder_btn.configure(state="disabled")
                elif kind == "cancelled":
                    self._lock(False)
                    self.status.configure(text="Остановлено. Можно продолжить позже.")
                elif kind == "error":
                    self._lock(False)
                    self.go.configure(text="Повторить")
                    self.status.configure(text=value)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(150, self._pump)

    def _lock(self, on: bool) -> None:
        state = "disabled" if on else "normal"
        self.go.configure(state=state)
        self.folder_btn.configure(state=state)
        self.close_btn.configure(text="Остановить" if on else "Не сейчас")
