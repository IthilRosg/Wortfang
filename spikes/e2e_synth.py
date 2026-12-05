"""Spike: persistent WGC capture of the fake game while it is covered, dialog crop -> RapidOCR."""
import ctypes, hashlib, sys, time, threading
import numpy as np
from PIL import Image, ImageGrab
from windows_capture import WindowsCapture
from rapidocr import RapidOCR

hwnd = ctypes.windll.user32.FindWindowW(None, "FakeHeartopia")
latest = {"img": None, "n": 0}
lock = threading.Lock()
cap = WindowsCapture(cursor_capture=False, draw_border=False, window_hwnd=hwnd, minimum_update_interval=200)
@cap.event
def on_frame_arrived(frame, control):
    buf = frame.frame_buffer  # BGRA ndarray
    with lock:
        latest["img"] = Image.fromarray(buf[:, :, [2, 1, 0]].copy())
        latest["n"] += 1
@cap.event
def on_closed(): pass
ctl = cap.start_free_threaded()
time.sleep(1.0)
screen = ImageGrab.grab(); screen.save("spikes/out/screen_during_cover.png")
ocr = RapidOCR(params={"Rec.lang_type": "de"})
def read(img):
    w, h = img.size
    crop = img.crop((int(w*.17), int(h*.66), int(w*.83), int(h*.96)))
    big = crop.resize((crop.width*2, crop.height*2), Image.Resampling.LANCZOS)
    r = ocr(np.array(big))
    read.k = getattr(read,'k',0)+1; big.save(f'spikes/out/crop{read.k}.png')
    print('  scores', [round(x,2) for x in (r.scores or [])])
    return [t for t in (r.txts or [])]
last_hash, still, seen = None, 0, []
t_end = time.time() + float(sys.argv[1]) if len(sys.argv) > 1 else time.time() + 25
frames0 = 0
while time.time() < t_end:
    time.sleep(0.4)
    with lock: img = latest["img"]; n = latest["n"]
    if img is None: continue
    small = np.asarray(img.convert("L").resize((64, 36)))
    hsh = hashlib.md5((small // 8).tobytes()).hexdigest()
    if hsh == last_hash: still += 1
    else: still, last_hash = 0, hsh
    if still == 2:   # frame unchanged for ~0.8s -> typing finished
        t = time.time(); txt = read(img); dt = time.time() - t
        if txt and (not seen or txt != seen[-1]):
            seen.append(txt); print(f"[{dt:.2f}s ocr] {txt}")
ctl.stop()
print("frames delivered:", latest["n"])
