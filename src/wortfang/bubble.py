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
    core: float = 0.45         # share of the middle columns (core_cols) the plate must cover: a menu panel is not a cloud
    core_cols: tuple[float, float] = (0.30, 0.70)
    cell_share: float = 0.25  # a thumbnail cell belongs to the plate when this much of it is plate colour
    close: int = 3             # cells: fills the holes the letters make
    inner: int = 3             # cells kept clear of the edge: the rim flickers when the scene behind moves
    cue_pixels: int = 10       # arrow pixels (in the every-second-pixel sample) that count as "the arrow is on"
    band: tuple[float, float] = (0.50, 0.90)   # where cut-scene subtitles sit in the crop (share of its height)
    edge: int = 55             # a letter edge: this much brighter or darker than the pixel three to the left
    caption_share: float = 0.30  # share of a text row that must be edge for the six densest rows to read as subtitles
    # Where the "next" arrow blinks and bobs (x from, x to, y from: shares of the crop; it sits at the very bottom).
    # Kept out of the settle picture: its 6-12 changing cells woke the detector again and again, and every wake-up
    # was a full OCR of a line that had not changed (live profile: ~11% of a core with a dialogue left open).
    # The typed text ends well above (lowest line ~0.83 of the height), so nothing a reading needs is hidden.
    arrow_zone: tuple[float, float, float] | None = (0.40, 0.60, 0.88)

    def mask(self, img: np.ndarray) -> np.ndarray:
        """Plate-coloured pixels (cream: warm white, a little redder than blue). `img` is RGB."""
        a = img[::2, ::2].astype(np.int16)          # every second pixel is plenty for a share and a mask
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        return (r > 235) & (g > 225) & (b > 190) & (b < 240) & (r - b > 12) & (r - b < 55)

    def _bubble_shaped(self, m: np.ndarray) -> bool:
        """The cloud fills the middle of the crop. Cream menu panels, cards and the crafting list also pass the plain
        share test (measured in 16:9: 0.15-0.18 of the crop, a panel on the left or a uniform sprinkle) and were
        read as lines without a speaker; the middle columns tell them apart (cloud 0.6-0.95, those <= 0.3)."""
        w = m.shape[1]
        return float(m[:, int(w * self.core_cols[0]):int(w * self.core_cols[1])].mean()) >= self.core

    def cue(self, img: np.ndarray) -> bool:
        """The yellow "next" arrow that blinks at the bottom of the bubble once the text is fully typed.
        Looked for in the lower middle of the crop only, and in its exact colour, so the scene cannot fake it."""
        h, w = img.shape[:2]
        a = img[int(h * 0.7):, int(w * 0.3):int(w * 0.7):2].astype(np.int16)[::2]
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        yellow = (r > 245) & (g > 222) & (g < 245) & (b > 100) & (b < 140)
        return int(yellow.sum()) >= self.cue_pixels

    def caption(self, img: np.ndarray) -> np.ndarray | None:
        """Cut-scene subtitles: white letters straight on the scene, no bubble. They are told from a busy scene by their
        edges: a line of text is a few rows with letter edges across a wide stretch, grass or fur is not.
        Returns a thumbnail of just the text's extent (the scene behind keeps moving and must not count), or None."""
        h = img.shape[0]
        y0, y1 = int(h * self.band[0]), int(h * self.band[1])
        if y1 - y0 < 12:
            return None
        g = np.asarray(Image.fromarray(img[y0:y1]).convert("L"), dtype=np.int16)
        e = np.zeros(g.shape, np.uint8)
        e[:, 3:] = np.abs(g[:, 3:] - g[:, :-3]) > self.edge
        d = np.asarray(Image.fromarray(e * 255).resize((80, 40), Image.Resampling.BOX), dtype=np.float32) / 255
        on = d >= 0.15
        rows = np.convolve(on.mean(axis=1), np.ones(6) / 6, mode="valid")
        top = int(rows.argmax())
        if rows[top] < self.caption_share:
            return None
        near = np.apply_along_axis(lambda r: np.convolve(r, np.ones(5) / 5, mode="same"), 1, on.astype(np.float32))
        on = on & (near >= 0.5)                                            # letters come in runs, a patch border is alone
        rows_on = on[max(0, top - 2):top + 8]
        cols = np.convolve(rows_on.sum(axis=0), np.ones(3), mode="same") >= 4
        if not cols.any():
            return None
        xs = np.flatnonzero(cols)
        out = np.zeros((SMALL[1], SMALL[0]), np.int16)
        a, b = int(SMALL[1] * self.band[0]), int(SMALL[1] * self.band[1])
        q = 10                                                     # coarse steps: a flickering edge must not move the box
        c0, c1 = int(xs[0]) // q * q, -(-(int(xs[-1]) + 1) // q) * q
        r0 = a + int((b - a) * (max(0, top - 2) // 4 * 4) / 40)
        r1 = a + int((b - a) * min(40, (top + 8) // 4 * 4 + 4) / 40)
        out[r0:r1, c0 * SMALL[0] // 80:c1 * SMALL[0] // 80] = 200  # where the text is, not what the scene does
        return out

    def thumb(self, img: np.ndarray) -> tuple[np.ndarray, bool]:
        """Grey thumbnail (same size as `frames.to_gray_small`) with everything outside the plate set to 0,
        and whether a bubble (or subtitles) is there. Without either the plain thumbnail comes back."""
        gray = np.asarray(Image.fromarray(img).convert("L").resize(SMALL, Image.Resampling.BOX), dtype=np.int16)
        m = self.mask(img)
        if m.size == 0 or float(m.mean()) < self.present or not self._bubble_shaped(m):
            cap = self.caption(img)
            return (gray, False) if cap is None else (cap, True)
        cells = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize(SMALL, Image.Resampling.BOX),
                           dtype=np.float32) >= 255 * self.cell_share
        closed = ~_dilate(~_dilate(cells, self.close), self.close)
        inside = ~_dilate(~closed, self.inner)
        if self.arrow_zone is not None:
            x0, x1, y0 = self.arrow_zone
            inside[int(SMALL[1] * y0):, int(SMALL[0] * x0):int(SMALL[0] * x1)] = False
        return np.where(inside, gray, 0).astype(np.int16), True


CREAM = Plate()

# Games whose dialogue sits on a plate of one colour (measured on Petit Planet: share 0.43-0.53 with a bubble, 0.00 without).
PLATES = {
    "petitplanet.exe": CREAM,
}


def plate_for(key: str) -> Plate | None:
    return PLATES.get(key.casefold())
