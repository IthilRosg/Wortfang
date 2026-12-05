"""A review session over the due cards (plan 3.2). No UI here, so it is easy to test."""
from __future__ import annotations

from collections import deque
from datetime import datetime

from . import srs
from .db import Entry, Notebook


class Session:
    """Queue of cards. A forgotten card ('again') waits `srs.RELEARN` and then comes back in the same session.

    While it waits it is not on screen: with one card left the session ends and the card returns later, instead of
    being shown again at once. A card deleted or marked known in the dictionary during the session drops out of it.
    """

    def __init__(self, notebook: Notebook, *, since: str | None = None, limit: int = 100, new_limit: int = 20):
        self.nb = notebook
        self.queue: deque[Entry] = deque(notebook.due_cards(limit=limit, new_limit=new_limit, since=since))
        self.waiting: list[tuple[datetime, str]] = []      # (when it may return, lemma)
        self.total = len(self.queue)
        self.done = 0

    def _prune(self) -> None:
        now = datetime.fromisoformat(self.nb.now())
        for item in [w for w in self.waiting if w[0] <= now]:
            self.waiting.remove(item)
            fresh = self.nb.entry(item[1])
            if fresh is not None:
                self.queue.append(fresh)
        while self.queue:
            fresh = self.nb.entry(self.queue[0].lemma)
            if fresh is not None and not fresh.known:
                self.queue[0] = fresh                       # also picks up an edited translation
                return
            self.queue.popleft()                            # deleted or marked known meanwhile

    @property
    def current(self) -> Entry | None:
        self._prune()
        return self.queue[0] if self.queue else None

    @property
    def remaining(self) -> int:
        self._prune()
        return len(self.queue) + len(self.waiting)

    def intervals(self) -> dict[int, str]:
        """Button captions ('10 мин', '3 дн') for the card on screen."""
        card = self.current
        return srs.preview(self.nb.card_state(card.lemma)) if card else {}

    def answer(self, grade: int) -> None:
        card = self.current
        if card is None:
            return
        self.queue.popleft()
        self.nb.review(card.lemma, grade)
        if grade == srs.AGAIN:
            self.waiting.append((datetime.fromisoformat(self.nb.now()) + srs.RELEARN, card.lemma))
        else:
            self.done += 1

    def know(self) -> None:
        """'I already know this word': out of the reviews for good (it can be returned in the dictionary)."""
        card = self.current
        if card is None:
            return
        self.queue.popleft()
        self.nb.mark_known(card.lemma)
        self.done += 1

    def refresh_current(self) -> None:
        """Re-read the card on screen (after its translation was edited)."""
        self._prune()
