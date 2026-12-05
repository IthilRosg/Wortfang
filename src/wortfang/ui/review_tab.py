"""«Повторение»: spaced-repetition cards (SM-2) over the words collected from the game."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import TYPE_CHECKING

from .. import speech, srs
from ..review import Session
from .common import FONT, FONT_BIG, FONT_MID, WrapLabel, make_text, plural_ru, show_example

if TYPE_CHECKING:
    from .app import App

MODES = {"Все карточки к повторению": False, "Слова из последней сессии": True}
GRADE_TEXT = {srs.AGAIN: "Снова", srs.HARD: "Трудно", srs.GOOD: "Хорошо", srs.EASY: "Легко"}


class ReviewTab(ttk.Frame):
    def __init__(self, master, app: "App"):
        super().__init__(master, padding=10)
        self.app = app
        self.session: Session | None = None
        self.revealed = False
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(2, weight=1)
        self.mode_var = tk.StringVar(value=next(iter(MODES)))
        mode = ttk.Combobox(top, textvariable=self.mode_var, values=list(MODES), state="readonly", width=30)
        mode.grid(row=0, column=0)
        mode.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.start_btn = ttk.Button(top, text="Начать", command=self.start)
        self.start_btn.grid(row=0, column=1, padx=6)
        self.counter = ttk.Label(top, text="")
        self.counter.grid(row=0, column=2, sticky="e")

        self.card = ttk.Frame(self, padding=(16, 12))
        self.card.grid(row=1, column=0, sticky="nsew", pady=8)
        self.card.columnconfigure(0, weight=1)
        self.title = WrapLabel(self.card, text="", font=FONT_BIG, anchor="center", justify="center")
        self.title.grid(row=0, column=0, sticky="ew")
        self.say_btn = ttk.Button(self.card, text="Озвучить", command=self.say)
        self.say_btn.grid(row=1, column=0, pady=4)
        self.front = make_text(self.card, height=2, font=FONT_MID)
        self.front.tag_configure("center", justify="center")
        self.front.grid(row=2, column=0, sticky="ew", pady=4)
        self.answer = WrapLabel(self.card, text="", font=("Segoe UI", 18), foreground="#2f6f4f", anchor="center",
                                justify="center")
        self.answer.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.example_ru = WrapLabel(self.card, text="", foreground="#777777", font=FONT_MID, anchor="center",
                                    justify="center")
        self.example_ru.grid(row=4, column=0, sticky="ew")
        self.message = WrapLabel(self.card, text="", font=FONT_MID, anchor="center", justify="center")
        self.message.grid(row=5, column=0, sticky="ew", pady=8)
        self.card.rowconfigure(6, weight=1)

        self.buttons = ttk.Frame(self)
        self.buttons.grid(row=2, column=0, sticky="ew")
        for i in range(4):
            self.buttons.columnconfigure(i, weight=1, uniform="g")
        self.reveal_btn = ttk.Button(self.buttons, text="Показать ответ  (Пробел)", command=self.reveal)
        self.grade_btns: dict[int, ttk.Button] = {}
        for i, g in enumerate(GRADE_TEXT):
            b = ttk.Button(self.buttons, command=lambda g=g: self.grade(g))
            self.grade_btns[g] = b
            b.grid(row=0, column=i, sticky="ew", padx=2, ipady=4)
        self.reveal_btn.grid(row=0, column=0, columnspan=4, sticky="ew", padx=2, ipady=6)

        extra = ttk.Frame(self)
        extra.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.know_btn = ttk.Button(extra, text="Знаю это слово", command=self.know)
        self.know_btn.pack(side="left")
        self.edit_btn = ttk.Button(extra, text="Изменить перевод", command=self.edit)
        self.edit_btn.pack(side="left", padx=6)
        self.voice_hint = ttk.Button(extra, text="Озвучка: как включить", command=self.show_hint)
        self.voice_hint.pack(side="right")
        self._show_idle()

    # --- session ------------------------------------------------------------------------------
    def refresh(self) -> None:
        """Counts changed (new words, edits): redraw the idle screen; a running session keeps going."""
        if self.session is None or self.session.current is None:
            self._show_idle()
        else:
            self.session.refresh_current()
            if self.revealed:
                self.answer.configure(text=self.session.current.ru or "— нет перевода —")

    def _since(self) -> str | None:
        return self.app.nb.last_session_start() if MODES[self.mode_var.get()] else None

    def _show_idle(self) -> None:
        self.session = None
        nb = self.app.nb
        st = nb.stats()
        since = self._since()
        if MODES[self.mode_var.get()] and since is None:
            note = "Пока нет записанных реплик."
        else:
            session = Session(nb, since=since, limit=100, new_limit=self.app.settings.new_per_session)
            n = session.total
            note = (f"К повторению сейчас: {plural_ru(n, 'карточка', 'карточки', 'карточек')}." if n
                    else "Карточек к повторению нет. Играйте дальше — новые слова появятся здесь сами.")
            self.start_btn.configure(state="normal" if n else "disabled")
        if MODES[self.mode_var.get()] and since is None:
            self.start_btn.configure(state="disabled")
        self.counter.configure(text=f"Всего слов: {st['lemmas']}  ·  знаю: {st['known']}  ·  "
                                    f"готово к повторению: {st['due']}  ·  новых: {st['new']}")
        self._clear_card()
        self.message.configure(text=note)
        self._buttons("idle")
        self.voice_hint.configure(state="normal" if not self.app.speaker.available else "disabled")

    def _clear_card(self) -> None:
        self.title.configure(text="")
        self.answer.configure(text="")
        self.example_ru.configure(text="")
        show_example(self.front, "")
        self.say_btn.grid_remove()

    def start(self) -> None:
        s = self.app.settings
        self.session = Session(self.app.nb, since=self._since(), limit=100, new_limit=s.new_per_session)
        self._show_card()

    def _show_card(self) -> None:
        sess = self.session
        if sess is None or sess.current is None:
            if sess is not None:
                done = sess.done
                self._show_idle()
                self.message.configure(text=f"Готово! Повторено: {plural_ru(done, 'карточка', 'карточки', 'карточек')}."
                                            " Загляните позже — когда подойдёт срок, карточки вернутся.")
            return
        e = sess.current
        self.revealed = False
        self.counter.configure(text=f"Осталось: {sess.remaining}  ·  повторено: {sess.done}")
        self.title.configure(text=e.title)
        self.answer.configure(text="")
        self.example_ru.configure(text="")
        self.message.configure(text="")
        show_example(self.front, e.example_de, e.surface)
        self.front.configure(state="normal")
        self.front.tag_add("center", "1.0", "end")
        self.front.configure(state="disabled")
        self.start_btn.configure(state="disabled")
        if self.app.speaker.available:
            self.say_btn.grid()
            if self.app.settings.speak:
                self.say()
        else:
            self.say_btn.grid_remove()
        self._buttons("front")

    def reveal(self) -> None:
        sess = self.session
        if sess is None or sess.current is None or self.revealed:
            return
        e = sess.current
        self.revealed = True
        self.answer.configure(text=e.ru or "— нет перевода —")
        self.example_ru.configure(text=e.example_ru)
        for g, caption in sess.intervals().items():
            self.grade_btns[g].configure(text=f"{GRADE_TEXT[g]}  ({g + 1})\n{caption}")
        self._buttons("back")

    def grade(self, grade: int) -> None:
        if self.session and self.revealed:
            self.session.answer(grade)
            self._show_card()

    def know(self) -> None:
        if self.session and self.session.current:
            self.session.know()
            self._show_card()
            self.app.dictionary_tab.reload()

    def edit(self) -> None:
        if not (self.session and self.session.current):
            return
        e = self.session.current
        ru = simpledialog.askstring("Перевод", f"Перевод слова «{e.title}»:", initialvalue=e.ru, parent=self)
        if ru is None:
            return
        self.app.nb.update_entry(e.lemma, ru=ru)
        self.session.refresh_current()
        self.answer.configure(text=self.session.current.ru if self.revealed else "")
        self.app.dictionary_tab.reload()

    def say(self) -> None:
        if self.session and self.session.current:
            self.app.speaker.speak(self.session.current.title)

    def show_hint(self) -> None:
        messagebox.showinfo("Озвучка", speech.HINT if not self.app.speaker.available
                            else "Немецкий голос найден: " + ", ".join(self.app.speaker.voices), parent=self)

    # --- layout of the buttons -------------------------------------------------------------------
    def _buttons(self, mode: str) -> None:
        self.reveal_btn.grid_remove()
        for b in self.grade_btns.values():
            b.grid_remove()
        if mode == "front":
            self.reveal_btn.grid()
        elif mode == "back":
            for b in self.grade_btns.values():
                b.grid()
        on = "normal" if mode in ("front", "back") else "disabled"
        self.know_btn.configure(state=on)
        self.edit_btn.configure(state=on)

    def on_key(self, event: tk.Event) -> None:
        if event.keysym == "space":
            self.reveal()
        elif event.char in "1234" and event.char:
            if self.revealed:
                self.grade(int(event.char) - 1)
