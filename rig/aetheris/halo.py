"""
The halo: the lit ring around the handheld's barrel, so the answer can be seen WITHOUT looking at the screen.

    boot        cyan, filling the ring one LED after another              (starting up)
    ready       cyan, slow breathing (4 s)                                (point and press TRIGGER)
                soft blue breathing if the next shot is a RETAKE of the same print
    capture     OFF                                                       (no stray light while the white LED shoots)
    analysing   cyan comet spinning round the ring                        (scoring, ~1.8 s)
    CLEAR       green: a quick wipe round the ring, then a steady glow
    REFER       red: a quick wipe, then a slow double "heartbeat" pulse
    UNSURE      amber: a quick wipe, then the two halves rocking back and forth ("on the fence")
    RETAKE      blue: three quick blinks, then a dim breathing glow
    menu, summary, info message   dim steady cyan
    warning / error message       amber / red, slow blink
    quit or shut down             fade out, then off

Every answer has its own MOTION as well as its own colour (steady / heartbeat / rocking / blinks), so the answers
can be told apart by someone who cannot tell red from green. After ~10 s an answer settles to a calmer, dimmer
version of itself and stays until the next TRIGGER.

The hardware (rig/PI_SETUP.md section 9 has the wiring): a 5 mm wide WS2812B-2020 (or SK6812-mini) addressable LED
strip, 144-160 LEDs per metre, ~24 LEDs round the barrel, driven by the Pi's SECOND SPI bus (SPI1, data on GPIO20 =
pin 38). The screen already uses SPI0, and its data line cannot be shared (the LEDs would read the screen's pixels as
colours). Why SPI and not the usual rpi_ws281x library on a PWM pin (GPIO12/13/18): that library needs root, turns
off the Pi's audio and is a C library; the SPI way is ~30 lines of numpy below, runs as the normal user, and only needs
spidev, which the LCD already uses.

How an SPI bus drives a WS2812 (written from scratch, no LED library): the LEDs read one data wire, 24 bits per LED
(green, red, blue, 8 bits each, most significant bit first). Each bit is a high pulse followed by low: a SHORT high
(~0.3 us) is a 0, a LONG high (~0.6 us) is a 1, ~1.25 us per bit. Clocking SPI at 6.4 MHz makes one SPI bit 156 ns,
so one SPI BYTE can draw one LED bit: 0b11000000 = 312 ns high (a 0), 0b11110000 = 625 ns high (a 1). Every byte ends
low, so a pause between bytes (the Pi's SPI1 can leave small gaps) only stretches a low part, which the LEDs accept.
After the last LED, the line stays low for 300 us ("reset"): the LEDs then show the new colours at once.

Displays without a strip: Halo(strip=None) still computes every frame, and `draw_ring` paints them as a glowing ring
for the desktop window (`--halo preview`) and the preview GIF (`python rig/aetheris_ui.py halo --gif halo.gif`).
"""

import math
import threading
import time

import numpy as np

# ---- LED colours (drive levels 0..1 per channel, NOT screen colours: LEDs mix differently, green is very bright) ----
CYAN = (0.0, 0.70, 1.0)        # the brand accent (ready, busy)
GREEN = (0.0, 1.0, 0.15)       # CLEAR
RED = (1.0, 0.0, 0.0)          # REFER
AMBER = (1.0, 0.28, 0.0)       # UNSURE (and warnings)
BLUE = (0.10, 0.25, 1.0)       # RETAKE
ANSWER_LED = {"clear": GREEN, "refer": RED, "unsure_refer": AMBER, "retake": BLUE}

# ---- Strip timing (SPI at 6.4 MHz: one SPI byte per LED bit) ----
SPI_HZ = 6_400_000
BIT_ONE, BIT_ZERO = 0b11110000, 0b11000000
RESET_US = 300                  # low time after the data; WS2812B V5 needs > 280 us, older chips > 50 us
SPIDEV_BUFSIZ = 4096            # the kernel's default largest single transfer: a frame must fit in one
GAMMA = 2.2                     # LEDs are linear; eyes are not. Fades look even only with this curve.

DEFAULT_LEDS = 24
DEFAULT_BRIGHTNESS = 0.30       # of full drive: the ring is diffused by the translucent halo, so this is plenty
MA_PER_CHANNEL = 12.0           # rough current of one colour at full drive (WS2812B-2020 / SK6812-mini: ~5-12 mA)
DEFAULT_MAX_MA = 400            # the strip takes its 5 V from the Pi's 5 V pin: keep it well under 1 A
SETTLE_S = 10.0                 # an answer calms down after this long


def high_time_us(byte, hz=SPI_HZ):
    """How long one encoded LED bit stays high (the check compares it with the chips' datasheet windows)."""
    return bin(byte).count("1") / hz * 1e6


def _bit_table():
    """For every byte value 0..255: the 8 SPI bytes that draw it, most significant bit first."""
    v = np.arange(256)[:, None]
    bits = (v >> np.arange(7, -1, -1)[None, :]) & 1
    return np.where(bits == 1, BIT_ONE, BIT_ZERO).astype(np.uint8)


_TABLE = _bit_table()


def reorder(rgb, order="GRB"):
    """(n, 3) uint8 RGB -> (n, len(order)) in the strip's wire order. With a W in the order (SK6812 RGBW strips),
    the white part of each colour moves to the white LED."""
    rgb = np.asarray(rgb, dtype=np.int16)
    chans = {"R": rgb[:, 0], "G": rgb[:, 1], "B": rgb[:, 2]}
    if "W" in order:
        w = rgb.min(axis=1)
        chans = {k: c - w for k, c in chans.items()}
        chans["W"] = w
    return np.stack([chans[c] for c in order], axis=1).astype(np.uint8)


def encode(rgb, order="GRB", hz=SPI_HZ):
    """(n, 3) uint8 RGB -> the SPI bytes for one frame: one low byte, then 8 SPI bytes per colour byte, then the
    reset (all low)."""
    wire = reorder(rgb, order).reshape(-1)
    reset = bytes(int(math.ceil(RESET_US * 1e-6 * hz / 8)))
    return b"\x00" + _TABLE[wire].tobytes() + reset


# ---------------------------------------------------------------------------------------------------------
# Patterns: (state, seconds in that state, LED angles) -> (n, 3) levels 0..1
# ---------------------------------------------------------------------------------------------------------

def state_of(screen, data):
    """The app's (screen, data) -> the halo's state: a tuple, so a change of state is a simple comparison."""
    data = data or {}
    if screen == "analysing":
        return ("capture",) if data.get("stage") == "capture" else ("analysing",)
    if screen == "result":
        return ("result", (data.get("result") or {}).get("answer", ""))
    if screen in ("ready", "aim"):                 # the live aiming preview (aim.py) is the ready screen with a camera
        return ("ready", bool(data.get("retake")))
    if screen == "message":
        if data.get("title") in ("Shutting down", "Goodbye"):
            return ("off",)
        return ("message", data.get("tone", "info"))
    if screen in ("boot", "menu", "summary", "off"):
        return (screen,)
    return ("menu",)                               # any screen added later: a dim, steady glow


def _ring(colour, level):
    return np.asarray(colour, dtype=float)[None, :] * np.asarray(level, dtype=float)[:, None]


def _breathe(t, period, lo, hi):
    """A smooth rise and fall between lo and hi (starts at lo)."""
    return lo + (hi - lo) * 0.5 * (1 - math.cos(2 * math.pi * t / period))


def _wipe(t, ang, seconds=0.35):
    """0..1 per LED: the ring lights up clockwise from the top within `seconds` (soft leading edge)."""
    front = t / seconds                            # 0 -> 1 round the ring
    frac = ang / (2 * math.pi)
    return np.clip((front - frac) * 6 + 1, 0, 1) if front < 1.2 else np.ones_like(ang)


def _heartbeat(t, period=1.6):
    """Two quick pulses, then a rest: lub-dub ... lub-dub."""
    p = t % period
    pulse = lambda c: math.exp(-((p - c) / 0.07) ** 2)          # noqa: E731
    return max(pulse(0.15), 0.8 * pulse(0.42))


def pattern(state, t, ang):
    """Levels (n, 3) in 0..1 (before brightness and gamma) for `state`, `t` seconds after it began.
    ang = each LED's angle, clockwise from the top of the ring (radians)."""
    n = len(ang)
    kind = state[0]
    settled = t > SETTLE_S
    if kind in ("off", "capture"):
        return np.zeros((n, 3))
    if kind == "boot":                             # filling up, one LED after another, then again
        front = (t / 1.6) % 1.0
        frac = ang / (2 * math.pi)
        return _ring(CYAN, np.where(frac <= front, 0.6, 0.06))
    if kind == "ready":
        colour = BLUE if state[1] else CYAN
        return _ring(colour, np.full(n, _breathe(t, 4.0, 0.12, 0.55)))
    if kind == "analysing":                        # a comet: bright head, fading tail, ~1 turn per 0.9 s
        head = (t / 0.9) % 1.0 * 2 * math.pi
        behind = (head - ang) % (2 * math.pi)      # how far each LED is behind the head
        return _ring(CYAN, np.exp(-behind / 1.6))
    if kind == "result":
        ans = state[1]
        colour = ANSWER_LED.get(ans, CYAN)
        wipe = _wipe(t, ang)
        if ans == "clear":                         # steady
            level = np.full(n, 0.45 if settled else 0.9)
        elif ans == "refer":                       # heartbeat on a glow
            base, beat = (0.25, 0.45) if settled else (0.4, 0.6)
            level = np.full(n, base + beat * _heartbeat(t))
        elif ans == "unsure_refer":                # the two halves rocking back and forth
            swing = math.sin(2 * math.pi * t / 1.6)
            side = np.sin(ang)                     # +1 right half, -1 left half
            # never very dim: at low levels the LEDs' 8 steps of green round to 0 and amber turns red
            mid, amp = (0.45, 0.2) if settled else (0.62, 0.33)
            level = mid + amp * swing * side
        elif ans == "retake":                      # three blinks, then a dim breathing glow
            if t < 0.9:
                level = np.full(n, 0.9 if (t % 0.3) < 0.15 else 0.05)
            else:
                level = np.full(n, _breathe(t - 0.9, 3.0, 0.08, 0.35))
            return _ring(colour, level)            # the blinks are the entrance: no wipe
        else:
            level = np.full(n, 0.5)
        return _ring(colour, wipe * level)
    if kind == "message":
        tone = state[1]
        if tone in ("warn", "error"):
            colour = AMBER if tone == "warn" else RED
            return _ring(colour, np.full(n, 0.5 if (t % 1.2) < 0.6 else 0.06))
        return _ring(CYAN, np.full(n, 0.3))
    return _ring(CYAN, np.full(n, 0.3))           # menu, summary


STATE_WORDS = {"boot": "starting: filling", "ready": "ready: breathing", "capture": "shot: off",
               "analysing": "analysing: spinning", "menu": "menu: dim", "summary": "summary: dim", "off": "off: faded out",
               "message": "message"}
RESULT_WORDS = {"clear": "CLEAR: steady green", "refer": "REFER: red heartbeat", "unsure_refer": "UNSURE: amber rocking",
                "retake": "RETAKE: blue blinks"}


def describe(state):
    if state[0] == "result":
        return RESULT_WORDS.get(state[1], "result")
    if state[0] == "ready" and state[1]:
        return "ready, retake: blue breathing"
    if state[0] == "message":
        return {"warn": "warning: amber blink", "error": "error: red blink"}.get(state[1], "message: dim")
    return STATE_WORDS.get(state[0], state[0])


# ---------------------------------------------------------------------------------------------------------
# The halo itself: follows the app, turns patterns into LED bytes, drives a strip (or nothing, for previews)
# ---------------------------------------------------------------------------------------------------------

class Halo:
    """
    set_view(screen, data) from the UI's main loop (cheap; call it every loop); frame(now) -> (n, 3) uint8.
    With a strip, a thread of its own redraws the ring `fps` times a second, so the ring stays smooth while the
    screen redraws slowly (static screens) or the model keeps the Pi busy.

    first_deg: where LED 0 sits, degrees clockwise from the top of the ring (seen from the user's side; the wires come
    up from below, so the strip usually starts at the bottom, 180). reverse: the strip runs anticlockwise.
    """

    def __init__(self, strip=None, n=DEFAULT_LEDS, brightness=DEFAULT_BRIGHTNESS, fps=30, first_deg=180.0,
                 reverse=False, max_ma=DEFAULT_MAX_MA, fade_s=0.8):
        self.strip, self.n, self.fps = strip, n, fps
        self.brightness, self.max_ma, self.fade_s = max(0.0, min(1.0, brightness)), max_ma, fade_s
        k = np.arange(n)
        self.ang = (math.radians(first_deg) + (-1 if reverse else 1) * 2 * math.pi * k / n) % (2 * math.pi)
        self.lock = threading.Lock()
        self.state, self.t_state = ("boot",), time.monotonic()
        self.prev, self.t_prev = None, None       # the frame being faded out (state changes cross-fade)
        self.last = np.zeros((n, 3), dtype=np.uint8)
        self._stop = threading.Event()
        self._thread = None

    # -- following the app --
    def set_view(self, screen, data, now=None):
        self.set_state(state_of(screen, data), now)

    def set_state(self, state, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            if state == self.state:
                return
            self.prev, self.t_prev = self.levels(now), now
            self.state, self.t_state = state, now
            if state == ("capture",) and self.strip is not None:
                # Dark NOW, from this thread, before the camera's exposure starts (not at the next redraw).
                self.prev = None
                self.last = np.zeros((self.n, 3), dtype=np.uint8)
                self.strip.show(self.last)

    # -- frames --
    def levels(self, now):
        """(n, 3) floats 0..1 for the current state, cross-faded from the previous state for 0.25 s
        (call with the lock held, or from one thread)."""
        lv = pattern(self.state, now - self.t_state, self.ang)
        if self.state == ("off",):
            # fade out from whatever was showing
            if self.prev is not None:
                lv = self.prev * max(0.0, 1 - (now - self.t_prev) / self.fade_s)
            return lv
        if self.prev is not None:
            a = (now - self.t_prev) / 0.25
            if a >= 1:
                self.prev = None
            else:
                lv = self.prev * (1 - a) + lv * a
        return lv

    def to_bytes(self, lv):
        """Levels -> LED drive bytes: gamma (even fades), brightness, then the current limit."""
        lv = np.clip(lv, 0, 1)
        peak = lv.max(axis=1, keepdims=True)                        # gamma on the brightness, not on the hue
        hue = np.divide(lv, peak, out=np.zeros_like(lv), where=peak > 0)
        drive = hue * (peak ** GAMMA) * self.brightness * 255.0
        # an LED fainter than 2 steps is switched off: there its colour falls apart (cyan at 1 step = pure blue)
        drive[drive.max(axis=1) < 2.0] = 0.0
        ma = drive.sum() / 255.0 * MA_PER_CHANNEL
        if ma > self.max_ma:
            return np.floor(drive * self.max_ma / ma).astype(np.uint8)     # floor: never over the limit
        return np.round(drive).astype(np.uint8)

    def frame(self, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            out = self.to_bytes(self.levels(now))
            self.last = out
        return out

    def describe(self):
        return describe(self.state)

    # -- the strip's own thread --
    def start(self):
        if self.strip is None or self._thread is not None:
            return self
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def _loop(self):
        period = 1.0 / self.fps
        while not self._stop.is_set():
            t0 = time.monotonic()
            with self.lock:
                if self.state != ("capture",):          # capture: already dark, leave the strip alone
                    self.last = self.to_bytes(self.levels(t0))
                    self.strip.show(self.last)
            self._stop.wait(max(0.0, period - (time.monotonic() - t0)))

    def close(self, fade=True):
        """Fade out (if the app did not already), stop the thread, turn every LED off and let go of the bus."""
        if fade and self.strip is not None and self._thread is not None:
            self.set_state(("off",))
            time.sleep(max(0.0, self.fade_s - (time.monotonic() - self.t_state)))
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        if self.strip is not None:
            self.strip.show(np.zeros((self.n, 3), dtype=np.uint8))
            self.strip.close()


# ---------------------------------------------------------------------------------------------------------
# Strips
# ---------------------------------------------------------------------------------------------------------

class SpiStrip:
    """
    A WS2812B / SK6812 strip on an SPI bus's MOSI pin (spidev; no root needed: the user is in the `spi` group).
    Default /dev/spidev1.0 = SPI1, data on GPIO20 (pin 38); needs `dtoverlay=spi1-1cs,cs0_pin=16` in config.txt
    (rig/PI_SETUP.md section 9; moves SPI1's unused chip-select off GPIO18, the LCD's backlight).
    order: GRB for WS2812B and SK6812 RGB strips, GRBW for SK6812 RGBW, RGB for a few clones.
    """

    def __init__(self, bus=1, device=0, order="GRB", hz=SPI_HZ):
        import spidev
        self.order, self.hz = order, hz
        self.spi = spidev.SpiDev()
        try:
            self.spi.open(bus, device)
        except (FileNotFoundError, OSError) as e:
            raise SystemExit(f"No /dev/spidev{bus}.{device} ({e}). Add `dtoverlay=spi1-1cs,cs0_pin=16` to "
                             f"/boot/firmware/config.txt and reboot (rig/PI_SETUP.md section 9).")
        self.spi.max_speed_hz = int(hz)
        self.spi.mode = 0

    def show(self, rgb):
        data = encode(rgb, self.order, self.hz)
        if len(data) > SPIDEV_BUFSIZ:
            # spidev would split it into several transfers, and a pause between them can end the frame early
            raise ValueError(f"{len(data)} bytes per frame > {SPIDEV_BUFSIZ}: too many LEDs for one SPI transfer")
        self.spi.writebytes2(data)

    def close(self):
        self.spi.close()


class MemoryStrip:
    """Keeps every frame (the check)."""

    def __init__(self):
        self.frames, self.closed = [], False

    def show(self, rgb):
        self.frames.append(np.array(rgb, dtype=np.uint8))

    def close(self):
        self.closed = True


# ---------------------------------------------------------------------------------------------------------
# Previews: the ring drawn as it would glow through the translucent halo
# ---------------------------------------------------------------------------------------------------------

def preview_colours(drive, brightness):
    """LED drive bytes -> screen colours for a preview: undo the brightness and gamma, so the picture shows the
    pattern as the eye sees it (a dim real ring looks dim; the preview stays readable)."""
    lv = np.asarray(drive, dtype=float) / 255.0 / max(brightness, 1e-6)
    peak = lv.max(axis=1, keepdims=True)
    hue = np.divide(lv, peak, out=np.zeros_like(lv), where=peak > 0)
    seen = np.clip(peak, 0, 1) ** (1 / GAMMA)
    return np.clip(hue ** (1 / GAMMA) * seen * 255, 0, 255)


def draw_ring(drive, ang, brightness, size=(200, 240), label=None):
    """A dark panel with the ring of LEDs glowing (a sharp dot per LED, a soft glow, and the diffused band the
    translucent halo makes), plus an optional caption. Returns an RGB PIL image."""
    from PIL import Image, ImageDraw, ImageFilter

    from . import theme as th
    w, h = size
    S = 2
    cx, cy, r = w * S / 2, (h * S) * 0.44, min(w, h) * S * 0.34
    cols = preview_colours(drive, brightness)
    dots = Image.new("RGB", (w * S, h * S), (0, 0, 0))
    d = ImageDraw.Draw(dots)
    for a, c in zip(ang, cols):
        x, y = cx + r * math.sin(a), cy - r * math.cos(a)
        rr = 6 * S
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=tuple(int(v) for v in c))
    band = dots.filter(ImageFilter.GaussianBlur(14 * S))
    glow = dots.filter(ImageFilter.GaussianBlur(4 * S))
    a = np.asarray(dots, dtype=float) * 0.6 + np.asarray(glow, dtype=float) * 1.6 + np.asarray(band, dtype=float) * 3.0
    base = Image.new("RGB", (w * S, h * S), th.BG)
    bd = ImageDraw.Draw(base)
    bd.ellipse((cx - r - 9 * S, cy - r - 9 * S, cx + r + 9 * S, cy + r + 9 * S), outline=th.LINE, width=2 * S)
    bd.ellipse((cx - r + 9 * S, cy - r + 9 * S, cx + r - 9 * S, cy + r - 9 * S), outline=th.LINE, width=1 * S)
    out = np.clip(np.asarray(base, dtype=float) + a, 0, 255).astype(np.uint8)
    img = Image.fromarray(out)
    if label:                                      # "CLEAR: steady green" -> two lines
        title, _, motion = label.partition(": ")
        dd = ImageDraw.Draw(img)
        dd.text((w * S / 2, h * S - 34 * S), title.upper(), font=th.font(10 * S, "semibold"), fill=th.TEXT,
                anchor="mm", )
        dd.text((w * S / 2, h * S - 18 * S), motion, font=th.font(10 * S, "regular"), fill=th.MUTED, anchor="mm")
    return img.resize((w, h), Image.Resampling.LANCZOS)


def side_by_side(screen_img, ring_img):
    """The screen with the halo panel to its right (the window preview and the GIF)."""
    from PIL import Image
    out = Image.new("RGB", (screen_img.width + ring_img.width, max(screen_img.height, ring_img.height)))
    out.paste(screen_img, (0, 0))
    out.paste(ring_img, (screen_img.width, 0))
    return out


class HaloPreviewDisplay:
    """Wraps a display (window or PNG): every picture gets the halo panel beside it. The halo has no strip here; its
    frames are computed when the screen is drawn (the run loop redraws every frame when a preview is on)."""

    def __init__(self, inner, halo):
        self.inner, self.halo = inner, halo

    def show(self, img):
        drive = self.halo.frame()
        self.inner.show(side_by_side(img, draw_ring(drive, self.halo.ang, self.halo.brightness,
                                                    label=self.halo.describe())))

    def pump(self):
        return self.inner.pump()

    def poll(self):
        return self.inner.poll() if hasattr(self.inner, "poll") else []

    def close(self):
        self.inner.close()


# ---------------------------------------------------------------------------------------------------------
# Checks (no Pi, no strip)
# ---------------------------------------------------------------------------------------------------------

ALL_STATES = [("boot",), ("ready", False), ("ready", True), ("capture",), ("analysing",),
              ("result", "clear"), ("result", "refer"), ("result", "unsure_refer"), ("result", "retake"),
              ("menu",), ("summary",), ("message", "info"), ("message", "warn"), ("message", "error"), ("off",)]


def checks():
    """{check name: passed}"""
    import sys
    import types
    res = {}

    # (a) bit timing inside the datasheet windows (high time of a 0 / a 1, in microseconds)
    t0, t1 = high_time_us(BIT_ZERO), high_time_us(BIT_ONE)
    res["halo: SPI bit timing fits WS2812B (0: 0.22-0.38 us, 1: 0.58-1.0) and SK6812 (0: 0.15-0.45, 1: 0.45-0.75)"] = (
        0.22 <= t0 <= 0.38 and 0.58 <= t1 <= 0.75 and 8 / SPI_HZ * 1e6 <= 1.3)

    # (b) the encoder: wire order, MSB first, reset length
    px = np.array([[0x01, 0x80, 0x00]], dtype=np.uint8)            # R=1, G=128, B=0
    data = encode(px, "GRB")
    g, r, b = data[1:9], data[9:17], data[17:25]
    reset_ok = len(data) == 1 + 24 + int(math.ceil(RESET_US * 1e-6 * SPI_HZ / 8)) and not any(data[25:])
    res["halo: encoder sends G, R, B, most significant bit first, one SPI byte per bit, then >= 280 us low"] = (
        data[0] == 0 and list(g) == [BIT_ONE] + [BIT_ZERO] * 7 and list(r) == [BIT_ZERO] * 7 + [BIT_ONE]
        and list(b) == [BIT_ZERO] * 8 and reset_ok and RESET_US >= 280)
    w = reorder(np.array([[200, 120, 50]], dtype=np.uint8), "GRBW")[0]
    res["halo: RGBW strips get the white part on the W LED"] = list(w) == [70, 150, 0, 50]
    res["halo: a 24-LED frame fits one SPI transfer"] = len(encode(np.zeros((24, 3), np.uint8))) <= SPIDEV_BUFSIZ

    # (c) every state draws; capture is dark; each answer has its colour
    h = Halo(n=24)
    ok = True
    for st in ALL_STATES:
        for t in (0.0, 0.5, 1.3, 4.0, 12.0):
            lv = pattern(st, t, h.ang)
            ok &= lv.shape == (24, 3) and np.all(lv >= 0) and np.all(lv <= 1.0 + 1e-9)
    res["halo: every state gives 24 levels in 0..1 at any time"] = bool(ok)
    res["halo: dark while the photo is taken, and when off"] = (
        not pattern(("capture",), 0.3, h.ang).any() and not pattern(("off",), 0.3, h.ang).any())

    def mean_colour(st, t=2.0):
        return pattern(st, t, h.ang).mean(axis=0)
    c, rf, un, rt = (mean_colour(("result", a)) for a in ("clear", "refer", "unsure_refer", "retake"))
    res["halo: CLEAR green, REFER red, UNSURE amber, RETAKE blue"] = (
        c[1] > 3 * c[0] and rf[0] > 3 * rf[1] and un[0] > un[1] > un[2] and un[1] > 0.15 * un[0]
        and rt[2] > 2 * rt[0] and rt[2] > 2 * rt[1])

    # (d) motion differs per answer (for colour blindness): over 2-6 s, CLEAR is steady, REFER pulses in time,
    #     UNSURE moves in space (the halves differ), RETAKE blinked at the start
    ts = np.linspace(2, 6, 200)
    def series(a):
        return np.array([pattern(("result", a), t, h.ang).sum(axis=1) for t in ts])   # (time, led)
    sc, sr, su = series("clear"), series("refer"), series("unsure_refer")
    blinks = [pattern(("result", "retake"), t, h.ang).sum() for t in np.arange(0, 0.9, 0.05)]
    res["halo: each answer moves differently (steady / heartbeat / rocking / blinks)"] = (
        sc.std(axis=0).max() < 1e-9 and sr.mean(axis=1).std() > 0.05 and su.std(axis=1).mean() > 0.1
        and sr.std(axis=1).max() < 1e-9 and sum(1 for a, b in zip(blinks, blinks[1:]) if b > 2 * a + 0.1) >= 2)

    # (e) brightness, gamma and the current limit
    h2 = Halo(n=24, brightness=1.0, max_ma=300)
    full = h2.to_bytes(np.ones((24, 3)))
    res["halo: full white at brightness 1 is capped at the current limit"] = (
        full.sum() / 255 * MA_PER_CHANNEL <= 300 + 1 and full.max() > 0)
    half = Halo(n=1, brightness=1.0).to_bytes(np.array([[0.5, 0.5, 0.0]]))
    res["halo: gamma on brightness keeps the hue (half amber-yellow stays R = G)"] = (
        half[0, 0] == half[0, 1] and 50 <= half[0, 0] <= 60 and half[0, 2] == 0)

    # (f) following the app: states from screens, the shot goes dark at once, answers show their colour
    strip = MemoryStrip()
    h3 = Halo(strip=strip, n=24, brightness=0.3)
    h3.set_view("ready", {"print_id": "S001"}, now=0.0)
    h3.set_view("analysing", {"stage": "capture"}, now=1.0)
    dark_now = len(strip.frames) == 1 and not strip.frames[0].any()
    h3.set_view("analysing", {"stage": "prepare"}, now=1.5)
    spin = [h3.frame(1.5 + k * 0.1) for k in range(1, 9)]
    heads = [int(np.argmax(f.sum(axis=1))) for f in spin]
    h3.set_view("result", {"result": {"answer": "refer"}}, now=3.0)
    red = h3.frame(4.0).astype(int)
    h3.set_view("message", {"title": "Goodbye"}, now=10.0)
    gone = not h3.frame(10.0 + h3.fade_s + 0.01).any()
    res["halo: follows the app (dark for the shot at once, spins, red for REFER, fades out at the end)"] = (
        dark_now and len(set(heads)) >= 6 and red[:, 0].sum() > 5 * red[:, 1].sum() and gone
        and state_of("result", {"result": {"answer": "clear"}}) == ("result", "clear")
        and state_of("ready", {"retake": True}) == ("ready", True) and state_of("menu", {}) == ("menu",))

    # (g) the SPI strip with a pretend spidev: right bus, speed, mode; the right bytes; off and closed at the end
    log = []

    class Spi:
        def open(self, bus, dev):
            log.append(("open", bus, dev))

        def writebytes2(self, d):
            log.append(("bytes", bytes(d)))

        def close(self):
            log.append(("close",))
    saved = sys.modules.get("spidev")
    sys.modules["spidev"] = types.SimpleNamespace(SpiDev=Spi)
    try:
        s = SpiStrip()
        spi = s.spi
        frame = np.array([[10, 20, 30]] * 24, dtype=np.uint8)
        h4 = Halo(strip=s, n=24, fps=200).start()
        h4.set_state(("ready", False))
        time.sleep(0.05)
        h4.close(fade=False)
        sent = [e[1] for e in log if e[0] == "bytes"]
        s2_ok = (log[0] == ("open", 1, 0) and spi.max_speed_hz == SPI_HZ and spi.mode == 0 and len(sent) >= 3
                 and sent[-1] == encode(np.zeros((24, 3), np.uint8)) and log[-1] == ("close",)
                 and encode(frame) != encode(np.zeros((24, 3), np.uint8)))
        res["halo: SPI strip on /dev/spidev1.0 at 6.4 MHz, redrawn by its thread, all off when closed"] = s2_ok
    finally:
        if saved is None:
            sys.modules.pop("spidev", None)
        else:
            sys.modules["spidev"] = saved

    # (h) the preview picture
    img = draw_ring(h3.to_bytes(pattern(("result", "clear"), 3.0, h3.ang)), h3.ang, 0.3, label="CLEAR")
    arr = np.asarray(img, dtype=float)
    res["halo: preview ring draws (green for CLEAR)"] = (
        img.size == (200, 240) and arr[..., 1].mean() > arr[..., 0].mean() + 3)
    return res
