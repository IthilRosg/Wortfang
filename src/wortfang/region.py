"""Dialogue area as fractions of the window's client area, remembered per game (plan 2.2)."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path

import numpy as np

# x, y, w, h: the bottom of the window. Measured on Petit Planet: a speech bubble (name plate at 0.76 of the height,
# up to five lines, 0.25-0.75 of the width) and centred cut-scene subtitles (0.17-0.83, 0.88-0.96). Starting at 0.75
# keeps out the quest list, hints and description panels that sit higher up and read as noise.
DEFAULT = (0.16, 0.75, 0.68, 0.24)

# Boxes measured on the real games (the generic default also catches choice buttons above the box).
PRESETS = {
    "xdt.exe": (0.28, 0.82, 0.46, 0.18),        # Heartopia: speaker pill plus two lines of text
    "petitplanet.exe": DEFAULT,                 # Petit Planet (process name confirmed with `python -m wortfang windows`)
}

# Where the player's answer buttons (white text on dark plates) can appear. In Petit Planet they hang next to the
# player's character, so their place follows the camera: a wide area above the speech bubble (0.79 of the height).
ANSWER_PRESETS = {
    "petitplanet.exe": (0.30, 0.20, 0.68, 0.59),
}


# The speech bubble is laid out by the window's WIDTH (its columns are 0.26-0.74 at every shape) while its height in
# pixels follows the width too, so on a wider picture it climbs higher up and the name plate above it with it.
# Top of the dialogue area per window shape (width / height), measured on Petit Planet: 5:4 (1280x1024) bubble from
# 0.787, name plate from ~0.745; 16:9 (1920x1080) bubble from 0.707, name plate from 0.674 (it was cut off at 0.75).
# Between the two the top is interpolated, below 5:4 it stays (a bigger area is harmless), above 16:9 it follows the
# same slope down to a floor (NOT measured: 16:10, 21:9 are an extrapolation).
ASPECT_TOPS = {
    "petitplanet.exe": ((1.25, 0.75), (16 / 9, 0.64)),
}
TOP_FLOOR = 0.45
BOTTOM = 0.99


def fit_region(key: str, aspect: float) -> "Region | None":
    """Dialogue area for a window of this shape, or None if the game has no per-shape measurements."""
    anchors = ASPECT_TOPS.get(key.casefold())
    if not anchors or aspect <= 0:
        return None
    (a0, y0), (a1, y1) = anchors
    if aspect <= a0:
        top = y0
    else:
        top = y0 + (y1 - y0) * (aspect - a0) / (a1 - a0)      # linear, also past the second anchor
    top = round(max(TOP_FLOOR, min(y0, top)), 3)
    base = PRESETS[key.casefold()]
    return Region(base[0], top, base[2], round(BOTTOM - top, 3))


def region_fit(key: str, profiles: "Profiles"):
    """Function window shape -> dialogue area for games measured per shape; None when the player saved an area of
    their own for this game (their choice stays) or the game has no per-shape measurements."""
    if profiles.get(key) or fit_region(key, 1.25) is None:
        return None
    return partial(fit_region, key)


def answers_region(key: str) -> "Region | None":
    preset = ANSWER_PRESETS.get(key.casefold())
    return Region(*preset) if preset else None


@dataclass(frozen=True)
class Region:
    x: float = DEFAULT[0]
    y: float = DEFAULT[1]
    w: float = DEFAULT[2]
    h: float = DEFAULT[3]

    def __post_init__(self) -> None:
        if not (0 <= self.x < 1 and 0 <= self.y < 1 and 0 < self.w <= 1 and 0 < self.h <= 1
                and self.x + self.w <= 1.0001 and self.y + self.h <= 1.0001):
            raise ValueError(f"region outside the window: {self}")

    def pixels(self, width: int, height: int) -> tuple[int, int, int, int]:
        x0, y0 = int(round(self.x * width)), int(round(self.y * height))
        x1, y1 = int(round((self.x + self.w) * width)), int(round((self.y + self.h) * height))
        return x0, y0, max(x0 + 1, min(x1, width)), max(y0 + 1, min(y1, height))

    def crop(self, img: np.ndarray) -> np.ndarray:
        x0, y0, x1, y1 = self.pixels(img.shape[1], img.shape[0])
        return img[y0:y1, x0:x1]

    @classmethod
    def from_pixels(cls, box: tuple[int, int, int, int], width: int, height: int) -> "Region":
        x0, y0, x1, y1 = box
        return cls(x0 / width, y0 / height, (x1 - x0) / width, (y1 - y0) / height)


class Profiles:
    """JSON file: game key (exe name or window title) -> region. Writes are atomic."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, key: str) -> Region | None:
        raw = self._load().get(key.casefold())
        try:
            return Region(**raw["region"]) if raw else None
        except (KeyError, TypeError, ValueError):
            return None

    def save(self, key: str, region: Region) -> None:
        data = self._load()
        data[key.casefold()] = {"region": asdict(region)}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
