"""Frame helpers: blank detection and the 'changed, then settled' trigger (plan 2.3, bug B7).

The game types dialogue out letter by letter. Running OCR on every frame wastes CPU and records
half-typed lines, so OCR runs only once the dialogue area has stopped changing.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

SMALL = (160, 60)


def to_gray_small(img: np.ndarray) -> np.ndarray:
    """Cheap fixed-size grayscale thumbnail used for change detection."""
    return np.asarray(Image.fromarray(img).convert("L").resize(SMALL, Image.Resampling.BOX), dtype=np.int16)


def is_blank(img: np.ndarray, spread: float = 4.0) -> bool:
    """True for a black / single-colour frame (exclusive fullscreen, protected content)."""
    if img.size == 0:
        return True
    step = max(1, min(img.shape[0], img.shape[1]) // 64)
    sample = img[::step, ::step].reshape(-1, img.shape[2] if img.ndim == 3 else 1).astype(np.float32)
    return bool(sample.std(axis=0).max() < spread)


@dataclass
class StillDetector:
    """update(thumbnail, t) -> True exactly once after the picture changed and then stayed put."""
    still_for: float = 0.8        # seconds without change before we call it settled
    max_wait: float = 6.0         # a permanently animating area (blinking arrow) must not block OCR forever
    pixel_delta: int = 40         # a pixel counts as changed above this grey-level difference
    min_changed: int = 6          # ...and the picture as changed above this many pixels

    def __post_init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._ref: np.ndarray | None = None
        self._pending = False
        self._changed_at = 0.0
        self._first_change = 0.0

    def force_pending(self, t: float) -> None:
        ago = t - self.still_for - 1e-6        # the epsilon keeps float rounding from delaying the read
        self._pending, self._changed_at, self._first_change = True, ago, ago

    def consume(self) -> None:
        """The caller reads now regardless: forget the pending trigger."""
        self._pending = False

    def update(self, thumb: np.ndarray, t: float) -> bool:
        if self._ref is None:
            self._ref = thumb
            self._pending, self._changed_at, self._first_change = True, t, t
        elif int((np.abs(thumb - self._ref) > self.pixel_delta).sum()) >= self.min_changed:
            self._ref = thumb
            if not self._pending:
                self._first_change = t
            self._pending, self._changed_at = True, t
        if self._pending and (t - self._changed_at >= self.still_for or t - self._first_change >= self.max_wait):
            self._pending = False
            return True
        return False
