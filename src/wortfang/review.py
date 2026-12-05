"""A review session over the due cards (plan 3.2). No UI here, so it is easy to test."""
from __future__ import annotations

from collections import deque

from . import srs
from .db import Entry, Notebook


class Session:
    """Queue of cards. A forgotten card ('again') comes back later in the same session."""

    def __init__(self, notebook: Notebook, *, since: str | None = None, limit: int = 100, new_limit: int = 20):
        self.nb = notebook
        self.queue: deque[Entry] = deque(notebook.due_cards(limit=limit, new_limit=new_limit, since=since))
        self.total = len(self.queue)
        self.done = 0

    @property
    def current(self) -> Entry | None:
        return self.queue[0] if self.queue else None

    @property
    def remaining(self) -> int:
        return len(self.queue)

    def intervals(self) -> dict[int, str]:
        """Button captions ('10 мин', '3 дн') for the card on screen."""
        return srs.preview(self.nb.card_state(self.current.lemma)) if self.current else {}

    def answer(self, grade: int) -> None:
        card = self.queue.popleft()
        self.nb.review(card.lemma, grade)
        if grade == srs.AGAIN:
            fresh = self.nb.entry(card.lemma)
            if fresh:
                self.queue.append(fresh)
        else:
            self.done += 1

    def know(self) -> None:
        """'I already know this word': out of the reviews for good (it can be returned in the dictionary)."""
        card = self.queue.popleft()
        self.nb.mark_known(card.lemma)
        self.done += 1

    def refresh_current(self) -> None:
        """Re-read the card on screen (after its translation was edited)."""
        if self.queue:
            fresh = self.nb.entry(self.queue[0].lemma)
            if fresh:
                self.queue[0] = fresh
