import json
import logging
import threading
import time

import numpy as np
import pytest

from wortfang import logsetup, paths
from wortfang.capture import Snapshot
from wortfang.db import Notebook
from wortfang.frames import StillDetector, is_blank, to_gray_small
from wortfang.hotkeys import parse_hotkey
from wortfang.ocr import Line, read_dialog, split_speaker
from wortfang.pipeline import Pipeline
from wortfang.region import Profiles, Region

BODY = "Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum."


def noise(seed, w=400, h=300):
    return np.random.default_rng(seed).integers(0, 256, (h, w, 3), dtype=np.uint8)


# --- frames -------------------------------------------------------------------
def test_is_blank():
    assert is_blank(np.zeros((100, 100, 3), np.uint8))
    assert is_blank(np.full((100, 100, 3), 200, np.uint8))
    assert is_blank(np.zeros((0, 0, 3), np.uint8))
    assert not is_blank(noise(1))


def test_still_detector_waits_for_typing_to_finish():
    d = StillDetector(still_for=0.8, max_wait=6.0)
    t = 0.0
    assert not d.update(to_gray_small(noise(1)), t)               # first picture: pending
    fired = []
    for i in range(10):                                           # "typing": changes every 0.1 s
        t += 0.1
        fired.append(d.update(to_gray_small(noise(10 + i)), t))
    assert not any(fired)
    still = to_gray_small(noise(99))
    fired = []
    for _ in range(12):
        t += 0.1
        fired.append(d.update(still, t))
    assert fired.count(True) == 1                                  # exactly once, after ~0.8 s
    assert not d.update(still, t + 5)                              # and nothing while nothing changes


def test_still_detector_max_wait_and_force():
    d = StillDetector(still_for=0.8, max_wait=2.0)
    t, hits = 0.0, 0
    for i in range(40):                                            # never settles (blinking arrow)
        t += 0.1
        hits += d.update(to_gray_small(noise(i)), t)
    assert hits >= 1
    d2 = StillDetector()
    pic = to_gray_small(noise(5))
    d2.update(pic, 0.0)
    d2.update(pic, 1.0)
    assert not d2.update(pic, 2.0)
    d2.force_pending(3.0)
    assert d2.update(pic, 3.0)


# --- region / profiles ----------------------------------------------------------
def test_region_pixels_and_crop():
    r = Region(0.25, 0.5, 0.5, 0.25)
    assert r.pixels(400, 200) == (100, 100, 300, 150)
    assert r.crop(np.zeros((200, 400, 3), np.uint8)).shape == (50, 200, 3)
    assert Region.from_pixels((100, 100, 300, 150), 400, 200) == r


@pytest.mark.parametrize("bad", [(-0.1, 0, 0.5, 0.5), (0.5, 0, 0.6, 0.5), (0, 0, 0, 0.5), (0, 0.9, 0.5, 0.3)])
def test_region_rejects_nonsense(bad):
    with pytest.raises(ValueError):
        Region(*bad)


def test_profiles_round_trip_and_damage(tmp_path):
    p = Profiles(tmp_path / "sub" / "profiles.json")
    assert p.get("Heartopia.exe") is None
    p.save("Heartopia.exe", Region(0.1, 0.6, 0.8, 0.3))
    assert Profiles(p.path).get("heartopia.EXE") == Region(0.1, 0.6, 0.8, 0.3)
    p.save("Other", Region())
    assert p.get("heartopia.exe") is not None
    p.path.write_text("{broken", encoding="utf-8")                 # a damaged file must not crash
    assert p.get("Other") is None
    p.save("Other", Region())
    assert p.get("other") == Region()
    p.path.write_text(json.dumps({"x": {"region": {"x": 5}}}), encoding="utf-8")
    assert p.get("x") is None
    assert not list(p.path.parent.glob("*.tmp"))


# --- ocr ------------------------------------------------------------------------
def L(text, conf, box):
    return Line(text, conf, box)


def test_split_speaker():
    name, body = split_speaker([L(BODY, .98, (0, 40, 400, 60)), L("Elsasani", .99, (0, 5, 80, 25))])
    assert name == "Elsasani" and [l.text for l in body] == [BODY]
    name, body = split_speaker([L("Hallo du da!", .99, (0, 5, 80, 25)), L(BODY, .98, (0, 40, 400, 60))])
    assert name == ""                                              # punctuation: not a name plate
    assert split_speaker([L(BODY, .98, (0, 0, 400, 20))])[0] == ""


class Ladder:
    """Garbage at 1.0 / 1.5, perfect at the third scale; records image widths."""
    def __init__(self, good_at):
        self.good_at, self.widths = good_at, []

    def read(self, img):
        self.widths.append(img.shape[1])
        if len(self.widths) == self.good_at:
            return [L(BODY, .99, (0, 0, 300, 20))]
        return [L("Xqz kvw rrt pplm", .55, (0, 0, 300, 20))]


def test_read_dialog_walks_the_scale_ladder():
    eng = Ladder(good_at=2)
    r = read_dialog(eng, noise(1, 200, 100))
    assert r.text == BODY and r.scale == 1.5 and eng.widths == [200, 300]       # one retry, no longer a ladder of four
    assert read_dialog(Ladder(good_at=3), noise(1, 200, 100)).scale in (1.0, 1.5)
    first = Ladder(good_at=1)
    assert read_dialog(first, noise(1, 200, 100)).scale == 1.0 and len(first.widths) == 1
    assert read_dialog(type("E", (), {"read": lambda s, i: []})(), noise(1)) is None


# --- pipeline -------------------------------------------------------------------
class Src:
    def __init__(self, image):
        self.image, self.closed, self.seq = image, False, 0

    def latest(self):
        self.seq += 1
        return None if self.image is None else Snapshot(self.image, self.seq, 0.0)

    def stop(self):
        pass


class Eng:
    def __init__(self, body=BODY, speaker="Elsasani", conf=.97):
        self.body, self.speaker, self.conf, self.calls = body, speaker, conf, 0
        self.fail = None
        self.delay = 0.0

    def read(self, img):
        self.calls += 1
        if self.fail:
            raise self.fail
        time.sleep(self.delay)
        out = [Line(self.body, self.conf, (0, 30, 300, 48))]
        if self.speaker:
            out.insert(0, Line(self.speaker, .99, (0, 2, 60, 18)))
        return out


class Tr:
    def translate(self, text): return "RU:" + text[:5]
    def translate_word(self, word): return "слово"


def make(src=None, eng=None, **kw):
    t = [0.0]
    pipe = Pipeline(source=src or Src(noise(1)), engine=eng or Eng(), notebook=Notebook(":memory:"),
                    game="Heartopia", translator=Tr(), clock=lambda: t[0], **kw)
    pipe.t = t
    return pipe


def step(pipe, dt=1.0):
    pipe.t[0] += dt
    return pipe.poll()


def test_pipeline_records_once_after_the_picture_settles():
    p = make()
    assert step(p, 0) is None                       # first frame: still pending
    ev = step(p)
    assert ev and ev.is_new and ev.speaker == "Elsasani" and ev.de == BODY and ev.ru == "RU:Ach, "
    assert "Obst" in ev.words and p.status.recorded == 1
    assert p.notebook.db.execute("SELECT count(*) FROM dialogs").fetchone()[0] == 1
    for _ in range(5):                              # unchanged picture: no more OCR, no duplicates
        assert step(p) is None
    assert p.engine.calls == 1
    p.source.image = noise(2)                       # picture changes but reads the same line
    step(p, 0)
    assert step(p) is None and p.status.recorded == 1


def test_pipeline_second_line_is_recorded():
    p = make()
    step(p, 0); step(p)
    p.engine.body = "Heute pflücke ich Äpfel im Garten, weil es so schön sonnig ist."
    p.source.image = noise(3)
    step(p, 0)
    ev = step(p)
    assert ev and ev.is_new and p.status.recorded == 2


def test_pipeline_rejects_garbage_and_low_confidence():
    for eng in (Eng("Xqz kvw rrt pplm"), Eng(conf=.3)):
        p = make(eng=eng)
        step(p, 0)
        assert step(p) is None and p.status.recorded == 0


def test_pipeline_blank_frame_warning_and_recovery():
    states = []
    p = make(src=Src(np.zeros((300, 400, 3), np.uint8)), on_status=lambda s: states.append(s.state))
    for _ in range(4):
        step(p)
    assert p.status.state != "blank"                   # a scene change or a loading screen: no alarm yet
    for _ in range(6):
        step(p)
    assert p.status.state == "blank" and "полноэкранном" in p.status.message
    assert p.engine.calls == 0
    p.source.image = noise(1)
    step(p, 0)
    assert step(p) is not None and p.status.recorded == 1


def test_pipeline_waits_for_first_frame_and_notices_closed_window():
    p = make(src=Src(None))
    assert step(p) is None and p.status.state == "waiting"
    p.source.closed = True
    step(p)
    assert p.status.state == "closed"


def test_minimized_window_is_reported():
    p = make()
    p.source.minimized = True
    assert step(p) is None and p.status.state == "waiting" and "свёрнуто" in p.status.message
    assert p.engine.calls == 0
    p.source.minimized = False
    step(p, 0)
    assert step(p) is not None


def test_pause_and_record_now():
    p = make()
    p.pause()
    for _ in range(3):
        assert step(p) is None
    assert p.engine.calls == 0
    assert p.toggle_pause() is False
    p.source.image = noise(4)
    step(p, 0)
    p.record_now()
    assert step(p, 0.0) is not None                 # forced: no waiting for the picture to settle


def test_ocr_timeout_is_skipped_and_retried():
    p = make(ocr_timeout=0.1)
    p.engine.delay = 0.5
    step(p, 0)
    assert step(p) is None and "замедлилось" in p.status.message
    time.sleep(0.6)                                  # the slow call finishes in the background
    p.engine.delay = 0.0
    ev = step(p)                                     # retried although the picture did not change
    assert ev and p.status.recorded == 1


def test_run_survives_exceptions_and_is_stoppable(caplog):
    p = make()
    p.engine.fail = RuntimeError("boom")
    stop = threading.Event()
    p.t[0] = 0.0
    p.clock = time.monotonic
    p.still = StillDetector(still_for=0.0)
    thread = threading.Thread(target=p.run, args=(stop, 0.01), daemon=True)
    with caplog.at_level(logging.ERROR, logger="wortfang"):
        thread.start()
        deadline = time.time() + 5
        while p.status.errors == 0 and time.time() < deadline:
            time.sleep(0.02)
        p.engine.fail = None
        stop.set()
        thread.join(5)
    assert p.status.errors >= 1 and not thread.is_alive()
    assert all(BODY not in r.getMessage() for r in caplog.records)


def test_idle_watchdog_warns_once():
    p = make(idle_warn=100.0, eng=Eng(body="Xqz kvw rrt pplm"))
    msgs = []
    p.on_status = lambda s: msgs.append(s.message)
    step(p, 0)
    for _ in range(3):
        step(p, 1.0)
    p.source.image = noise(6)
    step(p, 0); step(p, 1)
    p.t[0] += 200
    p.source.image = noise(7)
    step(p, 0); step(p, 1)
    assert any("без новых реплик" in m for m in msgs)
    assert sum("без новых реплик" in m for m in msgs) == 1


def test_client_view_crops_borders():
    p = make(client=lambda w, h: (10, 20, w - 10, h - 5))
    assert p._client_view(np.zeros((300, 400, 3), np.uint8)).shape == (275, 380, 3)


# --- hotkeys / paths / logging ---------------------------------------------------
def test_parse_hotkey():
    assert parse_hotkey("ctrl+alt+F9") == (0x2 | 0x1, 0x78)
    assert parse_hotkey("Shift+Win+a") == (0x4 | 0x8, ord("A"))
    assert parse_hotkey("ctrl+space") == (0x2, 0x20)
    for bad in ("f9", "ctrl+", "hyper+f9", "ctrl+f99", "ctrl+ü"):
        with pytest.raises(ValueError):
            parse_hotkey(bad)


def test_paths_follow_wortfang_home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORTFANG_HOME", str(tmp_path / "home"))
    assert paths.notebook_path().parent == tmp_path / "home"
    assert paths.log_dir().is_dir() and paths.model_dir().name == "tcbig"


def test_logging_rotates_and_writes_to_the_log_dir(tmp_path):
    path = logsetup.setup(tmp_path)
    root = logging.getLogger("wortfang")
    (h,) = root.handlers
    try:
        for i in range(5):
            logging.getLogger("wortfang.test").info("line %d", i)
        h.flush()
        assert path == tmp_path / "wortfang.log"
        assert "line 4" in path.read_text(encoding="utf-8")
        assert h.maxBytes == 1_000_000 and h.backupCount == 3
    finally:
        root.removeHandler(h)
        h.close()


# --- real-game findings (typing during OCR, moving scene without dialogue) -------------
def test_empty_area_is_not_retried_at_other_scales():
    eng = type("E", (), {"calls": 0, "read": lambda s, i: setattr(s, "calls", s.calls + 1) or []})()
    assert read_dialog(eng, noise(1)) is None and eng.calls == 1


def test_line_typed_during_ocr_is_read_again_once_it_settles():
    p = make()
    typing = [noise(7)]

    class Typing(Eng):
        def read(self, img):
            out = super().read(img)
            if self.calls == 1:
                p.source.image = typing[0]           # the game typed more while OCR was running
            return out

    p.engine = Typing()
    step(p, 0)
    assert step(p) is None and p.status.recorded == 0      # stale reading dropped
    assert step(p, 0) is None
    ev = step(p)                                            # picture changed, settles, read again
    assert ev and p.status.recorded == 1 and p.engine.calls == 2


def test_stale_rereads_are_bounded_on_a_never_settling_picture():
    p = make()
    n = [10]

    class Moving(Eng):
        def read(self, img):
            out = super().read(img)
            n[0] += 1
            p.source.image = noise(n[0])
            return out

    p.engine = Moving()
    got = None
    for _ in range(40):
        got = step(p, 1.0) or got
    assert got is not None and p.status.recorded >= 1


def test_empty_readings_back_off_the_settle_wait():
    p = make(eng=Eng(body="", speaker=""))
    base = p.still.max_wait
    p.engine.read = lambda img: []
    seen = []
    for i in range(60):
        p.source.image = noise(100 + i)
        step(p, 1.0)
        seen.append(p.still.max_wait)
    assert max(seen) > base and max(seen) <= 60.0
    p.engine.read = Eng().read                              # a dialogue appears: back to normal
    p.source.image = noise(999)
    for _ in range(80):
        step(p, 1.0)
    assert p.status.recorded == 1 and p.still.max_wait == base


def test_heartopia_has_a_region_preset():
    from wortfang.region import PRESETS
    assert Region(*PRESETS["xdt.exe"]).h < 0.3


def test_repeated_text_over_a_moving_scene_backs_off():
    p = make()
    base = p.still.max_wait
    for i in range(80):
        p.source.image = noise(500 + i)             # scene keeps moving, the HUD text never changes
        step(p, 1.0)
    assert p.still.max_wait > base and p.engine.calls < 25 and p.status.recorded == 1


def test_quote_marks_in_the_corner_are_not_the_speaker():
    lines = [L("●", .62, (1000, 2, 1030, 22)), L("Glenn", .99, (20, 5, 100, 25)), L(BODY, .98, (0, 40, 400, 60)),
             L("4", .5, (390, 30, 399, 38))]
    from wortfang.ocr import _glyph
    kept = [l for l in lines if not _glyph(l)]
    assert split_speaker(kept)[0] == "Glenn"
    assert [l.text for l in kept] == ["Glenn", BODY]
    assert not _glyph(L("5 €", .9, (0, 0, 10, 10))) and not _glyph(L("Ja", .9, (0, 0, 10, 10)))
