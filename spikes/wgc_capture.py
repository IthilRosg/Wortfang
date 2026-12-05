import sys, time, threading
from windows_capture import WindowsCapture
out = sys.argv[1]
cap = WindowsCapture(cursor_capture=False, draw_border=False, window_name="FakeHeartopia")
got = {}
@cap.event
def on_frame_arrived(frame, control):
    if "t" not in got:
        got["t"] = time.time()
        frame.save_as_image(out)
        got["size"] = (frame.width, frame.height)
        control.stop()
@cap.event
def on_closed():
    pass
t0 = time.time()
ctl = cap.start_free_threaded()
ctl.wait()
print("captured", got.get("size"), "in", round(got["t"]-t0, 2), "s")
