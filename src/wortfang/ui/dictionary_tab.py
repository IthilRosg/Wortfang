"""«Словарь»: search, filters, editing a translation, "знаю", delete, export. No row limit (bug B13)."""
from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING

from .. import export
from ..db import Entry
from .common import ARTICLE_TO_GENDER, FONT, GENDER_TO_ARTICLE, WrapLabel, make_text, plural_ru, show_example

if TYPE_CHECKING:
    from .app import App

SHOW = {"Новые (не отмечены «знаю»)": "new", "Все": "all", "Знаю": "known", "Переведены вручную": "manual",
        "Переведены автоматически": "auto", "Без перевода": "untranslated"}
ALL_GAMES = "Все игры"


class DictionaryTab(ttk.Frame):
    def __init__(self, master, app: "App"):
        super().__init__(master, padding=10)
        self.app = app
        self.rows: dict[str, Entry] = {}
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        # --- filters ---
        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, sticky="ew")
        bar.columnconfigure(0, weight=1)
        self.search = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.search)
        entry.grid(row=0, column=0, sticky="ew")
        self.search.trace_add("write", lambda *a: self.reload())
        self.show_var = tk.StringVar(value=next(iter(SHOW)))
        show = ttk.Combobox(bar, textvariable=self.show_var, values=list(SHOW), state="readonly", width=28)
        show.grid(row=0, column=1, padx=6)
        show.bind("<<ComboboxSelected>>", lambda e: self.reload())
        self.game_var = tk.StringVar(value=ALL_GAMES)
        self.game_box = ttk.Combobox(bar, textvariable=self.game_var, values=[ALL_GAMES], state="readonly", width=16)
        self.game_box.grid(row=0, column=2)
        self.game_box.bind("<<ComboboxSelected>>", lambda e: self.reload())
        self.session_var = tk.BooleanVar()
        ttk.Checkbutton(bar, text="Только из последней сессии", variable=self.session_var,
                        command=self.reload).grid(row=0, column=3, padx=6)

        # --- table ---
        body = ttk.Frame(self)
        body.grid(row=1, column=0, sticky="nsew", pady=6)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        cols = ("word", "ru", "seen", "game")
        self.tree = ttk.Treeview(body, columns=cols, show="headings", selectmode="extended")
        for name, text, width, stretch in (("word", "Слово", 170, False), ("ru", "Перевод", 260, True),
                                           ("seen", "Встреч", 60, False), ("game", "Игра", 110, False)):
            self.tree.heading(name, text=text)
            self.tree.column(name, width=width, stretch=stretch, anchor="e" if name == "seen" else "w")
        sb = ttk.Scrollbar(body, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.tag_configure("known", foreground="#999999")
        self.tree.tag_configure("manual", foreground="#1f6feb")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._select())
        self.tree.bind("<Delete>", lambda e: self.delete())

        # --- editor ---
        ed = ttk.LabelFrame(self, text="Слово", padding=8)
        ed.grid(row=2, column=0, sticky="ew")
        ed.columnconfigure(1, weight=1)
        ttk.Label(ed, text="Перевод:").grid(row=0, column=0, sticky="w")
        self.ru_var = tk.StringVar()
        self.ru_entry = ttk.Entry(ed, textvariable=self.ru_var)
        self.ru_entry.grid(row=0, column=1, sticky="ew", padx=6)
        self.ru_entry.bind("<Return>", lambda e: self.save())
        ttk.Label(ed, text="Артикль:").grid(row=0, column=2)
        self.article_var = tk.StringVar()
        self.article_box = ttk.Combobox(ed, textvariable=self.article_var, values=["", "der", "die", "das"],
                                        state="readonly", width=5)
        self.article_box.grid(row=0, column=3, padx=6)
        self.save_btn = ttk.Button(ed, text="Сохранить", command=self.save)
        self.save_btn.grid(row=0, column=4)
        self.info = WrapLabel(ed, text="", foreground="#777777")
        self.info.grid(row=1, column=0, columnspan=5, sticky="ew", pady=(6, 0))
        self.example = make_text(ed, height=2, font=FONT)
        self.example.grid(row=2, column=0, columnspan=5, sticky="ew")
        self.example_ru = WrapLabel(ed, text="", foreground="#2f6f4f")
        self.example_ru.grid(row=3, column=0, columnspan=5, sticky="ew")

        # --- actions ---
        act = ttk.Frame(self)
        act.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.know_btn = ttk.Button(act, text="Знаю", command=lambda: self.mark(True))
        self.know_btn.pack(side="left")
        self.back_btn = ttk.Button(act, text="Вернуть в изучение", command=lambda: self.mark(False))
        self.back_btn.pack(side="left", padx=6)
        self.del_btn = ttk.Button(act, text="Удалить", command=self.delete)
        self.del_btn.pack(side="left")
        ttk.Button(act, text="Экспорт в Anki (.apkg)…", command=lambda: self.export("apkg")).pack(side="right")
        ttk.Button(act, text="Текст для Anki (.txt)…", command=lambda: self.export("txt")).pack(side="right", padx=6)
        self.count = ttk.Label(act, text="")
        self.count.pack(side="right", padx=12)
        self._select()

    # --- data ------------------------------------------------------------------------------
    def _query(self) -> dict:
        nb = self.app.nb
        game = self.game_var.get()
        return dict(search=self.search.get(), show=SHOW[self.show_var.get()],
                    game="" if game == ALL_GAMES else game,
                    since=nb.last_session_start() if self.session_var.get() else None)

    def reload(self) -> None:
        nb = self.app.nb
        games = nb.games()
        self.game_box["values"] = [ALL_GAMES, *games]
        if self.game_var.get() not in (ALL_GAMES, *games):
            self.game_var.set(ALL_GAMES)
        keep = [e.lemma for e in self._selected()]
        entries = nb.entries(**self._query())
        self.rows = {}
        self.tree.delete(*self.tree.get_children())
        for e in entries:
            tags = tuple(t for t, on in (("known", e.known), ("manual", e.ru_manual)) if on)
            iid = self.tree.insert("", "end", values=(e.title, e.ru or "—", e.encounters, e.game), tags=tags)
            self.rows[iid] = e
        first = None
        for iid, e in self.rows.items():
            if e.lemma in keep:
                self.tree.selection_add(iid)
                first = first or iid
        if first:
            self.tree.see(first)                  # a refresh must not throw the list back to the top
        total = nb.stats()["lemmas"]
        self.count.configure(text=f"Показано {len(entries)} из {total}")
        self._select()

    def _selected(self) -> list[Entry]:
        return [self.rows[i] for i in self.tree.selection() if i in self.rows]

    def editing(self) -> bool:
        """True while the user has typed something into the edit fields that is not saved yet."""
        sel = self._selected()
        if len(sel) != 1:
            return False
        one = sel[0]
        return self.ru_var.get().strip() != one.ru.strip() or self.article_var.get() != GENDER_TO_ARTICLE[one.gender]

    def _select(self) -> None:
        sel = self._selected()
        one = sel[0] if len(sel) == 1 else None
        for w in (self.ru_entry, self.article_box, self.save_btn):
            w.configure(state="normal" if one else "disabled")
        if one:
            self.article_box.configure(state="readonly")
        for w in (self.know_btn, self.back_btn, self.del_btn):
            w.configure(state="normal" if sel else "disabled")
        if one is None:
            self.ru_var.set("")
            self.article_var.set("")
            self.info.configure(text="Выберите слово в списке, чтобы изменить перевод или артикль." if not sel
                                else f"Выбрано слов: {len(sel)}")
            show_example(self.example, "")
            self.example_ru.configure(text="")
            return
        self.ru_var.set(one.ru)
        self.article_var.set(GENDER_TO_ARTICLE[one.gender])
        notes = [one.display, plural_ru(one.encounters, "встреча", "встречи", "встреч")]
        if one.ru_manual:
            notes.append("перевод ваш")
        elif one.ru_auto:
            notes.append("перевод автоматический")
        if one.gender_guess and one.gender:
            notes.append("артикль определён по эвристике — проверьте")
        self.info.configure(text="  ·  ".join(notes))
        show_example(self.example, one.example_de, one.surface)
        self.example_ru.configure(text=one.example_ru)

    # --- actions ------------------------------------------------------------------------------
    def save(self) -> None:
        sel = self._selected()
        if len(sel) != 1:
            return
        e = sel[0]
        ru = self.ru_var.get().strip()
        gender = ARTICLE_TO_GENDER[self.article_var.get()]
        self.app.nb.update_entry(e.lemma, ru=ru if ru != e.ru else None, gender=gender if gender != e.gender else None)
        self.reload()
        self.app.review_tab.refresh()

    def mark(self, known: bool) -> None:
        for e in self._selected():
            self.app.nb.mark_known(e.lemma, known)
        self.reload()
        self.app.review_tab.refresh()

    def delete(self) -> None:
        sel = self._selected()
        if not sel:
            return
        what = f"слово «{sel[0].title}»" if len(sel) == 1 else plural_ru(len(sel), "слово", "слова", "слов")
        if not messagebox.askyesno("Wortfang", f"Удалить {what} из словаря? Если оно встретится в игре снова, "
                                               "оно добавится заново.", parent=self):
            return
        for e in sel:
            self.app.nb.delete_lemma(e.lemma)
        self.reload()
        self.app.review_tab.refresh()

    def export(self, kind: str) -> None:
        entries = self.app.nb.entries(**self._query())
        if not entries:
            messagebox.showinfo("Wortfang", "В текущем списке нет слов для экспорта.", parent=self)
            return
        translated = [e for e in entries if e.ru]
        skipped = len(entries) - len(translated)
        if not translated:
            messagebox.showinfo("Wortfang", "В текущем списке нет слов с переводом: нечего экспортировать.", parent=self)
            return
        ext, label = (".apkg", "Колода Anki") if kind == "apkg" else (".txt", "Текст для импорта в Anki")
        dest = filedialog.asksaveasfilename(parent=self, title="Экспорт", defaultextension=ext,
                                            initialfile=f"wortfang{ext}", filetypes=[(label, f"*{ext}")])
        if not dest:
            return
        try:
            n = (export.write_apkg if kind == "apkg" else export.write_text)(translated, dest)
        except OSError as e:
            messagebox.showerror("Wortfang", f"Не удалось сохранить файл: {e}", parent=self)
            return
        tail = (f" Ещё {plural_ru(skipped, 'слово', 'слова', 'слов')} без перевода пропущено." if skipped else "")
        how = ("Откройте файл двойным щелчком — Anki сам импортирует колоду; повторный экспорт обновит те же "
               "карточки, а не продублирует." if kind == "apkg"
               else "В Anki: Файл → Импорт; разделитель и теги подхватятся из заголовка файла.")
        messagebox.showinfo("Wortfang", f"Сохранено: {n}.{tail}\n\n{how}", parent=self)
