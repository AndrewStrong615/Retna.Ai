"""
Rig capture: take bench-rig photos on the Raspberry Pi 5 with the camera settings LOCKED.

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

Lights (see the build guide): IR 850 nm LED on GPIO17 (pin 11), warm white LED on GPIO27 (pin 13), each
switched through a transistor. The IR LED is for aiming and focusing without bright light; the white LED is
for the photo. MODEL EYE ONLY: no human eye goes in front of this rig before a light-safety check
(ISO 15004-2), an adult mentor and an approved study protocol.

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
"""

import argparse
import csv
import json
import os
import sys
import time

import numpy as np

SETTINGS_VERSION = 1
IR_PIN, WHITE_PIN = 17, 27          # BCM numbers (physical pins 11 and 13)
FULL_SIZE = (4608, 2592)            # Camera Module 3 full sensor
FOCUS_SIZE = (1152, 648)            # a quarter in each direction: fast frames for the focus sweep
SETTLE_FRAMES = 6                   # frames to wait after changing controls (they take a few frames to apply)
TOLERANCE = 0.05                    # asked vs reported settings may differ this much before we warn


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
    """The IR and white LEDs. Both start OFF; close() switches both off again."""

    def __init__(self):
        from gpiozero import LED
        self.ir, self.white = LED(IR_PIN), LED(WHITE_PIN)
        self.ir.off()
        self.white.off()

    def only(self, which):
        """Switch on one light ("ir", "white") or none (None), the other off."""
        self.ir.on() if which == "ir" else self.ir.off()
        self.white.on() if which == "white" else self.white.off()

    def close(self):
        self.only(None)


class Camera:
    """Thin wrapper around Picamera2, so the logic below can also run with PretendCamera in `check`."""

    def __init__(self, size):
        from picamera2 import Picamera2
        self.cam = Picamera2()
        # RGB888 + capture_image gives a correct PIL picture (capture_array of RGB888 is in BGR order).
        self.cam.configure(self.cam.create_still_configuration(main={"size": size, "format": "RGB888"}))
        self.cam.start()

    def set(self, controls):
        """Apply controls, then let a few frames pass so they are really in effect."""
        from libcamera import controls as lc
        c = dict(controls)
        if "AfMode" in c:                        # our json stores "manual"; libcamera wants its enum
            c["AfMode"] = lc.AfModeEnum.Manual
        self.cam.set_controls(c)
        for _ in range(SETTLE_FRAMES):
            self.cam.capture_metadata()

    def metadata(self):
        return self.cam.capture_metadata()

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
# Commands (camera and lights are passed in, so `check` can pass pretend ones)
# ---------------------------------------------------------------------------------------------------------

def do_focus(cam, lights, light, lo, hi, out_path):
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
    print("  coarse sweep: " + "  ".join(f"{p:.1f}:{'#' * int(round(10 * v / peak))}" for p, v in scores[:17]))
    return best


def do_settings(cam, lights, out_path, wait_s=2.0):
    s = load_settings(out_path) if os.path.exists(out_path) else {}
    if "lens_position" not in s:
        sys.exit(f"{out_path} has no focus yet: run `focus` first")
    lights.only("white")
    cam.set({"AfMode": "manual", "LensPosition": s["lens_position"], "AeEnable": True, "AwbEnable": True})
    time.sleep(wait_s)                                   # let auto exposure / white balance converge
    md = cam.metadata()
    lights.only(None)
    s.update({"exposure_us": int(md["ExposureTime"]), "analogue_gain": float(md["AnalogueGain"]),
              "colour_gains": [float(g) for g in md["ColourGains"]],
              "measured_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    save_settings(out_path, s)
    print(f"Locked: exposure {s['exposure_us']} us, gain {s['analogue_gain']:.2f}, colour gains "
          f"{s['colour_gains'][0]:.3f} / {s['colour_gains'][1]:.3f}, lens {s['lens_position']:.2f}. Saved {out_path}.")
    if s["analogue_gain"] > 4:
        print("NOTE: high gain means a noisy photo; a brighter white LED (smaller resistor, within its rating) helps.")


def do_shoot(cam, lights, settings_path, out_dir, name, repeat=1, settle_s=0.3):
    s = load_settings(settings_path)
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

    def set(self, controls):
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
    return results


def cmd_check(args):
    results = _checks()
    for name, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not all(results.values()):
        sys.exit(1)


def with_hardware(size, fn):
    """Open camera and lights, run fn(cam, lights), and always switch the lights off and close the camera."""
    lights = Lights()
    cam = None
    try:
        cam = Camera(size)
        return fn(cam, lights)
    finally:
        lights.close()
        if cam is not None:
            cam.close()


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
    args = p.parse_args()

    if args.cmd == "check":
        cmd_check(args)
    elif args.cmd == "focus":
        with_hardware(FOCUS_SIZE, lambda cam, lights: do_focus(cam, lights, args.light, args.lo, args.hi, args.out))
    elif args.cmd == "settings":
        # Measured at full size: exposure chosen on the photo's own sensor mode.
        with_hardware(FULL_SIZE, lambda cam, lights: do_settings(cam, lights, args.out))
    else:
        with_hardware(FULL_SIZE, lambda cam, lights: do_shoot(cam, lights, args.settings, args.out, args.name,
                                                               args.repeat))


if __name__ == "__main__":
    main()
