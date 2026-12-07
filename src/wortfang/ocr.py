"""OCR engine abstraction, scale ladder and speaker split (plan 2.4, bug B11).

RapidOCR (ONNX, German recogniser) is the engine. It is sensitive to scale: the same crop can read
perfectly at 1x and as garbage at 2x. So a reading below the confidence bar is retried on a short
ladder of scales and the best result wins.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from PIL import Image

from .quality import assess

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Line:
    text: str
    conf: float
    box: tuple[float, float, float, float]   # x0, y0, x1, y1 in the image that was read

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]


class Engine(Protocol):
    def read(self, img: np.ndarray) -> list[Line]: ...


class RapidEngine:
    """RapidOCR with the German recogniser; loaded on first use, one instance per process."""

    def __init__(self, lang: str = "de", threads: int = 2):
        # Two ONNX threads: ~2 CPU-seconds per read instead of ~5 with all cores spinning (wall time 1.1 s vs 0.8 s).
        self.lang, self.threads = lang, threads
        self._ocr = None
        self._lock = threading.Lock()

    def read(self, img: np.ndarray) -> list[Line]:
        with self._lock:
            if self._ocr is None:
                from rapidocr import RapidOCR
                # The detector gets the crop as it is (longest side up to 960 px). Its default scales the SHORT side up
                # to 736 px, which blows a 246x870 crop up threefold: twice the CPU for the same text (measured: 1.7 -> 0.9
                # CPU-s and 0.84 -> 0.39 s per bubble). The price is the odd icon read as a letter: see `_junk`.
                self._ocr = RapidOCR(params={"Rec.lang_type": self.lang,
                                          "Det.limit_type": "max", "Det.limit_side_len": 960,
                                          "EngineConfig.onnxruntime.intra_op_num_threads": self.threads,
                                          "EngineConfig.onnxruntime.inter_op_num_threads": 1})
            res = self._ocr(img)
        if res is None or res.txts is None:
            return []
        out = []
        for txt, score, box in zip(res.txts, res.scores, res.boxes):
            pts = np.asarray(box, dtype=float)
            out.append(Line(str(txt), float(score), (pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max())))
        return out


@dataclass(frozen=True)
class Reading:
    speaker: str
    text: str
    conf: float          # length-weighted mean confidence of the body lines
    scale: float = 1.0


_TERMINAL = re.compile(r"[.!?…,;:]$")
_JUNK = re.compile(r"[oO0.·]{1,3}")
JUNK_CONF = 0.85          # the "next" arrow read as "O"/"0"/"ooo" mostly scores 0.5-0.75 (but up to 0.94)...
ARROW_AT = (0.40, 0.60, 0.85)   # ...so a junk-shaped line is also dropped where the arrow sits (x from, x to, y from: shares of the crop)
ANSWER_DARK = 90          # grey level under which the plate behind an answer counts as dark (measured: ~45)


_CJK = re.compile(r"[⺀-鿿가-힯豈-﫿＀-￯]")


def _scrub(l: Line) -> Line:
    """Chinese/Japanese/Korean glyphs are never German: a shop sign in the scene, or the "next" arrow that the
    recogniser took for a "一" (live, 16:9). They are cut out; a line of nothing else is left empty and dropped."""
    if _CJK.search(l.text) is None:
        return l
    return Line(re.sub(r"\s{2,}", " ", _CJK.sub("", l.text)).strip(), l.conf, l.box)


def _junk(l: Line, size: tuple[int, int]) -> bool:
    """A shape the recogniser took for a few round letters: the blinking "next" arrow under the text, a smudge.
    `size` is (width, height) of the image that was read."""
    if _JUNK.fullmatch(l.text.strip()) is None:
        return False
    x0, x1, y0 = ARROW_AT
    cx, cy = (l.box[0] + l.box[2]) / 2 / size[0], (l.box[1] + l.box[3]) / 2 / size[1]
    return l.conf < JUNK_CONF or (x0 <= cx <= x1 and cy >= y0)


def _glyph(l: Line) -> bool:
    """One or two characters with no letter among them ("●", "4", "“"): the grey quote marks in the corner of the
    bubble, not dialogue. Left in, such a line sorts above the text and is taken for the speaker's name."""
    t = l.text.strip()
    return len(t) <= 2 and not any(c.isalpha() for c in t)


def split_speaker(lines: list[Line]) -> tuple[str, list[Line]]:
    """The name plate is a short, punctuation-free line above the text and narrower than it."""
    if len(lines) < 2:
        return "", lines
    ordered = sorted(lines, key=lambda l: (l.box[1], l.box[0]))
    first, rest = ordered[0], ordered[1:]
    body_w = max(l.box[2] for l in rest) - min(l.box[0] for l in rest)
    words = first.text.split()
    first_w = first.box[2] - first.box[0]
    # a line that has only just started typing is as short as the name plate itself (live: "Mobai" / "IthilR";
    # replay: "Yunguo" / "Sie hat mich gebe", 17 letters: a quick read catches the line at that stage more often)
    just_started = len(rest) == 1 and body_w < 3 * first_w and len(rest[0].text) <= 20
    if (len(words) <= 3 and len(first.text) <= 24 and not _TERMINAL.search(first.text.strip())
            and first.box[3] <= rest[0].box[1] + first.height * 0.5
            and (first_w < 0.5 * max(body_w, 1) or just_started)):
        return first.text.strip(), rest
    return "", ordered


_PAGER = re.compile(r"(?<!\d)\d{1,2}\s?/\s?\d{1,2}(?!\d)")
COLUMN_GAP = 4.0          # a gap of this many line heights inside one row: two columns, not two words


def looks_like_card(lines: list[Line]) -> bool:
    """A menu, a tutorial page or a crafting list rather than somebody speaking: its text stands in several columns
    (a list on the left, the page on the right) or it has a page counter ("Zurück 1/2"). A speech bubble is one block
    of text, and a name plate above it. Live (16:9): three tutorial pages were recorded as lines without a speaker."""
    if len(lines) < 3:
        return False
    if _PAGER.search(" ".join(l.text for l in lines)):
        return True
    rows: list[list[Line]] = []
    for l in sorted(lines, key=lambda l: (l.box[1] + l.box[3]) / 2):
        if rows and (l.box[1] + l.box[3]) / 2 - (rows[-1][-1].box[1] + rows[-1][-1].box[3]) / 2 < 0.5 * l.height:
            rows[-1].append(l)
        else:
            rows.append([l])
    wide = 0
    for row in rows:
        row.sort(key=lambda l: l.box[0])
        if any(b.box[0] - a.box[2] > COLUMN_GAP * min(a.height, b.height) for a, b in zip(row, row[1:])):
            wide += 1
    return wide >= 2


def _join(lines: list[Line]) -> str:
    # Reading order: top to bottom by the middle of each box; boxes whose middles are closer than half a line
    # belong to one row (they can differ by a few pixels) and go left to right. Font size may change inside one
    # bubble (a long reply is set smaller), so rows are not found by dividing the position by the height.
    def mid(l: Line) -> float:
        return (l.box[1] + l.box[3]) / 2
    rows: list[list[Line]] = []
    for l in sorted(lines, key=mid):
        if rows and mid(l) - mid(rows[-1][-1]) < 0.5 * min(l.height, rows[-1][-1].height):
            rows[-1].append(l)
        else:
            rows.append([l])
    ordered = [l for row in rows for l in sorted(row, key=lambda l: l.box[0])]
    return " ".join(l.text.strip() for l in ordered if l.text.strip())


def _on_dark(img: np.ndarray, box: tuple[float, float, float, float], scale: float = 1.0) -> bool:
    """True when a text line sits on a dark background (the player's answer buttons: white text on dark rounded
    plates). Median of the padded box, so the text pixels themselves do not matter."""
    x0, y0, x1, y1 = (v / scale for v in box)
    pad = max(3.0, 0.35 * (y1 - y0))
    patch = img[max(0, int(y0 - pad)):int(y1 + pad) + 1, max(0, int(x0 - pad)):int(x1 + pad) + 1]
    if patch.size == 0:
        return False
    gray = patch.mean(axis=2) if patch.ndim == 3 else patch
    return float(np.median(gray)) < ANSWER_DARK


def group_buttons(lines: list[Line]) -> list[list[Line]]:
    """Lines of one button wrap onto 2-3 rows that touch each other; between buttons there is a clear gap."""
    groups: list[list[Line]] = []
    for l in sorted(lines, key=lambda l: (l.box[1] + l.box[3]) / 2):
        if groups and l.box[1] - max(g.box[3] for g in groups[-1]) <= 0.4 * l.height:
            groups[-1].append(l)
        else:
            groups.append([l])
    return groups


def _score(lines: list[Line]) -> float:
    if not lines:
        return 0.0
    weight = sum(len(l.text) for l in lines) or 1
    conf = sum(l.conf * len(l.text) for l in lines) / weight
    known = assess(_join(lines)).known_ratio
    return conf * (0.5 + 0.5 * known)


def _resize(img: np.ndarray, scale: float) -> np.ndarray:
    if scale == 1.0:
        return img
    im = Image.fromarray(img)
    return np.asarray(im.resize((max(8, int(im.width * scale)), max(8, int(im.height * scale))),
                                Image.Resampling.LANCZOS))


def read_dialog(engine: Engine, img: np.ndarray, *, good: float = 0.9,
                scales: tuple[float, ...] = (1.0, 1.5), answers: bool = False) -> Reading | None:
    """Read the dialogue crop; None if nothing legible was found.

    With `answers` the crop is the area of the player's answer buttons: only text on dark plates counts, there is
    no name plate, and the text of each button is a row of its own (rows are joined with a newline)."""
    best: tuple[float, list[Line], float] | None = None
    for scale in scales:
        seen = _resize(img, scale)
        lines = [l for l in map(_scrub, engine.read(seen))
                 if l.text and not _junk(l, (seen.shape[1], seen.shape[0])) and (answers or not _glyph(l))]
        if answers:
            lines = [l for l in lines if _on_dark(img, l.box, scale)]
        if not lines and scale == scales[0]:
            return None                       # nothing detected at the natural size: an empty area, do not retry
        score = _score(lines)
        if best is None or score > best[0]:
            best = (score, lines, scale)
        if lines and min(l.conf for l in (lines if answers else split_speaker(lines)[1]) or lines) >= good and score >= good * 0.9:
            break                             # the text itself is sure (a doubtful name plate alone is no reason for a second pass)
    if best is None or not best[1]:
        return None
    _, lines, scale = best
    if answers:
        speaker, body = "", lines
        text = "\n".join(_join(g) for g in group_buttons(lines))
    else:
        speaker, body = split_speaker(lines)
        if not speaker and looks_like_card(body):
            return None                       # a menu page, not speech
        text = _join(body)
    if not text:
        return None
    weight = sum(len(l.text) for l in body) or 1
    return Reading(speaker, text, sum(l.conf * len(l.text) for l in body) / weight, scale)
