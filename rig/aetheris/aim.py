"""
The live aiming preview: what the camera sees, on the handheld's screen, BEFORE the photo, so the print in the model
eye can be lined up. Without it the first sign of a badly placed print is a RETAKE answer ~2 s after the shot.

What it shows (screen "aim", 320 x 240):

    left   a zoomed square of the live camera picture around the calibrated circle (rig/crop.py calibrate: where the
           crop will cut). The ring is that circle; it turns green when the glowing aerial image sits in it. If the
           image is off, an arrow points from its centre to the ring's centre ("bring the glow into the ring").
    right  four live measures, each with a bar, and READY / ALIGN:
             CENTRE  how far the image's centre is from the ring's centre (share of the ring's radius)
             SIZE    the image's radius / the ring's radius (the model eye's distance from the lens changes it)
             FOCUS   sharpness (variance of the Laplacian, as capture.py's focus sweep) / the best seen while aiming:
                     focus is locked, so this rises when the print sits at the distance focus was set for
             GLARE   share of the ring that is nearly white: reflections the polarizer missed
    footer the aiming light's brightness and when it switches itself off

Light: while aiming the white LED is DIMMED (PWM, `--aim-light`, default 5%; the light-safety board: its own fixed
dim path) and switches off by itself after `--aim-timeout` seconds (default 30) without a button press; full
brightness only for the shot, as before. rig/light_safety.py also counts it against each print's light budget and
cuts it when its share is used. MODEL EYE ONLY. A real eye would need an invisible infrared aiming light (and a camera without an IR-cut filter: the Camera
Module 3 NoIR, not the standard one in the v1 parts list) and a light-safety assessment (ISO 15004-2) first.

How it runs: a Viewfinder thread grabs the camera's small second stream (~14 frames/s, capture.AIM_LORES), cuts the
square around the circle, and measures it; the screen takes the newest result each frame. The camera stays in the
photo's own full-resolution mode the whole time, so the shot is exactly what it was before (locked settings).

Speed on the Pi (written for, NOT yet measured on the real panel; `python rig/aetheris_ui.py bench` prints the
numbers on any computer): the text and bars on the right are drawn at most 5 times a second (`chrome`, cached); each
frame only the picture square is redrawn and, on the LCD, only that 184 x 184 window is sent over SPI (67.7 kB instead
of the full 153.6 kB: ~14 ms at 40 MHz instead of ~31 ms).

Everything here is hand-written with numpy + Pillow (the threshold, erosion and row filling are rig/crop.py's own).
The limits for READY are educated guesses until real rig frames exist (AIM_LIMITS).
"""

import math
import os
import sys
import threading
import time

import numpy as np
from PIL import Image, ImageDraw

from . import theme as th

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.dirname(HERE)
if RIG not in sys.path:
    sys.path.insert(0, RIG)
from crop import erode, fill_rows, otsu_threshold  # noqa: E402
import fast_aim  # noqa: E402  (Alejandro's C++ for the slow step of measure(), numpy when not built)

S = th.SUPERSAMPLE
VIEW_BOX = (10, 28, 194, 212)         # where the camera square sits on the 320 x 240 screen (x0, y0, x1, y1)
VIEW = VIEW_BOX[2] - VIEW_BOX[0]      # 184 screen pixels
ZOOM = 1.3                            # the square shows 1.3 x the circle's radius on each side of its centre
WORK = 96                             # the image's outline is found on a 96 x 96 grey copy (fast on the Pi)
CHROME_EVERY = 0.2                    # redraw the text and bars at most 5 times a second
AIM_TIMEOUT = 30.0                    # seconds without a button press -> aiming light off, preview paused
HOT_C = 75.0                          # Pi CPU temperature above which the preview slows down (it throttles at 80)
# READY when all of these hold (guesses until real rig frames exist; change here):
AIM_LIMITS = {"offset": 0.08,         # centre within 8% of the ring's radius
              "size": (0.90, 1.10),   # image radius 90-110% of the ring's
              "coverage": 0.85,       # 85% of the ring lit (the aerial image is darker at its edge)
              "glare": 0.005}         # under 0.5% of the ring nearly white
GLARE_LEVEL = 250                     # grey level counted as "nearly white"


# ---------------------------------------------------------------------------------------------------------
# Measuring one preview square
# ---------------------------------------------------------------------------------------------------------

def view_square(frame, circle, zoom=ZOOM):
    """
    The square of a camera frame (RGB array or PIL picture) around `circle` = (cx, cy, r) in that frame's pixels,
    2 * zoom * r wide, as a PIL picture. Parts outside the frame come out black, so the circle's centre is always the
    square's centre (the ring is then always drawn in the same place).
    """
    img = frame if isinstance(frame, Image.Image) else Image.fromarray(np.asarray(frame))
    cx, cy, r = circle
    half = zoom * r
    return img.crop((int(round(cx - half)), int(round(cy - half)), int(round(cx + half)), int(round(cy + half))))


def measure(square, zoom=ZOOM):
    """
    How well the aerial image sits in the ring. `square` = view_square's output (the ring is centred, radius
    side / (2 zoom)). Returns a dict:
        found     is there a lit disc at all (False: no light, no print, lens far off)
        dx, dy    the disc's centre minus the ring's centre, in ring radii (+x right, +y down on the screen)
        offset    sqrt(dx^2 + dy^2)
        size      the disc's radius / the ring's radius (radius of a circle with the disc's area)
        coverage  share of the ring's inside that is lit
        sharp     variance of the Laplacian on the middle of the ring (bigger = more fine detail in focus)
        glare     share of the ring's inside that is nearly white
        ready     all of AIM_LIMITS hold

    Steps (rig/crop.py's find_circle, without its slow connected-components walk: the square is already centred on
    the right place, so the disc is the only big bright thing in it):
      1. grey copy at WORK x WORK; Otsu's threshold splits lit from dark (never below 20, so a black frame finds
         nothing);
      2. erode by 2 px: thin lens-rim arcs and small LED glints vanish;
      3. grow what is left back by 2 px (lit pixels only) and fill each row, so dark vessels inside count as disc;
         that is the disc: its centre of mass, and the radius of a circle with its area.
    """
    grey = square.convert("L")
    small = np.asarray(grey.resize((WORK, WORK), Image.Resampling.BOX))
    c = (WORK - 1) / 2
    R = WORK / (2 * zoom)
    yy, xx = np.mgrid[0:WORK, 0:WORK]
    ring = (xx - c) ** 2 + (yy - c) ** 2 <= R ** 2
    out = {"found": False, "dx": 0.0, "dy": 0.0, "offset": 1.0, "size": 0.0, "coverage": 0.0, "sharp": 0.0,
           "glare": 0.0, "ready": False}
    t = max(20, otsu_threshold(small)) if small.max() > 20 else 255
    bright = small > t
    core = erode(bright, 2)
    if core.sum() < 0.05 * ring.sum():           # less than 5% of the ring's area: nothing to aim at
        return out
    # Grow back by 2 px = shrink the background by 2 px. (Padded first: erode() treats the outside of the picture as
    # "not background", which would grow the core into a frame along the edge and catch the lens rim there.)
    grown = ~erode(np.pad(~core, 3, constant_values=True), 2)[3:-3, 3:-3]
    disc = fill_rows(grown & bright)              # keep only lit pixels near the core
    ys, xs = np.nonzero(disc)                     # (filled rows: dark vessels do not pull the centre away)
    area = len(xs)
    out.update(found=True, dx=float((xs.mean() - c) / R), dy=float((ys.mean() - c) / R),
               size=float(math.sqrt(area / math.pi) / R), coverage=float((disc & ring).sum() / ring.sum()))
    out["offset"] = math.hypot(out["dx"], out["dy"])
    # Sharpness and glare on the full-size square (fine detail and small glints vanish at WORK size).
    # src/aimfast.cpp does both in one pass when it is built (rig/fast_aim.py); else the numpy below, unchanged.
    fast = fast_aim.ring_stats(np.asarray(grey), zoom, GLARE_LEVEL)
    if fast is not None:
        out["sharp"], out["glare"] = fast
    else:
        _ring_stats_numpy(np.asarray(grey, dtype=np.float32), zoom, out)
    lim = AIM_LIMITS
    out["ready"] = bool(out["offset"] <= lim["offset"] and lim["size"][0] <= out["size"] <= lim["size"][1]
                        and out["coverage"] >= lim["coverage"] and out["glare"] <= lim["glare"])
    return out


def _ring_stats_numpy(grey_big, zoom, out):
    """measure()'s sharpness and glare in numpy (the reference for src/aimfast.cpp's ring_stats)."""
    n = grey_big.shape[0]
    cb, Rb = (n - 1) / 2, n / (2 * zoom)
    yb, xb = np.mgrid[0:n, 0:n]
    d2 = (xb - cb) ** 2 + (yb - cb) ** 2
    lap = 4 * grey_big[1:-1, 1:-1] - grey_big[:-2, 1:-1] - grey_big[2:, 1:-1] - grey_big[1:-1, :-2] - grey_big[1:-1, 2:]
    middle = d2[1:-1, 1:-1] <= (0.6 * Rb) ** 2
    out["sharp"] = float(lap[middle].var()) if middle.any() else 0.0
    inside = d2 <= Rb ** 2
    out["glare"] = float((grey_big[inside] >= GLARE_LEVEL).mean())


def cpu_temp():
    """The Pi's CPU temperature in degrees C (None where the file does not exist, e.g. on a laptop)."""
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            return int(f.read().strip()) / 1000.0
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------------------
# The Viewfinder thread
# ---------------------------------------------------------------------------------------------------------

class Viewfinder:
    """
    Grabs and measures preview frames on its own thread while aiming is on; the screen reads latest().

        grab()      -> the newest small camera frame (RGB array); may wait for the next frame (~70 ms)
        on_start()  aiming light on (dimmed) + the camera's aiming controls; runs on this thread
        on_stop()   aiming light OFF + the camera back to the photo's frame limits; runs on this thread
        circle      (cx, cy, r): the calibrated circle in grab()'s pixels

    start() / stop() only ask; the thread does the switching, so the screen never waits on the camera.
    stop(wait=True) waits until the light is off and the camera is free (the shot calls it before shooting).
    The camera is only ever touched from this thread while aiming and from the shot after stop(wait=True), never at
    the same time.
    """

    def __init__(self, grab, circle, on_start=None, on_stop=None, max_fps=15.0, temp=cpu_temp, thread=True):
        self.grab, self.circle = grab, tuple(float(v) for v in circle)
        self.on_start, self.on_stop = on_start or (lambda: None), on_stop or (lambda: None)
        self.max_fps, self.temp = max_fps, temp
        self.want = threading.Event()              # aiming asked for
        self.idle = threading.Event()              # light off, camera free
        self.idle.set()
        self.closing = False
        self.lock = threading.Lock()
        self._latest = None
        self.peak = 0.0                            # best sharpness seen on this print (FOCUS bar = sharp / peak)
        self.seen = 0                              # frames with an image since aiming started
        self.fps = 0.0
        self.hot = None
        self.error = None
        self.frames = 0
        self.thread = None
        self.auto = None                           # autocapture.AutoCapture or None: point-and-shoot on each frame
        self.gen = 0                               # bumped by start(): frames measured before it are dropped
        if thread:                                 # thread=False: process() only (previews, checks, bench)
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()

    def start(self, arm=None):
        """Aiming on. arm (auto-capture): True = may fire at once (first print, retake), False = wait until the
        old print is taken out, None = as before (the light was only switched off and on)."""
        self.error = None
        self.peak, self.seen = 0.0, 0              # a new print (or the same one, moved): sharpness starts over
        with self.lock:
            self.gen += 1
            self._latest = None                    # no stale frame (e.g. the last print's READY) on the new screen
        if self.auto is not None:
            self.auto.restart(arm)
        self.idle.clear()
        self.want.set()

    def stop(self, wait=False, timeout=3.0):
        self.want.clear()
        if wait:
            self.idle.wait(timeout)

    def close(self):
        self.closing = True
        if self.thread is None:
            return
        self.stop(wait=True)
        self.want.set()                             # wake the thread so it can end
        self.thread.join(timeout=3.0)

    def latest(self):
        """The newest measured frame: {"view": PIL square, "m": measures, "fps", "hot", "error"} (or None)."""
        with self.lock:
            out = dict(self._latest) if self._latest else {}
        out.update(fps=self.fps, hot=self.hot, error=self.error)
        return out

    def process(self, frame, now=None):
        """One frame -> what the screen shows. Also used directly (no thread) for previews and checks.
        now: the frame's time (default: the clock now); auto-capture uses it for steadiness and its countdown."""
        sq = view_square(frame, self.circle)
        m = measure(sq)
        m["focus"] = None
        if m["found"]:
            # Sharpness depends on the print (more vessels and lesions = more detail), so there is no fixed "sharp
            # enough": the bar compares with the best seen on THIS print (the best slowly fades, ~10 s half-life).
            # Shown after ~1 s of frames; it drops when the print moves past the distance focus was set for.
            # Only glare-free frames set the best: a bright reflection has hard edges, so it looks "sharp" and would
            # leave a best the print itself never reaches once the glare is tilted away (auto-capture would wait).
            if m["glare"] <= AIM_LIMITS["glare"]:
                self.peak = max(self.peak * 0.995, m["sharp"])
                self.seen += 1
            if self.seen >= 12 and self.peak > 0:
                m["focus"] = m["sharp"] / self.peak
        out = {"view": sq, "m": m}
        if self.auto is not None:                  # point-and-shoot: guidance, countdown, "fire" (autocapture.py)
            out["auto"] = self.auto.update(m, time.monotonic() if now is None else now)
        return out

    def _loop(self):
        last_temp, t_prev = 0.0, None
        while not self.closing:
            if not self.want.wait(timeout=0.5):
                continue
            if self.closing:
                break
            try:
                self.on_start()
                self.idle.clear()
                while self.want.is_set() and not self.closing:
                    t0 = time.monotonic()
                    gen = self.gen
                    frame = self.grab()
                    shown = self.process(frame, time.monotonic())
                    with self.lock:
                        if gen == self.gen:                     # not a frame from before start()
                            self._latest = shown
                    self.frames += 1
                    if t_prev is not None:                      # frames per second, smoothed
                        rate = 1.0 / max(1e-3, t0 - t_prev)
                        self.fps = 0.8 * self.fps + 0.2 * rate if self.fps else rate
                    t_prev = t0
                    if t0 - last_temp > 2.0:
                        self.hot, last_temp = self.temp(), t0
                    cap = self.max_fps if not (self.hot and self.hot >= HOT_C) else min(self.max_fps, 5.0)
                    time.sleep(max(0.0, 1.0 / cap - (time.monotonic() - t0)))
            except Exception as e:                              # camera unplugged, ...: show it, stop aiming
                self.error = f"{type(e).__name__}: {e}"
                self.want.clear()
            finally:
                try:
                    self.on_stop()
                finally:
                    t_prev = None
                    self.fps = 0.0
                    self.idle.set()


# ---------------------------------------------------------------------------------------------------------
# A made-up rig camera for the demo and the previews
# ---------------------------------------------------------------------------------------------------------

DEMO_FRAME = (640, 360)
DEMO_CIRCLE = (330.0, 178.0, 120.0)          # where the "calibration" says the aerial image belongs


class DemoAimCamera:
    """
    Pretend aiming for `demo` and the previews: a cartoon aerial image (engines.demo_photo) in a dark frame with a lens-
    rim arc and two LED glints, that starts off to one side, too small, soft and with a glare spot, and settles into
    the ring over ~4 s, then wobbles a little (a hand on a bench). frame_at(seconds since aiming started).
    """

    def __init__(self, photo_for, kind="clear", gap=0.0, shake=0.0):
        self.photo_for, self.kind, self.t0 = photo_for, kind, time.monotonic()
        self.gap, self.shake = gap, shake          # gap: seconds of no image first (the print being swapped);
        self._disc = {}                            # shake: a fading hand tremor (ring radii), for "Hold still"

    def restart(self, kind=None):
        self.t0 = time.monotonic()
        self._disc = {}                            # the next print: draw its picture again
        if kind:
            self.kind = kind

    def grab(self):
        time.sleep(1 / 14)                     # the real camera's pace
        return self.frame_at(time.monotonic() - self.t0)

    def frame_at(self, tau):
        from PIL import ImageFilter
        w, h = DEMO_FRAME
        cx, cy, R = DEMO_CIRCLE
        if tau < self.gap:                         # the print is being swapped: only the lens rim and the glints
            frame = Image.new("RGB", (w, h), (5, 4, 4))
            d = ImageDraw.Draw(frame)
            d.arc((cx - 1.45 * R, cy - 1.45 * R, cx + 1.45 * R, cy + 1.45 * R), 200, 330, fill=(120, 116, 110),
                  width=3)
            return np.asarray(frame)
        tau -= self.gap
        k = math.exp(-tau / 1.3)                   # 1 -> 0 as the user lines it up
        jit = self.shake * math.exp(-tau / 1.6) * math.sin(2 * math.pi * 4.0 * tau)   # a hand settling down
        x = cx + R * (0.55 * k + 0.02 * math.sin(2.1 * tau) + jit)
        y = cy + R * (-0.35 * k + 0.02 * math.sin(1.7 * tau + 1) + 0.6 * jit)
        r = R * (1.0 - 0.22 * k)
        blur = 0.4 + 3.5 * k
        frame = Image.new("RGB", (w, h), (5, 4, 4))
        d = ImageDraw.Draw(frame)
        d.arc((cx - 1.45 * R, cy - 1.45 * R, cx + 1.45 * R, cy + 1.45 * R), 200, 330, fill=(120, 116, 110), width=3)
        for gx, gy in ((cx + 1.55 * R, cy - 0.95 * R), (cx - 1.7 * R, cy + 0.55 * R)):
            d.ellipse((gx - 5, gy - 5, gx + 5, gy + 5), fill=(255, 255, 255))
        size = max(8, int(2 * r / 0.94))           # demo_photo's disc fills 94% of its square
        key = (self.kind, size)
        if key not in self._disc:
            self._disc = {key: self.photo_for(self.kind).resize((size, size), Image.Resampling.BILINEAR)}
        disc = self._disc[key]
        # the aerial image is turned 180 degrees in the camera (indirect ophthalmoscopy) and a little dimmer
        disc = disc.rotate(180).point(lambda v: int(v * 0.92))
        if tau < 2.5:                              # a glare spot the user gets rid of by tilting
            dd = ImageDraw.Draw(disc)
            g = size * 0.09
            dd.ellipse((size * 0.42 - g, size * 0.45 - g, size * 0.42 + g, size * 0.45 + g), fill=(255, 255, 250))
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        frame.paste(disc, (int(round(x - size / 2)), int(round(y - size / 2))), mask)
        if blur > 0.5:
            frame = frame.filter(ImageFilter.GaussianBlur(blur))
        return np.asarray(frame)


# ---------------------------------------------------------------------------------------------------------
# Drawing the aim screen
# ---------------------------------------------------------------------------------------------------------

_chrome = {"key": None, "img": None, "t": -1.0, "version": 0}
_mask = {}


def chrome_version():
    """Bumped whenever the text / bars part of the aim screen was redrawn (the runner then sends the whole screen to
    the LCD; otherwise only the picture square)."""
    return _chrome["version"]


def _meter(c, x0, x1, y, label, value, k, ok, marker=None):
    """One measure as a list row: label and value on one line, a thin track under them with a fill (k = 0..1) or a
    marker (0..1, with the OK band shaded); the value and the fill turn green when this measure is OK."""
    from .screens import mix, section_label
    good = th.ANSWER_COLOURS["clear"]
    col = good if ok else th.ANSWER_COLOURS["unsure_refer"]
    section_label(c, x0, y, label, fill=th.FAINT)
    c.text(x1, y, value, 8.5, "medium", good if ok else th.TEXT, anchor="rs")
    c.rect(x0, y + 5, x1, y + 7.5, fill=th.SURFACE_2, radius=1.2)
    if marker is not None:
        lo, hi = x0 + (x1 - x0) * 0.25, x0 + (x1 - x0) * 0.75     # the OK band in the middle
        c.rect(lo, y + 5, hi, y + 7.5, fill=mix(good, th.BG, 0.7), radius=1.2)
        mx = x0 + (x1 - x0) * max(0.0, min(1.0, marker))
        c.rect(mx - 1.4, y + 3, mx + 1.4, y + 9.5, fill=col if not ok else good, radius=1)
    elif k > 0:
        c.rect(x0, y + 5, x0 + (x1 - x0) * max(0.0, min(1.0, k)), y + 7.5, fill=col, radius=1.2)


def _draw_chrome(d):
    """Everything on the aim screen except the camera square: status bar (with the aiming light's state), the
    state word, the four measures, and the soft keys."""
    from .screens import Canvas, softkeys, top_bar
    c = Canvas()
    live = d.get("live", True)
    light = d.get("light")
    # status bar: the print, and the aiming light (or a heat warning) instead of the old footer line
    hot = (d.get("hot") or 0) >= HOT_C
    auto = d.get("auto") if live and not d.get("error") else None
    if auto is not None and not hot and light is not None:
        # auto-capture: no "off in" countdown while someone is lining up (that keeps the light on)
        right = f"{d.get('print_id', '')} \u00b7 auto{'' if auto.get('enabled', True) else ' off'} \u00b7 light " \
                f"{100 * light:.0f}%"
    elif hot:
        right = f"Pi hot {d['hot']:.0f} \u00b0C \u00b7 preview slowed"
    elif live and light is not None:
        left = d.get("left_s")
        right = f"{d.get('print_id', '')} \u00b7 light {100 * light:.0f}%" + (
            f" \u00b7 off in {max(0, left):.0f} s" if left is not None else "")
    elif not live and light is not None:
        right = f"{d.get('print_id', '')} \u00b7 light off"
    else:
        right = d.get("print_id", "")
    top_bar(c, d, right=right)
    x0, y0, x1, y1 = VIEW_BOX
    c.rect(x0 - 1, y0 - 1, x1 + 1, y1 + 1, fill=th.SURFACE, radius=8)
    m = d.get("m") or {}
    x, xr = 206, 310
    if d.get("error"):
        word, col, sub = "Camera", th.ANSWER_COLOURS["refer"], "Not responding"
    elif not live:
        word, col, sub = "Paused", th.MUTED, "Aiming light off"
    elif auto is not None:
        word, sub = auto["word"], auto["sub"]
        col = {"fire": th.ANSWER_COLOURS["clear"], "hold": th.ANSWER_COLOURS["clear"], "swap": th.MUTED,
               "search": th.ANSWER_COLOURS["retake"]}.get(auto["phase"], th.ANSWER_COLOURS["unsure_refer"])
        if auto["phase"] == "swap":
            word = "Swap print"
        elif auto["cue"] in ("left", "right", "up", "down"):
            sub = "Bring the glow into the ring"
        elif auto["cue"] in ("closer", "back"):
            sub = "Image too " + ("small" if m.get("size", 1) < 1 else "big")
    elif m.get("ready"):
        word, col, sub = "Ready", th.ANSWER_COLOURS["clear"], "Press the trigger"
    elif m.get("found"):
        word, col, sub = "Align", th.ANSWER_COLOURS["unsure_refer"], "Move glow into the ring"
    else:
        word, col, sub = "No image", th.ANSWER_COLOURS["retake"], "Light on? Print in place?"
    c.circle(x + 4, 42, 4, fill=col)
    size_w = 15
    while size_w > 11 and c.text_width(word, size_w, "semibold") > xr - (x + 13):
        size_w -= 1                                        # long cues ("Move closer") still fit
    c.text(x + 13, 42.5, word, size_w, "semibold", th.TEXT, anchor="lm")
    if d.get("retake"):
        sub = "Retake " + d.get("print_id", "")
    for i, ln in enumerate(c.wrap(sub, xr - x, 8.5, "regular")[:2]):
        c.text(x, 64 + 11 * i, ln, 8.5, "regular",
               th.ANSWER_COLOURS["retake"] if d.get("retake") else th.MUTED, anchor="ls")
    c.line(x, 84, xr, 84, th.LINE)
    lim = AIM_LIMITS
    ys = (102, 128, 154, 180)
    if m.get("found") and live:
        off, sz, foc, gl = m["offset"], m["size"], m.get("focus"), m["glare"]
        _meter(c, x, xr, ys[0], "Centre", f"{100 * off:.0f}%", 1 - min(1.0, off / 0.4), off <= lim["offset"])
        _meter(c, x, xr, ys[1], "Size", f"{100 * sz:.0f}%", 0, lim["size"][0] <= sz <= lim["size"][1],
               marker=0.5 + (sz - 1.0) / 0.4)
        if foc is None:                                    # still learning this print's best
            _meter(c, x, xr, ys[2], "Focus", "\u2026", 0, False)
        else:
            _meter(c, x, xr, ys[2], "Focus", "best" if foc >= 0.9 else f"{100 * foc:.0f}%", foc, foc >= 0.9)
        _meter(c, x, xr, ys[3], "Glare", f"{100 * gl:.1f}%", min(1.0, gl / (4 * lim["glare"])), gl <= lim["glare"])
    else:
        for y, label in zip(ys, ("Centre", "Size", "Focus", "Glare")):
            _meter(c, x, xr, y, label, "\u2013", 0, False)
    c.text(x, 204, "Model eye only", 7.5, "regular", th.FAINT, anchor="ls")
    if d.get("error"):
        softkeys(c, left=("FOCUS", "Try again"), right=("TRIGGER", "Capture"))
    elif auto is not None and auto.get("enabled", True):
        softkeys(c, left=("FOCUS", "Light off"), right=("TRIGGER", "Capture now"))
    elif live:
        softkeys(c, left=("FOCUS", "Light off"), right=("TRIGGER", "Capture"))
    else:
        softkeys(c, left=("FOCUS", "Aim again"), right=("TRIGGER", "Capture"))
    return c.finish()


def _chrome_keys(d):
    """(state, numbers): a change of state (READY, paused, another print, ...) redraws at once; changed numbers
    only every CHROME_EVERY seconds (they flicker otherwise, and each redraw costs the Pi ~40 ms)."""
    m = d.get("m") or {}
    q = lambda v, s=100: int(round((v or 0) * s))     # noqa: E731 - values as shown on the screen
    a = d.get("auto") or {}
    state = (d.get("print_id"), d.get("retake"), d.get("count"), d.get("live", True), bool(d.get("error")),
             m.get("found"), m.get("ready"), int(d.get("hot") or 0) >= HOT_C, d.get("light"),
             a.get("phase"), a.get("cue"), a.get("enabled"))
    numbers = (q(m.get("offset")), q(m.get("size")), (-1 if m.get("focus") is None else q(m.get("focus"), 20)), q(m.get("glare"), 1000),
               int(round(d.get("fps") or 0)), int(d.get("left_s") or 0), int(d.get("hot") or 0))
    return state, numbers


def _round_mask():
    if "m" not in _mask:
        big = Image.new("L", (VIEW * S, VIEW * S), 0)
        ImageDraw.Draw(big).rounded_rectangle((0, 0, VIEW * S - 1, VIEW * S - 1), radius=8 * S, fill=255)
        _mask["m"] = big.resize((VIEW, VIEW), Image.Resampling.LANCZOS)
    return _mask["m"]


def _draw_view(d, t):
    """The camera square at 2x, with the ring, the centre mark and the arrow, then halved (smooth edges)."""
    from .screens import mix
    n = VIEW * S
    view = d.get("view")
    live = d.get("live", True)
    m = d.get("m") or {}
    if view is not None:
        pic = view.convert("RGB").resize((n, n), Image.Resampling.BILINEAR)
        if not live:
            pic = Image.blend(Image.new("RGB", pic.size, th.BG), pic, 0.3)
    else:
        pic = Image.new("RGB", (n, n), th.SURFACE)
    dr = ImageDraw.Draw(pic)
    c = (n - 1) / 2
    R = n / (2 * ZOOM)
    ready = m.get("ready") and live
    auto = d.get("auto") if live and not d.get("error") else None
    if auto is not None:
        # auto-capture: the ring turns green only when the shot is being taken; during the countdown a green arc
        # fills it (below); while waiting for the print swap it stays dim
        ready = auto["phase"] == "fire"
    col = th.ANSWER_COLOURS["clear"] if ready else mix(th.TEXT, th.BG, 0.15)
    if not live or d.get("error") or (auto is not None and auto["phase"] == "swap"):
        col = th.FAINT
    w = 2 * S if ready else int(1.5 * S)
    dr.ellipse((c - R, c - R, c + R, c + R), outline=col, width=w)
    # tick marks at 12, 3, 6 and 9 o'clock, outside the ring (they never cover the picture)
    for a in range(0, 360, 90):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        dr.line((c + (R + 4 * S) * ca, c + (R + 4 * S) * sa, c + (R + 10 * S) * ca, c + (R + 10 * S) * sa),
                fill=col, width=int(1.5 * S))
    if auto is not None and auto["phase"] in ("hold", "fire") and auto.get("enabled", True):
        # auto-capture's countdown: the ring fills clockwise from 12 o'clock; full = the photo is being taken
        k = max(0.0, min(1.0, auto.get("hold", 0.0)))
        green = th.ANSWER_COLOURS["clear"]
        if k >= 0.999:
            dr.ellipse((c - R, c - R, c + R, c + R), outline=green, width=4 * S)
        elif k > 0:
            dr.arc((c - R, c - R, c + R, c + R), -90, -90 + 360 * k, fill=green, width=4 * S)
    if auto is not None and auto["cue"] in ("closer", "back") and m.get("found"):
        # size cue: four chevrons at the ticks, pointing out (the image should grow) or in (shrink)
        grow = m["size"] < 1.0
        amber = th.ANSWER_COLOURS["unsure_refer"]
        for a in range(45, 360, 90):
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            px, py = -sa, ca
            r0 = R * (0.80 if grow else 0.92)
            tip = r0 + (7 * S if grow else -7 * S)
            base = r0
            pts = [(c + base * ca + 5 * S * px, c + base * sa + 5 * S * py), (c + tip * ca, c + tip * sa),
                   (c + base * ca - 5 * S * px, c + base * sa - 5 * S * py)]
            dr.line(pts, fill=amber, width=2 * S, joint="curve")
    cr = 4 * S                                                  # a small cross at the ring's centre
    dr.line((c - cr, c, c + cr, c), fill=col, width=S)
    dr.line((c, c - cr, c, c + cr), fill=col, width=S)
    if live and m.get("found") and not ready and m["offset"] > AIM_LIMITS["offset"]:
        fx, fy = c + m["dx"] * R, c + m["dy"] * R               # the image's centre ...
        amber = th.ANSWER_COLOURS["unsure_refer"]
        dr.ellipse((fx - 3 * S, fy - 3 * S, fx + 3 * S, fy + 3 * S), fill=amber)
        L = math.hypot(c - fx, c - fy)                          # ... and an arrow towards the ring's centre
        if L > 14 * S:
            ux, uy = (c - fx) / L, (c - fy) / L
            ex, ey = c - ux * 7 * S, c - uy * 7 * S
            dr.line((fx + ux * 5 * S, fy + uy * 5 * S, ex, ey), fill=amber, width=2 * S)
            hx, hy = -uy, ux
            dr.polygon([(ex + ux * 6 * S, ey + uy * 6 * S), (ex - ux * 3 * S + hx * 5 * S, ey - uy * 3 * S + hy * 5 * S),
                        (ex - ux * 3 * S - hx * 5 * S, ey - uy * 3 * S - hy * 5 * S)], fill=amber)
    if not live or d.get("error") or view is None or not m.get("found"):
        # a small label in the middle: why there is nothing to aim at
        msg = ("Camera problem" if d.get("error") else "Light off" if not live
               else "Waiting for the camera" if view is None else "No image")
        sub = ("FOCUS: aim again" if not live else "" if view is None or d.get("error")
               else "Light on? Print in place?")
        overlay = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.rounded_rectangle((n / 2 - 62 * S, n / 2 - 15 * S, n / 2 + 62 * S, n / 2 + (17 if sub else 9) * S),
                             radius=6 * S, fill=th.SURFACE + (230,), outline=th.LINE, width=S)
        od.text((n / 2, n / 2 - 3 * S), msg, font=th.font(11, "semibold"), fill=th.TEXT, anchor="mm")
        if sub:
            od.text((n / 2, n / 2 + 9 * S), sub, font=th.font(8.5, "regular"), fill=th.MUTED, anchor="mm")
        pic.paste(overlay.convert("RGB"), (0, 0), overlay.split()[3])
    return pic.reduce(S)


def render(d, t=0.0):
    """The aim screen (320 x 240). The right-hand part is cached and redrawn at most every CHROME_EVERY seconds."""
    state, numbers = _chrome_keys(d)
    now = time.monotonic()
    old = _chrome["key"] or (None, None)
    if (_chrome["img"] is None or d.get("_fresh") or state != old[0]
            or (numbers != old[1] and now - _chrome["t"] >= CHROME_EVERY)):
        _chrome.update(key=(state, numbers), img=_draw_chrome(d), t=now, version=_chrome["version"] + 1)
    out = _chrome["img"].copy()
    out.paste(_draw_view(d, t), VIEW_BOX[:2], _round_mask())
    return out


# ---------------------------------------------------------------------------------------------------------
# Example screens for `aetheris_ui.py render`
# ---------------------------------------------------------------------------------------------------------

def samples(photo_for):
    """[(file name, data)] of the aim screen: lining up (off-centre, glare), ready, no image, paused."""
    cam = DemoAimCamera(photo_for, "clear")
    vf = Viewfinder(grab=None, circle=DEMO_CIRCLE, thread=False)
    out = []
    base = {"print_id": "S018", "count": 17, "light": 0.25, "fps": 14.0}
    for name, tau, extra in (("12_aim_align", 0.35, {"left_s": 29.6}), ("13_aim_ready", 6.0, {"left_s": 24.0}),
                             ("14_aim_no_image", None, {"left_s": 27.0}),
                             ("15_aim_paused", 6.0, {"live": False, "fps": None})):
        vf.start()                             # (no thread: just resets the FOCUS bar's best)
        if tau is None:
            frame = np.zeros((DEMO_FRAME[1], DEMO_FRAME[0], 3), np.uint8) + 4
        else:
            for k in np.linspace(0, tau, 14):  # the frames before this one, as a real session would see them
                vf.process(cam.frame_at(k))
            frame = cam.frame_at(tau)
        shown = vf.process(frame)
        out.append((name, dict(base, **shown, **extra, _fresh=True)))
    return out
