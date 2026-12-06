"""The player's answer buttons: dark rounded plates with light text, found by their shape before any OCR.

In Petit Planet the answers hang next to the player's character on plates of one dark colour. Looking for the
plates first means the OCR is only started when there is something that can be an answer (a dark plate of
button size with light letters inside), and not for every dark popup or an empty meadow.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Buttons:
    plate: tuple[int, int, int] = (53, 46, 42)   # the plate's own colour (measured: the same in every frame)
    tol: int = 6                # per channel
    light: int = 185            # a letter pixel is brighter than this
    step: int = 3               # sample every third pixel: shape does not need more
    plate_share: float = 0.55   # share of a plate's box that must be dark (the letters take the rest)
    min_w: float = 0.14         # a button is at least this wide, as a share of the area's width
    min_h: int = 14             # ...and this many sampled rows tall (about 42 px)
    pill_h: int = 28            # a plate up to this many sampled rows tall is one line (a prompt may look like that)
    text: tuple[float, float] = (0.06, 0.45)    # share of light letter pixels inside a plate

    def find(self, img: np.ndarray) -> list[tuple[int, int, int, int]]:
        """Boxes (x0, y0, x1, y1 in the picture's pixels) of everything that looks like an answer button. `img` is RGB."""
        s = self.step
        a = img[::s, ::s].astype(np.int16)
        gray = ((a[..., 0] * 3 + a[..., 1] * 6 + a[..., 2]) // 10).astype(np.int16)
        dark = (np.abs(a - np.array(self.plate, np.int16)).max(axis=2) <= self.tol).astype(np.uint8)
        if not dark.any():
            return []
        # closing fills the letters' holes, so a plate with text becomes one solid blob
        solid = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (11, 9)))
        n, _, stats, _ = cv2.connectedComponentsWithStats(solid, connectivity=4)
        min_w = max(8, int(dark.shape[1] * self.min_w))
        found = []
        for i in range(1, n):
            x, y, w, h, area = (int(v) for v in stats[i])
            if w < min_w or h < self.min_h or area < 0.75 * w * h:
                continue
            cell = gray[y:y + h, x:x + w]
            if not self.text[0] <= float((cell > self.light).mean()) <= self.text[1]:
                continue
            if float(dark[y:y + h, x:x + w].mean()) < self.plate_share:
                continue
            if h <= self.pill_h and self._key_hint(gray, x, y, h):
                continue                              # an interaction prompt ("F  Aufheben"), not an answer
            found.append((x * s, y * s, (x + w) * s, (y + h) * s))
        return found

    def _key_hint(self, gray: np.ndarray, x: int, y: int, h: int) -> bool:
        """The key cap of an interaction prompt (a dark square with a white "F") stands just before a one-line plate."""
        mid = y + h // 2
        patch = gray[max(0, mid - 5):mid + 6, max(0, x - 13):max(0, x - 2)]
        return patch.size > 0 and float((patch < 100).mean()) > 0.2 and float((patch > 120).mean()) > 0.15

    def present(self, img: np.ndarray) -> bool:
        return bool(self.find(img))


BUTTONS = {
    "petitplanet.exe": Buttons(),
}


def buttons_for(key: str) -> Buttons | None:
    return BUTTONS.get(key.casefold())
