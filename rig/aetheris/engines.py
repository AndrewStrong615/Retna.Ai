"""
Where the answers come from. The app (app.py) only talks to an Engine:

    engine.start(status)            load what is needed; status("Loading the model") shows on the boot screen.
                                    Raise EngineError(title, message) to show a message screen instead.
    engine.shoot(print_id, stage, eye="")   take ONE photo of the print and answer it (eye: left / right / "", as
                                    picked on the web results page; recorded with the answer). Call stage("capture"),
                                    stage("prepare"), stage("analyse", photo) as it goes (the analysing screen
                                    follows along); return a Result.
    engine.stop()                   lights off, camera closed.

  and, if engine.can_aim (the live aiming preview, aim.py):
    engine.aim(on, arm=None)        aiming light (dimmed) + live preview on / off. Must not block: it only asks the
                                    Viewfinder thread. shoot() stops aiming itself (light off) before the photo.
                                    arm: for auto-capture (autocapture.py): True = may fire at once, False = wait
                                    until the old print is taken out, None = as it was.
    engine.aim_view()               the newest preview: {"view", "m" (measures), "fps", "hot", "error", "light",
                                    "auto" (auto-capture's state, when on)}
    engine.use_auto(ac)             hand the Viewfinder an autocapture.AutoCapture (or None: off)
    engine.shoot(..., auto=False, t_lock=None)   auto=True: auto-capture fired at t_lock (time.monotonic()); the
                                    shot is a burst (capture.do_burst), the sharpest frame kept. TRIGGER also bursts
                                    when the engine's `burst` > 1. Result.capture says how it was taken.

Two engines:
  DemoEngine  no model, no camera, no files: made-up retina pictures and a fixed list of answers, with the real
              timing (~1.8 s per photo). For trying the UI on any computer.
  RigEngine   the real thing, rig/pi_screen.py's own steps: capture.py shoots with the locked settings (or `--fake`
              hands out saved frames), pi_screen.measure_frame crops, preprocesses and scores it, answer_rows applies
              the quality gate and the three answers, finish() writes answers.csv and the site's rig_log.csv.
              Every number and rule is pi_screen.py's: the UI only shows them.

Heat maps ("where the model looked"): RigEngine uses the bundle's heat-map file when it has one
(rig/pi_bundle.py heatmap; same answers, the map comes out of the same model pass) and puts the photo with its map in
Result.heat; DemoEngine draws a pretend map over its cartoon lesions. The result screen shows it (menu: Heat map on/off).

Lesion marks ("what it found", `--marks`, off by default): RigEngine then loads the bundle's marks model instead
(rig/pi_bundle.py marks: the same network, so the same answers, plus the heat map and the lesion head's maps in one
pass) and puts the photo with rings around the marked kinds in Result.marks (ring_marks). A visual aid on a bench demo:
a photo without rings is not shown to be healthy, and no answer depends on them.

Both eyes: when the bundle has a `both_eyes` block and this person's other eye was read earlier in the session,
RigEngine also fills Result.pair with pi_screen.pair_up's answer for the two eyes together, exactly as `live` does.
"""

import datetime
import math
import os
import sys
import time
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import aim as aim_mod

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.dirname(HERE)


class EngineError(Exception):
    """A problem to show on the screen (title, message), e.g. "Rig not set up"."""

    def __init__(self, title, message):
        super().__init__(f"{title}: {message}")
        self.title, self.message = title, message


@dataclass
class Result:
    print_id: str
    frame: str
    answer: str                    # clear / refer / unsure_refer / retake
    reason: str = ""               # the gate's reason when answer == "retake"
    score: float = None            # standardized score (8-view mean if the bundle has 8 views)
    tiers: tuple = None            # (t_sick, t_healthy): below t_sick = clear, above t_healthy = refer
    views_agree: bool = True
    seconds: float = 0.0
    photo: object = field(default=None, repr=False)   # the processed photo (PIL), as the model saw it
    views_same_side: str = ""      # "8/8" = every view on the same side of the cutoff (pi_screen.views_same_side)
    eye: str = ""                  # left / right when picked on the web results page (rig/results_web.py)
    heat: object = field(default=None, repr=False)    # the same photo with the heat map over it (PIL), or None
    capture: dict = None           # how the photo was taken: {"mode": auto / manual, "n", "kept", "sharpness", ...}
    marks: object = field(default=None, repr=False)   # the same photo with lesion rings (PIL), or None (`--marks`)
    marks_kinds: tuple = ()        # the kinds ringed on it, e.g. ("HE", "EX"); () = the head marked nothing
    pair: dict = None              # both eyes of this person read together (pi_screen.pair_up): {"answer", "score",
                                   # "fellow_answer", "with"}; None = no readable photo of the other eye yet

    def as_view(self):
        return {"answer": self.answer, "reason": self.reason, "score": self.score, "tiers": self.tiers,
                "views_agree": self.views_agree, "seconds": self.seconds, "print_id": self.print_id,
                "photo": self.photo, "heat": self.heat, "views_same_side": self.views_same_side,
                "capture": self.capture, "marks": self.marks, "marks_kinds": self.marks_kinds, "pair": self.pair}


def ring_marks(photo, cells, kinds, show):
    """The photo with the marked cells of the kinds in `show` ringed (heat_overlay.mark_rings, rings 2 cells wide
    for the small screen) and the kinds that have at least one mark: (PIL picture, ("HE", ...))."""
    import heat_overlay
    cells = np.asarray(cells, dtype=bool).copy()
    for j, kind in enumerate(kinds):
        if kind not in show:
            cells[j] = False
    found = tuple(k for j, k in enumerate(kinds) if cells[j].any())
    return heat_overlay.mark_rings(photo, cells, kinds, thick=2), found


# ---------------------------------------------------------------------------------------------------------
# Made-up retina pictures (no dataset photo is needed or shipped)
# ---------------------------------------------------------------------------------------------------------

def demo_photo(kind="clear", size=320, seed=0):
    """
    A cartoon of a processed fundus photo (black outside the eye, as preprocess.py's output): an orange-red disc,
    darker towards the edge, a bright optic disc, branching vessels; "refer" adds red blots and yellow exudates,
    "unsure_refer" a few, "retake" blurs it. For demos and previews only: it means nothing medically.
    """
    rng = np.random.default_rng(seed + {"clear": 0, "refer": 1, "unsure_refer": 2, "retake": 3}.get(kind, 0))
    s = size
    yy, xx = np.mgrid[0:s, 0:s].astype(np.float32)
    cx = cy = (s - 1) / 2
    R = s * 0.47
    rr = np.hypot(xx - cx, yy - cy) / R
    base = np.array([196, 92, 48], np.float32)                 # warm orange-red background
    shade = np.clip(1.08 - 0.55 * rr ** 2.2, 0, 1)[..., None]  # darker at the rim
    img = base * shade
    # the optic disc: bright yellowish, off to one side, with the macula (darker) on the other
    ox, oy = cx + s * 0.22, cy - s * 0.03
    od = np.exp(-(((xx - ox) / (s * 0.065)) ** 2 + ((yy - oy) / (s * 0.075)) ** 2))[..., None]
    img = img * (1 - od) + np.array([250, 214, 150], np.float32) * od
    mac = np.exp(-(((xx - (cx - s * 0.12)) / (s * 0.09)) ** 2 + ((yy - cy) / (s * 0.09)) ** 2))[..., None]
    img = img * (1 - 0.35 * mac)
    pic = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(pic)
    # vessels: wandering lines leaving the optic disc up and down, thinning as they go
    for k in range(7):
        # mostly towards the macula (left), curving up or down; a couple to the right
        side = math.pi if k < 5 else 0.0
        ang = side + (1 if k % 2 else -1) * rng.uniform(0.35, 1.25)
        x, y, w = ox, oy, s * 0.016
        for _ in range(28):
            ang += rng.normal(0, 0.18)
            nx, ny = x + math.cos(ang) * s * 0.022, y + math.sin(ang) * s * 0.022
            d.line((x, y, nx, ny), fill=(128, 34, 26), width=max(1, int(w)))
            x, y, w = nx, ny, w * 0.95
            if math.hypot(x - cx, y - cy) > R:
                break
    n_lesions = {"refer": 26, "unsure_refer": 6}.get(kind, 0)
    for _ in range(n_lesions):                               # red dots / blots
        a, rad = rng.uniform(0, 2 * math.pi), R * math.sqrt(rng.uniform(0.02, 0.6))
        x, y, r = cx + rad * math.cos(a), cy + rad * math.sin(a), rng.uniform(1.2, 3.6) * s / 320
        d.ellipse((x - r, y - r, x + r, y + r), fill=(110, 20, 18))
    for _ in range(n_lesions // 2):                          # hard exudates: small yellow flecks
        a, rad = rng.uniform(0, 2 * math.pi), R * math.sqrt(rng.uniform(0.02, 0.4))
        x, y, r = cx - s * 0.08 + rad * math.cos(a), cy + rad * math.sin(a), rng.uniform(1.0, 2.6) * s / 320
        d.ellipse((x - r, y - r, x + r, y + r), fill=(246, 214, 112))
    if kind == "retake":
        pic = pic.filter(ImageFilter.GaussianBlur(s / 70))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).ellipse((cx - R, cy - R, cx + R, cy + R), fill=255)
    out = Image.new("RGB", (s, s), (0, 0, 0))
    out.paste(pic, (0, 0), mask.filter(ImageFilter.GaussianBlur(1)))
    return out


LESION_COLOURS = ((110, 20, 18), (246, 214, 112))     # demo_photo's blots and exudates


def demo_cam(photo, grid=16):
    """A PRETEND heat map for a demo_photo cartoon: how many of its drawn lesion pixels fall in each cell of a
    grid x grid map, softened. Only for demos and previews (the real map comes from the model: heatmap.py)."""
    a = np.asarray(photo.convert("RGB"), dtype=np.int16)
    lesion = np.zeros(a.shape[:2], bool)
    for c in LESION_COLOURS:
        lesion |= np.abs(a - np.array(c)).max(axis=2) <= 6
    s = a.shape[0] // grid
    cells = lesion[:s * grid, :s * grid].reshape(grid, s, grid, s).mean(axis=(1, 3))
    if cells.max() <= 0:
        return np.zeros((grid, grid))
    soft = np.asarray(Image.fromarray((cells * 255 / cells.max()).astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(1.2)), dtype=np.float64)
    strength = min(1.0, lesion.mean() * 300)           # more drawn lesions = stronger evidence
    return soft / max(soft.max(), 1e-6) * strength


def demo_heat(photo):
    """The cartoon with its pretend heat map over it."""
    import heat_overlay
    return heat_overlay.overlay(photo, demo_cam(photo), 0.6)


def demo_marks(photo):
    """PRETEND lesion marks for a demo_photo cartoon: its drawn blots ringed as haemorrhages and its yellow dots as
    hard exudates, on cells of 4 x 4 px like the real head's. Only for demos and previews (the real marks come from
    the lesion head: lesion_head.py, pi_bundle.py marks). Returns (picture, kinds found)."""
    a = np.asarray(photo.convert("RGB"), dtype=np.int16)
    g = a.shape[0] // 4
    cells = np.stack([(np.abs(a - np.array(c)).max(axis=2) <= 6)[:4 * g, :4 * g].reshape(g, 4, g, 4).any(axis=(1, 3))
                      for c in LESION_COLOURS])
    return ring_marks(photo, cells, ["HE", "EX"], ("HE", "EX"))


# ---------------------------------------------------------------------------------------------------------
# DemoEngine: no model, no camera
# ---------------------------------------------------------------------------------------------------------

DEMO_SCRIPT = [("refer", 2.31, ""), ("clear", -1.62, ""), ("unsure_refer", 0.21, ""), ("retake", 0.0, "low_detail"),
               ("clear", -0.94, ""), ("refer", 1.12, ""), ("clear", -2.05, ""), ("retake", 0.0, "unusual_eye_area")]


class DemoEngine:
    name = "demo"
    session_name = "demo"

    def __init__(self, photos=None, seconds=1.8, script=DEMO_SCRIPT, aim=True, aim_light=0.25, burst=3,
                 swap_gap=0.7, shake=0.05, marks=False):
        self.photos_dir, self.seconds, self.script, self.k = photos, seconds, script, 0
        self.burst, self.swap_gap, self.shake = burst, swap_gap, shake
        self.files = []
        self.views = 1
        self.can_aim, self.aim_light = aim, aim_light
        self.viewfinder = None
        self.heat_available = True
        self.marks_available = marks                # pretend lesion marks on the cartoons (`demo --marks`)

    def start(self, status):
        status("Starting the demo")
        if self.photos_dir:
            exts = (".png", ".jpg", ".jpeg")
            self.files = sorted(f for f in os.listdir(self.photos_dir) if f.lower().endswith(exts))
        if self.can_aim:                            # a cartoon aerial image that settles into the ring
            self.aim_cam = aim_mod.DemoAimCamera(lambda kind: demo_photo(kind, seed=self.k), self._next_kind(),
                                                 gap=self.swap_gap, shake=self.shake)
            self.viewfinder = aim_mod.Viewfinder(self.aim_cam.grab, aim_mod.DEMO_CIRCLE, temp=lambda: None,
                                                 on_start=lambda: self.aim_cam.restart(self._next_kind()))
        time.sleep(min(0.6, self.seconds / 3))      # a moment on the boot screen

    def _next_kind(self):
        return self.script[self.k % len(self.script)][0]

    def aim(self, on, arm=None):
        if self.viewfinder is not None:
            self.viewfinder.start(arm) if on else self.viewfinder.stop()

    def aim_view(self):
        return dict(self.viewfinder.latest(), light=self.aim_light) if self.viewfinder else {}

    def use_auto(self, ac):
        if self.viewfinder is not None:
            self.viewfinder.auto = ac

    def shoot(self, print_id, stage, eye="", auto=False, t_lock=None):
        if self.viewfinder is not None:
            self.viewfinder.stop(wait=True)
        t0 = time.perf_counter()
        answer, score, reason = self.script[self.k % len(self.script)]
        stage("capture")
        time.sleep(0.25 * self.seconds)
        # a pretend burst: the sharpest of `burst` frames (made-up numbers; the real ones come from capture.do_burst)
        n = self.burst if (auto or self.burst > 1) else 1
        sharp = [round(100 - 9 * ((j + self.k) % 3), 1) for j in range(n)]
        cap = {"mode": "auto" if auto else "manual", "n": n, "kept": sharp.index(max(sharp)), "sharpness": sharp}
        stage("prepare")
        time.sleep(0.15 * self.seconds)
        if self.files:
            photo = Image.open(os.path.join(self.photos_dir, self.files[self.k % len(self.files)])).convert("RGB")
        else:
            photo = demo_photo(answer, seed=self.k)
        stage("analyse", photo)
        time.sleep(0.6 * self.seconds)
        self.k += 1
        heat = demo_heat(photo) if not self.files else None    # pretend maps only for the cartoons
        marks, kinds = demo_marks(photo) if self.marks_available and not self.files else (None, ())
        return Result(print_id, f"{print_id}_demo{self.k}", answer, reason, score, (-0.40, 0.55),
                      answer != "unsure_refer", time.perf_counter() - t0, photo,
                      "5/8" if answer == "unsure_refer" else "8/8", eye, heat=heat, capture=cap,
                      marks=marks, marks_kinds=kinds)

    def stop(self):
        if self.viewfinder is not None:
            self.viewfinder.close()


# ---------------------------------------------------------------------------------------------------------
# RigEngine: the real screener (rig/pi_screen.py + rig/capture.py)
# ---------------------------------------------------------------------------------------------------------

class RigEngine:
    name = "rig"

    def __init__(self, site, settings, out=None, fake=None, white_pin=None, threads=None, aim=True, aim_light=None,
                 aim_fps=15.0, heatmap=True, burst=1, aim_pin=None, marks=False, mark_kinds=("HE", "EX")):
        self.site_dir, self.settings, self.fake, self.threads = site, settings, fake, threads
        self.want_heat, self.heat_available = heatmap, False
        # Lesion marks (`run --marks`): the bundle's marks model instead of model.onnx (same answers, more model
        # time). Only the kinds in mark_kinds are ringed: on simulated rig prints the soft-exudate and
        # microaneurysm marks also fired on glare and noise (CLAUDE.md, "Points of interest v0").
        self.want_marks, self.marks_available, self.mark_kinds = marks, False, tuple(mark_kinds)
        self.rows, self.view_scores = [], {}    # this session's answers and view scores: for the both-eyes answer
        self.white_pin, self.aim_pin = white_pin, aim_pin     # aim_pin: the light-safety board (PI_SETUP.md s. 10)
        self.burst = burst                  # frames per shot (1 = capture.do_shoot, exactly as `live`)
        self.can_aim, self.aim_light, self.aim_fps = aim, aim_light, aim_fps
        self.viewfinder = None
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.out = out or os.path.join(site, "sessions", f"ui-{stamp}")
        self.session_name = os.path.basename(os.path.normpath(self.out))
        self.cam = self.lights = None
        self.views = 1

    def start(self, status):
        sys.path.insert(0, RIG)
        import capture
        import pi_screen
        self.capture, self.ps = capture, pi_screen
        if not os.path.exists(os.path.join(self.site_dir, "site.json")):
            raise EngineError("Rig not set up", f"No site.json in {self.site_dir}. Run rig/pi_screen.py setup with "
                                                "200 set-up prints first (rig/PI_SETUP.md).")
        if not os.path.exists(self.settings):
            raise EngineError("No camera settings", f"{self.settings} is missing. Run rig/capture.py focus and "
                                                    "settings first (rig/PI_SETUP.md).")
        status("Checking the model")
        try:
            self.site, self.bundle = pi_screen.load_site(self.site_dir)
        except SystemExit as e:                     # pi_screen speaks in SystemExit; show it on the screen
            raise EngineError("Model check failed", str(e))
        self.views = self.bundle["views"]
        status("Loading the model")
        try:
            # With --marks: the lesion-marks model (scores and features of model.onnx, plus the heat map and the
            # lesion maps). Else the heat-map model when the bundle has one (plus the map), else model.onnx.
            self.model = None
            if self.want_marks:
                self.model = pi_screen.open_marks_model(self.bundle, self.threads)
                if self.model is None:
                    raise EngineError("No lesion marks", f"The bundle {self.bundle['folder']} has no marks file. "
                                      "Add one with rig/pi_bundle.py marks, or start without --marks.")
                self.marks_available = True
                self.heat_available = self.want_heat and bool(self.model.heat)   # needs heatmap.json's colour scale
            elif self.want_heat:
                self.model = pi_screen.open_heat_model(self.bundle, self.threads)
                self.heat_available = self.model is not None
            self.model = self.model or pi_screen.open_model(self.bundle, self.threads)
        except SystemExit as e:
            raise EngineError("Model check failed", str(e))
        except ImportError:
            raise EngineError("ONNX Runtime missing", "pip install onnxruntime in the venv (rig/PI_SETUP.md).")
        status("Opening the camera" if not self.fake else "Opening the pretend camera")
        if self.aim_light is None:
            self.aim_light = capture.AIM_LIGHT
        try:
            # SafeLights (rig/light_safety.py): per-eye light budget, flash and aiming watchdogs, light_log.csv.
            self.lights = capture.open_lights(self.fake, self.white_pin or capture.WHITE_PIN, None, self.aim_pin,
                                              os.path.join(self.out, "light_log.csv"), dimmable=self.can_aim)
        except capture.LightRefused as e:
            raise EngineError("Light self-test needed", str(e))
        except Exception as e:                       # pin busy, gpiozero missing, ...
            raise EngineError("Light problem", f"{type(e).__name__}: {e}")
        try:
            self.cam = capture.FileCamera(self.fake) if self.fake else capture.Camera(
                capture.FULL_SIZE, lores=capture.AIM_LORES if self.can_aim else None)
        except SystemExit as e:
            raise EngineError("Camera problem", str(e))
        except Exception as e:                       # no camera cable, picamera2 missing, pin busy, ...
            raise EngineError("Camera problem", f"{type(e).__name__}: {e}")
        if self.can_aim:
            self._start_viewfinder()
        self.frames_dir = os.path.join(self.out, "frames")
        self.keep = os.path.join(self.out, "processed")
        os.makedirs(self.keep, exist_ok=True)

    def _start_viewfinder(self):
        """
        The aiming preview. The small stream is AIM_LORES (640 x 360) on the real camera; the pretend camera's frames
        are shrunk to 640 wide with their own shape. The calibrated circle (site.json's copy of rig_calib.json, in
        full-frame pixels) is scaled to that size: it is where rig/crop.py will cut, so it is the ring to aim at.
        """
        capture = self.capture
        try:
            s = capture.load_settings(self.settings)
            controls = capture.aim_controls(s)
        except SystemExit as e:
            raise EngineError("Camera settings", str(e))
        calib = self.site["calib"]
        fw, fh = calib["frame_size"]
        if self.fake:
            self.cam.lores = (capture.AIM_LORES[0], max(2, round(fh * capture.AIM_LORES[0] / fw / 2) * 2))
        lw, lh = self.cam.lores
        if abs(lw / lh - fw / fh) > 0.02:
            raise EngineError("Preview size", f"the preview is {lw}x{lh} but the calibration frames are {fw}x{fh}: "
                                              "another shape, so the ring would be in the wrong place.")
        k = lw / fw
        circle = (calib["center"][0] * k, calib["center"][1] * k, calib["radius"] * k)

        def on_start():                              # (on the Viewfinder's thread)
            self.cam.set(controls, settle=False)     # focus + white balance locked, exposure follows the dim light
            self.lights.dim(self.aim_light)

        def on_stop():
            self.lights.only(None)                   # light OFF first
            self.cam.set({"FrameDurationLimits": capture.STILL_FRAME_LIMITS_US}, settle=False)

        self.viewfinder = aim_mod.Viewfinder(self.cam.preview_rgb, circle, on_start, on_stop, max_fps=self.aim_fps)

    def set_subject(self, print_id):
        """The print (eye) the aiming light and the next flash go to, for the light budget."""
        if self.lights is not None and hasattr(self.lights, "set_subject"):
            self.lights.set_subject(print_id)

    def aim(self, on, arm=None):
        if self.viewfinder is not None:
            self.viewfinder.start(arm) if on else self.viewfinder.stop()

    def aim_view(self):
        return dict(self.viewfinder.latest(), light=self.aim_light) if self.viewfinder else {}

    def use_auto(self, ac):
        if self.viewfinder is not None:
            self.viewfinder.auto = ac

    def shoot(self, print_id, stage, eye="", auto=False, t_lock=None):
        if self.viewfinder is not None:
            self.viewfinder.stop(wait=True)          # aiming light off, camera free, before the locked shot
        ps, t0 = self.ps, time.perf_counter()
        name = ps.next_free(self.frames_dir, print_id)
        stage("capture")
        cap = frame = None
        try:
            if auto or self.burst > 1:
                # the flash + a burst; the sharpness is measured inside the calibrated circle (where crop.py cuts)
                calib = self.site["calib"]
                region = (calib["center"][0], calib["center"][1], calib["radius"])
                path, cap = self.capture.do_burst(self.cam, self.lights, self.settings, self.frames_dir, name,
                                                  n=max(1, self.burst), region=region,
                                                  mode="auto" if auto else "manual", t_lock=t_lock,
                                                  subject=print_id)
                frame = cap.pop("image")             # the photo just saved: no need to read it back
            else:
                path, = self.capture.do_shoot(self.cam, self.lights, self.settings, self.frames_dir, name,
                                              subject=print_id)
                cap = {"mode": "manual", "n": 1, "kept": 0}
        except self.capture.LightRefused as e:          # this eye's light budget is used: no photo, light off
            raise EngineError("Light limit reached", str(e))
        except SystemExit as e:
            raise EngineError("Capture failed", str(e))
        stage("prepare")
        try:
            measured = ps.measure_frame(path, self.model, self.bundle, self.site["calib"], self.keep,
                                        on_prepared=lambda img: stage("analyse", img), frame=frame)
        except Exception as e:                       # e.g. a frame of another size than the calibration
            raise EngineError("Could not read the photo", f"{name}: {e}")
        row, = ps.answer_rows([measured], self.bundle, self.site, eye)
        # Both eyes (only when the bundle has a both_eyes block): if this person's other eye was read earlier in
        # this session, the two are also judged together, exactly as `pi_screen.py live` does.
        self.view_scores[name] = measured["views"]
        paired = [p for p in ps.pair_up(self.rows + [row], self.view_scores, self.bundle.get("both_eyes")) if row in p]
        ps.finish([row], self.out, self.site_dir)       # answers.csv + the site's rig_log.csv, as `live`
        self.rows.append(row)
        pair = {"answer": row["pair_answer"], "score": float(row["pair_score"]),
                "fellow_answer": row["pair_fellow_answer"], "with": row["pair_with"]} if paired else None
        photo = Image.open(os.path.join(self.keep, name + ".jpg")).convert("RGB")
        heat = ps.heat_picture(photo, measured["cam"], self.model) if "cam" in measured and self.heat_available else None
        marks, kinds = None, ()
        if "marks" in measured:                         # the lesion head's maps came out of the same pass
            info = self.model.marks_info
            marks, kinds = ring_marks(photo, ps.marked_cells(measured["marks"], info), info["kinds"], self.mark_kinds)
        t = self.site["tiers"]
        return Result(print_id, name, row["answer"], row["reason"], float(row["score"]),
                      (t["t_sick"], t["t_healthy"]), bool(row["views_agree"]), time.perf_counter() - t0, photo,
                      row["views_same_side"], eye, heat=heat, capture=cap, marks=marks, marks_kinds=kinds, pair=pair)

    def stop(self):
        if self.viewfinder is not None:
            self.viewfinder.close()
        if self.lights is not None:
            self.lights.close()
        if self.cam is not None:
            self.cam.close()
