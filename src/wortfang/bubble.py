"""The speech bubble as a plate of one colour: the settle detector looks only inside it.

In Petit Planet the dialogue sits on a cream cloud while the scene behind it keeps moving, so a detector that
watches the whole box never sees "still" and falls back to the slow `max_wait`. Masking everything outside the
plate makes the typed text the only thing that can change, and tells at once whether a bubble is on screen at all.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from .frames import SMALL


def _dilate(m: np.ndarray, k: int) -> np.ndarray:
    """Binary dilation with a (2k+1) square, done as two 1-D passes (the outside counts as empty)."""
    if k <= 0:
        return m
    p = np.pad(m, k)
    h = np.zeros_like(p)
    for d in range(-k, k + 1):
        h |= np.roll(p, d, axis=1)
    v = np.zeros_like(p)
    for d in range(-k, k + 1):
        v |= np.roll(h, d, axis=0)
    return v[k:-k, k:-k]


@dataclass(frozen=True)
class Plate:
    present: float = 0.12      # share of the crop the plate must cover to count as "a bubble is on screen"
    cell_share: float = 0.25   # a thumbnail cell belongs to the plate when this much of it is plate colour
    close: int = 3             # cells: fills the holes the letters make
    inner: int = 3             # cells kept clear of the edge: the rim flickers when the scene behind moves
    cue_pixels: int = 10       # arrow pixels (in the every-second-pixel sample) that count as "the arrow is on"

    def mask(self, img: np.ndarray) -> np.ndarray:
        """Plate-coloured pixels (cream: warm white, a little redder than blue). `img` is RGB."""
        a = img[::2, ::2].astype(np.int16)          # every second pixel is plenty for a share and a mask
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        return (r > 235) & (g > 225) & (b > 190) & (b < 240) & (r - b > 12) & (r - b < 55)

    def cue(self, img: np.ndarray) -> bool:
        """The yellow "next" arrow that blinks at the bottom of the bubble once the text is fully typed.
        Looked for in the lower middle of the crop only, and in its exact colour, so the scene cannot fake it."""
        h, w = img.shape[:2]
        a = img[int(h * 0.7):, int(w * 0.3):int(w * 0.7):2].astype(np.int16)[::2]
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        yellow = (r > 245) & (g > 222) & (g < 245) & (b > 100) & (b < 140)
        return int(yellow.sum()) >= self.cue_pixels

    def thumb(self, img: np.ndarray) -> tuple[np.ndarray, bool]:
        """Grey thumbnail (same size as `frames.to_gray_small`) with everything outside the plate set to 0,
        and whether a bubble is there. Without a bubble the plain thumbnail comes back."""
        gray = np.asarray(Image.fromarray(img).convert("L").resize(SMALL, Image.Resampling.BOX), dtype=np.int16)
        m = self.mask(img)
        if m.size == 0 or float(m.mean()) < self.present:
            return gray, False
        cells = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize(SMALL, Image.Resampling.BOX),
                           dtype=np.float32) >= 255 * self.cell_share
        closed = ~_dilate(~_dilate(cells, self.close), self.close)
        inside = ~_dilate(~closed, self.inner)
        return np.where(inside, gray, 0).astype(np.int16), True


CREAM = Plate()

# Games whose dialogue sits on a plate of one colour (measured on Petit Planet: share 0.43-0.53 with a bubble, 0.00 without).
PLATES = {
    "petitplanet.exe": CREAM,
}


def plate_for(key: str) -> Plate | None:
    return PLATES.get(key.casefold())
