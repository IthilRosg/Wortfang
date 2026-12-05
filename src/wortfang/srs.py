"""Spaced repetition: a small SM-2 (plan 3.2).

Four answers: AGAIN, HARD, GOOD, EASY. A card is `(interval_days, ease, reps, lapses)`;
`schedule` returns the next state and the delay until it is due. Pure functions, no I/O.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta

AGAIN, HARD, GOOD, EASY = 0, 1, 2, 3
GRADES = {"again": AGAIN, "hard": HARD, "good": GOOD, "easy": EASY}
MIN_EASE, MAX_INTERVAL = 1.3, 365.0
RELEARN = timedelta(minutes=10)


@dataclass(frozen=True)
class State:
    interval_days: float = 0.0
    ease: float = 2.5
    reps: int = 0
    lapses: int = 0


def schedule(state: State, grade: int) -> tuple[State, timedelta]:
    """Next state and how long until the card comes back."""
    if grade not in (AGAIN, HARD, GOOD, EASY):
        raise ValueError(f"unknown grade {grade!r}")
    if grade == AGAIN:
        lapses = state.lapses + (1 if state.reps > 0 else 0)
        return State(0.0, max(MIN_EASE, state.ease - 0.2), 0, lapses), RELEARN
    ease = state.ease
    if state.reps == 0:                        # first success after a new/forgotten card
        days = {HARD: 1.0, GOOD: 1.0, EASY: 4.0}[grade]
    elif state.reps == 1:
        days = {HARD: 2.0, GOOD: 3.0, EASY: 6.0}[grade]
    else:
        days = {HARD: state.interval_days * 1.2,
                GOOD: state.interval_days * ease,
                EASY: state.interval_days * ease * 1.3}[grade]
    if grade == HARD:
        ease = max(MIN_EASE, ease - 0.15)
    elif grade == EASY:
        ease += 0.15
    days = min(MAX_INTERVAL, max(1.0, days))
    return replace(state, interval_days=round(days, 2), ease=round(ease, 2), reps=state.reps + 1), timedelta(days=days)


def preview(state: State) -> dict[int, str]:
    """Human text for each button, e.g. {GOOD: '3 дн'} (shown under the answer buttons)."""
    out = {}
    for g in (AGAIN, HARD, GOOD, EASY):
        delay = schedule(state, g)[1]
        out[g] = f"{round(delay.total_seconds() / 60)} мин" if delay < timedelta(hours=1) else f"{delay.days} дн"
    return out
