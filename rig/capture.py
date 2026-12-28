"""
Rig capture: take bench-rig photos on the Raspberry Pi (v1: Pi 4 2GB + Camera Module 3 standard) with the camera
settings LOCKED.

Why locked settings matter
--------------------------
Left on automatic, the camera re-chooses exposure, gain, white balance and focus for every shot. Then two
photos of the same print differ in brightness, colour and sharpness for reasons that have nothing to do with
the eye, and that is exactly the "camera shift" the clinic study measures. For the rig to be ONE camera (one
new "clinic"), every photo must be taken with the same numbers. So:

  1. focus     sweep the lens through its positions, measure sharpness at each, keep the sharpest
               (run once per rig set-up, with a print in place)
  2. settings  let the camera choose exposure and white balance ONCE under the white LED, read the numbers
               it chose, and save them with the focus position in rig_settings.json
  3. shoot     every photo after that uses exactly those numbers (auto exposure, auto white balance and
               autofocus all OFF), white LED on only for the shot, saved as full-resolution PNG
               (lossless: no JPEG step of our own on top of the camera's processing)
  Then: rig/crop.py calibrate (once) and crop, then preprocess.py with the training photos' flags.

Lights, v1 rig (rig/PI_SETUP.md has the wiring): ONE white LED, switched by a PN2222 transistor from GPIO12
(physical pin 32; was GPIO27 until 2026-12-07, which the handheld's 2-inch LCD needs for its reset line):
GPIO12 -> 1 kOhm -> transistor base; LED + 220 Ohm from the Pi's 5 V pin to the collector;
emitter to ground. `--white-pin` changes the pin. v1 has no IR LED; if one is added later (an earlier build plan
had IR 850 nm on GPIO17 for aiming in the dark), pass `--ir-pin 17` and `focus --light ir` works again.
MODEL EYE ONLY: no human eye goes in front of this rig before a light-safety check (ISO 15004-2), an adult
mentor and an approved study protocol.

Light safety (rig/light_safety.py, rig/PI_SETUP.md section 10): every command's lights are wrapped in SafeLights:
each period of light is timed, logged to light_log.csv (in the output folder) and to ~/.aetheris/light_ledger.csv,
and counted against a per-eye budget (`shoot --name` = the eye/print); a flash is switched off after 0.7 s even if
this program hangs between on and off. With the light-safety board (`--aim-pin 13`), a hardware timer also cuts the
flash after ~1 s, locks it out for ~2 s, and the aiming light has its own fixed, dim path (no PWM on the flash pin).
`focus` now sweeps under the dim aiming light, and `settings` lets auto exposure settle over a few short flashes
(<= 0.6 s each) instead of one 2 s light: the hardware timer would cut anything longer.

No Pi yet? Every command takes `--fake <folder>`: a pretend camera that hands out the photos in that folder
(any PNG/JPG, e.g. rig frames saved earlier or rig_sim.py output; in name order, round and round), blurred
more the further the lens is from a pretend best focus (9 dioptres), and pretend lights that only print. So
on the laptop (PowerShell, no picamera2 or gpiozero needed):
  python rig/capture.py focus --out rig_settings.json --fake frames_saved
  python rig/capture.py settings --out rig_settings.json --fake frames_saved
  python rig/capture.py shoot --settings rig_settings.json --out frames --name U001 --fake frames_saved
`--fake synthetic` makes cartoon rig frames instead (rig/crop.py's test frames).

Usage (on the Pi, in the venv that has picamera2 and gpiozero; they come with Raspberry Pi OS):
  python rig/capture.py focus --out rig_settings.json
  python rig/capture.py settings --out rig_settings.json
  python rig/capture.py shoot --settings rig_settings.json --out frames --name print07
  python rig/capture.py shoot --settings rig_settings.json --out frames --name print07 --repeat 3
  python rig/capture.py check     (runs anywhere: tests the logic with a pretend camera; also in selftest.py)

Each `shoot` appends a row to <out>/capture_log.csv: file, time, the settings asked for and the settings the
camera reports it actually used. If they differ by more than 5%, it says so: that photo was not taken with
the locked settings.

Picamera2 notes: `LensPosition` is in dioptres (1 / distance in metres; 0 = far away, the Camera Module 3
reaches about 10 = 10 cm); `ExposureTime` is in microseconds; `ColourGains` is (red gain, blue gain).
The focus sweep is clipped to the range the camera itself reports (camera_controls["LensPosition"]).
v1 geometry (30 D lens ~4.5 cm from the model eye, camera 13-14 cm behind the lens): the aerial image floats
~3.3 cm (1/30 m) in front of the 30 D lens, so ~10 cm from the camera, ~10 dioptres: right at the Camera
Module 3's closest focus. If the sweep's best is at the top of the range, move the camera 1-2 cm further back.
"""

import argparse
import csv
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import light_safety                 # noqa: E402  (rig/light_safety.py: dose budget, watchdogs, light log)
from light_safety import LightRefused  # noqa: E402,F401  (callers catch capture.LightRefused)

SETTINGS_VERSION = 1
WHITE_PIN = 12                      # BCM number of the white LED's transistor (physical pin 32; the LCD uses 27)
IR_PIN = None                       # v1 has no IR LED (an earlier plan: GPIO17, physical pin 11)
FULL_SIZE = (4608, 2592)            # Camera Module 3 full sensor
FOCUS_SIZE = (1152, 648)            # a quarter in each direction: fast frames for the focus sweep
SETTLE_FRAMES = 6                   # frames to wait after changing controls (they take a few frames to apply)
TOLERANCE = 0.05                    # asked vs reported settings may differ this much before we warn

# Live aiming preview (rig/aetheris, the handheld's screen). While aiming, the camera keeps running in the SAME
# full-resolution mode as the photo and also hands out a small second stream ("lores", YUV420 on the Pi 4) for the
# screen, so a shot needs no camera restart and is taken exactly as before. The full-resolution mode runs at
# ~14 frames/s on the Camera Module 3, which is enough to aim.
AIM_LORES = (640, 360)              # 16:9 like the sensor; the screen shows a zoomed square around the aerial image
AIM_LIGHT = 0.05                    # white LED brightness while aiming (0..1): dimmed by PWM, full only for the shot.
                                    # 5 % (was 25 % until 2026-12-08): white aiming light is most of an eye's light dose
                                    # (light_safety.py estimate); auto exposure (<= 1/10 s, gain) makes up the rest
AIM_PWM_HZ = 2000                   # PWM frequency for the dimmed LED (high, so the rolling shutter shows no bands)
# While aiming, auto exposure is ON (the light is dimmer than for the photo) but no exposure may be longer than
# 1/10 s, so the preview stays at 10-14 frames/s. The shot then locks everything again (locked_controls).
AIM_FRAME_LIMITS_US = (70_000, 100_000)
STILL_FRAME_LIMITS_US = (100, 1_000_000_000)   # Picamera2's own default for still configurations, restored after


# ---------------------------------------------------------------------------------------------------------
# Sharpness: how much fine detail is in focus
# ---------------------------------------------------------------------------------------------------------

def sharpness(gray, centre_share=0.4):
    """
    Variance of the Laplacian on the centre of the frame (Pech-Pacheco et al. 2000): a standard focus measure.

    The Laplacian (4 * pixel - its four neighbours) is near 0 on smooth areas and large on sharp edges such as
    vessel borders. A blurred image has weak edges, so the spread (variance) of the Laplacian is small; in
    focus it is largest. Only the centre is used: that is where the aerial image is, not the lens rim.
    """
    g = np.asarray(gray, dtype=np.float32)
    h, w = g.shape
    ch, cw = int(h * centre_share / 2), int(w * centre_share / 2)
    c = g[h // 2 - ch:h // 2 + ch, w // 2 - cw:w // 2 + cw]
    lap = 4 * c[1:-1, 1:-1] - c[:-2, 1:-1] - c[2:, 1:-1] - c[1:-1, :-2] - c[1:-1, 2:]
    return float(lap.var())


def to_gray(rgb):
    """Grey from an RGB array, with the usual weights (as Pillow's convert("L"))."""
    rgb = np.asarray(rgb, dtype=np.float32)
    return 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]


def sweep(measure, positions):
    """Measure sharpness at each lens position; return (best position, [(position, sharpness), ...])."""
    scores = [(p, measure(p)) for p in positions]
    return max(scores, key=lambda s: s[1])[0], scores


def focus_search(measure, lo=4.0, hi=12.0, coarse=0.5, fine=0.1):
    """
    Two-step focus search: a coarse sweep over [lo, hi], then a fine sweep +-coarse around the best.
    The aerial image is ~10-12 cm from the camera, i.e. ~8-10 dioptres, inside the default range.
    """
    n = int(round((hi - lo) / coarse)) + 1
    best, scores = sweep(measure, [round(lo + i * coarse, 3) for i in range(n)])
    lo2, hi2 = max(lo, best - coarse), min(hi, best + coarse)
    n2 = int(round((hi2 - lo2) / fine)) + 1
    best, scores2 = sweep(measure, [round(lo2 + i * fine, 3) for i in range(n2)])
    return best, scores + scores2


# ---------------------------------------------------------------------------------------------------------
# Hardware: the camera and the two LEDs (imported only when used, so `check` runs on any computer)
# ---------------------------------------------------------------------------------------------------------

class Lights:
    """
    The white LED (and an IR LED, if the rig has one). All start OFF; close() switches all off again.
    gpiozero's LED(pin) drives the GPIO pin high for on: 3.3 V through the 1 kOhm resistor into the PN2222's
    base (~2.6 mA), which switches the LED's 5 V circuit on (~8 mA through 220 Ohm).

    dimmable=True (the handheld's aiming preview): the white LED is a PWMLED instead. The transistor then switches
    the LED on and off `pwm_hz` times a second; the share of time it is on (the duty cycle) sets how bright it
    looks. dim(0.05) = 5 % of the light for aiming; only("white") = fully on (duty 1.0) for the shot.
    GPIO12 is one of the Pi's hardware-PWM pins, but gpiozero's default (lgpio) times the pulses in software,
    which is plenty for an LED.

    aim_pin (the light-safety board, rig/PI_SETUP.md section 10): the aiming light is a SEPARATE pin that switches the
    LED through its own 10 kOhm path (a fixed ~0.25 mA, so `level` is ignored), and the flash pin is plain on/off:
    never PWM it, because every pulse would restart the board's hardware flash timer.
    """

    def __init__(self, white_pin=WHITE_PIN, ir_pin=IR_PIN, dimmable=False, pwm_hz=AIM_PWM_HZ, aim_pin=None):
        from gpiozero import LED, PWMLED
        self.aim = LED(aim_pin) if aim_pin is not None else None
        pwm = dimmable and self.aim is None
        self.white = PWMLED(white_pin, frequency=pwm_hz) if pwm else LED(white_pin)
        self.dimmable = dimmable or self.aim is not None
        self.ir = LED(ir_pin) if ir_pin is not None else None
        self.only(None)

    def only(self, which):
        """Switch on one light ("ir", "white") or none (None), the other off."""
        if which == "ir" and self.ir is None:
            print("NOTE: this rig has no IR LED (--ir-pin not given); no light on.")
        if self.ir is not None:
            self.ir.on() if which == "ir" else self.ir.off()
        if self.aim is not None:
            self.aim.off()
        self.white.on() if which == "white" else self.white.off()

    def dim(self, level):
        """White LED at `level` (0..1) for aiming, IR off. Only with dimmable=True; else full on or off."""
        if self.ir is not None:
            self.ir.off()
        level = max(0.0, min(1.0, float(level)))
        if self.aim is not None:                 # safety board: the fixed dim path, the flash off
            self.white.off()
            self.aim.on() if level > 0 else self.aim.off()
        elif self.dimmable:
            self.white.value = level
        else:
            self.white.on() if level > 0 else self.white.off()

    def close(self):
        self.only(None)


class Camera:
    """Thin wrapper around Picamera2, so the logic below can also run with PretendCamera in `check`."""

    def __init__(self, size, lores=None):
        from picamera2 import Picamera2
        self.cam = Picamera2()
        self.lores = tuple(lores) if lores else None
        # RGB888 + capture_image gives a correct PIL picture (capture_array of RGB888 is in BGR order).
        extra = {}
        if self.lores:
            # A second, small stream for the aiming preview. On the Pi 4 it can only be YUV420. Two buffers, so the
            # camera can fill one while we read the other (one full-size RGB buffer is ~36 MB).
            extra = {"lores": {"size": self.lores, "format": "YUV420"}, "buffer_count": 2}
        self.cam.configure(self.cam.create_still_configuration(main={"size": size, "format": "RGB888"}, **extra))
        self.cam.start()

    def set(self, controls, settle=True):
        """Apply controls, then (settle=True) let a few frames pass so they are really in effect."""
        from libcamera import controls as lc
        c = dict(controls)
        if "AfMode" in c:                        # our json stores "manual"; libcamera wants its enum
            c["AfMode"] = lc.AfModeEnum.Manual
        if self.lens_range() is None:            # a camera with fixed focus: picamera2 refuses these two controls
            c.pop("AfMode", None), c.pop("LensPosition", None)
        self.cam.set_controls(c)
        for _ in range(SETTLE_FRAMES if settle else 0):
            self.cam.capture_metadata()

    def preview_rgb(self):
        """The newest small aiming frame (the lores stream) as an RGB array (h, w, 3). Waits for the next frame."""
        if not self.lores:
            raise RuntimeError("camera opened without a lores stream (Camera(size, lores=AIM_LORES))")
        return yuv420_to_rgb(self.cam.capture_array("lores"), *self.lores)

    def preview_pair(self):
        """The newest small frame for rig/focus_live.py: (brightness at full lores size, RGB at half that size)."""
        from focus_live import split_yuv
        return split_yuv(self.cam.capture_array("lores"), *self.lores)

    def metadata(self):
        return self.cam.capture_metadata()

    def lens_range(self):
        """(min, max) LensPosition the camera accepts, as it reports it (None if it has no focus motor)."""
        info = self.cam.camera_controls.get("LensPosition")
        return (float(info[0]), float(info[1])) if info else None

    def gray(self):
        return to_gray(np.asarray(self.cam.capture_image("main")))

    def image(self):
        """Returns (PIL image, the metadata of THAT frame)."""
        req = self.cam.capture_request()
        try:
            return req.make_image("main"), dict(req.get_metadata())
        finally:
            req.release()

    def close(self):
        self.cam.stop()
        self.cam.close()


# ---------------------------------------------------------------------------------------------------------
# Settings file
# ---------------------------------------------------------------------------------------------------------

def load_settings(path):
    with open(path) as f:
        s = json.load(f)
    if s.get("version") != SETTINGS_VERSION:
        sys.exit(f"{path}: settings version {s.get('version')}, this script reads {SETTINGS_VERSION}")
    return s


def save_settings(path, s):
    s["version"] = SETTINGS_VERSION
    with open(path, "w") as f:
        json.dump(s, f, indent=2)


def locked_controls(s):
    """The controls that make every shot the same: everything automatic switched off."""
    if "exposure_us" not in s or "lens_position" not in s:
        sys.exit("settings are incomplete: run `focus` and then `settings` first")
    return {
        "AfMode": "manual", "LensPosition": float(s["lens_position"]),
        "AeEnable": False, "ExposureTime": int(s["exposure_us"]), "AnalogueGain": float(s["analogue_gain"]),
        "AwbEnable": False, "ColourGains": tuple(float(g) for g in s["colour_gains"]),
    }


def differences(asked, reported):
    """Settings the camera reports that differ from what we asked by more than TOLERANCE."""
    pairs = [("ExposureTime", asked["ExposureTime"]), ("AnalogueGain", asked["AnalogueGain"]),
             ("LensPosition", asked["LensPosition"])]
    out = []
    for key, want in pairs:
        got = reported.get(key)
        if got is not None and abs(got - want) > TOLERANCE * max(abs(want), 1e-6):
            out.append(f"{key} asked {want:g}, got {got:g}")
    gains = reported.get("ColourGains")
    if gains is not None:
        for name, want, got in zip(("red gain", "blue gain"), asked["ColourGains"], gains):
            if abs(got - want) > TOLERANCE * want:
                out.append(f"{name} asked {want:.3f}, got {got:.3f}")
    return out


# ---------------------------------------------------------------------------------------------------------
# The aiming preview: controls while aiming, and the small YUV frames -> RGB
# ---------------------------------------------------------------------------------------------------------

def aim_controls(s):
    """
    Camera controls while AIMING: focus locked where `focus` put it (so the preview is as sharp as the photo will
    be), white balance locked to the photo's gains (same colours), but auto exposure ON, because the aiming light
    is dimmer than the photo's, and no frame longer than 1/10 s (a smooth preview).
    """
    if "lens_position" not in s:
        sys.exit("settings have no focus yet: run `focus` first")
    c = {"AfMode": "manual", "LensPosition": float(s["lens_position"]), "AeEnable": True,
         "FrameDurationLimits": AIM_FRAME_LIMITS_US}
    if "colour_gains" in s:
        c.update({"AwbEnable": False, "ColourGains": tuple(float(g) for g in s["colour_gains"])})
    else:                                        # `settings` not run yet: let white balance float while aiming
        c["AwbEnable"] = True
    return c


def yuv420_to_rgb(a, w, h):
    """
    One YUV420 frame, as Picamera2's capture_array("lores") returns it (a 2-D uint8 array: h rows of Y, then the
    U plane and the V plane, each a quarter of the size, packed into rows of the same stride), -> RGB (h, w, 3).

    Y is brightness per pixel; U and V are colour differences (blue - Y, red - Y), stored once per 2 x 2 block.
    The Pi's still configuration uses full-range BT.601 (sYCC, like JPEG), so:
        R = Y + 1.402 (V - 128)
        G = Y - 0.344136 (U - 128) - 0.714136 (V - 128)
        B = Y + 1.772 (U - 128)
    A row may be padded beyond w ("stride"); the padding is cut off here.
    Alejandro's C++ version (src/aimfast.cpp, via rig/fast_aim.py) runs when it is built; else the numpy below.
    """
    try:
        import fast_aim
        fast = fast_aim.yuv420_to_rgb(a, w, h)
    except ImportError:                          # rig/ not on the path: numpy
        fast = None
    if fast is not None:
        return fast
    a = np.asarray(a)
    stride = a.shape[1]
    y = a[:h, :w].astype(np.float32)
    # U: h/2 rows of w/2 values, with a stride of stride/2 -> packed into h/4 full rows of `stride` bytes
    chroma = a[h:h + h // 2].reshape(-1)
    half = (h // 2) * (stride // 2)
    u = chroma[:half].reshape(h // 2, stride // 2)[:, :w // 2].astype(np.float32) - 128
    v = chroma[half:2 * half].reshape(h // 2, stride // 2)[:, :w // 2].astype(np.float32) - 128
    u = u.repeat(2, 0).repeat(2, 1)[:h, :w]      # one colour value per 2 x 2 block -> per pixel
    v = v.repeat(2, 0).repeat(2, 1)[:h, :w]
    rgb = np.stack([y + 1.402 * v, y - 0.344136 * u - 0.714136 * v, y + 1.772 * u], -1)
    return np.clip(rgb + 0.5, 0, 255).astype(np.uint8)


def rgb_to_yuv420(rgb):
    """The reverse (for the check only): RGB (h, w, 3) -> the packed YUV420 array the camera would hand out."""
    rgb = np.asarray(rgb, dtype=np.float32)
    h, w = rgb.shape[:2]
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    u = (b - y) / 1.772 + 128
    v = (r - y) / 1.402 + 128
    def pool(c):                                 # average each 2 x 2 block
        return c.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    planes = [np.clip(p + 0.5, 0, 255).astype(np.uint8) for p in (y, pool(u), pool(v))]
    return np.concatenate([planes[0], planes[1].reshape(h // 4, w), planes[2].reshape(h // 4, w)], axis=0)


# ---------------------------------------------------------------------------------------------------------
# Commands (camera and lights are passed in, so `check` can pass pretend ones)
# ---------------------------------------------------------------------------------------------------------

def do_focus(cam, lights, light, lo, hi, out_path):
    rng = cam.lens_range() if hasattr(cam, "lens_range") else None
    if rng is not None and (lo < rng[0] or hi > rng[1]):
        lo, hi = max(lo, rng[0]), min(hi, rng[1])
        print(f"Sweep clipped to the camera's own LensPosition range: {lo:g} to {hi:g} dioptres.")
    if hasattr(lights, "set_subject"):
        lights.set_subject("model eye (calibration)", budgeted=False)
    if light == "white":
        # The dim aiming light, not the flash: a sweep takes ~10 s, longer than a flash may last (light_safety.py).
        # Auto exposure is on, so the dimmer light only means longer exposures; sharpness compares the same.
        lights.dim(AIM_LIGHT)
    else:
        lights.only(light)
    cam.set({"AeEnable": True, "AwbEnable": True})     # let brightness settle so sharpness is comparable

    def measure(pos):
        cam.set({"AfMode": "manual", "LensPosition": pos})
        return sharpness(cam.gray())

    best, scores = focus_search(measure, lo, hi)
    lights.only(None)
    s = load_settings(out_path) if os.path.exists(out_path) else {}
    s.update({"lens_position": best, "focus_light": light,
              "focus_scores": [[p, round(v, 2)] for p, v in scores]})
    save_settings(out_path, s)
    peak = max(v for _, v in scores)
    print(f"Sharpest at LensPosition {best:.2f} dioptres (about {100 / max(best, 0.01):.0f} cm). Saved {out_path}.")
    if best >= hi - 0.15:
        print("NOTE: the sharpest position is at the near end of the range: the aerial image may be closer than the "
              "camera can focus. Move the camera 1-2 cm further from the lens and sweep again.")
    print("  coarse sweep: " + "  ".join(f"{p:.1f}:{'#' * int(round(10 * v / peak))}" for p, v in scores[:17]))
    return best


def do_settings(cam, lights, out_path, wait_s=0.6, max_flashes=5, tol=0.03):
    """
    Let auto exposure and white balance find their numbers under the photo's own (full) white light, then save them.
    The light comes as short flashes of `wait_s` seconds (the safety board's hardware timer cuts anything over ~1 s,
    and software allows 0.7 s). Between flashes auto exposure is HELD at the numbers it reached, so it does not run
    away in the dark; the next flash carries on from there. Done when exposure x gain changes by less than `tol`
    from one flash to the next (usually 2-3 flashes).
    """
    s = load_settings(out_path) if os.path.exists(out_path) else {}
    if "lens_position" not in s:
        sys.exit(f"{out_path} has no focus yet: run `focus` first")
    if hasattr(lights, "set_subject"):
        lights.set_subject("model eye (calibration)", budgeted=False)
    cam.set({"AfMode": "manual", "LensPosition": s["lens_position"]})
    prev, md, converged = None, None, False
    for k in range(max_flashes):
        try:
            lights.only("white")
            cam.set({"AeEnable": True, "AwbEnable": True}, settle=False)
            time.sleep(wait_s)                           # auto exposure / white balance work on these frames
            md = cam.metadata()
        finally:
            lights.only(None)
        exp, gain, cg = int(md["ExposureTime"]), float(md["AnalogueGain"]), tuple(float(g) for g in md["ColourGains"])
        cam.set({"AeEnable": False, "AwbEnable": False, "ExposureTime": exp, "AnalogueGain": gain,
                 "ColourGains": cg}, settle=False)       # hold them while the light is off
        level = exp * gain
        if prev is not None and abs(level / prev[0] - 1) < tol and max(abs(a / b - 1) for a, b in zip(cg, prev[1])) < tol:
            converged = True
            break
        prev = (level, cg)
    s.update({"exposure_us": exp, "analogue_gain": gain, "colour_gains": list(cg),
              "measured_at": time.strftime("%Y-%m-%d %H:%M:%S"), "settings_flashes": k + 1,
              "settings_converged": converged})
    save_settings(out_path, s)
    print(f"Locked: exposure {s['exposure_us']} us, gain {s['analogue_gain']:.2f}, colour gains "
          f"{s['colour_gains'][0]:.3f} / {s['colour_gains'][1]:.3f}, lens {s['lens_position']:.2f} "
          f"({k + 1} flashes). Saved {out_path}.")
    if not converged:
        print(f"NOTE: auto exposure was still moving after {max_flashes} flashes: run `settings` again.")
    if s["analogue_gain"] > 4:
        print("NOTE: high gain means a noisy photo; a brighter white LED (smaller resistor, within its rating) helps.")


def do_shoot(cam, lights, settings_path, out_dir, name, repeat=1, settle_s=0.3, subject=None):
    """
    subject: the eye (on the bench: the print id) the light goes to, for the light budget (default: `name`).
    Raises LightRefused (light off, nothing saved) when that eye's light budget is used.
    """
    s = load_settings(settings_path)
    if hasattr(lights, "set_subject"):
        lights.set_subject(subject or name)
    asked = locked_controls(s)
    os.makedirs(out_dir, exist_ok=True)
    log_path = os.path.join(out_dir, "capture_log.csv")
    new_log = not os.path.exists(log_path)
    saved = []
    cam.set(asked)
    with open(log_path, "a", newline="") as f:
        log = csv.writer(f)
        if new_log:
            log.writerow(["file", "time", "settings_file", "exposure_us", "analogue_gain", "red_gain",
                          "blue_gain", "lens_position", "reported_exposure_us", "reported_gain",
                          "reported_lens_position", "warnings"])
        for i in range(repeat):
            fname = f"{name}.png" if repeat == 1 else f"{name}_{i + 1}.png"
            path = os.path.join(out_dir, fname)
            if os.path.exists(path):
                sys.exit(f"{path} exists: pick another --name (photos are never overwritten)")
            try:
                lights.only("white")
                time.sleep(settle_s)                     # the LED reaches full, steady brightness
                img, md = cam.image()
            finally:
                lights.only(None)                        # light off even if the capture failed
            # compress_level 1: lossless and fast on the Pi (PNG compression level never changes pixels)
            img.save(path, compress_level=1)
            warn = differences(asked, md)
            log.writerow([fname, time.strftime("%Y-%m-%d %H:%M:%S"), os.path.basename(settings_path),
                          asked["ExposureTime"], asked["AnalogueGain"], *asked["ColourGains"],
                          asked["LensPosition"], md.get("ExposureTime"), md.get("AnalogueGain"),
                          md.get("LensPosition"), "; ".join(warn)])
            print(f"Saved {path}" + (f"  WARNING: {'; '.join(warn)}" if warn else ""))
            saved.append(path)
    return saved


# ---------------------------------------------------------------------------------------------------------
# Burst: auto-capture's shot (rig/aetheris/autocapture.py) and the handheld's TRIGGER
# ---------------------------------------------------------------------------------------------------------

BURST = 3                           # frames per burst; the sharpest is kept
BURST_SETTLE_FRAMES = 2             # frames thrown away after the light comes on (the rolling shutter: a frame that
                                    # was already being read out when the LED switched on is lit only in part)
BURST_MAX_WAIT_FRAMES = 12          # at most this many frames waiting for the camera to report the locked settings
BURST_FLASH_SHARE = 0.6             # the whole burst (wait + frames) ends within this share of the flash watchdog
                                    # (light_safety.MAX_FLASH_S, 0.7 s): ~0.42 s, ~6 frames at the CM3's ~14 frames/s.
                                    # The wait is cut short first, then frames, so the watchdog never cuts the light
                                    # in the middle of a burst (that would leave dark frames).
BURST_FRAME_S = 1 / 14              # assumed frame time until the camera's own frames have been timed


def region_gray(img, region=None, step=2):
    """
    The grey picture of `region` = (cx, cy, r) of a full frame (the calibrated circle: where rig/crop.py cuts), its
    middle +-0.6 r square (the aerial image, not the dark rim), every `step`-th pixel (a 4608 x 2592 frame is big;
    the Laplacian's ranking of frames does not change). region=None: the frame's centre 40%, as sharpness().
    """
    a = np.asarray(img)
    if region is not None:
        cx, cy, r = region
        h = int(0.6 * r)
        y0, x0 = max(0, int(cy) - h), max(0, int(cx) - h)
        a = a[y0:int(cy) + h, x0:int(cx) + h]
    else:
        H, W = a.shape[:2]
        a = a[int(H * 0.3):int(H * 0.7), int(W * 0.3):int(W * 0.7)]
    return to_gray(a[::step, ::step])


def burst_sharpness(img, region=None):
    """Sharpness of one burst frame (src/sharpness.cpp if built, else numpy: rig/fast_sharpness.py)."""
    import fast_sharpness
    return fast_sharpness.sharpness(region_gray(img, region))


def do_burst(cam, lights, settings_path, out_dir, name, n=BURST, region=None, mode="manual", t_lock=None,
             settle_frames=BURST_SETTLE_FRAMES, subject=None):
    """
    The handheld's shot: the white LED at full ("the flash"), the locked settings, `n` full-resolution frames, and
    only the SHARPEST kept (a hand on a bench still moves a little; one of the frames is usually crisper).

    Faster than do_shoot, so the frames are taken while the image is still where auto-capture saw it lined up:
      - the locked settings and the full light are switched on TOGETHER (do_shoot waits for the settings first,
        then 0.3 s for the light: ~0.75 s in all);
      - instead of fixed waits, frames are thrown away until (a) `settle_frames` frames have passed since the light
        came on and (b) the camera reports the locked settings (within 5%; at most BURST_MAX_WAIT_FRAMES frames,
        then it goes ahead and the log says so). On the Camera Module 3 (~14 frames/s) that is ~0.15-0.3 s.
    Light safety: the flash goes through the same lights as do_shoot (light_safety.SafeLights): `subject` (default:
    `name`; on the bench the print id) is the eye it counts against, and a used-up budget raises LightRefused before
    any light (nothing saved). The flash is kept within BURST_FLASH_SHARE of the flash watchdog: the wait for the
    settings is cut short, then fewer frames are taken (at least one), so the light is never cut mid-burst.
    Saves <out_dir>/<name>.png (the sharpest frame; never overwrites) and appends to capture_log.csv (as do_shoot)
    and burst_log.csv (mode, every frame's sharpness, which was kept, time from the lock / the light to each step).
    Returns (path, info).
    """
    import fast_sharpness  # noqa: F401  (fail early if the module is missing)
    s = load_settings(settings_path)
    asked = locked_controls(s)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{name}.png")
    if os.path.exists(path):
        sys.exit(f"{path} exists: pick another --name (photos are never overwritten)")
    if hasattr(lights, "set_subject"):
        lights.set_subject(subject or name)      # the eye (print) this flash counts against
    flash_s = BURST_FLASH_SHARE * getattr(lights, "max_flash_s", light_safety.MAX_FLASH_S)
    t0 = time.monotonic()
    t_lock = t0 if t_lock is None else t_lock
    begin, end = getattr(cam, "begin_burst", None), getattr(cam, "end_burst", None)
    if begin:
        begin()                                  # pretend cameras: the same print for the whole burst
    sharp, best, dropped, ok_settings = [], None, 0, False
    try:
        cam.set(asked, settle=False)
        lights.only("white")                     # SafeLights: raises LightRefused (light off) if the budget is used
        t_on = time.monotonic()
        frame_s, t_prev = BURST_FRAME_S, t_on
        for i in range(BURST_MAX_WAIT_FRAMES):
            md = cam.metadata()                  # waits for the next frame
            now = time.monotonic()
            if dropped:                          # time the camera's own frames (the first wait includes the switch)
                frame_s = now - t_prev
            t_prev = now
            dropped += 1
            ok_settings = not differences(asked, md)
            if dropped >= settle_frames and ok_settings:
                break
            if now - t_on + (n + 1) * frame_s > flash_s:
                break                            # no more waiting: the burst itself must fit in the flash
        t_first = time.monotonic()
        for k in range(n):
            if k and time.monotonic() - t_on + frame_s > flash_s:
                break                            # one more frame would run past the flash limit: keep what we have
            img, md = cam.image()
            v = burst_sharpness(img, region)
            sharp.append(v)
            if best is None or v > best[0]:
                best = (v, k, img, md)
        t_done = time.monotonic()
    finally:
        lights.only(None)                        # light off even if the capture failed
        if end:
            end()
    _, kept, img, md = best
    img.save(path, compress_level=1)
    warn = differences(asked, md)
    log_path = os.path.join(out_dir, "capture_log.csv")
    new_log = not os.path.exists(log_path)
    with open(log_path, "a", newline="") as f:
        log = csv.writer(f)
        if new_log:
            log.writerow(["file", "time", "settings_file", "exposure_us", "analogue_gain", "red_gain",
                          "blue_gain", "lens_position", "reported_exposure_us", "reported_gain",
                          "reported_lens_position", "warnings"])
        log.writerow([os.path.basename(path), time.strftime("%Y-%m-%d %H:%M:%S"), os.path.basename(settings_path),
                      asked["ExposureTime"], asked["AnalogueGain"], *asked["ColourGains"], asked["LensPosition"],
                      md.get("ExposureTime"), md.get("AnalogueGain"), md.get("LensPosition"), "; ".join(warn)])
    info = {"mode": mode, "n": len(sharp), "n_asked": n, "kept": kept, "ms_flash": 1000 * (t_done - t_on), "sharpness": sharp, "dropped": dropped,
            "settings_reported": ok_settings, "ms_lock_to_light": 1000 * (t_on - t_lock),
            "ms_light_to_first": 1000 * (t_first - t_on), "ms_burst": 1000 * (t_done - t_first),
            "ms_lock_to_first": 1000 * (t_first - t_lock)}
    blog = os.path.join(out_dir, "burst_log.csv")
    new_b = not os.path.exists(blog)
    with open(blog, "a", newline="") as f:
        w = csv.writer(f)
        if new_b:
            w.writerow(["file", "time", "mode", "frames", "kept", "sharpness", "frames_waited", "settings_reported",
                        "ms_lock_to_first_frame", "ms_light_to_first_frame", "ms_burst", "ms_flash"])
        w.writerow([os.path.basename(path), time.strftime("%Y-%m-%d %H:%M:%S"), mode, len(sharp), kept + 1,
                    " ".join(f"{v:.1f}" for v in sharp), dropped, ok_settings, f"{info['ms_lock_to_first']:.0f}",
                    f"{info['ms_light_to_first']:.0f}", f"{info['ms_burst']:.0f}", f"{info['ms_flash']:.0f}"])
    short = f", {len(sharp)} of {n} fitted in the flash" if len(sharp) < n else ""
    print(f"Saved {path} (sharpest of {len(sharp)}: frame {kept + 1}{short})" + (f"  WARNING: {'; '.join(warn)}" if warn else ""))
    return path, info


# ---------------------------------------------------------------------------------------------------------
# Check with a pretend camera (no Pi needed)
# ---------------------------------------------------------------------------------------------------------

class PretendCamera:
    """
    Behaves like Camera for this script: a fixed pattern of stripes, blurred more the further the lens
    position is from `sharp_at`, and metadata that echoes the controls (or not, to test the warning).
    """

    def __init__(self, sharp_at=8.7, drift=1.0):
        self.sharp_at, self.drift, self.c = sharp_at, drift, {}
        rng = np.random.default_rng(0)
        self.base = rng.random((120, 200)).astype(np.float32) * 255

    def set(self, controls, settle=True):
        self.c.update(controls)

    def metadata(self):
        return {"ExposureTime": 12000, "AnalogueGain": 2.0, "ColourGains": (1.9, 1.6),
                "LensPosition": self.c.get("LensPosition", 0.0)}

    def gray(self):
        from PIL import Image, ImageFilter
        blur = 0.3 + 3.0 * abs(self.c.get("LensPosition", 0.0) - self.sharp_at)
        return np.asarray(Image.fromarray(self.base.astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur)),
                          dtype=np.float32)

    def image(self):
        from PIL import Image
        md = {"ExposureTime": int(self.c["ExposureTime"] * self.drift), "AnalogueGain": self.c["AnalogueGain"],
              "ColourGains": self.c["ColourGains"], "LensPosition": self.c["LensPosition"]}
        return Image.fromarray(np.stack([self.base] * 3, -1).astype(np.uint8)), md

    def close(self):
        pass


class PretendLights:
    def __init__(self):
        self.state, self.history = None, []

    def only(self, which):
        self.state = which
        self.history.append(which)

    def dim(self, level):
        self.state = f"white {round(100 * level)}%" if level > 0 else None
        self.history.append(self.state)

    def close(self):
        self.only(None)


class FileCamera:
    """
    `--fake <folder>`: a pretend camera for the laptop, built from saved pictures. Each photo taken is the next
    picture in the folder (name order, round and round), blurred more the further the lens position is from a
    pretend best focus `sharp_at`; auto exposure / white balance report fixed made-up numbers, and with them
    off the metadata echoes the locked settings. `--fake synthetic` uses rig/crop.py's cartoon rig frames.
    Lets focus -> settings -> shoot -> rig/pi_screen.py run end to end before the parts arrive.
    """

    AUTO = {"ExposureTime": 16000, "AnalogueGain": 1.5, "ColourGains": (1.85, 1.45)}

    def __init__(self, source, sharp_at=9.0):
        self.source, self.sharp_at, self.c, self.i = source, sharp_at, {}, 0
        self.lores, self._small, self.t0 = None, {}, time.monotonic()
        if source == "synthetic":
            self.names = [f"synthetic_{k}" for k in range(8)]
        else:
            exts = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")
            self.names = sorted(f for f in os.listdir(source) if f.lower().endswith(exts))
            if not self.names:
                sys.exit(f"--fake {source}: no pictures in that folder")

    def _picture(self, k):
        from PIL import Image
        name = self.names[k % len(self.names)]
        if self.source == "synthetic":
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from crop import synthetic_frame
            return synthetic_frame(seed=k % len(self.names))
        return Image.open(os.path.join(self.source, name)).convert("RGB")

    def _blurred(self, img):
        from PIL import ImageFilter
        radius = 3.0 * abs(self.c.get("LensPosition", 0.0) - self.sharp_at) * max(img.size) / 1000
        return img if radius < 0.2 else img.filter(ImageFilter.GaussianBlur(radius))

    def lens_range(self):
        return (0.0, 15.0)

    def set(self, controls, settle=True):
        self.c.update(controls)

    def metadata(self):
        md = dict(self.AUTO) if self.c.get("AeEnable", True) else {
            "ExposureTime": self.c["ExposureTime"], "AnalogueGain": self.c["AnalogueGain"],
            "ColourGains": self.c["ColourGains"]}
        md["LensPosition"] = self.c.get("LensPosition", 0.0)
        return md

    def gray(self):
        img = self._blurred(self._picture(self.i))                                    # blur at full size,
        return to_gray(np.asarray(img.resize((max(1, img.size[0] // 4), max(1, img.size[1] // 4)))))  # then shrink

    def begin_burst(self):
        """do_burst: the next image() calls are frames of the SAME print (k = 0, 1, 2, ...), the first one exactly
        what a single shot gives, later ones with a little made-up hand-shake blur, so the sharpest is frame 1."""
        self.burst_k = 0

    def end_burst(self):
        self.burst_k = None
        self.i += 1

    def image(self):
        img = self._blurred(self._picture(self.i))
        k = getattr(self, "burst_k", None)
        if k is None:
            self.i += 1
        else:
            from PIL import ImageFilter
            self.burst_k += 1
            if k > 0:                            # frames 2, 3, ...: a slight blur (the hand moved a little)
                img = img.filter(ImageFilter.GaussianBlur(0.6 * k * max(img.size) / 1000))
        return img, self.metadata()

    def preview_rgb(self):
        """
        The aiming preview: the picture the NEXT shot will hand out, shrunk to `lores` (set by the caller, e.g.
        640 wide with the frames' own shape), blurred like a shot at this lens position, and shifted by a slow
        made-up hand tremor of ~1.5% of the width, so the screen moves as a live camera would. ~14 frames/s.
        """
        from PIL import Image
        k = self.i % len(self.names)
        if k not in self._small:                 # decode each (big) saved frame once
            self._small = {k: self._picture(k).resize(self.lores, Image.Resampling.BILINEAR)}
        img = self._blurred(self._small[k])
        t = time.monotonic() - self.t0
        amp = 0.015 * self.lores[0]
        # whole pixels: a sub-pixel shift would be resampled, which softens the picture by a different amount each
        # frame and makes the focus measure jump (a real sensor has no such step)
        dx, dy = round(amp * np.sin(1.3 * t)), round(amp * np.sin(0.9 * t + 1.0))
        img = img.transform(img.size, Image.Transform.AFFINE, (1, 0, -dx, 0, 1, -dy), Image.Resampling.NEAREST)
        time.sleep(max(0.0, 1 / 14 - (time.monotonic() - self.t0 - t)))   # about the real camera's frame rate
        return np.asarray(img)

    def close(self):
        pass


class PrintLights:
    """`--fake`: pretend lights that say what a real rig would switch (and remember it in `history`)."""

    def __init__(self):
        self.state, self.history = None, []

    def only(self, which):
        if which != self.state:
            print(f"  [pretend lights] {which or 'all'} {'on' if which else 'off'}")
        self.state = which
        self.history.append(which)

    def dim(self, level):
        """Aiming light: the white LED at `level` (0..1)."""
        state = f"white {round(100 * level)}%" if level > 0 else None
        if state != self.state:
            print(f"  [pretend lights] {state + ' (aiming)' if state else 'all off'}")
        self.state = state
        self.history.append(state)

    def close(self):
        self.only(None)


def _checks():
    """Returns {check name: passed}. Run by `python rig/capture.py check` and by selftest.py."""
    import tempfile
    from contextlib import redirect_stdout
    from io import StringIO
    from PIL import Image

    results = {}
    with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        settings = os.path.join(tmp, "rig_settings.json")
        cam, lights = PretendCamera(sharp_at=8.7), PretendLights()
        best = do_focus(cam, lights, "ir", 4.0, 12.0, settings)
        results["focus sweep finds the sharpest lens position (within 0.1 dioptre)"] = abs(best - 8.7) <= 0.1
        do_settings(cam, lights, settings, wait_s=0)
        s = load_settings(settings)
        ctrl = locked_controls(s)
        results["settings lock exposure, gain, white balance and focus (all automatic off)"] = (
            ctrl["AeEnable"] is False and ctrl["AwbEnable"] is False and ctrl["AfMode"] == "manual"
            and ctrl["ExposureTime"] == 12000 and ctrl["ColourGains"] == (1.9, 1.6) and ctrl["LensPosition"] == best)
        frames = os.path.join(tmp, "frames")
        paths = do_shoot(cam, lights, settings, frames, "print01", repeat=2, settle_s=0)
        pixels_same = all(np.array_equal(np.asarray(Image.open(p))[..., 0], cam.base.astype(np.uint8)) for p in paths)
        results["shots are saved as lossless PNG (pixels unchanged)"] = (
            len(paths) == 2 and all(p.endswith(".png") for p in paths) and pixels_same)
        results["white light only during the shot, everything off afterwards"] = (
            lights.state is None and "white" in lights.history)
        drifting = PretendCamera(drift=1.2)
        do_shoot(drifting, lights, settings, frames, "print02", settle_s=0)
        with open(os.path.join(frames, "capture_log.csv")) as f:
            rows = list(csv.DictReader(f))
        results["log notes a shot whose exposure differs from the locked one"] = (
            len(rows) == 3 and rows[0]["warnings"] == "" and "ExposureTime" in rows[2]["warnings"])
        try:
            do_shoot(cam, lights, settings, frames, "print01", repeat=2, settle_s=0)
            refused = False
        except SystemExit:
            refused = True
        results["refuses to overwrite an earlier photo"] = refused
        # --fake <folder>: the whole focus -> settings -> shoot chain on saved pictures, as on the laptop.
        saved = os.path.join(tmp, "saved")
        os.makedirs(saved)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from crop import synthetic_frame
        for k in range(2):
            synthetic_frame(w=640, h=360, center=(330, 170), radius=120, seed=k).save(os.path.join(saved, f"f{k}.png"))
        fcam, flights = FileCamera(saved), PrintLights()
        settings2 = os.path.join(tmp, "fake_settings.json")
        best2 = do_focus(fcam, flights, "white", 4.0, 12.0, settings2)
        do_settings(fcam, flights, settings2, wait_s=0)
        shots = do_shoot(fcam, flights, settings2, os.path.join(tmp, "fake_frames"), "U001", repeat=3, settle_s=0)
        first = np.asarray(Image.open(shots[0]), dtype=np.int16)
        orig = np.asarray(Image.open(os.path.join(saved, "f0.png")), dtype=np.int16)
        with open(os.path.join(tmp, "fake_frames", "capture_log.csv")) as f:
            fake_rows = list(csv.DictReader(f))
        results["--fake folder: focus finds the pretend best focus, shots cycle the saved pictures, log clean"] = (
            abs(best2 - 9.0) <= 0.1 and len(shots) == 3 and np.abs(first - orig).mean() < 1.0
            and all(r["warnings"] == "" for r in fake_rows) and flights.state is None)
        # Aiming: the controls keep focus and white balance locked but let exposure follow the dim light; the
        # pretend camera's preview is the next shot's picture, small; dimming is remembered, and the shot is full.
        aim = aim_controls(load_settings(settings2))
        fcam.lores = (320, 180)
        prev = fcam.preview_rgb()
        nxt = np.asarray(Image.open(os.path.join(saved, f"f{fcam.i % 2}.png")).resize((320, 180)), dtype=np.int16)
        flights.dim(AIM_LIGHT)
        dimmed = flights.state
        do_shoot(fcam, flights, settings2, os.path.join(tmp, "fake_frames"), "U002", settle_s=0)
        results["aiming: focus + white balance locked, exposure free (<= 1/10 s); preview = next shot, small"] = (
            aim["AeEnable"] is True and aim["AwbEnable"] is False and aim["LensPosition"] == best2
            and aim["FrameDurationLimits"][1] <= 100_000 and prev.shape == (180, 320, 3)
            and np.abs(prev.astype(np.int16) - nxt).mean() < 12 and dimmed == f"white {round(100 * AIM_LIGHT)}%"
            and flights.history[-2:] == ["white", None])
        # Burst (the handheld's shot): full light only for the burst, frames waited for until the camera reports the
        # locked settings, the sharpest of 3 kept (the pretend camera blurs frames 2 and 3 a little), both logs written,
        # the pretend camera moves on by ONE print, and an existing name is refused.
        i_before, flights.history = fcam.i, []
        bpath, info = do_burst(fcam, flights, settings2, os.path.join(tmp, "fake_frames"), "U003", n=3,
                               region=(330, 170, 120), mode="auto")
        kept = np.asarray(Image.open(bpath), dtype=np.int16)
        single = np.asarray(fcam._blurred(fcam._picture(i_before)), dtype=np.int16)
        with open(os.path.join(tmp, "fake_frames", "burst_log.csv")) as f:
            brow = list(csv.DictReader(f))
        try:
            do_burst(fcam, flights, settings2, os.path.join(tmp, "fake_frames"), "U003")
            b_refused = False
        except SystemExit:
            b_refused = True
        results["burst: light full only for the burst, waits for the locked settings, keeps the sharpest of 3, logs it"] = (
            flights.history[:1] == ["white"] and flights.history[1] is None and flights.state is None
            and info["kept"] == 0 and info["sharpness"][0] > info["sharpness"][1] > info["sharpness"][2]
            and info["settings_reported"] and info["dropped"] >= BURST_SETTLE_FRAMES
            and np.abs(kept - single).max() == 0 and fcam.i == i_before + 1
            and len(brow) == 1 and brow[0]["mode"] == "auto" and brow[0]["kept"] == "1" and b_refused)
        # a camera that never reports the locked settings: the burst still happens (after a bounded wait), and says so
        class Stubborn(PretendCamera):
            def metadata(self):
                return dict(super().metadata(), ExposureTime=20000)
        stubborn = Stubborn()
        _, info2 = do_burst(stubborn, lights, settings, frames, "print03", n=2)
        results["burst: a camera that never reports the locked settings is shot after a bounded wait, noted"] = (
            info2["dropped"] == BURST_MAX_WAIT_FRAMES and info2["settings_reported"] is False and lights.state is None)
        # a slow camera (0.05 s a frame) asked for 10 frames: the burst stops early so the flash stays inside
        # BURST_FLASH_SHARE of the watchdog (0.42 s), never cut mid-burst
        class Slow(PretendCamera):
            def metadata(self):
                time.sleep(0.05)
                return super().metadata()

            def image(self):
                time.sleep(0.05)
                return super().image()
        _, info3 = do_burst(Slow(), lights, settings, frames, "print04", n=10)
        limit_ms = 1000 * BURST_FLASH_SHARE * light_safety.MAX_FLASH_S
        results["burst: a slow camera's burst is shortened to fit inside the flash limit (light never cut mid-burst)"] = (
            1 <= info3["n"] < 10 and info3["ms_flash"] <= limit_ms + 30 and lights.state is None)
        # Light safety (light_safety.py): the same chain through SafeLights. Focus under the dim light, settings in
        # short flashes, every period of light logged under its subject, a shot refused once its eye's budget is used.
        llog = os.path.join(tmp, "safe", "light_log.csv")
        safe = open_lights(fake=saved, light_log=llog)
        scam = FileCamera(saved)
        settings3 = os.path.join(tmp, "safe_settings.json")
        do_focus(scam, safe, "white", 4.0, 12.0, settings3)
        do_settings(scam, safe, settings3, wait_s=0)
        do_shoot(scam, safe, settings3, os.path.join(tmp, "safe"), "S001", settle_s=0)
        safe.totals["S002"] = safe.budget                # this eye has had its light already
        try:
            do_shoot(scam, safe, settings3, os.path.join(tmp, "safe"), "S002", settle_s=0)
            refused = False
        except LightRefused:
            refused = not os.path.exists(os.path.join(tmp, "safe", "S002.png")) and safe.state is None
        safe.close()
        with open(llog) as f:
            lrows = list(csv.DictReader(f))
        cal = [r for r in lrows if r["subject"] == "model eye (calibration)"]
        results["light safety: focus under the dim light, settings in short flashes, each light period logged "
                "per eye; a shot is refused (light off, no photo) once that eye's budget is used"] = (
            isinstance(safe, light_safety.SafeLights) and cal[0]["channel"] == "aim" and cal[0]["level"] == f"{AIM_LIGHT:.2f}"
            and [r["channel"] for r in cal[1:]] == ["flash", "flash"] and load_settings(settings3)["settings_converged"]
            and any(r["subject"] == "S001" and r["channel"] == "flash" for r in lrows)
            and refused and lrows[-1]["note"] == "refused: budget")
        # the burst (auto-capture's shot) goes through the same budget: logged as one flash under its print id,
        # and refused (light off, nothing saved) once that print's budget is used
        do_burst(scam, safe, settings3, os.path.join(tmp, "safe"), "S003_auto", n=3, subject="S003")
        safe.totals["S004"] = safe.budget
        try:
            do_burst(scam, safe, settings3, os.path.join(tmp, "safe"), "S004_auto", n=3, subject="S004")
            b_refused = False
        except LightRefused:
            b_refused = not os.path.exists(os.path.join(tmp, "safe", "S004_auto.png")) and safe.state is None
        safe.close()
        with open(llog) as f:
            lrows2 = list(csv.DictReader(f))
        results["light safety: a burst is one budgeted flash under its print id, refused once the budget is used"] = (
            [r["channel"] for r in lrows2 if r["subject"] == "S003"] == ["flash"] and b_refused
            and lrows2[-1]["subject"] == "S004" and lrows2[-1]["note"] == "refused: budget")
    # The real Lights class with a stand-in gpiozero: on the safety board the flash pin is never PWM'd, and the aiming
    # light is its own pin; on the v1 wiring the flash pin is PWM-dimmed.
    import types
    pins = {}

    class _Pin:
        def __init__(self, pin, frequency=None):
            self.pin, self.pwm, self.value = pin, frequency is not None, 0
            pins[pin] = self

        def on(self):
            self.value = 1

        def off(self):
            self.value = 0

    real = sys.modules.get("gpiozero")
    sys.modules["gpiozero"] = types.SimpleNamespace(LED=_Pin, PWMLED=_Pin)
    try:
        board = Lights(12, None, dimmable=True, aim_pin=13)
        board.dim(0.25)
        aiming = (pins[12].value, pins[13].value)
        board.only("white")
        flash = (pins[12].value, pins[13].value)
        board.close()
        no_pwm = not pins[12].pwm and not pins[13].pwm and (pins[12].value, pins[13].value) == (0, 0)
        v1 = Lights(12, None, dimmable=True)
        v1.dim(0.25)
        v1_ok = pins[12].pwm and pins[12].value == 0.25
    finally:
        if real is None:
            sys.modules.pop("gpiozero")
        else:
            sys.modules["gpiozero"] = real
    results["lights: safety board = flash pin plain on/off (never PWM), aiming on its own pin; v1 = PWM-dimmed"] = (
        aiming == (0, 1) and flash == (1, 0) and no_pwm and v1_ok)
    # The camera's small aiming stream is YUV420: our conversion back to RGB must match the colours (smooth picture;
    # colour is stored once per 2 x 2 block, so sharp colour edges would blur a little: that is the format).
    yy, xx = np.mgrid[0:36, 0:64].astype(np.float32)
    rgb = np.stack([60 + 2.5 * xx, 40 + 4 * yy, 200 - 1.5 * xx - yy], -1).clip(0, 255).astype(np.uint8)
    packed = rgb_to_yuv420(rgb)
    back = yuv420_to_rgb(packed, 64, 36)
    padded = np.zeros((packed.shape[0], 80), np.uint8)               # a row stride wider than the picture
    y_rows = 36
    padded[:y_rows, :64] = packed[:y_rows]
    u_pl, v_pl = packed[36:45].reshape(18, 32), packed[45:54].reshape(18, 32)
    up, vp = np.zeros((18, 40), np.uint8), np.zeros((18, 40), np.uint8)
    up[:, :32], vp[:, :32] = u_pl, v_pl
    padded[36:] = np.concatenate([up.reshape(-1), vp.reshape(-1)]).reshape(-1, 80)
    back_padded = yuv420_to_rgb(padded, 64, 36)
    results["aiming: YUV420 -> RGB (full-range BT.601) gives the colours back, also with a padded row stride"] = (
        back.shape == (36, 64, 3) and np.abs(back.astype(int) - rgb.astype(int)).max() <= 5
        and np.abs(back.astype(int) - rgb.astype(int)).mean() < 1.5
        and np.array_equal(back, back_padded))
    return results


def cmd_check(args):
    results = _checks()
    for name, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not all(results.values()):
        sys.exit(1)


def open_lights(fake=None, white_pin=WHITE_PIN, ir_pin=IR_PIN, aim_pin=None, light_log=None, dimmable=True):
    """
    The lights wrapped in light_safety.SafeLights (budget, watchdogs, light log). aim_pin = the light-safety board.
    With real hardware on the board, refuses (LightRefused) until `light_safety.py hwtest` has passed in the last 24 h.
    """
    raw = PrintLights() if fake else Lights(white_pin, ir_pin, dimmable=dimmable, aim_pin=aim_pin)
    try:
        return light_safety.protect(raw, board="safe" if aim_pin is not None else "v1", log_path=light_log,
                                    hardware=not fake)
    except Exception:
        raw.close()
        raise


def with_hardware(size, fn, fake=None, white_pin=WHITE_PIN, ir_pin=IR_PIN, aim_pin=None, light_log=None):
    """Open camera and lights (or, with `fake`, the pretend ones), run fn(cam, lights), and always switch the
    lights off and close the camera. light_log: CSV of every period of light (light_safety.py)."""
    lights = open_lights(fake, white_pin, ir_pin, aim_pin, light_log)
    cam = None
    try:
        cam = FileCamera(fake) if fake else Camera(size)
        return fn(cam, lights)
    finally:
        lights.close()
        if cam is not None:
            cam.close()


def add_hardware_args(*parsers):
    """The options every hardware command shares: which pins, or a pretend camera."""
    for q in parsers:
        q.add_argument("--fake", default=None, metavar="FOLDER",
                       help="no Pi: pretend camera from the pictures in FOLDER ('synthetic' = cartoon frames)")
        q.add_argument("--white-pin", type=int, default=WHITE_PIN, help=f"BCM pin of the white LED's transistor ({WHITE_PIN})")
        q.add_argument("--ir-pin", type=int, default=IR_PIN, help="BCM pin of an IR LED, if the rig has one")
        q.add_argument("--aim-pin", type=int, default=None,
                       help="the light-safety board's aiming pin (13); without it: the v1 wiring (PWM-dimmed flash pin)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("focus", help="sweep the lens and save the sharpest position")
    f.add_argument("--out", required=True, help="settings file (json), created or updated")
    f.add_argument("--light", choices=["ir", "white"], default="white",
                   help="light during the sweep (white: model eye, same light as the photo)")
    f.add_argument("--lo", type=float, default=4.0, help="nearest-to-far sweep range in dioptres (4..12)")
    f.add_argument("--hi", type=float, default=12.0)
    s = sub.add_parser("settings", help="measure exposure and white balance once and lock them")
    s.add_argument("--out", required=True, help="the settings file from `focus`")
    t = sub.add_parser("shoot", help="take photos with the locked settings")
    t.add_argument("--settings", required=True)
    t.add_argument("--out", required=True, help="folder for the PNGs and capture_log.csv")
    t.add_argument("--name", required=True, help="file name without extension, e.g. print07")
    t.add_argument("--repeat", type=int, default=1, help="photos in a row (name_1, name_2, ...)")
    c = sub.add_parser("check", help="test the logic with a pretend camera (no Pi needed)")
    add_hardware_args(f, s, t)
    args = p.parse_args()
    hw = {"fake": args.fake, "white_pin": args.white_pin, "ir_pin": args.ir_pin,
          "aim_pin": args.aim_pin} if args.cmd != "check" else {}
    if args.cmd in ("focus", "settings"):
        hw["light_log"] = os.path.join(os.path.dirname(os.path.abspath(args.out)), "light_log.csv")
    elif args.cmd == "shoot":
        hw["light_log"] = os.path.join(args.out, "light_log.csv")

    try:
        if args.cmd == "check":
            cmd_check(args)
        elif args.cmd == "focus":
            with_hardware(FOCUS_SIZE, lambda cam, lights: do_focus(cam, lights, args.light, args.lo, args.hi,
                                                                   args.out), **hw)
        elif args.cmd == "settings":
            # Measured at full size: exposure chosen on the photo's own sensor mode.
            with_hardware(FULL_SIZE, lambda cam, lights: do_settings(cam, lights, args.out), **hw)
        else:
            with_hardware(FULL_SIZE, lambda cam, lights: do_shoot(cam, lights, args.settings, args.out, args.name,
                                                                   args.repeat), **hw)
    except LightRefused as e:
        sys.exit(f"LIGHT SAFETY: {e}")


if __name__ == "__main__":
    main()
