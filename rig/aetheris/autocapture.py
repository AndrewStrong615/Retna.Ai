"""
Point-and-shoot auto-capture: the device takes the photo itself the moment the aerial image is centred, the right
size, free of glare, in focus and STILL, so nobody has to judge "now" and press the trigger with a shaking hand.

It sits on top of the live aiming preview (aim.py). Every preview frame (~14 a second) is measured there (where the
lit disc is, how big, how sharp, how much glare); AutoCapture turns that stream of measures into:

    phase   what is going on                             what the screen says (cue)
    swap    the last print is still in place            "Swap in the next print"  (no new photo of the same print)
    search  no lit disc in view                         "No image"
    guide   a disc, but one thing is off                the ONE most important fix: "Move left", "Move closer",
                                                        "Tilt: glare", "Find focus", "Hold still" (+ the arrow)
    hold    everything is right: a short countdown      "Hold still" + a ring filling up (~0.5 s)
    fire    the countdown finished: shoot now           (the app takes the burst: full light, 3 frames, keeps
                                                        the sharpest; see capture.do_burst)

Why a countdown (hold) and a steadiness test, not "fire on the first good frame": the preview is small (640 x 360)
and a single frame can look right by chance while the hand is sweeping through. Requiring the disc to stay put
(centre and size moving less than `steady` ring radii over the last `steady_s` seconds) AND every check to hold for
`hold_s` seconds means the hand has actually stopped, so the full-resolution frames ~0.2 s later are still lined up.

Focus: the lens is locked (rig/capture.py focus), so the print is sharp only at one distance. The preview cannot know
the absolute "sharp enough" (more vessels = more detail), so, as the FOCUS bar does, it compares with the best seen on
THIS print (aim.Viewfinder.peak). That is exactly the "peak" a person looks for while rocking the device in and out:
fire when the picture is within `focus` (90%) of the sharpest seen. The burst then keeps the sharpest of its frames.

"Swap" rule: after a photo of a print, the NEXT print's auto-capture waits until the picture has gone dark for a
moment (`swap_gap_s`: the old print taken out). Otherwise the old print, still in place, would be photographed again
under the next print's id. A RETAKE (same print on purpose) and the first print of a session are armed at once.
TRIGGER always shoots by hand, whatever the phase (the manual fallback).

Directions: the cue and the arrow say where the IMAGE must move ON THE SCREEN (towards the ring's centre). Whether
the device must then move the same way or the opposite way depends on the optics (the indirect image is inverted);
the words are therefore screen words, and GUIDE_WORDS can be changed once the real rig is tried. Size: a smaller
image is GUESSED to mean the print is too far (cue "Move closer"); flip SIZE_CLOSER if the rig says otherwise.

MODEL EYE AND PRINTS ONLY. On a real eye, a white aiming light and an automatic flash would need an infrared aiming
light, a NoIR camera and a light-safety assessment (ISO 15004-2 / ANSI Z80.36) first.

All hand-written (no libraries beyond the standard one); `checks()` runs on any computer.
"""

import math
import time
from collections import deque

# When to fire (guesses until real rig frames exist; aim.AIM_LIMITS holds the centre / size / glare limits):
LOCK = {"focus": 0.90,          # within 90% of the sharpest seen on this print
        "steady": 0.04,         # centre and size move less than 4% of the ring's radius ...
        "steady_s": 0.40,       # ... over the last 0.4 s
        "hold_s": 0.50,         # every check true for 0.5 s in a row -> fire
        "swap_gap_s": 0.40}     # next print: armed once the picture has been dark this long
SIZE_CLOSER = True              # image too small -> "Move closer" (a guess; False = "Move back")
GUIDE_WORDS = {"left": "Move left", "right": "Move right", "up": "Move up", "down": "Move down",
               "closer": "Move closer", "back": "Move back", "glare": "Tilt: glare", "coverage": "Light the ring",
               "focus_learn": "Find focus", "focus": "Find focus", "still": "Hold still",
               "search": "No image", "swap": "Swap in the next print", "hold": "Hold still",
               "fire": "Capturing", "manual": "Press TRIGGER"}
GUIDE_SUBS = {"search": "Light on? Print in place?", "swap": "or TRIGGER: same print again",
              "focus_learn": "Ease slowly in and out", "focus": "Ease slowly in and out",
              "glare": "Tilt the eye slightly", "still": "Almost there", "hold": "Capturing in a moment",
              "fire": "Flash + burst", "coverage": "Print fully in place?"}


class AutoCapture:
    """
    Feed it every measured preview frame: update(m, now) -> state dict
        {"phase", "cue" (key of GUIDE_WORDS), "word", "sub", "hold" 0..1, "closeness" 0..1, "fire" bool,
         "armed", "enabled", "dir" (dx, dy) or None}
    `m` is aim.measure()'s dict plus "focus" (sharp / peak, None while still learning), as Viewfinder.process makes.
    fire is True on exactly ONE frame; after that the state stays "fire" until restart() (the app shoots then).
    enabled=False: the same guidance, but it never fires (auto-capture switched off in the menu).
    """

    def __init__(self, limits=None, lock=None, enabled=True, beeper=None):
        from .aim import AIM_LIMITS
        self.limits = dict(limits or AIM_LIMITS)
        self.lock = dict(LOCK, **(lock or {}))
        self.enabled = enabled
        self.beeper = beeper                     # beeper.Beeper or None: the sound follows each state
        self.armed = True
        self.restart(armed=True)

    def restart(self, armed=None):
        """A new aiming session (a print, or the same print after the light was off). armed=None keeps the old
        armed state (light off/on on the same print); True = may fire at once; False = wait for the swap."""
        if armed is not None:
            self.armed = armed
        self.track = deque()                     # (time, dx, dy, size) of recent frames with a disc
        self.hold_since = None
        self.dark_since = None
        self.fired = False
        self.last = None
        self._axis = None                        # "h" / "v": the direction word last shown (no flicker)

    # ---- the checks, one by one (in the order a person should fix them) -------------------------------------
    def _first_problem(self, m, now):
        """The ONE thing to fix first, as a GUIDE_WORDS key; None = everything is right."""
        lim = self.limits
        if m["offset"] > lim["offset"]:
            dx, dy = -m["dx"], -m["dy"]          # the image must move towards the ring's centre
            # the bigger of the two directions; stick with the last one unless the other is clearly (1.3x) bigger,
            # so the word does not flicker between "left" and "down" on a diagonal
            horiz = abs(dx) >= abs(dy)
            if self._axis == "v" and abs(dx) < 1.3 * abs(dy):
                horiz = False
            elif self._axis == "h" and abs(dy) < 1.3 * abs(dx):
                horiz = True
            self._axis = "h" if horiz else "v"
            if horiz:
                return "right" if dx > 0 else "left"
            return "down" if dy > 0 else "up"
        self._axis = None
        if m["size"] < lim["size"][0]:
            return "closer" if SIZE_CLOSER else "back"
        if m["size"] > lim["size"][1]:
            return "back" if SIZE_CLOSER else "closer"
        if m["coverage"] < lim["coverage"]:
            return "coverage"
        if m["glare"] > lim["glare"]:
            return "glare"
        if m.get("focus") is None:
            return "focus_learn"
        if m["focus"] < self.lock["focus"]:
            return "focus"
        if not self._steady(now):
            return "still"
        return None

    def _steady(self, now):
        """Centre and size moved less than `steady` ring radii over the last `steady_s` seconds (and the track covers
        at least ~60% of that window: one frame says nothing about motion)."""
        win = self.lock["steady_s"]
        pts = [p for p in self.track if now - p[0] <= win + 1e-9]
        if len(pts) < 3 or now - pts[0][0] < 0.6 * win:
            return False
        spread = max(max(p[k] for p in pts) - min(p[k] for p in pts) for k in (1, 2, 3))
        return spread <= self.lock["steady"]

    def _closeness(self, m):
        """0..1, how near to a lock this frame is (sets the beeps' pace): centre counts most, then size, focus."""
        if not m.get("found"):
            return 0.0
        c_off = 1 - min(1.0, max(0.0, m["offset"] - self.limits["offset"]) / 0.5)
        lo, hi = self.limits["size"]
        c_size = 1 - min(1.0, max(0.0, lo - m["size"], m["size"] - hi) / 0.3)
        c_foc = 0.0 if m.get("focus") is None else min(1.0, m["focus"] / self.lock["focus"])
        c_glare = 1.0 if m["glare"] <= self.limits["glare"] else 0.5
        return 0.5 * c_off + 0.2 * c_size + 0.2 * c_foc + 0.1 * c_glare

    def update(self, m, now=None):
        now = time.monotonic() if now is None else now
        if self.fired:                                     # waiting for the app to shoot
            return self._state("fire", "fire", now, m, hold=1.0)
        if not m.get("found"):
            self.track.clear()
            self.hold_since = None
            if self.dark_since is None:
                self.dark_since = now
            if not self.armed and now - self.dark_since >= self.lock["swap_gap_s"]:
                self.armed = True                          # the old print was taken out
            return self._state("swap" if not self.armed else "search", "swap" if not self.armed else "search",
                               now, m)
        self.dark_since = None
        self.track.append((now, m["dx"], m["dy"], m["size"]))
        while self.track and now - self.track[0][0] > 2 * self.lock["steady_s"]:
            self.track.popleft()
        if not self.armed:                                 # same print still there: guide nothing, wait
            return self._state("swap", "swap", now, m)
        problem = self._first_problem(m, now)
        if problem is not None:
            self.hold_since = None
            return self._state("guide", problem, now, m)
        if self.hold_since is None:
            self.hold_since = now
        k = (now - self.hold_since) / self.lock["hold_s"]
        if k >= 1.0 and self.enabled:
            self.fired = True
            return self._state("fire", "fire", now, m, hold=1.0, fire=True)
        if not self.enabled:                               # auto-capture off: right, but the person presses
            return self._state("hold", "manual", now, m, hold=min(1.0, k))
        return self._state("hold", "hold", now, m, hold=min(1.0, k))

    def _state(self, phase, cue, now, m, hold=0.0, fire=False):
        s = {"phase": phase, "cue": cue, "word": GUIDE_WORDS[cue], "sub": GUIDE_SUBS.get(cue, ""),
             "hold": hold, "closeness": 1.0 if phase in ("hold", "fire") else self._closeness(m),
             "fire": fire, "armed": self.armed, "enabled": self.enabled, "t": now,
             "dir": (-m["dx"], -m["dy"]) if cue in ("left", "right", "up", "down") else None,
             "size_dir": (1 if cue == ("closer" if SIZE_CLOSER else "back") else -1)
             if cue in ("closer", "back") else 0}
        if cue == "manual":
            s["sub"] = "Auto-capture is off"
        self.last = s
        if self.beeper is not None:
            self.beeper.update(s, now)
        return s


# ---------------------------------------------------------------------------------------------------------
# Checks (no camera, no screen): python rig/aetheris_ui.py check runs them
# ---------------------------------------------------------------------------------------------------------

def _m(dx=0.0, dy=0.0, size=1.0, glare=0.0, focus=1.0, found=True, coverage=0.97):
    return {"found": found, "dx": dx, "dy": dy, "offset": math.hypot(dx, dy), "size": size, "coverage": coverage,
            "glare": glare, "focus": focus, "sharp": 100.0, "ready": False}


def _feed(ac, frames, t0=0.0, fps=14.0):
    """Feed (measure) frames at fps; returns [(time, state)]."""
    out = []
    for i, m in enumerate(frames):
        t = t0 + i / fps
        out.append((t, ac.update(m, t)))
    return out


def checks():
    results = {}
    # (a) the cue is the one most important fix, and points the image towards the ring's centre
    ac = AutoCapture()
    cues = {}
    for name, m in (("right of ring", _m(dx=0.3)), ("above ring", _m(dy=-0.3)), ("small", _m(size=0.7)),
                    ("big", _m(size=1.3)), ("glare", _m(glare=0.02)), ("focus", _m(focus=0.6)),
                    ("learning", _m(focus=None)), ("off and small", _m(dx=-0.2, size=0.7))):
        ac.restart(armed=True)
        cues[name] = ac.update(m, 0.0)["cue"]
    results["auto: one cue at a time, centre first (image right -> 'left', above -> 'down'), then size, glare, focus"] = (
        cues == {"right of ring": "left", "above ring": "down", "small": "closer", "big": "back", "glare": "glare",
                 "focus": "focus", "learning": "focus_learn", "off and small": "right"})

    # (b) steady and right: fires once, after hold_s (not before), and stays "fire" until restarted
    ac = AutoCapture()
    seq = _feed(ac, [_m()] * 30)
    fire_t = [t for t, s in seq if s["fire"]]
    results["auto: a steady, centred, sharp image fires exactly once, ~0.25 s to see it is still + 0.5 s hold"] = (
        len(fire_t) == 1 and 0.7 <= fire_t[0] <= 0.9 and seq[-1][1]["phase"] == "fire"
        and any(s["phase"] == "hold" and 0 < s["hold"] < 1 for _, s in seq))

    # (c) never fires: a shaking hand, glare, soft focus, no image; one bad frame restarts the countdown
    def never(frames):
        a = AutoCapture()
        return not any(s["fire"] for _, s in _feed(a, frames))
    shake = [_m(dx=0.05 * math.sin(2 * math.pi * 3 * i / 14), size=1.0) for i in range(80)]   # 3 Hz tremor, 5%
    results["auto: never fires while the hand shakes, with glare, out of focus, or with no image"] = (
        never(shake) and never([_m(glare=0.01)] * 80) and never([_m(focus=0.7)] * 80)
        and never([_m(found=False)] * 80))
    a = AutoCapture()
    frames = [_m()] * 10 + [_m(dx=0.2)] + [_m()] * 6      # the hold starts, one frame off -> starts again
    seq = _feed(a, frames)
    results["auto: one off-centre frame cancels the countdown"] = (not any(s["fire"] for _, s in seq)
                                                                    and seq[10][1]["cue"] == "left")

    # (d) the swap rule: the next print waits until the picture went dark for a moment
    a = AutoCapture()
    a.restart(armed=False)
    same = _feed(a, [_m()] * 40)                          # the old print never leaves
    swap = _feed(a, [_m(found=False)] * 8 + [_m()] * 30, t0=3.0)
    results["auto: after a photo, the same print still in place is NOT shot again; after a swap it is"] = (
        not any(s["fire"] for _, s in same) and same[-1][1]["phase"] == "swap"
        and sum(s["fire"] for _, s in swap) == 1)

    # (e) switched off: same guidance, never fires
    a = AutoCapture(enabled=False)
    seq = _feed(a, [_m()] * 40)
    results["auto: switched off it still guides (cue 'Press TRIGGER') but never fires"] = (
        not any(s["fire"] for _, s in seq) and seq[-1][1]["cue"] == "manual")
    return results
