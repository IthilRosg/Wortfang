"""Capture -> settle -> OCR -> filter -> dedupe -> translate -> notebook (plan 2.3 / 2.5, bugs B1, B7).

`Pipeline.poll()` does one step and never blocks for long; `run()` calls it in a loop and survives
any exception (logged, retried with a growing pause), so a failure can no longer silently end the
capture. Dialogue text is never written to the log, only its length.
"""
from __future__ import annotations

import functools
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field

import numpy as np

from .analyze import analyze
from .bubble import Plate
from .buttons import Buttons
from .capture import Source
from .db import PLAYER, Notebook, kind_for
from .dedupe import Stabilizer, related
from .dictionary import Dictionary
from . import polish
from .enrich import enrich
from .frames import StillDetector, is_blank, to_gray_small
from .ocr import Engine, read_dialog
from .quality import Quality, assess
from .region import Region
from .speakers import plausible_name, snap_speaker
from .textutil import clean, key, repair_text
from .translate import Translator

log = logging.getLogger(__name__)

MAX_STALE = 5           # re-reads allowed when the picture changed during OCR (then take what we have)
HELD_TIMEOUT = 4.0       # seconds a held line waits for the next reading before it is stored on its own
RECHECK_DELAY = 1.5     # a line that ends mid-sentence is read once more after this long (the typing may have paused)
SENTENCE_END = ".!?…\"“”»«)"
ANSWER_STILL = 0.5      # seconds the answer plates must stay unchanged (the dialogue uses the detector's 0.8)
BUTTON_LOOK = 0.5      # seconds between two looks for answer plates (the shape test is the dearest part of a look)
MAX_WAIT_IDLE = 60.0    # longest settle wait after repeated empty readings
BLANK_WARN = 8.0         # seconds of a black frame in a row before we warn: a scene change or a loading screen is no fault


@dataclass
class Status:
    state: str = "starting"      # starting | waiting | watching | reading | blank | paused | closed | error
    message: str = ""
    recorded: int = 0            # new dialogue lines stored this session
    seen: int = 0                # lines that went through OCR and passed the filters
    errors: int = 0
    last_dialog_at: float | None = None


@dataclass(frozen=True)
class Event:
    dialog_id: int
    is_new: bool
    speaker: str
    de: str
    ru: str
    words: tuple[str, ...]
    kind: str = "speech"       # speech | answer | system (see `db.kind_for`)


@dataclass
class Pipeline:
    source: Source
    engine: Engine
    notebook: Notebook
    game: str
    region: Region = field(default_factory=Region)
    dictionary: Dictionary | None = None
    translator: Translator | None = None
    names: frozenset[str] = frozenset()
    client: Callable[[int, int], tuple[int, int, int, int]] | None = None   # frame size -> client box
    still: StillDetector = field(default_factory=StillDetector)
    clock: Callable[[], float] = time.monotonic
    ocr_timeout: float = 8.0
    idle_warn: float = 300.0
    min_confidence: float = 0.6
    on_event: Callable[[Event], None] | None = None
    on_status: Callable[[Status], None] | None = None
    answers: Region | None = None      # where the player's answer buttons show up: a second look with its own settle detector
    choices: bool = False              # this pipeline reads the answer buttons (set for the second look only)
    plate: Plate | None = None         # the colour of the speech bubble: settle is judged inside it, a moving scene is ignored
    buttons: Buttons | None = None     # the answer plates (second look only): no plate on screen, no reading
    fit: Callable[[float], Region | None] | None = None   # window shape (width/height) -> dialogue area; None: `region` stays as given
    when: Callable[[], bool] | None = None   # second look only: answer plates count only while this says yes (a speech bubble is up)

    def __post_init__(self) -> None:
        self.status = Status()
        self._aspect: float | None = None
        self._answers: Pipeline | None = None
        if self.answers is not None and not self.choices:
            self._answers = Pipeline(
                source=self.source, engine=self.engine, notebook=self.notebook, game=self.game, region=self.answers,
                dictionary=self.dictionary, translator=self.translator, names=self.names, client=self.client,
                clock=self.clock, ocr_timeout=self.ocr_timeout, idle_warn=float("inf"),
                min_confidence=self.min_confidence, choices=True, buttons=self.buttons, on_event=self._answer_event,
                when=(lambda: self._bubble) if self.plate is not None else None,
                still=StillDetector(still_for=ANSWER_STILL))   # a menu may be up for only a second or two: settle sooner
        self._mask = self.buttons if (self.answers is not None and not self.choices) else None
        if not self.choices:
            self.buttons = None                    # answer plates are the second look's business, the dialogue has its bubble
        self._stab = Stabilizer(confirmations=1)   # the settle detector already guarantees a stable picture
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr")
        self._inflight: Future | None = None
        self._blank_since: float | None = None   # when the current run of black frames began
        self._paused = False
        self._force = False
        self._started = self.clock()
        self._base_wait = self.still.max_wait
        self._repeats = 0       # consecutive readings of the same text
        self._last_key = ""
        self._misses = 0        # consecutive reads that found no dialogue
        self._stale = 0         # consecutive reads dropped because the picture kept changing
        self._idle_warned = False
        self._inflight_ctx: tuple[np.ndarray, bool, bool] | None = None
        self._queue: list[tuple[str, str]] = []      # lines let through but not stored yet (a database hiccup keeps them)
        self._held: tuple[str, str] | None = None    # a settled line the player clicked past while OCR was running
        self._held_at = 0.0
        self._rechecked = ""    # key of the unfinished line already read a second time
        self._bubble = False    # a speech bubble was on screen at the last look (only with a plate)
        self._cued: np.ndarray | None = None    # the bubble's picture when the "next" arrow last triggered a read
        self._gated = self.plate is not None or self.buttons is not None   # something must be on screen before we read
        self._plates: list[tuple[int, int, int, int]] = []   # answer plates found at the last button look (crop pixels)
        self._plates_at = -1e9

    # --- controls (hotkeys / UI) --------------------------------------------
    def _answer_event(self, ev: Event) -> None:
        if ev.is_new:
            self.status.recorded += 1
        if self.on_event:
            self.on_event(ev)

    def pause(self, paused: bool = True) -> None:
        if self._answers is not None:
            self._answers.pause(paused)
        self._paused = paused
        if paused:
            self.still.reset()
            self._held = None                      # nothing may be stored after the click, not even a held line
        self._set("paused" if paused else "watching")

    def toggle_pause(self) -> bool:
        self.pause(not self._paused)
        return self._paused

    def record_now(self) -> None:
        """'Record this line now': read the current picture without waiting for it to settle."""
        self._force = True

    # --- status -----------------------------------------------------------
    def _set(self, state: str, message: str = "") -> None:
        if (state, message) != (self.status.state, self.status.message):
            self.status.state, self.status.message = state, message
            if self.on_status:
                self.on_status(self.status)

    # --- one step -----------------------------------------------------------
    def poll(self) -> Event | None:
        ev = self._poll()
        if self._answers is not None:
            try:
                extra = self._answers.poll()
                ev = ev or extra
            except Exception:                      # the answer buttons must never stop the dialogue capture
                self.status.errors += 1
                log.exception("answer buttons step failed")
        return ev

    def _poll(self) -> Event | None:
        if self._paused:
            return None
        if self._held is not None and self.clock() - self._held_at >= HELD_TIMEOUT and self._inflight is None:
            self._release_held(None)               # nothing superseded it for a while: it was a line of its own
        if self._queue:
            ev = self._store()
            self._set("watching")
            return ev
        if self.source.closed:
            self._set("closed", "Окно игры закрыто или недоступно для захвата")
            return None
        if getattr(self.source, "minimized", False):
            self._set("waiting", "Окно игры свёрнуто. Разверните его: из свёрнутого окна кадры не приходят")
            return None
        snap = self.source.latest()
        if snap is None:
            self._set("waiting", "Жду первый кадр из окна игры")
            return None
        now = self.clock()
        img = self._client_view(snap.image)
        self._refit(img)
        if is_blank(img):
            if self._blank_since is None:
                self._blank_since = now
                self.still.reset()                 # the picture is gone: what comes next is compared with nothing
            if now - self._blank_since >= BLANK_WARN:
                self._set("blank", "Кадр чёрный или однотонный. Возможно, игра в полноэкранном режиме: "
                                   "переключите её на оконный или «без рамки»")
            return None
        self._blank_since = None
        crop = self.region.crop(img)
        thumb, bubble = self._thumb(crop)
        forced, self._force = self._force, False
        if self._gated and bubble != self._bubble:
            self._bubble = bubble
            if bubble:
                self._misses = 0                   # a bubble came: read soon, whatever the idle back-off says
                self.still.max_wait = self._base_wait
            else:
                self._release_held(None)           # the bubble is gone: the line held back was the last one
                self._cued = None
                self._repeats, self._last_key = 0, ""
                if self.choices:
                    self._stab.forget()            # the answers were closed: the same ones again are a new question
            self.still.reset()                     # a new picture: compare with nothing from before the change
        if self._gated and not bubble and not forced:
            self._set("watching", "")              # no bubble and no subtitles: nothing to read, so no OCR at all
            self._watchdog(now)
            return None
        if forced:
            self.still.update(thumb, now)          # keep the reference picture current, but do not wait for it to settle
            self.still.consume()
            return self._read(crop, thumb, now, True)
        settled = self.still.update(thumb, now)
        if not settled and self._arrow(crop, thumb):
            self.still.consume()
            return self._read(crop, thumb, now, False, final=True)
        if not settled:
            self._set("watching", "")
            self._watchdog(now)
            return None
        return self._read(crop, thumb, now, forced)

    def _refit(self, img: np.ndarray) -> None:
        """The window changed shape (or this is the first frame): take the dialogue area measured for that shape."""
        if self.fit is None or img.size == 0:
            return
        aspect = img.shape[1] / img.shape[0]
        if self._aspect is not None and abs(aspect / self._aspect - 1) < 0.02:
            return
        self._aspect = aspect
        region = self.fit(aspect)
        if region is not None and region != self.region:
            log.info("window shape %.2f: dialogue area %s", aspect, region)
            self.region = region
            self.still.reset()

    def _arrow(self, crop: np.ndarray, thumb: np.ndarray) -> bool:
        """True once per line: the bubble's "next" arrow shows, so the typing is over and the player may click any
        moment (the full line can stay on screen for about a second, less than the settle wait plus a reading)."""
        if self.plate is None or not self._bubble or not self.plate.cue(crop):
            return False
        if self._cued is not None and int((np.abs(thumb - self._cued) > self.still.pixel_delta).sum()) < self.still.min_changed:
            return False                           # the same line as at the last arrow: it was read already
        self._cued = thumb
        return True

    def _miss(self) -> None:
        """No dialogue on screen: look less and less often, a moving scene must not keep the OCR busy."""
        self._misses += 1
        self.still.max_wait = min(MAX_WAIT_IDLE, self._base_wait * 2 ** self._misses)

    def _thumb(self, crop: np.ndarray) -> tuple[np.ndarray, bool]:
        """The picture the settle detector compares: only the bubble's inside when the game has one."""
        if self.buttons is not None:
            return self._plates_thumb(crop)
        if self.plate is None:
            return to_gray_small(crop), False
        return self.plate.thumb(crop)

    def _plates_thumb(self, crop: np.ndarray) -> tuple[np.ndarray, bool]:
        """Answer plates: found by shape every so often (that costs a little), the thumbnail shows only their inside."""
        now = self.clock()
        if self.when is not None and not self.when():
            # Answers are only ever offered during a conversation. Dark plates with light text outside one are the
            # game's other prompts ("F Aufheben", the header of a discovery card): live, 47 of 58 plate frames in 16:9.
            self._plates, self._plates_at = [], -1e9
        elif now - self._plates_at >= BUTTON_LOOK:
            self._plates, self._plates_at = self.buttons.find(crop), now
        gray = to_gray_small(crop)
        if not self._plates:
            return gray, False
        h, w = crop.shape[:2]
        out = np.zeros_like(gray)
        for x0, y0, x1, y1 in self._plates:
            a, b = y0 * gray.shape[0] // h, -(-y1 * gray.shape[0] // h)
            c, d = x0 * gray.shape[1] // w, -(-x1 * gray.shape[1] // w)
            out[a:b, c:d] = gray[a:b, c:d]
        return out, True

    def _plates_crop(self, crop: np.ndarray) -> np.ndarray:
        """Only the part of the answer area that holds the plates (a little margin around): next to a big character the
        detector, which shrinks a wide crop, misses the tiny letters of a one-word button ("Ja."); on the plate itself
        they read at once. Looked for afresh (the cached ones may be from before the last button popped up); none
        found: the whole area."""
        plates = self.buttons.find(crop) if self.buttons is not None else []
        if not plates:
            return crop
        h, w = crop.shape[:2]
        pad = max(8, int(0.03 * h))
        x0, y0 = max(0, min(p[0] for p in plates) - pad), max(0, min(p[1] for p in plates) - pad)
        x1, y1 = min(w, max(p[2] for p in plates) + pad), min(h, max(p[3] for p in plates) + pad)
        return crop[y0:y1, x0:x1] if x1 > x0 and y1 > y0 else crop

    def _unplated(self, crop: np.ndarray) -> np.ndarray:
        """The dialogue area may reach the answer buttons next to the player's character (wide windows, live run: the
        answer got glued to the line and the name). The second look reads them, so here they are painted over."""
        plates = self._mask.find(crop) if self._mask is not None else []
        if not plates:
            return crop
        out = crop.copy()
        h, w = crop.shape[:2]
        for x0, y0, x1, y1 in plates:
            out[max(0, y0 - 4):min(h, y1 + 4), max(0, x0 - 4):min(w, x1 + 4)] = 255
        return out

    def _changed_since(self, thumb: np.ndarray) -> bool:
        snap = self.source.latest()
        if snap is None:
            return False
        now_thumb = self._thumb(self.region.crop(self._client_view(snap.image)))[0]
        return int((np.abs(now_thumb - thumb) > self.still.pixel_delta).sum()) >= self.still.min_changed

    def _client_view(self, img: np.ndarray) -> np.ndarray:
        if self.client is None:
            return img
        x0, y0, x1, y1 = self.client(img.shape[1], img.shape[0])
        return img[y0:y1, x0:x1]

    def _watchdog(self, now: float) -> None:
        since = self.status.last_dialog_at if self.status.last_dialog_at is not None else self._started
        if not self._idle_warned and now - since >= self.idle_warn:
            self._idle_warned = True
            log.warning("no dialogue lines for %.0f s while capture is running", now - since)
            self._set("watching", f"Уже {int((now - since) // 60)} мин без новых реплик. "
                                  "Проверьте, что выбрана область диалога")

    def _read(self, crop: np.ndarray, thumb: np.ndarray, now: float, forced: bool, final: bool = False) -> Event | None:
        if self._inflight is None:
            self._set("reading")
            self._inflight = self._pool.submit(functools.partial(read_dialog, answers=self.choices), self.engine,
                                               self._plates_crop(crop) if self.choices else self._unplated(crop))
            self._inflight_ctx = (thumb, forced, final)
            wait = self.ocr_timeout
        elif not self._inflight.done():
            if forced:
                self._force = True                 # a manual request must not be lost while the OCR is busy
            self.still.force_pending(now)          # previous OCR still running: try again next poll
            return None
        else:
            wait = 0.0                             # a slow OCR from an earlier poll has finished: take its result
            if forced:
                self._force = True                 # ...and read the current picture too, as the user asked
        fut = self._inflight
        try:
            reading = fut.result(timeout=wait)
        except FutureTimeout:
            # keep the call: with an OCR that always needs longer than the timeout its result is still collected
            log.warning("OCR took longer than %.1f s; will collect it on the next poll", self.ocr_timeout)
            self.still.force_pending(now)
            self._set("watching", "Распознавание замедлилось, повторю")
            return None
        except BaseException:
            self._inflight = None
            raise
        self._inflight = None
        thumb, forced, final = self._inflight_ctx         # the frame this reading belongs to, not the one of this poll
        if self._paused:
            return None                            # paused while reading: nothing may be stored after the click
        self._set("watching")
        if reading is None:
            self._release_held(None)               # the box is gone: the line held back is the last one of the scene
            self._miss()
            return self._store() if self._queue else None
        speaker = reading.speaker
        names = self._cast()
        if self.choices:
            speaker = PLAYER
            options = [o for o in (repair_text(clean(x)) for x in reading.text.split("\n"))
                       if assess(o, confidence=reading.conf, min_confidence=self.min_confidence, names=names,
                                 choice=True).ok]
            text = "\n".join(options)              # a button that is no German sentence is left out, the rest stays
            q = (Quality(0, 0, 0.0, True) if options else Quality(0, 0, 0.0, False, "no answers"))
        else:
            speaker, said = snap_speaker(speaker, clean(reading.text), names)
            text = repair_text(said)
            q = assess(text, confidence=reading.conf, min_confidence=self.min_confidence, names=names,
                       plated=bool(speaker))
        if not forced and self._stale < MAX_STALE and self._changed_since(thumb):
            self._stale += 1                  # the line was still being typed while OCR ran: wait and read again
            # no back-off here: dialogue is on screen, so waiting longer only loses lines (live run: 6 -> 24 s)
            if q.ok:                          # ...or the player clicked on: keep this line until we know which
                self._release_held(text)
                self._held = (text, speaker)
                self._held_at = now
            log.debug("picture changed during OCR; reading again once it settles")
            return self._store() if self._queue else None
        self._stale = 0
        if not q.ok:
            log.debug("rejected a reading: %s (%d letters)", q.reason, q.letters)
            self._release_held(None)
            self._miss()
            return self._store() if self._queue else None
        if not (forced or final or self.choices) and text[-1] not in SENTENCE_END and key(text) != self._rechecked:
            # the sentence stops mid-word: the game may have paused while typing, and a few more letters
            # change too few pixels to wake the detector. Hold the line and look once more.
            self._rechecked = key(text)
            self._release_held(text)
            self._held, self._held_at = (text, speaker), now
            self.still.force_pending(now + RECHECK_DELAY)
            return self._store() if self._queue else None
        self._release_held(text)
        self._misses = 0
        k = key(text)
        if k == self._last_key and not forced:      # the same text again (HUD hint over a moving scene): look less often
            self._repeats += 1
        else:
            self._repeats, self._last_key = 0, k
        self.still.max_wait = min(MAX_WAIT_IDLE, self._base_wait * 2 ** self._repeats)
        line = text if forced else self._stab.feed(text, speaker, choice=self.choices)
        if line:
            self._enqueue(text if self.choices else line, speaker)      # (the stabiliser flattens the line breaks)
        return self._store() if self._queue else None

    def _cast(self) -> frozenset[str]:
        """The names to trust: the given ones and the speakers the notebook has seen (leaving out what an older run
        stored as a speaker and is no name, a piece of a sentence)."""
        return self.names | frozenset(n for n in self.notebook.speakers(self.game) if plausible_name(n))

    def _enqueue(self, line: str, speaker: str) -> None:
        for one in (line.split("\n") if self.choices else [line]):    # every answer button is a line of its own
            self.status.seen += 1
            self._queue.append((one, speaker))     # kept until the notebook has really accepted it

    def _release_held(self, text: str | None) -> None:
        """Decide what became of the line held back while OCR ran: the same line typed out further (or read
        again) supersedes it, anything else (the next line, an empty box) means it was a line of its own."""
        held, self._held = self._held, None
        if held is None or (text is not None and related(held[0], text)):
            return
        line = self._stab.feed(held[0], held[1], choice=self.choices)
        if line:
            self._enqueue(held[0] if self.choices else line, held[1])

    def _store(self) -> Event:
        line, speaker = self._queue[0]
        ev = self._record(line, speaker)           # a database hiccup raises here and the line stays queued
        self._queue.pop(0)
        return ev

    def _record(self, line: str, speaker: str) -> Event:
        known = self.notebook.known_lemmas()
        names = self._cast()
        res = analyze(line, speaker=speaker or None, known=known, names=names)
        entries = [enrich(c, self.dictionary, self.translator) for c in res.candidates]
        ru = ""
        if self.translator is not None:
            try:
                ru = polish.translate_line(self.translator, line, names)
            except Exception:
                log.exception("translation failed; storing the line without it")
        did, is_new = self.notebook.add_dialog(
            self.game, line, ru, [(e.candidate, e.ru, e.gender, e.auto, e.gender_guess) for e in entries], speaker)
        if is_new:
            self.status.recorded += 1
        self.status.last_dialog_at = self.clock()
        self._idle_warned = False
        log.info("dialogue %s (%d chars, %d words, new=%s)", did, len(line), len(entries), is_new)
        ev = Event(did, is_new, speaker, line, ru, tuple(e.candidate.display for e in entries), kind_for(speaker))
        if self.on_event:
            self.on_event(ev)
        return ev

    # --- loop ---------------------------------------------------------------
    def run(self, stop: threading.Event, interval: float = 0.25) -> None:
        pause = 0.0
        while not stop.is_set():
            try:
                self.poll()
                pause = 0.0
                stop.wait(interval)
            except Exception:
                self.status.errors += 1
                pause = min(30.0, max(1.0, pause * 2))
                log.exception("capture step failed (#%d); retrying in %.0f s", self.status.errors, pause)
                self._set("error", "Сбой, пробую снова")
                stop.wait(pause)
        self._pool.shutdown(wait=False, cancel_futures=True)
        if self._answers is not None:
            self._answers._pool.shutdown(wait=False, cancel_futures=True)
