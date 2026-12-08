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
  python rig/capture.py build-sharpness   (once per computer: compiles src/sharpness.cpp, the C++ focus measure)

Sharpness in C++: `focus` scores every lens position with the variance of the Laplacian. src/sharpness.cpp
(Alejandro) does the same math in C++; once `build-sharpness` has compiled it (g++ on the Pi; MinGW g++ on
Windows), `sharpness()` uses it automatically and falls back to the numpy version when it is not built.
`RETNA_SHARPNESS=python` forces numpy. The focus result records which one ran ("sharpness_engine").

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
import ctypes
import json
import os
import sys
import time

import numpy as np

SETTINGS_VERSION = 1
WHITE_PIN = 12                      # BCM number of the white LED's transistor (physical pin 32; the LCD uses 27)
IR_PIN = None                       # v1 has no IR LED (an earlier plan: GPIO17, physical pin 11)
FULL_SIZE = (4608, 2592)            # Camera Module 3 full sensor
FOCUS_SIZE = (1152, 648)            # a quarter in each direction: fast frames for the focus sweep
SETTLE_FRAMES = 6                   # frames to wait after changing controls (they take a few frames to apply)
TOLERANCE = 0.05                    # asked vs reported settings may differ this much before we warn


# ---------------------------------------------------------------------------------------------------------
# Sharpness: how much fine detail is in focus
# ---------------------------------------------------------------------------------------------------------

def sharpness(gray, centre_share=0.4, engine="auto"):
    """
    Variance of the Laplacian on the centre of the frame (Pech-Pacheco et al. 2000): a standard focus measure.

    The Laplacian (4 * pixel - its four neighbours) is near 0 on smooth areas and large on sharp edges such as
    vessel borders. A blurred image has weak edges, so the spread (variance) of the Laplacian is small; in
    focus it is largest. Only the centre is used: that is where the aerial image is, not the lens rim.

    engine: "auto" = the C++ version (src/sharpness.cpp) if it is built, else numpy; "cpp" = C++ only (error
    if not built); "python" = numpy only. Both give the same number (to float rounding; `check` compares them).
    """
    if engine != "python":
        native = native_sharpness()
        if native is not None:
            return native_call(native, gray, centre_share)
        if engine == "cpp":
            raise RuntimeError(f"C++ sharpness not built ({native_library_path()} missing): "
                               "run `python rig/capture.py build-sharpness`")
    return sharpness_numpy(gray, centre_share)


def sharpness_numpy(gray, centre_share=0.4):
    """The numpy version of sharpness() (the original; the C++ one must agree with it)."""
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


# ---------------------------------------------------------------------------------------------------------
# The C++ sharpness (src/sharpness.cpp): built once with `build-sharpness`, loaded with ctypes (no extra package)
# ---------------------------------------------------------------------------------------------------------

SRC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
NATIVE_FILE = {"win32": "sharpness.dll", "darwin": "libsharpness.dylib"}.get(sys.platform, "libsharpness.so")
_FLOAT_P = ctypes.POINTER(ctypes.c_float)
_native = {}                        # library path -> loaded function (or None if it could not be loaded)


def native_library_path(folder=None):
    """Where the compiled library lives: next to sharpness.cpp, named for this operating system."""
    return os.path.join(folder or SRC_DIR, NATIVE_FILE)


def load_native(path):
    """The C function laplacian_variance(const float*, int h, int w, double centre_share) from a built library."""
    fn = ctypes.CDLL(os.path.abspath(path)).laplacian_variance
    fn.restype = ctypes.c_double
    fn.argtypes = [_FLOAT_P, ctypes.c_int, ctypes.c_int, ctypes.c_double]
    return fn


def native_call(fn, gray, centre_share=0.4):
    """Run the C++ function on a grey image: float32, one block of memory row after row, as the C++ code reads it."""
    g = np.ascontiguousarray(gray, dtype=np.float32)
    h, w = g.shape
    return float(fn(g.ctypes.data_as(_FLOAT_P), h, w, float(centre_share)))


def native_sharpness(path=None):
    """The C++ sharpness if it is built and loads, else None (the numpy version is used). RETNA_SHARPNESS=python
    switches it off. Loaded once per path; a library that fails to load is reported once, not at every frame."""
    if os.environ.get("RETNA_SHARPNESS", "").strip().lower() == "python":
        return None
    path = path or native_library_path()
    if path not in _native:
        _native[path] = None
        if os.path.exists(path):
            try:
                _native[path] = load_native(path)
            except (OSError, AttributeError) as e:
                print(f"NOTE: {path} could not be loaded ({e}); using the numpy sharpness. "
                      "Run `python rig/capture.py build-sharpness` again on this computer.")
    return _native[path]


def sharpness_engine():
    """"cpp" or "python": which sharpness() would run now (saved with the focus result)."""
    return "cpp" if native_sharpness() is not None else "python"


def build_native(src=None, out=None, compiler=None):
    """Compile src/sharpness.cpp into a shared library with g++ (or c++ / clang++). Returns the library path.
    Raises RuntimeError with a plain message if no compiler is found or the compile fails."""
    import shutil
    import subprocess
    src = src or os.path.join(SRC_DIR, "sharpness.cpp")
    out = out or native_library_path(os.path.dirname(src))
    cxx = compiler or next((c for c in ("g++", "c++", "clang++") if shutil.which(c)), None)
    if cxx is None:
        hint = (" On Windows install MinGW-w64 (g++), e.g. from winlibs.com, and add its bin folder to PATH."
                if sys.platform == "win32" else " On the Pi: sudo apt install -y g++")
        raise RuntimeError("No C++ compiler found (g++, c++ or clang++)." + hint)
    cmd = [cxx, "-O2", "-shared", "-o", out, src]
    if sys.platform == "win32":
        cmd += ["-static-libgcc", "-static-libstdc++"]   # the .dll then needs no MinGW files on PATH to load
    else:
        cmd.insert(3, "-fPIC")
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed:\n{done.stderr.strip()}")
    _native.pop(out, None)                               # load the new build next time
    return out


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
    """

    def __init__(self, white_pin=WHITE_PIN, ir_pin=IR_PIN):
        from gpiozero import LED
        self.white = LED(white_pin)
        self.ir = LED(ir_pin) if ir_pin is not None else None
        self.only(None)

    def only(self, which):
        """Switch on one light ("ir", "white") or none (None), the other off."""
        if which == "ir" and self.ir is None:
            print("NOTE: this rig has no IR LED (--ir-pin not given); no light on.")
        if self.ir is not None:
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
# Commands (camera and lights are passed in, so `check` can pass pretend ones)
# ---------------------------------------------------------------------------------------------------------

def do_focus(cam, lights, light, lo, hi, out_path):
    rng = cam.lens_range() if hasattr(cam, "lens_range") else None
    if rng is not None and (lo < rng[0] or hi > rng[1]):
        lo, hi = max(lo, rng[0]), min(hi, rng[1])
        print(f"Sweep clipped to the camera's own LensPosition range: {lo:g} to {hi:g} dioptres.")
    lights.only(light)
    cam.set({"AeEnable": True, "AwbEnable": True})     # let brightness settle so sharpness is comparable

    def measure(pos):
        cam.set({"AfMode": "manual", "LensPosition": pos})
        return sharpness(cam.gray())

    best, scores = focus_search(measure, lo, hi)
    lights.only(None)
    s = load_settings(out_path) if os.path.exists(out_path) else {}
    s.update({"lens_position": best, "focus_light": light, "sharpness_engine": sharpness_engine(),
              "focus_scores": [[p, round(v, 2)] for p, v in scores]})
    save_settings(out_path, s)
    peak = max(v for _, v in scores)
    print(f"Sharpest at LensPosition {best:.2f} dioptres (about {100 / max(best, 0.01):.0f} cm). Saved {out_path}.")
    if best >= hi - 0.15:
        print("NOTE: the sharpest position is at the near end of the range: the aerial image may be closer than the "
              "camera can focus. Move the camera 1-2 cm further from the lens and sweep again.")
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

    def set(self, controls):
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

    def image(self):
        img = self._blurred(self._picture(self.i))
        self.i += 1
        return img, self.metadata()

    def close(self):
        pass


class PrintLights:
    """`--fake`: pretend lights that say what a real rig would switch."""

    def __init__(self):
        self.state = None

    def only(self, which):
        if which != self.state:
            print(f"  [pretend lights] {which or 'all'} {'on' if which else 'off'}")
        self.state = which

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
        results["focus result records which sharpness ran (cpp or python)"] = (
            load_settings(settings2).get("sharpness_engine") in ("cpp", "python"))

        # The C++ sharpness (src/sharpness.cpp), compiled into the temporary folder: the check neither needs nor
        # changes a library built earlier. Same number as numpy on sharp, blurred and odd-sized frames, and the
        # focus sweep lands on the same lens position with either.
        results["sharpness: numpy fallback when the C++ library is missing or RETNA_SHARPNESS=python"] = (
            native_sharpness(os.path.join(tmp, "missing", NATIVE_FILE)) is None
            and sharpness(cam.base, engine="python") == sharpness_numpy(cam.base))
        name = "C++ sharpness (src/sharpness.cpp) = numpy's, and the focus sweep picks the same lens position"
        try:
            fn, why_not = load_native(build_native(out=os.path.join(tmp, NATIVE_FILE))), ""
        except (RuntimeError, OSError) as e:
            fn, why_not = None, str(e).splitlines()[0]
        if fn is None:
            results[f"{name} (NOT TESTED on this computer: {why_not})"] = True
        else:
            rng = np.random.default_rng(1)
            grays = [PretendCamera().gray(), rng.random((648, 1152)).astype(np.float32) * 255,
                     rng.random((101, 77)).astype(np.float32) * 255, np.full((50, 60), 128, np.float32)]
            for pos in (4.0, 8.7, 11.0):
                pc = PretendCamera(sharp_at=8.7)
                pc.set({"LensPosition": pos})
                grays.append(pc.gray())
            same = all(np.isclose(native_call(fn, g), sharpness_numpy(g), rtol=1e-4, atol=1e-3) for g in grays)

            def sweep_with(measure_gray):
                pc = PretendCamera(sharp_at=8.7)

                def measure(pos):
                    pc.set({"LensPosition": pos})
                    return measure_gray(pc.gray())
                return focus_search(measure, 4.0, 12.0)[0]

            results[name] = same and sweep_with(lambda g: native_call(fn, g)) == sweep_with(sharpness_numpy)
    return results


def cmd_check(args):
    results = _checks()
    for name, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not all(results.values()):
        sys.exit(1)


def cmd_build_sharpness(args):
    """Compile src/sharpness.cpp for this computer, then show that it loads and agrees with numpy."""
    try:
        path = build_native(compiler=args.compiler)
    except RuntimeError as e:
        sys.exit(f"Could not build the C++ sharpness: {e}\nNothing changes: focus keeps using the numpy version.")
    fn = native_sharpness(path)
    if fn is None:
        sys.exit(f"Built {path}, but it does not load here; focus keeps using the numpy version.")
    g = PretendCamera().gray()
    cpp, py = native_call(fn, g), sharpness_numpy(g)
    big = np.random.default_rng(0).random((FOCUS_SIZE[1], FOCUS_SIZE[0])).astype(np.float32) * 255
    t0 = time.perf_counter()
    for _ in range(20):
        native_call(fn, big)
    t_cpp = (time.perf_counter() - t0) / 20
    t0 = time.perf_counter()
    for _ in range(20):
        sharpness_numpy(big)
    t_py = (time.perf_counter() - t0) / 20
    print(f"Built {path}.")
    print(f"Test frame: C++ {cpp:.3f}, numpy {py:.3f} ({'same' if np.isclose(cpp, py, rtol=1e-4) else 'DIFFERENT'}).")
    print(f"Focus-size frame {FOCUS_SIZE[0]}x{FOCUS_SIZE[1]}: C++ {1000 * t_cpp:.1f} ms, numpy {1000 * t_py:.1f} ms.")
    print("`focus` now uses the C++ version on this computer (RETNA_SHARPNESS=python switches it off).")


def with_hardware(size, fn, fake=None, white_pin=WHITE_PIN, ir_pin=IR_PIN):
    """Open camera and lights (or, with `fake`, the pretend ones), run fn(cam, lights), and always switch the
    lights off and close the camera."""
    lights = PrintLights() if fake else Lights(white_pin, ir_pin)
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
    b = sub.add_parser("build-sharpness", help="compile src/sharpness.cpp (the C++ focus measure) for this computer")
    b.add_argument("--compiler", default=None, help="C++ compiler to use (default: g++, c++ or clang++, first found)")
    add_hardware_args(f, s, t)
    args = p.parse_args()
    hw = {"fake": args.fake, "white_pin": args.white_pin, "ir_pin": args.ir_pin} \
        if args.cmd not in ("check", "build-sharpness") else {}

    if args.cmd == "check":
        cmd_check(args)
    elif args.cmd == "build-sharpness":
        cmd_build_sharpness(args)
    elif args.cmd == "focus":
        with_hardware(FOCUS_SIZE, lambda cam, lights: do_focus(cam, lights, args.light, args.lo, args.hi, args.out),
                      **hw)
    elif args.cmd == "settings":
        # Measured at full size: exposure chosen on the photo's own sensor mode.
        with_hardware(FULL_SIZE, lambda cam, lights: do_settings(cam, lights, args.out), **hw)
    else:
        with_hardware(FULL_SIZE, lambda cam, lights: do_shoot(cam, lights, args.settings, args.out, args.name,
                                                               args.repeat), **hw)


if __name__ == "__main__":
    main()
