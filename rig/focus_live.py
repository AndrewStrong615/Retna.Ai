"""
Live focus helper: move the hand lens (20 D or 30 D) by hand and the Pi tells you, as you move it, when the picture is
in focus and as good as it gets. MODEL EYE AND PRINTS ONLY: never point the light at a person's or an animal's eye.

    python3 rig/focus_live.py                     on the Pi, then open  http://<the Pi's name>:8090/  on a laptop or phone
    python3 rig/focus_live.py --show              also shows it on the rig's 2-inch screen, and on a monitor if one is used
    python3 rig/focus_live.py --fake              pretend camera and lens (any computer; to see what it looks like)
    python3 rig/focus_live.py check               tests the logic without a camera (also in selftest.py)

The page shows the live picture, ONE instruction in big letters ("Getting sharper: keep going", "Too far: go back",
"IN FOCUS: hold still"), a focus bar, and beeps that get faster as you get closer (switch Sound on), so you can watch
the lens instead of the screen. The same instruction is printed in the terminal.

How it knows the picture is in focus
    The camera's own focus is held FIXED while you move the lens (--camera-cm: the distance it looks at, default 11 cm),
    so the picture gets sharp only when the lens puts its floating image exactly there. If the camera kept refocusing,
    it would hide what your hand is doing.
    Sharpness = how strong the fine edges are inside the lit circle (variance of the Laplacian, as rig/capture.py),
    divided by the circle's brightness squared, so a brighter picture does not count as a sharper one.
    A photo with many vessels scores higher than a plain one, so there is no fixed "sharp enough". Instead it remembers
    the sharpest and the blurriest it has seen; the focus bar runs from one to the other. It says "in focus" only AFTER you have gone through the best point and out the other side:
    before that nobody can know whether it still gets sharper. So: sweep slowly through, then come back.

What "best photo" means here (all must hold for half a second; the limits are educated guesses until real photos exist):
    focus   the top 10% of the focus bar                glare   almost nothing burnt-out white
    centre  the circle near the middle, not cut off     size    at least 90% of the biggest circle seen while sharp
    shape   round (a bitten-off circle = the light or the lens is off to one side)      still   the circle is not moving
It judges the picture, not the eye: it says nothing about disease.

Only the retina: the camera cannot focus nearer than ~10 cm, so from there the retina fills only about half the
picture's height. The live view shows the camera's whole picture; button "Only the retina" zooms in on the circle and blacks out the rest. Every
photo is saved twice: the whole frame (`--out`, what rig/crop.py and pi_screen.py read) and, in `--out`/retina, the retina alone,
cut out at full resolution and turned the right way up.

Buttons: Take photo (full-size PNG, `--out`), "Take it for me" (one photo by itself when everything is right: your hands
stay on the lens), Find focus (hold the lens still: the camera tries every distance the floating image can be at), Focus
nearer / farther (one step of the camera's focus by hand, while you watch), Fine-tune camera (hold the lens still: the camera's own focus searches a little to each side), Start
over (new print), Light on/off. The first photo also measures and locks exposure and colour, and writes rig_settings.json
for rig/capture.py and rig/crop.py.

Light: the white LED at 5% while aiming (--aim-light, at most 25%), full only for a photo, always through rig/light_safety.py. Aiming light is
logged as bench calibration on the model eye (as `capture.py focus`): not counted against a print's budget, renewed in
periods under the watchdog's 60 s, and switched off after --idle-min (5) minutes without a button press. Photos DO count
against the budget of the print named with --name (~7 in 24 h).
--flashlight: the rig's own LED stays off, for photos too, and a lamp held right beside the camera lens lights the model
eye instead. That lamp is neither timed nor counted by light_safety.py, so it is for the MODEL EYE ONLY, like all of this.

Distances to start from (thin-lens arithmetic, not measured on the rig):
                    model eye to lens     lens to camera     print width
    20 D lens       about 73 mm           about 160 mm       18-19 mm
    30 D lens       about 45 mm           about 145 mm       21 mm
The V1 bench lens's focal length is unconfirmed (said to be 20 D, measured about 1 inch): check it, see rig/PI_SETUP.md.
The page has no password: use it on your home network only.
"""

import argparse
import http.server
import io
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from collections import deque

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import capture                                                              # noqa: E402
import light_safety                                                         # noqa: E402
from crop import (crop_circle, erode, fill_rows, find_circle, largest_component,     # noqa: E402
                  otsu_threshold)

LIVE = (1280, 720)              # the measured stream: twice aim.py's, because fine detail is what focus is about
FIND_W = 160                    # the circle is found on a small copy
FIND_R = 0.06                   # Find focus also takes a small print (the first real one was 0.10 of the height)
RENEW_S = 45.0                  # aiming light renewed this often (light_safety cuts it at 60 s)
# focus: 0 = the blurriest seen on this print, 1 = the sharpest (the blurriest is not 0 sharpness: sensor grain is
# "detail" too, and with dim light it can be most of the number).
LIMITS = {"focus": 0.90,        # in focus from here on
          "past": 0.70,         # the best point counts as "gone through" once focus fell below this
          "range": 1.35,        # sharpest / blurriest must differ this much before focus means anything
          "again": 1.5,         # this much sharper than the old best: that was a false one, sweep through again
          "offset": 0.15,       # circle centre from the picture's centre, as a share of the picture's height
          "radius": 0.12,       # smallest circle worth judging, same unit
          "size": 0.90,         # share of the biggest circle seen while sharp
          "round": 0.85,        # radius from the area / half of the widest extent
          "glare": 0.005,       # share of the circle that is burnt-out white
          "steady": 0.012,      # movement over 0.4 s, share of the picture's height
          "hold_s": 0.5}        # everything right for this long -> IN FOCUS
WORDS = {"off": ("Light is off", "Press Light on"),
         "search": ("No picture yet", "The lens goes about 7 cm (3 in) from the model eye, the camera 16 cm (6 1/4 in) behind the lens. White spots are reflections, not the retina"),
         "room": ("Too much room light", "Dim the room or cover bright things beside the lens, so that only the print is bright"),
         "small": ("Circle too small", "Move the lens slowly toward or away from the model eye"),
         "centre": ("Centre the circle", "Move the lens so the circle goes the way the arrow points"),
         "shape": ("Circle is cut off", "Line up the model eye, the lens and the camera"),
         "glare": ("Glare", "Tilt the lens a little until the white spot moves away"),
         "start": ("Find the sharpest point", "Move the lens slowly toward or away from the camera"),
         "better": ("Getting sharper", "Keep going the same way"),
         "worse": ("Getting blurry", "Go back the other way"),
         "back": ("Close", "Move slowly back to the sharpest point"),
         "size": ("Sharp, but the circle can be bigger", "Move the model eye a little nearer to or further from the lens"),
         "still": ("In focus", "Now hold still"),
         "good": ("IN FOCUS: hold still", "Best picture so far. Take the photo"),
         "busy": ("Hold the lens still", "The camera is working")}


# ---------------------------------------------------------------------------------------------------------
# Measuring one frame
# ---------------------------------------------------------------------------------------------------------

def split_yuv(a, w, h):
    """
    One YUV420 frame (see capture.yuv420_to_rgb for the layout) -> (Y at full size, RGB at half size).
    Focus needs only the brightness plane Y. For the screen, U and V are already stored at half size, so averaging Y
    down to half size gives a colour picture without enlarging anything.
    """
    a = np.asarray(a)
    stride = a.shape[1]
    y = a[:h, :w]
    chroma = a[h:h + h // 2].reshape(-1)
    n = (h // 2) * (stride // 2)
    u = chroma[:n].reshape(h // 2, stride // 2)[:, :w // 2].astype(np.float32) - 128
    v = chroma[n:2 * n].reshape(h // 2, stride // 2)[:, :w // 2].astype(np.float32) - 128
    s = y.astype(np.uint16)
    y2 = ((s[::2, ::2] + s[1::2, ::2] + s[::2, 1::2] + s[1::2, 1::2]) / 4).astype(np.float32)
    rgb = np.stack([y2 + 1.402 * v, y2 - 0.344136 * u - 0.714136 * v, y2 + 1.772 * u], -1)
    return y, np.clip(rgb + 0.5, 0, 255).astype(np.uint8)


def smooth(a):
    """
    Gaussian-like smoothing: the weights 1 4 6 4 1 along rows and columns, twice (about 1.4 pixels wide). In decimals,
    not whole grey levels as Pillow does it: in a dark picture that rounding alone looks like fine detail.
    """
    g = np.asarray(a, dtype=np.float32)
    for _ in range(2):
        g = (g[:-4] + g[4:] + 4 * (g[1:-3] + g[3:-1]) + 6 * g[2:-2]) / 16
        g = (g[:, :-4] + g[:, 4:] + 4 * (g[:, 1:-3] + g[:, 3:-1]) + 6 * g[:, 2:-2]) / 16
    return g


def reflections(y, white=245, biggest=0.09, halo=0.025):
    """
    Where the light's own reflections are (True = ignore), on any copy of the picture: burnt-out white spots too small to
    be a retina (radius under `biggest` of the picture's height) or running out of the picture, each with a soft edge of `halo` round it. A retina that
    is itself burnt out is one big white disc and is kept: the exposure is turned down for it instead.
    """
    h, w = y.shape
    todo, spots = y >= white, np.zeros((h, w), bool)
    if not todo.any():
        return spots
    todo, k = todo.copy(), 0
    while todo.any() and k < 12:                                # a handful at most in a real picture
        one, k = largest_component(todo), k + 1
        todo &= ~one
        if one[0].any() or one[-1].any() or one[:, 0].any() or one[:, -1].any():
            spots |= one                                        # a big one running out of the picture: a lamp or its mirror
        elif one.sum() <= math.pi * (biggest * h) ** 2:
            spots |= one | todo                                 # the largest is small, so all the rest are too
            break
    if spots.any():                                             # grow: erode the background
        g = max(1, round(halo * h))
        spots = ~erode(np.pad(~spots, 2 * g, constant_values=True), g)[2 * g:-2 * g, 2 * g:-2 * g]
    return spots


def find_disc(small, spots, where=None):
    """
    The lit, filled, roundish patch on the small copy: {"found", "room"[, "cx", "cy", "r" (in its pixels), "round", "cut"]}.
    where: look only at these pixels (True) and take only a patch that lies wholly inside them.
    """
    h, w = small.shape
    ok = ~spots if where is None else where & ~spots
    if ok.sum() < 40 or small[ok].max() <= 20:
        return {"found": False, "room": False}
    bright = (small > max(20, otsu_threshold(small[ok][None]))) & ok
    solid = erode(bright, 1)                                    # thin lens-rim arcs and small glints fall away
    core = largest_component(solid)
    if where is not None:                                       # what runs out of the window (a wall) is passed over
        inner = erode(where, 2)
        for _ in range(8):
            if core is None or not (core & ~inner).any():
                break
            solid &= ~core
            core = largest_component(solid)
    if core is None:
        return {"found": False, "room": False}
    grown = ~erode(np.pad(~core, 2, constant_values=True), 1)[2:-2, 2:-2]
    disc = fill_rows(grown & bright)                            # dark vessels inside still count as circle
    ys, xs = np.nonzero(disc)
    # A retina is a FILLED disc. The hand lens's rim and the edge of the model eye are rings with nothing inside.
    if len(xs) < 40 or ((grown & bright) | (spots & disc)).sum() < 0.5 * len(xs):
        return {"found": False, "room": False}
    around = ~disc if where is None else where & ~disc
    # A lit room: the "circle" fills most of the picture, or the dark part is not dark.
    if len(xs) > 0.6 * (w * h if where is None else where.sum()) or \
            np.median(small[around]) > 0.5 * np.median(small[disc]):
        return {"found": False, "room": True}
    r = math.sqrt(len(xs) / math.pi)
    half = max(xs.max() - xs.min() + 1, ys.max() - ys.min() + 1) / 2
    cut = bool(xs.min() == 0 or ys.min() == 0 or xs.max() == w - 1 or ys.max() == h - 1)
    if r / half < 0.7:                  # not a disc, nor half of one: haze between reflections (first real pictures, 2026-12-29)
        return {"found": False, "room": False}
    if where is not None and (cut or (disc & ~erode(where, 1)).any()):
        return {"found": False, "room": False}                  # runs out of the window: a wall, not a print
    return {"found": True, "room": False, "cx": xs.mean() + 0.5, "cy": ys.mean() + 0.5, "r": r,
            "round": min(1.0, r / half), "cut": cut}


def measure(y, at=None):
    """
    Where the lit circle is and how good it looks. Distances are shares of the picture's height.
    at: (dx, dy) of a click on the print; then only the patch round it counts.
    Returns {"found", "room", "dx", "dy" (from the picture's centre), "r", "round", "cut", "glare", "level", "sharp"}.
    """
    H, W = y.shape
    out = {"found": False, "room": False, "dx": 0.0, "dy": 0.0, "r": 0.0, "round": 0.0, "cut": False, "glare": 0.0,
           "level": 0.0, "sharp": 0.0}
    k = W / FIND_W
    small = np.asarray(Image.fromarray(y).resize((FIND_W, round(H / k)), Image.Resampling.BOX))
    if small.max() <= 20:
        return out
    spots = reflections(small)                                  # they would pass for a small, very sharp "retina"
    h, w = small.shape
    yy, xx = np.ogrid[:h, :w]
    if at is not None:
        px, py = w / 2 + at[0] * h, h / 2 + at[1] * h
        far = np.hypot(xx + 0.5 - px, yy + 0.5 - py) / h
        d = find_disc(small, spots, far < 0.28)
        if not d["found"] or math.hypot(d["cx"] - px, d["cy"] - py) > d["r"]:       # the click decides, whatever is there
            d = {"found": True, "room": False, "cx": px, "cy": py, "r": 0.1 * h, "round": 1.0, "cut": False}
    else:
        d = find_disc(small, spots) if spots.mean() <= 0.5 else {"found": False, "room": False}
        if not d["found"] or d["cut"]:
            # A wall or a lamp outside the hand lens can outshine the print (real picture, 2026-12-29). The lens is held
            # in the middle, so look there alone, with a brightness cut of its own.
            mid = find_disc(small, spots, np.hypot(xx + 0.5 - w / 2, yy + 0.5 - h / 2) / h < 0.4)
            d = mid if mid["found"] else d
            if d["found"] and d["cut"] and d["r"] > 0.3 * h and math.hypot(d["cx"] - w / 2, d["cy"] - h / 2) > 0.45 * h:
                d = {"found": False, "room": True}              # a big bright thing at the side is not worth an arrow
    if not d["found"]:
        out["room"] = d["room"]
        return out
    cx, cy, r = d["cx"], d["cy"], d["r"]
    out.update(found=True, dx=float((cx - w / 2) / h), dy=float((cy - h / 2) / h), r=float(r / h), round=float(d["round"]),
               cut=d["cut"])
    # Fine detail: the middle 70% of the circle at full size. Smoothed a little first: the aiming light is dim, and
    # sensor grain (one-pixel detail) would otherwise drown the vessels' edges (several pixels wide).
    X, Y, R = cx * k, cy * k, r * k
    q = int(0.7 * R)
    x0, x1, y0, y1 = max(0, int(X) - q), min(W, int(X) + q), max(0, int(Y) - q), min(H, int(Y) + q)
    part = y[y0:y1, x0:x1]
    seen = ~(np.asarray(Image.fromarray(spots).resize((W, H), Image.Resampling.NEAREST))[y0:y1, x0:x1])
    if min(part.shape) < 24 or seen.mean() < 0.3:               # mostly reflections: nothing left to judge
        out["found"] = False
        return out
    g = smooth(part)
    lap = 4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]
    yy, xx = np.ogrid[y0 + 5:y1 - 5, x0 + 5:x1 - 5]             # smooth() and the Laplacian lose 4 + 1 pixels a side
    inside = ((xx - X) ** 2 + (yy - Y) ** 2 <= q * q) & seen[5:-5, 5:-5]        # a reflection's hard edge is not detail
    if inside.sum() < 100:
        out["found"] = False
        return out
    level = float(g[1:-1, 1:-1][inside].mean())
    out["level"] = float(np.percentile(part[::4, ::4][seen[::4, ::4]], 90))
    out["glare"] = float((part >= 250).mean())
    out["sharp"] = float(lap[inside].var() / max(level, 1.0) ** 2 * 1e4)
    return out


class Calm:
    """
    Less grain in the shown picture: the running average of up to 12 frames (sensor grain is random, so 12 frames have
    ~3.5x less of it) for as long as nothing moves. It starts again when the picture changes. Focus is still measured on
    the single frames, so the numbers stay comparable while the lens is moved.
    """
    FRAMES = 12

    def __init__(self):
        self.y = self.rgb = self.small = None
        self.n = 0

    def __call__(self, y, rgb):
        # Movement is judged on a 40 x 22 copy, where grain has averaged out already.
        small = np.asarray(Image.fromarray(y).resize((40, 22), Image.Resampling.BOX), dtype=np.float32)
        if self.y is None or self.y.shape != y.shape or np.abs(small - self.small).max() > 6 + 0.06 * self.small.max():
            self.y, self.rgb, self.small, self.n = y.astype(np.float32), rgb.astype(np.float32), small, 1
        else:
            self.n = min(self.FRAMES, self.n + 1)
            for old, new in ((self.y, y), (self.rgb, rgb), (self.small, small)):
                old += (new - old) / self.n
        return (self.y + 0.5).astype(np.uint8), (self.rgb + 0.5).astype(np.uint8)


def visible(rgb, gain):
    """
    The camera's whole picture for looking at, brightened when it is dark (nothing in place yet, light off). Only the
    picture shown: focus is measured on the original. `gain` is the last frame's, followed slowly so it does not flicker.
    """
    want = min(8.0, max(1.0, 200.0 / max(float(np.percentile(rgb[::8, ::8], 99)), 1.0)))
    gain += 0.3 * (want - gain)
    if gain < 1.05:
        return rgb, gain
    return np.minimum(rgb.astype(np.float32) * gain, 255).astype(np.uint8), gain


def only_circle(rgb, m):
    """The picture with everything outside the circle black (nothing moved or enlarged)."""
    h, w = rgb.shape[:2]
    yy, xx = np.ogrid[:h, :w]
    inside = (xx + 0.5 - w / 2 - m["dx"] * h) ** 2 + (yy + 0.5 - h / 2 - m["dy"] * h) ** 2 <= (m["r"] * h) ** 2
    return rgb * inside[..., None].astype(np.uint8)


def zoom_view(y, rgb, m):
    """
    The part of the frame around the circle (16:9, the circle fills 87% of its height), black outside the circle.
    Colour comes from the half-size picture, fine detail from the full-size brightness y.
    Returns (picture, the circle's centre x, y and radius in shares of the new picture's height).
    """
    H, W = y.shape
    cx, cy, R = W / 2 + m["dx"] * H, H / 2 + m["dy"] * H, m["r"] * H
    hh = max(8, int(1.15 * R / 2))                              # half the new height, in half-size pixels
    ww = int(hh * W / H)
    x2, y2 = int(cx / 2) - ww, int(cy / 2) - hh                 # top left corner, in half-size pixels
    box = (x2, y2, x2 + 2 * ww, y2 + 2 * hh)                    # Pillow's crop fills what lies outside with black
    size = (4 * ww, 4 * hh)
    colour = np.asarray(Image.fromarray(rgb).crop(box).resize(size, Image.Resampling.BILINEAR), dtype=np.float32)
    detail = np.asarray(Image.fromarray(y).crop(tuple(2 * v for v in box)), dtype=np.float32) - capture.to_gray(colour)
    px, py = cx - 2 * x2, cy - 2 * y2
    yy, xx = np.ogrid[:size[1], :size[0]]
    out = np.clip(colour + detail[..., None], 0, 255) * ((xx - px) ** 2 + (yy - py) ** 2 <= (1.04 * R) ** 2)[..., None]
    return Image.fromarray(out.astype(np.uint8)), [px / size[1], py / size[1], R / size[1]]


def retina_only(img):
    """The retina cut out of a full photo at full resolution, upright (rig/crop.py), or None if no clear circle."""
    try:
        c = find_circle(img)
    except ValueError:
        return None
    if c["roundness"] < LIMITS["round"] or not 0.01 < c["share_of_frame"] < 0.6:
        return None
    return crop_circle(img, c["center"], c["radius"])


# ---------------------------------------------------------------------------------------------------------
# The coach: a stream of measures -> one instruction
# ---------------------------------------------------------------------------------------------------------

class Coach:
    """update(m, now) -> {"cue", "word", "sub", "focus" 0..1 or None, "score" 0..100, "good", "arrow"}."""

    def __init__(self, limits=None):
        self.lim = dict(LIMITS, **(limits or {}))
        self.reset()

    def reset(self):
        """A new print: forget the best."""
        self.peak, self.low = 0.0, None # sharpest and blurriest seen
        self.passed = False             # gone through the peak and out the other side
        self.best_r = 0.0               # biggest circle seen while sharp
        self.track = deque()            # (time, sharpness, dx, dy, r)
        self.good_since = self.lost_since = None

    def _trend(self, now):
        """How sharpness changed over the last ~0.7 s: +1 rising, -1 falling, 0 neither."""
        new = [p[1] for p in self.track if now - p[0] <= 0.25]
        old = [p[1] for p in self.track if 0.45 <= now - p[0] <= 0.8]
        if not new or not old:
            return 0
        k = np.median(new) / max(np.median(old), 1e-9)
        return 1 if k > 1.06 else -1 if k < 0.94 else 0

    def _moving(self, now):
        pts = [p for p in self.track if now - p[0] <= 0.4]
        if len(pts) < 3:
            return True
        return max(max(p[k] for p in pts) - min(p[k] for p in pts) for k in (2, 3, 4)) > self.lim["steady"]

    def update(self, m, now):
        lim = self.lim
        if not m["found"]:
            self.track.clear()
            self.good_since = None
            self.lost_since = now if self.lost_since is None else self.lost_since
            if now - self.lost_since > 3.0:            # the print was taken out: the next one starts fresh
                since = self.lost_since
                self.reset()
                self.lost_since = since
            return self._say("room" if m["room"] else "search", m)
        self.lost_since = None
        self.track.append((now, m["sharp"], m["dx"], m["dy"], m["r"]))
        while now - self.track[0][0] > 1.0:
            self.track.popleft()
        s = float(np.median([p[1] for p in list(self.track)[-3:]]))          # one odd frame cannot set the best
        # Only a clean circle sets the best: a reflection's hard edge looks "sharp", and so does a cut-off edge.
        clean = m["glare"] <= lim["glare"] and m["r"] >= lim["radius"] and len(self.track) >= 3
        if clean:
            # A quick first sweep misses the very top, so coming back a little sharper than "the best" is normal and
            # does not mean starting over; only a MUCH sharper place does.
            if s > lim["again"] * self.peak:
                self.passed = False
            self.peak = max(self.peak * 0.9995, s)     # fades slowly, so an unreachable best does not stay for ever
            self.low = s if self.low is None else min(self.low, s)
        focus = None
        if self.low is not None and self.peak > lim["range"] * self.low:
            focus = min(1.0, max(0.0, (s - self.low) / (self.peak - self.low)))
            if clean and focus < lim["past"]:
                self.passed = True
        sharp = focus is not None and self.passed and focus >= lim["focus"]
        if sharp and clean:
            self.best_r = max(self.best_r * 0.9995, m["r"])
        offset = math.hypot(m["dx"], m["dy"])
        size = m["r"] / self.best_r if self.best_r else 1.0
        trend = self._trend(now)
        if m["r"] < lim["radius"]:
            cue = "small"
        elif offset > lim["offset"]:
            cue = "centre"
        elif m["cut"] or m["round"] < lim["round"]:
            cue = "shape"
        elif m["glare"] > lim["glare"]:
            cue = "glare"
        elif not sharp or trend > 0:                   # still rising: do not stop here
            cue = "better" if trend > 0 else "worse" if trend < 0 else "back" if self.passed else "start"
        elif size < lim["size"]:
            cue = "size"
        elif self._moving(now):
            cue = "still"
        else:
            cue = "good"
        if cue == "good":
            self.good_since = now if self.good_since is None else self.good_since
            if now - self.good_since < lim["hold_s"]:
                cue = "still"
        else:
            self.good_since = None
        return self._say(cue, m, focus, size, offset)

    def _say(self, cue, m, focus=None, size=0.0, offset=1.0):
        # One number for the beeps and the bar: focus counts most. Below 100 until the best point has been passed.
        score = 0.0
        if focus is not None:
            score = 100 * (0.7 * (focus if self.passed else min(focus, 0.6)) + 0.1 * min(1.0, size)
                           + 0.1 * max(0.0, 1 - max(0.0, offset - self.lim["offset"]) / 0.3)
                           + 0.1 * (m["glare"] <= self.lim["glare"]))
        word, sub = WORDS[cue]
        return {"cue": cue, "word": word, "sub": sub, "focus": focus, "passed": self.passed,
                "score": round(100.0 if cue == "good" else min(99.0, score)), "good": cue == "good",
                "arrow": [-m["dx"], -m["dy"]] if cue == "centre" else None}


# ---------------------------------------------------------------------------------------------------------
# The session: camera + light + coach + the buttons
# ---------------------------------------------------------------------------------------------------------

MAX_AIM_LEVEL = 0.25      # the brightest live light --aim-light allows (it was the project's default until 2026-12-08)


def aim_level(text):
    """--aim-light's value: above 0 and at most MAX_AIM_LEVEL. Refused, not trimmed, so nobody is misled."""
    value = float(text)
    if not 0 < value <= MAX_AIM_LEVEL:         # also refuses "nan"
        raise argparse.ArgumentTypeError(f"must be above 0 and at most {MAX_AIM_LEVEL}")
    return value


STEP_D = 0.25             # one press of Focus nearer / farther, in dioptres (about 3 mm at 11 cm)
FIND_D = (1.0, 15.0)      # where Find focus looks: 1 m to 7 cm. Also far beyond the hand lens: with a print nearer to it
                          # than its focal length (5 cm for 20 D) the lens is a magnifier and the image lies far behind it


class OutsideLight:
    """
    --flashlight: stands in for SafeLights when somebody holds a lamp beside the camera. It never opens the LED's pin, so
    the rig's own light cannot come on; "on" and "off" are only answers for the code that asks. Model eye only: nothing
    here can time, limit or count the lamp's light.
    """
    outside = True

    def set_subject(self, subject, budgeted=True):
        pass

    def only(self, which):
        pass

    def dim(self, level):
        return True

    def close(self):
        pass


class Session:
    """
    Everything that touches the camera or the light happens in step(), on ONE thread. The web page only puts button
    presses into a queue and reads the newest picture and state.
    """

    def __init__(self, cam, lights, out, name="print", camera_cm=11.0, idle_min=5.0, level=capture.AIM_LIGHT,
                 clock=time.monotonic, crop=False):
        self.cam, self.lights, self.out, self.name = cam, lights, out, name
        self.level, self.idle_s, self.clock = level, 60 * idle_min, clock
        self.settings = os.path.join(out, "rig_settings.json")
        self.coach, self.keys, self.lock = Coach(), queue.Queue(), threading.Lock()
        self.auto, self.auto_done, self.note = False, False, ""
        self.lit_at, self.pressed_at = None, clock()
        self.zoom, self.zoomed, self.placed_at = crop, False, None      # asked for / on now / circle in place since
        self.crop, self.find_due = crop, crop      # --crop: zoom wherever the print is, and Find focus once by itself
        self.at = None                             # where the print was clicked on the page, (dx, dy)
        self.seen_at = None                        # a circle, anywhere in the picture, since
        self.outside = getattr(lights, "outside", False)               # a lamp we cannot switch
        self.locked = False                        # exposure and colour measured for the photos
        self.ev, self.n, self.last_photo = 0.0, 0, None
        self.calm = Calm()
        self.view, self.gain = None, 1.0           # the picture shown now (also for the small screen), its brightening
        self.jpeg, self.state = b"", dict(cue="search", word="Starting", sub="", focus=None, score=0, good=False)
        rng = cam.lens_range()
        self.lens = 100.0 / camera_cm              # dioptres = 1 / metres
        if rng is not None:
            self.lens = min(max(self.lens, rng[0]), rng[1])
        else:
            self.note = "This camera cannot change its focus: move the lens or the camera instead"
        os.makedirs(out, exist_ok=True)
        self._aim()

    # ---- light and camera -----------------------------------------------------------------------------------
    def _aim(self):
        """Dim light on, automatic exposure on, camera focus held."""
        self.lights.set_subject("model eye (calibration)", budgeted=False)
        self.cam.set({"AfMode": "manual", "LensPosition": self.lens, "AeEnable": True, "AwbEnable": True,
                      "ExposureValue": self.ev, "FrameDurationLimits": capture.AIM_FRAME_LIMITS_US}, settle=False)
        self.lit_at = self.clock() if self.lights.dim(self.level) else None

    def _dark(self, why=""):
        self.lights.only(None)
        self.lit_at, self.note = None, why or self.note

    def _expose(self, m):
        """Automatic exposure averages the whole picture, which is mostly black, so it tends to burn out the circle:
        nudge its target (ExposureValue, in stops) until the circle itself is well lit."""
        if self.n % 10:
            return
        if not m["found"]:                              # back towards normal, or a circle lost once stays too dark to find
            ev = self.ev - math.copysign(min(0.5, abs(self.ev)), self.ev)
        else:
            ev = self.ev - 0.5 if m["level"] > 225 else self.ev + 0.5 if m["level"] < 80 else self.ev
        ev = min(2.0, max(-4.0, ev))
        if ev != self.ev:
            self.ev = ev
            self.cam.set({"ExposureValue": ev}, settle=False)

    # ---- the buttons ----------------------------------------------------------------------------------------
    def press(self, key):
        self.keys.put(key)

    def _busy(self, what):
        with self.lock:
            word, sub = WORDS["busy"]
            self.state = dict(self.state, cue="busy", word=word, sub=what, good=False, arrow=None)

    def _do(self, key):
        self.pressed_at = self.clock()
        if key == "light" and self.outside:
            self.note = "Your own lamp lights the eye (--flashlight): the rig's LED stays off"
        elif key == "light":
            self._dark() if self.lit_at is not None else self._aim()
        elif isinstance(key, tuple):               # a click on the live picture: the print is here
            if not self.zoomed:                    # (a zoomed picture's places are not the camera's)
                self.at, self.find_due = key, False
                self.coach.reset()
                self.tune(wide=True)
        elif key == "reset":
            self.at = None
            self.find_due = self.crop
            self.coach.reset()
            self.auto_done, self.note = False, "Started over"
        elif key == "auto":
            self.auto, self.auto_done = not self.auto, False
        elif key == "zoom":
            self.zoom = not self.zoom
        elif key == "photo":
            self.photo()
        elif key == "tune":
            self.tune()
        elif key == "find":
            self.tune(wide=True)
        elif key in ("nearer", "farther"):
            self.nudge(STEP_D if key == "nearer" else -STEP_D)

    def nudge(self, dioptres):
        """One step of the camera's own focus, by hand."""
        rng = self.cam.lens_range()
        if rng is None:
            self.note = "This camera cannot change its focus: move the lens or the camera instead"
            return
        self.lens = min(max(round(self.lens + dioptres, 3), max(rng[0], 1.0)), rng[1])      # 1 dioptre = 1 m: far enough
        self.locked = False                             # the photo's settings belong to one focus position
        self.cam.set({"AfMode": "manual", "LensPosition": self.lens}, settle=False)
        self.coach.reset()                              # sharpness has a new best now
        self.note = self._looks_at() + (" (as near as it goes)" if self.lens == rng[1] else "")

    def _looks_at(self):
        return f"Camera now looks at {100 / self.lens:.1f} cm (to start there next time: --camera-cm {100 / self.lens:.1f})"

    def photo(self):
        """Lock the settings (first time: measured under the photo's own light), then one full-size photo."""
        self._busy("Taking the photo")
        if self.outside:                                # a lamp held by hand is never twice in the same place
            self.locked = False
        try:
            self.cam.set({"FrameDurationLimits": capture.STILL_FRAME_LIMITS_US}, settle=False)
            s = capture.load_settings(self.settings) if self.locked else {}
            s.update(lens_position=self.lens, focus_light="white")
            capture.save_settings(self.settings, s)
            if not self.locked:
                capture.do_settings(self.cam, self.lights, self.settings)
                self.locked = True
            i = 1
            while os.path.exists(os.path.join(self.out, f"{self.name}_{i:02d}.png")):
                i += 1
            path = capture.do_shoot(self.cam, self.lights, self.settings, self.out, f"{self.name}_{i:02d}",
                                    subject=self.name)[0]
            with Image.open(path) as img:
                shown = img.convert("RGB")
            self.note = f"Saved {path}. No clear circle in it, so no retina-only copy"
            cut = retina_only(shown)
            if cut is not None:
                # its own folder: rig/crop.py and pi_screen.py read every picture in `out` as a whole frame
                os.makedirs(os.path.join(self.out, "retina"), exist_ok=True)
                small = os.path.join(self.out, "retina", os.path.basename(path))
                cut.save(small, compress_level=1)
                shown, self.note = cut, f"Saved the retina: {small} (whole picture: {path})"
            buf = io.BytesIO()
            shown.thumbnail((1152, 1152))
            shown.save(buf, "JPEG", quality=88)
            self.last_photo = buf.getvalue()
        except light_safety.LightRefused as e:
            self.note = f"No photo. LIGHT SAFETY: {e}"
        finally:
            self._aim()

    def tune(self, wide=False):
        """
        The camera's own focus searches 0.6 dioptres to each side and keeps the sharpest (the lens stays still).
        wide: first every half dioptre over FIND_D, for when nothing is sharp because the distances are off.
        """
        rng = self.cam.lens_range()
        if self.lit_at is None or rng is None:
            self.note = "Fine-tune needs the light on and a camera that can focus"
            return
        self._busy("Trying every camera focus: about 30 seconds. Hold everything still" if wide else
                   "Fine-tuning the camera's focus: about 5 seconds")
        self._aim()                                     # a fresh light period: the search must not be cut half-way
        old, best = self.lens, []

        def search(places):
            for p in places:
                if not rng[0] <= p <= rng[1]:
                    continue
                self.cam.set({"AfMode": "manual", "LensPosition": p})             # waits until it is in effect
                m = measure(self.cam.preview_pair()[0], self.at)
                if m["found"] and m["r"] >= FIND_R and m["round"] >= LIMITS["round"] and m["glare"] < 0.5:
                    best.append((m["sharp"], p))
        try:
            if wide:
                search(np.arange(FIND_D[0], FIND_D[1] + 0.01, 0.5).tolist())
            centre = max(best)[1] if best else old
            if best or not wide:
                search([round(centre + 0.15 * k, 3) for k in range(-4, 5)])
        finally:
            self.lens = max(best)[1] if best else old
            self.locked = False                         # the photo's settings belong to one focus position
            self._aim()
        self.coach.reset()                              # sharpness has a new best now: sweep once more
        self.note = self._looks_at() + ("" if wide else ". Sweep the lens through once more") if best else \
            "Found no lit, round retina to focus on (reflections do not count): camera focus unchanged"

    def _show(self, view, state):
        """Hand the picture and the state to the page (JPEG) and to the small screen (self.view)."""
        buf = io.BytesIO()
        view.save(buf, "JPEG", quality=75)
        with self.lock:
            self.view, self.jpeg, self.state = view, buf.getvalue(), state

    # ---- one frame ------------------------------------------------------------------------------------------
    def step(self):
        while not self.keys.empty():
            self._do(self.keys.get())
        now = self.clock()
        if self.lit_at is not None and not self.outside and now - self.pressed_at > self.idle_s:
            self._dark(f"Light switched off after {self.idle_s / 60:.0f} minutes without a button press")
        if self.lit_at is None:                         # light off (or refused): still show what the camera sees
            shown, self.gain = visible(self.cam.preview_pair()[1], self.gain)
            self.n += 1
            word, sub = WORDS["off"]
            self._show(Image.fromarray(shown), dict(self.state, cue="off", word=word, sub=sub, focus=None, score=0,
                       good=False, arrow=None, circle=None, zoomed=False, auto=self.auto, light=False, note=self.note, n=self.n))
            return self.state
        if now - self.lit_at > RENEW_S:                 # below the watchdog's 60 s: a hung program still goes dark
            self.lit_at = now if self.lights.dim(self.level) else None
        y, rgb = self.cam.preview_pair()
        m = measure(y, self.at)
        y, rgb = self.calm(y, rgb)                      # from here on only for showing
        self.n += 1
        self._expose(m)
        s = self.coach.update(m, self.clock())
        if self.auto and not s["good"] and s["cue"] in ("search", "room"):
            self.auto_done = False                      # the print was taken out: ready for the next one
        # Zoom once the circle has sat near the middle for half a second. Zoomed out again when it is lost or drifts well
        # away (twice the limit, so the view does not flip back and forth), to show where it went.
        far = math.hypot(m["dx"], m["dy"])
        seen = m["found"] and m["r"] >= FIND_R
        placed = seen and (self.crop or far <= LIMITS["offset"] * (2 if self.zoomed else 1))
        # Only the retina is shown as soon as one has been there for half a second; without one, everything is.
        self.seen_at = (now if self.seen_at is None else self.seen_at) if seen else None
        if self.find_due and seen and now - self.seen_at >= 1.5:        # a print has settled in view: focus on it, once
            self.find_due = False
            self.keys.put("find")
        cut = self.zoom and seen and now - self.seen_at >= 0.5
        self.placed_at = (now if self.placed_at is None else self.placed_at) if placed else None
        self.zoomed = self.zoom and placed and now - self.placed_at >= 0.5
        circle = [0.5 * W_H + m["dx"], 0.5 + m["dy"], m["r"]] if m["found"] else None
        if self.zoomed:
            view, circle = zoom_view(y, rgb, m)
            shown, self.gain = visible(np.asarray(view), self.gain)
            view = Image.fromarray(shown)
        else:
            shown, self.gain = visible(rgb, self.gain)
            if cut:                                     # off-centre: left where it is, so you see where to move it
                shown = only_circle(shown, m)
            view = Image.fromarray(shown)
        s.update(auto=self.auto, light=True, note=self.note, n=self.n, photo=self.last_photo is not None,
                 circle=circle, zoom=self.zoom, zoomed=self.zoomed)
        self._show(view, s)
        if self.auto and s["good"] and not self.auto_done:
            self.auto_done = True
            self.photo()
        return s


W_H = LIVE[0] / LIVE[1]
KEYS = ("photo", "auto", "tune", "find", "nearer", "farther", "reset", "light", "zoom")      # the page's buttons


# ---------------------------------------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------------------------------------

PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Live focus</title><style>
*{box-sizing:border-box}body{margin:0;background:#0e1114;color:#eef1f4;font:17px/1.4 system-ui,sans-serif}
main{max-width:min(1000px,max(420px,calc((100vh - 230px)*16/9)));margin:auto;padding:12px}#say{border-radius:10px;padding:12px 18px;background:#262c33}
#say.good{background:#0f7a43}#say.warn{background:#7a4a0f}#word{font-size:clamp(26px,5vw,44px);font-weight:700;line-height:1.15}
#view{position:relative;margin:10px 0;background:#000;border-radius:10px;overflow:hidden;aspect-ratio:16/9}
#view img,#view svg{position:absolute;inset:0;width:100%;height:100%}
#bar{height:22px;border-radius:6px;background:#262c33;overflow:hidden}#fill{height:100%;width:0;background:#5aa9e6}
.good~#row #fill{background:#22b566}#row{display:flex;gap:12px;align-items:center}#row #bar{flex:1}
#buttons{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}
button{font:inherit;padding:11px 15px;border:0;border-radius:8px;background:#39424c;color:inherit;cursor:pointer}
button.main{background:#1f6fb2}button[aria-pressed=true]{background:#0f7a43}button:focus-visible{outline:3px solid #9cd0ff}
#note{color:#b6c0ca;min-height:1.4em;overflow-wrap:anywhere}#shot{max-width:100%;border-radius:10px;margin-top:10px}
</style><main><div id=say role=status><div id=word>Connecting</div><div id=sub></div></div>
<div id=view><img id=pic alt="Live camera picture"><svg id=svg viewBox="0 0 1.7778 1" aria-hidden=true>
<circle id=mid cx=.8889 cy=.5 r=.03 fill=none stroke=#fff stroke-width=.004 opacity=.6 />
<circle id=c fill=none stroke=#fff stroke-width=.006 /><line id=a stroke=#ffb347 stroke-width=.02 stroke-linecap=round marker-end="url(#h)" />
<defs><marker id=h viewBox="0 0 10 10" refX=6 refY=5 markerWidth=4 markerHeight=4 orient=auto><path d="M0 0 10 5 0 10z" fill=#ffb347 /></marker></defs></svg></div>
<div>Wrong thing circled? Click the print in the picture. Start over forgets the click.</div>
<div id=row><b>Focus</b><div id=bar><div id=fill></div></div><span id=num></span></div>
<div id=buttons><button class=main data-k=photo>Take photo</button><button id=auto data-k=auto aria-pressed=false>Take it for me</button>
<button id=zoom data-k=zoom aria-pressed=false>Only the retina</button>
<button id=sound aria-pressed=false>Sound</button><button data-k=find>Find focus</button><button data-k=nearer>Focus nearer</button><button data-k=farther>Focus farther</button>
<button data-k=tune>Fine-tune camera</button><button data-k=reset>Start over</button>
<button id=light data-k=light>Light on/off</button></div><div id=note></div><img id=shot hidden alt="Last photo"></main><script>
const $=i=>document.getElementById(i);let S={},ac=null,lastNote='',seen=-1,beepAt=0;
document.querySelectorAll('[data-k]').forEach(b=>b.onclick=()=>fetch('do/'+b.dataset.k,{method:'POST',headers:{'X-Rig':'1'}}));
$('view').onclick=e=>{if(S.zoomed)return;const b=$('view').getBoundingClientRect();fetch('do/at/'+((e.clientX-b.left)/b.width).toFixed(4)+'/'+((e.clientY-b.top)/b.height).toFixed(4),{method:'POST',headers:{'X-Rig':'1'}})};
$('sound').onclick=()=>{ac=ac?(ac.close(),null):new AudioContext();$('sound').setAttribute('aria-pressed',!!ac)};
function beep(f,d){const o=ac.createOscillator(),g=ac.createGain();o.frequency.value=f;g.gain.value=.12;o.connect(g).connect(ac.destination);o.start();o.stop(ac.currentTime+d)}
setInterval(()=>{if(!ac||!S.light||!S.focus||S.cue=='busy')return;const n=performance.now();
 if(n<beepAt)return;if(S.good){beep(1320,.22);beepAt=n+260}else{const p=S.score/100;beep(330+500*p*p,.05);beepAt=n+900-760*p}},30);
async function tick(){try{S=await(await fetch('state',{cache:'no-store'})).json();
 $('word').textContent=S.word;$('sub').textContent=S.sub;
 $('say').className=S.good?'good':['glare','shape','room','off'].includes(S.cue)?'warn':'';
 const f=S.focus==null||!S.passed?0:Math.round(100*S.focus);$('fill').style.width=f+'%';$('fill').style.background=S.good?'#22b566':'';
 $('num').textContent=S.passed&&S.focus!=null?f+'%':'sweep through once';
 const c=S.circle,C=$('c'),A=$('a');C.style.display=c?'':'none';A.style.display=S.arrow&&c?'':'none';
 if(c){C.setAttribute('cx',c[0]);C.setAttribute('cy',c[1]);C.setAttribute('r',c[2]);C.setAttribute('stroke',S.good?'#22e07a':'#fff');
  if(S.arrow){const L=Math.hypot(...S.arrow)||1,k=Math.min(L,.25)/L;A.setAttribute('x1',c[0]);A.setAttribute('y1',c[1]);A.setAttribute('x2',c[0]+S.arrow[0]*k);A.setAttribute('y2',c[1]+S.arrow[1]*k)}}
 $('zoom').setAttribute('aria-pressed',!!S.zoom);$('mid').style.display=S.zoomed?'none':'';$('auto').setAttribute('aria-pressed',!!S.auto);$('light').textContent=S.light?'Light off':'Light on';
 if(S.note!=lastNote){lastNote=S.note;$('note').textContent=S.note;if(S.photo){$('shot').src='photo.jpg?'+Date.now();$('shot').hidden=false}}
 if(S.n!=seen){seen=S.n;const im=new Image();im.onload=()=>{$('pic').src=im.src};im.src='frame.jpg?'+S.n}
}catch(e){S={};$('word').textContent='Lost the Pi';$('sub').textContent='Is the program still running?';$('say').className='warn'}
setTimeout(tick,70)}tick()</script>"""


def lcd_picture(view, s):
    """The rig's small screen (320 x 240): the camera's picture (16:9) on top, the instruction and focus below."""
    from PIL import ImageDraw
    from aetheris import theme
    img = Image.new("RGB", (320, 240), (14, 17, 20))
    img.paste(view.convert("RGB").resize((320, 180), Image.Resampling.BILINEAR), (0, 0))
    d = ImageDraw.Draw(img)
    c = s.get("circle")
    if c:
        x, y, r = (180 * v for v in c)
        d.ellipse((x - r, y - r, x + r, y + r), outline=(34, 224, 122) if s["good"] else (255, 255, 255), width=2)
    d.rectangle((0, 180, 320, 240), fill=(15, 122, 67) if s["good"] else (38, 44, 51))
    size = 13                                              # theme.font draws for a screen twice this size
    while size > 7 and d.textlength(s["word"], font=theme.font(size)) > 304:
        size -= 1
    d.text((8, 184), s["word"], font=theme.font(size), fill=(238, 241, 244))
    if s["focus"] is not None and s.get("passed"):
        d.rectangle((8, 220, 312, 232), fill=(14, 17, 20))
        d.rectangle((8, 220, 8 + round(304 * s["focus"]), 232), fill=(90, 169, 230))
    return img


def open_lcd(args):
    """--show: the rig's 2-inch screen (rig/aetheris/displays.py). Returns (the screen or None, a message)."""
    if not os.path.exists("/dev/spidev0.0"):
        return None, ("Small screen: SPI is off. If the rig has the 2-inch screen: sudo raspi-config nonint do_spi 0, "
                      "then sudo reboot.")
    try:
        from aetheris import displays
        return displays.ST7789Display(speed_hz=args.lcd_mhz * 1e6, rotate=args.lcd_rotate, invert=not args.lcd_no_invert,
                                      bgr=args.lcd_bgr), ("Showing the live picture on the small screen. If it stays "
                                                          "dark: python rig/device_test.py screen")
    except Exception as e:                                  # a missing package or a pin in use must not stop the camera
        return None, (f"Small screen did not start: {type(e).__name__}: {e}. If the device's own screen program is "
                      "running: sudo systemctl stop aetheris-ui")


def screen_env(env, run_dir, x_dir="/tmp/.X11-unix"):
    """
    The environment a window needs to appear on this computer's own screen, or None if no desktop is running.
    A terminal on the desktop has it already. Over SSH it is missing, so the desktop's own socket is looked up:
    Wayland (Raspberry Pi OS today: <run_dir>/wayland-0) first, then X11 (/tmp/.X11-unix/X0 = display :0).
    """
    env = dict(env)
    # over SSH with X forwarding DISPLAY points at the laptop ("localhost:10.0"), not at the Pi's screen
    if env.get("WAYLAND_DISPLAY") or env.get("DISPLAY", "").startswith(":"):
        return env
    for folder, start, key, value in ((run_dir, "wayland-", "WAYLAND_DISPLAY", "{}"), (x_dir, "X", "DISPLAY", ":{}")):
        names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        for n in names:
            number = n[len(start):]
            if n.startswith(start) and number.isdigit():             # not wayland-0.lock
                env.pop("DISPLAY", None)
                env[key] = value.format(n if key == "WAYLAND_DISPLAY" else number)
                env["XDG_RUNTIME_DIR"] = run_dir
                return env
    return None


def show_on_screen(url):
    """--show: the page in its own window on this computer's screen. Returns (the browser's process or None, a message)."""
    if sys.platform.startswith("linux"):
        env = screen_env(os.environ, f"/run/user/{os.getuid()}")
        if env is None:
            return None, "Monitor: no desktop is running on this Pi, so no window there."
        browser = shutil.which("chromium") or shutil.which("chromium-browser")
        if browser:
            try:
                return subprocess.Popen(
                    [browser, f"--app={url}", "--start-maximized", "--password-store=basic", "--ozone-platform-hint=auto"],
                    env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True), "Opening the live picture on this computer's screen."
            except OSError as e:
                return None, f"--show: the browser did not start ({e})."
        os.environ.update(env)
    import webbrowser                                       # any other computer: its usual browser
    ok = webbrowser.open(url)
    return None, "Opening the live picture in the browser." if ok else "--show: no browser found on this computer."


def serve(session, port, host=""):
    """The page's little web server (Python's own), on its own thread. Returns the server."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def _send(self, body, kind, code=200):
            try:
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass                                            # the browser went away

        def do_GET(self):
            path = self.path.split("?")[0]
            with session.lock:
                jpeg, state, photo = session.jpeg, json.dumps(session.state), session.last_photo
            if path == "/":
                self._send(PAGE.encode(), "text/html; charset=utf-8")
            elif path == "/state":
                self._send(state.encode(), "application/json")
            elif path == "/frame.jpg" and jpeg:
                self._send(jpeg, "image/jpeg")
            elif path == "/photo.jpg" and photo:
                self._send(photo, "image/jpeg")
            else:
                self._send(b"not found", "text/plain", 404)

        def do_POST(self):
            key = self.path[len("/do/"):] if self.path.startswith("/do/") else ""
            # The extra header keeps other websites open in the same browser from pressing these buttons.
            if self.headers.get("X-Rig") == "1" and key.startswith("at/"):              # a click: at/<x>/<y>, 0..1
                try:
                    x, y = (float(v) for v in key[3:].split("/"))
                except ValueError:
                    x = y = -1.0
                if 0 <= x <= 1 and 0 <= y <= 1:
                    session.press(((x - 0.5) * W_H, y - 0.5))
                    self._send(b"ok", "text/plain")
                    return
            if self.headers.get("X-Rig") != "1" or key not in KEYS:
                self._send(b"no", "text/plain", 403)
                return
            session.press(key)
            self._send(b"ok", "text/plain")

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# ---------------------------------------------------------------------------------------------------------
# A pretend camera with a pretend hand
# ---------------------------------------------------------------------------------------------------------

class PretendRig:
    """
    A cartoon retina in a dark frame. `z` = how far the lens is from the sharp place (mm; blur grows with |z|), `x` =
    sideways shift (share of the height). hand(seconds) -> (z, x) moves them for `--fake`: slowly through focus and back.
    """

    def __init__(self, hand=None, noise=2.0, best=100 / 11.0):
        from aetheris import engines
        self.disc = np.asarray(engines.demo_photo("refer", size=360).convert("RGB"), dtype=np.float32)
        self.hand, self.noise, self.best = hand, noise, best
        self.z, self.x, self.gain, self.glare, self.room = 0.0, 0.0, 1.0, False, False
        self.rim = False                       # the hand lens's lit rim and three reflections, as on the real rig
        self.print_in, self.lens, self.t0 = True, best, time.monotonic()
        self.rng = np.random.default_rng(0)
        self.last = {}

    def set(self, controls, settle=True):
        self.lens = controls.get("LensPosition", self.lens)
        self.last.update(controls)

    def lens_range(self):
        return (0.0, 15.0)

    def metadata(self):
        return {"ExposureTime": 8000, "AnalogueGain": 1.5, "ColourGains": (2.0, 1.6), "LensPosition": self.lens}

    def _scene(self):
        w, h = LIVE
        a = np.full((h, w, 3), 150.0 if self.room else 4.0, np.float32)
        if self.print_in:
            defocus = float(abs(self.z + 12.0 * (self.lens - self.best)))          # 1 dioptre at 11 cm is ~12 mm
            img = Image.fromarray(np.clip(self.disc * self.gain, 0, 255).astype(np.uint8))
            d = np.asarray(img.filter(ImageFilter.GaussianBlur(0.35 * defocus)), dtype=np.float32)
            x0, y0 = int(w / 2 - 180 + self.x * h), h // 2 - 180
            a[y0:y0 + 360, x0:x0 + 360] = np.maximum(a[y0:y0 + 360, x0:x0 + 360], d)
            if self.glare:
                a[h // 2 - 20:h // 2 + 20, w // 2 - 20:w // 2 + 20] = 255
        if self.rim:
            yy, xx = np.ogrid[:h, :w]
            d = np.hypot(xx - w / 2, yy - h / 2)
            a[(np.abs(d - 280) < 9) & (xx < w / 2 + 60)] = 170
            for cx, cy, r in ((610, 350, 22), (600, 510, 30), (690, 545, 15)):
                a = np.maximum(a, np.clip(255 * (1.6 - np.hypot(xx - cx, yy - cy) / r), 0, 255)[..., None])
        return np.clip(a + self.rng.normal(0, self.noise, a.shape[:2])[..., None], 0, 255).astype(np.uint8)

    def preview_pair(self):
        if self.hand:
            time.sleep(1 / 14)
            self.z, self.x = self.hand(time.monotonic() - self.t0)
        rgb = self._scene()
        return np.asarray(Image.fromarray(rgb).convert("L")), rgb[::2, ::2]

    def image(self):
        return Image.fromarray(self._scene()), self.metadata()

    def close(self):
        pass


def pretend_hand(t):
    """Sideways into place, through focus and out, then back, and rest there a while; again every 24 s."""
    t %= 24
    x = 0.3 * max(0.0, 1 - t / 3)
    z = -30 + 6 * (t - 3) if 3 < t < 11 else 18 - 6 * (t - 11) if 11 <= t < 14 else 0.0 if t >= 14 else -30.0
    return z, x


# ---------------------------------------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------------------------------------

def _checks():
    import contextlib
    import tempfile
    import urllib.error
    import urllib.request
    res = {}

    def at(**kw):
        rig = PretendRig()
        for k, v in kw.items():
            setattr(rig, k, v)
        return measure(rig.preview_pair()[0])

    sharp, spots = [[at(z=z, rim=rim)["sharp"] for z in (0.0, 5.0, 12.0)] for rim in (False, True)]
    res["reflections: never taken for the retina, and they hardly change the focus number of a real one"] = (
        not at(print_in=False, rim=True)["found"] and all(abs(b / a - 1) < 0.25 for a, b in zip(sharp, spots))
        and abs(at(rim=True)["r"] - 0.235) < 0.02)
    rig = PretendRig()
    rig.print_in, rig.rim = False, True
    lamp = rig.preview_pair()[0].copy()
    lamp[600:, 480:760] = 255                                   # a big white patch running out at the bottom
    res["a white patch at the picture's edge is not a retina"] = not measure(lamp)["found"]
    yy, xx = np.ogrid[:LIVE[1], :LIVE[0]]
    m = measure(np.where(np.hypot(xx - 640, yy - 360) < 75, 120, 4).astype(np.uint8))
    res["a small lit print is found, and big enough for Find focus"] = m["found"] and FIND_R <= m["r"] < LIMITS["radius"]
    grain = np.random.default_rng(1)
    calm, seen = Calm(), []
    for k in range(30):
        x = 100 if k < 20 else 200                              # still for 20 frames, then the picture jumps
        a = np.full((720, 1280), 20.0)
        a[200:500, x:x + 300] = 120
        a = np.clip(a + grain.normal(0, 12, a.shape), 0, 255).astype(np.uint8)
        seen.append(calm(a, np.repeat(a[::2, ::2, None], 3, 2))[0].astype(float))
    res["a still picture loses most of its grain, a moving one is not smeared"] = (
        seen[19][250:450, 150:350].std() < 0.4 * seen[0][250:450, 150:350].std()
        and abs(seen[20][250:450, 110:190].mean() - 20) < 3)
    wall = np.full((720, 1280), 4, np.uint8)                    # a plain bright wall at one side, a print in the lens
    wall[:, 880:] = 200
    wall[np.hypot(xx - 700, yy - 410) < 75] = 170
    m, c = measure(wall), measure(wall, (0.0, -0.3))
    res["a bright wall beside the lens is not taken for the print, and a click decides"] = (
        m["found"] and abs(m["dx"] - 60 / 720) < 0.02 and abs(m["dy"] - 50 / 720) < 0.02
        and c["found"] and c["dx"] == 0 and abs(c["dy"] + 0.3) < 1e-6
        and abs(measure(wall, (0.1, 0.05))["dx"] - 60 / 720) < 0.02)
    m = at(x=0.2)
    res["the circle is found where it is, whatever the focus"] = (
        abs(m["dx"] - 0.2) < 0.02 and abs(m["dy"]) < 0.02 and abs(m["r"] - 0.47 * 360 / 720) < 0.02
        and abs(at(z=15, x=0.2)["dx"] - 0.2) < 0.02)
    sweep = [at(z=z)["sharp"] for z in (0, 3, 6, 12, 20)]
    res["sharpness falls steadily as the lens leaves the sharp place"] = all(a > 1.15 * b for a, b in zip(sweep, sweep[1:4]))
    res["a darker picture does not count as a blurrier one"] = abs(at(gain=0.6, noise=0)["sharp"] / at(noise=0)["sharp"] - 1) < 0.1
    res["no print, a lit room and glare are recognised"] = (not at(print_in=False)["found"] and at(room=True)["room"]
                                                              and at(glare=True)["glare"] > LIMITS["glare"])
    # half-size colour picture = capture.py's own conversion, averaged down (flat colour blocks)
    w, h, stride = 64, 32, 96
    raw = np.zeros((h * 3 // 2, stride), np.uint8)
    raw[:h] = 120
    raw[h:h + h // 4], raw[h + h // 4:] = 90, 170
    y, rgb = split_yuv(raw, w, h)
    res["the live colours match rig/capture.py's"] = (y.shape == (h, w) and np.abs(
        rgb.astype(int) - capture.yuv420_to_rgb(raw, w, h)[::2, ::2].astype(int)).max() <= 1)

    def disc_right(img):
        """Is the brightest spot (the optic disc) in the right half? It is in the cartoon, so upright = left."""
        return np.asarray(img.convert("L").resize((16, 16), Image.Resampling.BOX)).argmax() % 16 >= 8

    rig = PretendRig(noise=0)
    rig.x = 0.05
    y, rgb = rig.preview_pair()
    pic, (px, py, pr) = zoom_view(y, rgb, measure(y))
    a, h = np.asarray(pic).astype(int), pic.height
    yy, xx = np.ogrid[:h, :pic.width]
    away = np.hypot(xx / h - px, yy / h - py)
    res["the zoomed view shows the retina large and nothing around it, off-centre or at the frame's edge too"] = (
        0.4 < pr < 0.47 and abs(px - pic.width / h / 2) < 0.02 and a[away > 1.1 * pr].max() == 0
        and a[away < 0.8 * pr].sum(-1).min() > 60
        and zoom_view(y, rgb, dict(measure(y), dx=0.8, dy=-0.4))[0].size == pic.size)
    cut = retina_only(rig.image()[0])
    rig.print_in = False
    res["the retina-only copy is the circle alone, upright; without a circle there is none"] = (
        cut is not None and abs(cut.width - 338) < 14 and np.asarray(cut.convert("L"))[:20, :20].max() == 0
        and retina_only(rig.image()[0]) is None
        and not disc_right(cut) and disc_right(cut.rotate(180)))

    def run(path, **kw):
        """Feed a list of lens positions at 14 frames/s; returns [(z, state)]."""
        rig, c, out = PretendRig(), Coach(), []
        for k, v in kw.items():
            setattr(rig, k, v)
        for i, z in enumerate(path):
            rig.z = z
            out.append((z, c.update(measure(rig.preview_pair()[0]), i / 14)))
        return out

    there = list(np.linspace(-24, 14, 70))
    back = there + list(np.linspace(14, 0, 28)) + [0.0] * 20
    r = run(back)
    cues = [s["cue"] for _, s in r]
    good = [(i, z) for i, (z, s) in enumerate(r) if s["good"]]
    res["sweeping in: 'getting sharper'; past it: 'getting blurry'; back at the best and still: IN FOCUS"] = (
        "better" in cues[20:42] and "worse" in cues[45:72] and "better" in cues[72:98] and r[-1][1]["good"]
        and r[-1][1]["score"] == 100)
    res["IN FOCUS is said only at the sharp place, and never on the way in"] = (
        bool(good) and min(i for i, _ in good) >= 98 - 8 and max(abs(z) for _, z in good) < 2.0)
    res["never IN FOCUS when resting blurry, or before the best point was passed"] = (
        not any(s["good"] for _, s in run(there + [14.0] * 40)) and not any(s["good"] for _, s in run([0.0] * 60)))
    fast = [-24.0, -18, -12, -7, -2.2, 3.1, 8, 14] + list(np.linspace(14, 0, 20)) + [0.0] * 20
    res["a quick first sweep that jumps over the best point still ends IN FOCUS"] = run(fast)[-1][1]["good"]
    dim = run(back, noise=14, gain=0.55)
    res["dim, grainy pictures (the 5% light): still IN FOCUS at the sharp place only"] = (
        dim[-1][1]["good"] and max(abs(z) for z, s in dim if s["good"]) < 2.0)
    res["glare, off-centre and no print each get their own instruction, never IN FOCUS"] = (
        run(back, glare=True)[-1][1]["cue"] == "glare" and run(back, x=0.3)[-1][1]["cue"] == "centre"
        and run(back, x=0.3)[-1][1]["arrow"][0] < 0 and run(back, print_in=False)[-1][1]["cue"] == "search")
    c = Coach()
    still = {"found": True, "room": False, "dx": 0, "dy": 0, "r": 0.24, "round": 1.0, "cut": False, "glare": 0.0,
             "level": 150, "sharp": 10.0}
    for i in range(100):
        s = c.update(dict(still, sharp=10.0 if i > 25 or i < 10 else 5.0, dx=0.03 * (i % 2) * (i < 60)), i / 14)
        if i == 59:
            shaking = s["cue"]
    res["never IN FOCUS while the circle shakes; IN FOCUS once it is still"] = shaking == "still" and s["good"]

    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        t = [0.0]
        rig = PretendRig()
        lights = light_safety.protect(capture.PrintLights(), hardware=False, log_path=os.path.join(tmp, "light_log.csv"))
        ses = Session(rig, lights, tmp, name="F1", clock=lambda: t[0])
        ses.press("auto")
        for z in back + [0.0] * 10:
            rig.z, t[0] = z, t[0] + 1 / 14
            ses.step()
        shot = os.path.join(tmp, "F1_01.png")
        s = json.load(open(ses.settings))
        res["'Take it for me' takes exactly one photo, with locked settings, and goes back to the dim light"] = (
            os.path.exists(shot) and os.path.exists(os.path.join(tmp, "retina", "F1_01.png")) and not os.path.exists(os.path.join(tmp, "F1_02.png")) and "exposure_us" in s
            and abs(s["lens_position"] - 100 / 11) < 1e-6 and lights.state == "white 5%" and ses.last_photo is not None)
        for _ in range(12):                                     # a print's light budget is ~7 photos
            ses.photo()
        res["photos stop when the print's light budget is used, and the note says so"] = (
            "LIGHT SAFETY" in ses.note and not os.path.exists(os.path.join(tmp, "F1_12.png")))
        rig.z = 5.0                                             # hand slightly off: the camera can make up for it
        ses.tune()
        # 0.15 dioptre steps are 1.8 mm here; blur below ~1 mm of defocus cannot be told apart
        res["Fine-tune camera moves its focus to where the lens put the picture"] = (
            abs(rig.z + 12 * (ses.lens - rig.best)) < 2.0 and abs(ses.lens - rig.best) > 0.2)
        n = len([x for x in lights.history if x == "white 5%"])
        t[0] += 50
        ses.step()
        renewed = len([x for x in lights.history if x == "white 5%"]) == n + 1
        t[0] += 301
        ses.step()
        res["the light is renewed while in use and goes off after 5 minutes without a press"] = (
            renewed and lights.state is None and ses.state["cue"] == "off")
        ses.press("light")
        ses.step()
        server = serve(ses, 0, "127.0.0.1")
        base = f"http://127.0.0.1:{server.server_address[1]}/"
        get = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        ok = b"Live focus" in get(base).read() and "word" in json.load(get(base + "state"))
        ok = ok and Image.open(io.BytesIO(get(base + "frame.jpg").read())).size [0] >= 600
        for k in KEYS:
            get(urllib.request.Request(base + "do/" + k, method="POST", headers={"X-Rig": "1"}))
            ok = ok and f"data-k={k}>" in PAGE.replace(" aria-pressed=false", "").replace(" aria-pressed=true", "")
        try:
            get(urllib.request.Request(base + "do/photo", method="POST"))
            ok = False
        except urllib.error.HTTPError as e:
            ok = ok and e.code == 403
        res["the page, the picture and the buttons work; another website cannot press them"] = ok and ses.keys.qsize() == len(KEYS)
        server.shutdown()
        server.server_close()
        lights.close()

    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        lights = capture.open_lights(True, capture.WHITE_PIN, None, None, os.path.join(tmp, "l.csv"))
        dark = np.full((LIVE[1], LIVE[0]), 24, np.uint8)        # nothing in place, almost black, a faint shape in it
        dark[200:400, 300:700] = 30

        class Dark:
            def lens_range(self): return None
            def set(self, *a, **k): pass
            def preview_pair(self): return dark, np.repeat(dark[::2, ::2, None], 3, 2)
        ses = Session(Dark(), lights, tmp)
        ses.ev = -4.0
        for _ in range(100):
            s = ses.step()
        on = np.asarray(ses.view).max()
        ses.press("light")
        n, s = ses.n, ses.step()
        lcd = np.asarray(lcd_picture(ses.view, s))
        a = only_circle(np.full((360, 640, 3), 90, np.uint8), {"dx": 0.3, "dy": 0.0, "r": 0.2})
        res["a retina off to one side: shown where it is, everything around it black"] = (
            (a[180, 320 + 108] == 90).all() and (a[180, 100] == 0).all() and (a[20, 428] == 0).all()
            and abs((a[..., 0] > 0).sum() / (math.pi * 72 ** 2) - 1) < 0.02)
        res["the camera's picture is always shown: nothing in focus, almost dark, or the light off (page and small screen)"] = (
            on > 150 and ses.ev == 0 and s["cue"] == "off" and s["n"] == n + 1 and np.asarray(ses.view).max() > 150
            and lcd.shape == (240, 320, 3) and lcd[:180].max() > 150)
        lights.close()

    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        lights = capture.open_lights(True, capture.WHITE_PIN, None, None, os.path.join(tmp, "l.csv"))
        ses = Session(Dark(), lights, tmp, level=aim_level("0.25"))
        lit = lights.state == "white 25%"
        lights.close()

    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        rig = PretendRig(best=100 / 8.3)                        # everything 8 inches apart: the image floats too near
        ses = Session(rig, OutsideLight(), tmp)
        ses.press("find")
        ses.step()
        found = abs(ses.lens - rig.best) < 0.12 and "8." in ses.note
        ses.press("nearer"), ses.press("nearer"), ses.press("farther")
        before = ses.lens
        ses.step()
        for _ in range(12):
            ses.step()
        whole = ses.view.size == (LIVE[0] // 2, LIVE[1] // 2) and not ses.zoomed
        ses.press("zoom")
        for _ in range(60):                                     # the circle must have been there for half a second
            ses.step()
            time.sleep(0.01)
        res["the whole camera picture is shown; 'Only the retina' zooms in and blacks out the rest"] = whole and ses.zoomed
        res["Find focus: the camera finds an image far from where it started; nearer / farther move it one step"] = (
            found and abs(ses.lens - before - STEP_D) < 1e-6 and rig.lens == ses.lens)
        rig.lens, rig.rim = 100 / 11, True
        ses.lens = 100 / 11
        ses.press("find")
        ses.step()
        res["Find focus works with reflections in the picture"] = abs(ses.lens - rig.best) < 0.12
        rig.print_in, before = False, ses.lens          # the rim and the reflections alone are nothing to focus on
        ses.press("find")
        ses.step()
        res["Find focus with nothing in view leaves the focus alone"] = ses.lens == before and "unchanged" in ses.note

    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        rig = PretendRig(best=100 / 40.0)                       # the hand lens used as a magnifier: the image is far away
        ses = Session(rig, OutsideLight(), tmp)
        ses.press("find")
        ses.step()
        res["Find focus also finds an image far behind the hand lens"] = abs(ses.lens - rig.best) < 0.15

    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        t, rig = [0.0], PretendRig(best=100 / 9.0)              # --crop: a small print, off-centre, reflections round it
        small = Image.fromarray(rig.disc.astype(np.uint8)).resize((150, 150))
        rig.disc = np.zeros_like(rig.disc)
        rig.disc[105:255, 105:255] = np.asarray(small)
        rig.x, rig.rim, rig.print_in = -0.2, True, False
        ses = Session(rig, OutsideLight(), tmp, clock=lambda: t[0], crop=True)
        def run(n):
            for _ in range(n):
                t[0] += 0.1
                ses.step()
        run(30)
        waits = not ses.zoomed and ses.find_due                 # nothing there yet: whole picture, no search
        rig.print_in = True
        run(30)
        res["--crop: once a small print is in view it is focused on once and shown alone"] = (
            waits and ses.zoomed and not ses.find_due and abs(ses.lens - rig.best) < 0.15)

    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        t, rig = [0.0], PretendRig()
        ses = Session(rig, OutsideLight(), tmp, name="F1", clock=lambda: t[0])
        ses.press("light")
        cues = []
        for z in back + [0.0] * 10:
            rig.z, t[0] = z, t[0] + 1 / 14
            cues.append(ses.step()["cue"])
        t[0] += 4000                                            # an hour later: there is no light of ours to switch off
        later = ses.step()
        ses.photo(), ses.photo()
        res["--flashlight: focus and photos work with the rig's own light never switched on"] = (
            cues[-1] == "good" and "off" not in cues and later["light"] and not os.path.exists(os.path.join(tmp, "light_log.csv"))
            and all(os.path.exists(os.path.join(tmp, "retina", f"F1_0{i}.png")) for i in (1, 2)))

    def refused(text):
        try:
            aim_level(text)
        except argparse.ArgumentTypeError:
            return True
    res["--aim-light: the live light at 25%; more than that, 0 or nonsense is refused"] = (
        lit and all(refused(x) for x in ("0.26", "1", "0", "-1", "nan")))

    with tempfile.TemporaryDirectory() as tmp:                  # --show finds the desktop's screen, also over SSH
        run, x11 = os.path.join(tmp, "run"), os.path.join(tmp, "x11")
        os.makedirs(run), os.makedirs(x11)
        none = screen_env({"DISPLAY": "localhost:10.0"}, run, x11)
        open(os.path.join(x11, "X0"), "w").close()
        x = screen_env({"DISPLAY": "localhost:10.0"}, run, x11)
        for n in ("wayland-0", "wayland-0.lock"):
            open(os.path.join(run, n), "w").close()
        way = screen_env({}, run, x11)
        res["--show finds the Pi's own screen (desktop, or over SSH), and says so when there is none"] = (
            none is None and x["DISPLAY"] == ":0" and way["WAYLAND_DISPLAY"] == "wayland-0"
            and way["XDG_RUNTIME_DIR"] == run and screen_env({"DISPLAY": ":1"}, run, x11) == {"DISPLAY": ":1"})
    return res


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", nargs="?", choices=["run", "check"], default="run")
    p.add_argument("--name", default="print", help="the print in the model eye (photo file names; its light budget)")
    p.add_argument("--out", default="frames/live", help="folder for photos, rig_settings.json and light_log.csv")
    p.add_argument("--camera-cm", type=float, default=11.0, help="distance the camera's own focus is held at, in cm")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--show", action="store_true",
                   help="live picture on the rig's 2-inch screen and on a monitor plugged into the Pi (only the retina once it is found, else everything)")
    p.add_argument("--lcd-rotate", type=int, choices=[0, 90, 180, 270], default=90, help="270 if upside down")
    p.add_argument("--lcd-mhz", type=float, default=40)
    p.add_argument("--lcd-no-invert", action="store_true", help="if the colours look like a negative")
    p.add_argument("--lcd-bgr", action="store_true", help="if red and blue are swapped")
    p.add_argument("--idle-min", type=float, default=5.0, help="light off after this many minutes without a press")
    p.add_argument("--aim-light", type=aim_level, default=capture.AIM_LIGHT, metavar="0..0.25",
                   help="brightness of the live light, model eye only: 0.25 if the print looks black through the lens "
                        "(no effect with --aim-pin: that board's aiming light is fixed)")
    p.add_argument("--flashlight", action="store_true",
                   help="the rig's LED stays off: you light the MODEL EYE with a lamp held right beside the camera lens")
    p.add_argument("--crop", action="store_true",
                   help="start with only the retina shown, and press Find focus by itself once a print is in view")
    p.add_argument("--white-pin", type=int, default=capture.WHITE_PIN)
    p.add_argument("--aim-pin", type=int, default=None, help="13 with the light-safety board")
    p.add_argument("--fake", action="store_true", help="pretend camera, lens and light")
    args = p.parse_args()
    if args.command == "check":
        res = _checks()
        for name, ok in res.items():
            print(("PASS  " if ok else "FAIL  ") + name)
        sys.exit(0 if all(res.values()) else 1)
    if not 7 <= args.camera_cm <= 100:
        sys.exit("--camera-cm: between 7 and 100")
    if os.path.basename(args.name) != args.name or args.name in ("", ".", ".."):
        sys.exit("--name: a plain name, e.g. F1")

    os.makedirs(args.out, exist_ok=True)
    cam = server = window = lcd = None
    try:
        lights = OutsideLight() if args.flashlight else capture.open_lights(
            args.fake, args.white_pin, None, args.aim_pin, os.path.join(args.out, "light_log.csv"))
    except light_safety.LightRefused as e:
        sys.exit(f"LIGHT SAFETY: {e}")
    try:
        cam = PretendRig(pretend_hand) if args.fake else capture.Camera(capture.FULL_SIZE, lores=LIVE)
        ses = Session(cam, lights, args.out, args.name, args.camera_cm, args.idle_min, level=args.aim_light,
                      crop=args.crop)
        server = serve(ses, args.port)
        import socket
        print(f"Open  http://{'localhost' if args.fake else socket.gethostname() + '.local'}:{args.port}/  in a browser "
              "(same Wi-Fi). Model eye only. Ctrl-C stops.")
        if args.flashlight:
            print("The rig's own light stays OFF. Hold your lamp right beside the camera lens, at the MODEL EYE only: "
                  "nothing limits a lamp's light, so never point it at a person's or animal's eye.")
        if args.show:
            lcd, said = open_lcd(args)
            print(said)
            window, said = show_on_screen(f"http://localhost:{args.port}/")
            print(said)
        last = ""
        while True:
            s = ses.step()
            if lcd is not None:
                lcd.show(lcd_picture(ses.view, s))
            line = s["word"] + ("" if s["focus"] is None or not s["passed"] else f"  (focus {100 * s['focus']:.0f}%)")
            if line != last:
                print("\r" + line.ljust(70), end="", flush=True)
                last = line
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        lights.close()
        if lcd is not None:
            lcd.close()
        if window is not None and window.poll() is None:
            window.terminate()                              # only the window this program opened
        if server is not None:
            server.shutdown()
        if cam is not None:
            cam.close()


if __name__ == "__main__":
    main()
