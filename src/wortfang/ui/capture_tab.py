"""«Захват»: pick the game window, start/stop, see what is being recorded, choose the region."""
from __future__ import annotations

import logging
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING

from .. import capture, controller, diagnostics, models, paths, update
from ..pipeline import Event, Status
from ..region import PRESETS, Profiles, Region
from .common import WrapLabel
from .picker import RegionPicker

if TYPE_CHECKING:
    from .app import App

STATE_TEXT = {"starting": "Запуск…", "waiting": "Жду диалог", "watching": "Слежу за окном", "reading": "Читаю реплику",
              "blank": "Диалога на экране нет", "paused": "Пауза", "closed": "Окно игры закрыто",
              "error": "Ошибка"}


class CaptureTab(ttk.Frame):
    def __init__(self, master, app: "App"):
        super().__init__(master, padding=10)
        self.app = app
        self.windows: list[capture.Window] = []
        self.status = Status()
        self._release: update.Release | None = None
        self._picking = False
        self.columnconfigure(0, weight=1)
        self.rowconfigure(5, weight=1)
        s = app.settings

        # --- window and game ---
        top = ttk.LabelFrame(self, text="Игра", padding=8)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Окно:").grid(row=0, column=0, sticky="w")
        self.window_var = tk.StringVar()
        self.window_box = ttk.Combobox(top, textvariable=self.window_var, state="readonly")
        self.window_box.grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(top, text="Обновить список", command=self.refresh_windows).grid(row=0, column=2)
        ttk.Label(top, text="Название игры:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.game_var = tk.StringVar(value=s.game)
        ttk.Entry(top, textvariable=self.game_var).grid(row=1, column=1, sticky="ew", padx=6, pady=(6, 0))
        ttk.Label(top, text="по нему слова группируются и получают тег в Anki", foreground="#777777").grid(
            row=1, column=2, pady=(6, 0))

        # --- controls ---
        bar = ttk.Frame(self)
        bar.grid(row=1, column=0, sticky="ew", pady=8)
        self.start_btn = ttk.Button(bar, text="Начать захват", command=self.toggle)
        self.start_btn.pack(side="left")
        self.pause_btn = ttk.Button(bar, text="Пауза  (Ctrl+Alt+F9)", command=app.capture.toggle_pause, state="disabled")
        self.pause_btn.pack(side="left", padx=6)
        self.now_btn = ttk.Button(bar, text="Записать сейчас  (Ctrl+Alt+F10)", command=app.capture.record_now,
                                  state="disabled")
        self.now_btn.pack(side="left")
        self.region_btn = ttk.Button(bar, text="Область диалога…", command=self.pick_region)
        self.region_btn.pack(side="right")

        self.state_label = WrapLabel(self, text="Остановлено", font=("Segoe UI", 11, "bold"))
        self.state_label.grid(row=2, column=0, sticky="ew")
        self.note_label = WrapLabel(self, text="", foreground="#777777")
        self.note_label.grid(row=3, column=0, sticky="ew")
        self.update_row = ttk.Frame(self)
        self.update_row.grid(row=4, column=0, sticky="ew")
        self.update_label = WrapLabel(self.update_row, text="", foreground="#2f81f7")
        self.update_label.pack(side="left", fill="x", expand=True)
        self.update_btn = ttk.Button(self.update_row, text="Открыть страницу релиза", command=self._open_release)

        # --- recent lines ---
        box = ttk.LabelFrame(self, text="Недавно записано", padding=4)
        box.grid(row=5, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self.log = tk.Text(box, wrap="word", height=8, font=("Segoe UI", 11), state="disabled", relief="flat")
        sb = ttk.Scrollbar(box, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        self.log.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.log.tag_configure("who", foreground="#777777")
        self.log.tag_configure("ru", foreground="#2f6f4f")
        self.log.tag_configure("seen", foreground="#999999")
        self.log.tag_configure("sys", foreground="#8a8a8a", font=("Segoe UI", 10, "italic"))   # toasts, subtitles, menu text

        # --- settings ---
        opts = ttk.LabelFrame(self, text="Настройки", padding=8)
        opts.grid(row=6, column=0, sticky="ew", pady=(8, 0))
        self.vars = {}
        for i, (key, text) in enumerate([
                ("translate", "Переводить реплики (нужна модель перевода)"),
                ("speak", "Озвучивать по-немецки (если в Windows есть немецкий голос)"),
                ("overlay", "Кружок-индикатор поверх игры"),
                ("check_updates", "Проверять обновления раз в сутки")]):
            var = tk.BooleanVar(value=getattr(s, key))
            self.vars[key] = var
            ttk.Checkbutton(opts, text=text, variable=var, command=self._store).grid(row=i // 2, column=i % 2,
                                                                                    sticky="w", padx=(0, 16))
        ttk.Button(opts, text="Сохранить диагностику…", command=self.save_diagnostics).grid(
            row=0, column=2, rowspan=2, sticky="e", padx=(16, 0))
        opts.columnconfigure(2, weight=1)
        model_row = ttk.Frame(opts)
        model_row.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        ttk.Button(model_row, text="Модель перевода…", command=app.open_models).pack(side="left")
        self.model_label = ttk.Label(model_row, text="", foreground="#777777")
        self.model_label.pack(side="left", padx=8)
        self.refresh_model_state()
        self.refresh_windows()

    def refresh_model_state(self) -> None:
        self.model_label.configure(text="установлена" if models.installed()
                                   else "не скачана: реплики сохраняются без перевода")

    # --- window list ---------------------------------------------------------------
    def refresh_windows(self) -> None:
        self.windows = capture.list_windows()
        self.window_box["values"] = [f"{w.title}  —  {w.exe}" for w in self.windows]
        want = self.app.settings.window.casefold()
        for i, w in enumerate(self.windows):
            if want and (want in w.title.casefold() or want in w.exe.casefold()):
                self.window_box.current(i)
                return
        if self.windows and not self.window_box.get():
            self.window_box.current(0)

    def selected(self) -> capture.Window | None:
        i = self.window_box.current()
        return self.windows[i] if 0 <= i < len(self.windows) else None

    def _store(self) -> None:
        s = self.app.settings
        for key, var in self.vars.items():
            setattr(s, key, bool(var.get()))
        s.game = self.game_var.get().strip() or s.game
        s.save()
        self.app.apply_overlay()

    # --- start / stop -----------------------------------------------------------------
    def toggle(self) -> None:
        cap = self.app.capture
        if cap.running:
            self.start_btn.configure(state="disabled")
            cap.stop()
            return
        win = self.selected()
        if win is None:
            messagebox.showinfo("Wortfang", "Выберите окно игры. Если его нет в списке — запустите игру и нажмите «Обновить список».")
            return
        if capture.user32 and capture.user32.IsIconic(win.hwnd):
            messagebox.showinfo("Wortfang", "Окно игры свёрнуто — Windows не отдаёт картинку свёрнутых окон. Разверните игру.")
            return
        s = self.app.settings
        s.window = win.exe or win.title
        self._store()
        cap.start(win, controller.saved_region(win), s.game)
        self.app.overlay_for(win.hwnd)
        self.start_btn.configure(text="Остановить захват")
        self.pause_btn.configure(state="normal")
        self.now_btn.configure(state="normal")

    def _stopped(self) -> None:
        self.start_btn.configure(text="Начать захват", state="normal")
        self.pause_btn.configure(state="disabled")
        self.now_btn.configure(state="disabled")
        if self.status.state != "error":
            self.state_label.configure(text="Остановлено")
        self.app.overlay.hide()

    # --- messages from the capture thread -------------------------------------------------
    def poll(self) -> None:
        q = self.app.capture.messages
        refresh_notebook = False
        while True:
            try:
                kind, payload = q.get_nowait()
            except Exception:
                break
            if kind == "status":
                self._status(payload)
            elif kind == "event":
                self._event(payload)
                refresh_notebook = refresh_notebook or payload.is_new
            elif kind == "note":
                self.note_label.configure(text=payload)
            elif kind == "stopped":
                self._stopped()
        if refresh_notebook:
            self.app.notebook_changed()

    def _status(self, st: Status) -> None:
        self.status = st
        text = STATE_TEXT.get(st.state, st.state)
        counts = f"  ·  записано новых: {st.recorded}" if st.recorded else ""
        self.state_label.configure(text=text + counts)
        if st.message:
            self.note_label.configure(text=st.message)
        self.app.overlay.set_state(st.state)

    def _event(self, e: Event) -> None:
        self.log.configure(state="normal")
        system = e.kind == "system"
        who = f"{e.speaker}: " if e.speaker else "[система] "
        self.log.insert("end", who, ("who",))
        self.log.insert("end", e.de + "\n", ("sys",) if system else () if e.is_new else ("seen",))
        if e.ru:
            self.log.insert("end", e.ru + "\n", ("sys",) if system else ("ru",))
        self.log.insert("end", "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    # --- region -----------------------------------------------------------------------------
    def pick_region(self) -> None:
        win = self.app.capture.picker_target(self.selected())     # while capturing: the captured window, not the list's
        if win is None:
            messagebox.showinfo("Wortfang", "Сначала выберите окно игры.")
            return
        if self._picking:
            return
        self._picking = True
        self.region_btn.configure(state="disabled")
        self.note_label.configure(text="Делаю снимок окна игры…")
        cap = self.app.capture

        def work() -> None:
            try:
                image = cap.frame() if cap.running else controller.grab_frame(win)
            except Exception:
                logging.getLogger(__name__).exception("grabbing a frame for the region picker failed")
                image = None                  # the button must come back even if the window vanished meanwhile
            self.after(0, lambda: self._open_picker(win, image))

        threading.Thread(target=work, daemon=True).start()

    def _open_picker(self, win: capture.Window, image) -> None:
        self._picking = False
        self.region_btn.configure(state="normal")
        self.note_label.configure(text="")
        if image is None:
            messagebox.showinfo("Wortfang", "Не удалось получить картинку окна. Разверните игру (свёрнутые окна "
                                            "не отдают кадры) и повторите.")
            return
        key = win.exe or win.title
        preset = PRESETS.get(key.casefold())
        default = Region(*preset) if preset else Region()
        engine_holder = self.app.capture

        def save(region: Region) -> None:
            Profiles(paths.profiles_path()).save(key, region)
            engine_holder.set_region(region, win.hwnd)
            self.note_label.configure(text="Область сохранена для этой игры")

        RegionPicker(self.winfo_toplevel(), image, controller.saved_region(win), default,
                     lambda img, region: controller.read_region(engine_holder.engine, img, region), save)

    # --- diagnostics and updates ----------------------------------------------------------------
    def save_diagnostics(self) -> None:
        dest = filedialog.asksaveasfilename(parent=self, title="Сохранить диагностику", defaultextension=".zip",
                                            initialfile="wortfang-diagnostics.zip", filetypes=[("ZIP", "*.zip")])
        if not dest:
            return
        try:
            diagnostics.save(dest, self.app.settings, self.app.nb.stats(), self.app.speaker.voices)
        except OSError as e:
            messagebox.showerror("Wortfang", f"Не удалось сохранить: {e}")
            return
        messagebox.showinfo("Wortfang", "Готово. В архиве версии, настройки, счётчики и журнал работы — "
                                        "без текста диалогов и без словаря.")

    def show_update(self, release: update.Release) -> None:
        self._release = release
        self.update_label.configure(text=f"Вышла новая версия {release.version}.")
        self.update_btn.pack(side="right")

    def _open_release(self) -> None:
        if self._release:
            webbrowser.open(self._release.page_url)
