"""
The slow steps outside the aiming preview, from Alejandro's C++ (src/retinafast.cpp) when it has been built, else
nothing: each wrapper returns None and the caller runs its own code, unchanged. Both give the same result (checked by
`python fast_retina.py check` and by selftest.py when a C++ compiler is there).

    cut_disc         rig/crop.py crop_circle          the circle cut out of a camera frame
    mask_rgb, enhance_finish   preprocess.py enhance  the photo minus its local average
    eight_views      rig/pi_screen.py score_photo     the 8 turns / flips for the model
    heat_mix         heat_overlay.py overlay          the heat map over the photo
    blur             rig_sim.py _blur                 Gaussian blur of a float picture
    auc              analyze.py auc (and rig_finetune.py wauc)   AUC, 2,000 times per confidence range
    save_png         rig/capture.py                   a full-size photo as PNG (saves with Pillow when not built)

save_png is a C++ step plus Python's own zlib: the file is packed in 4 pieces at the same time, one per processor core,
with zlib's quickest setting that still shrinks a noisy camera frame. Lossless, and a normal PNG for every program.

Build once per machine (the Pi, or any computer with g++):

    python fast_retina.py build
    python fast_retina.py check

(the library is not in git: it is built per machine). `python fast_retina.py bench` times old against new.
"""

import contextlib
import ctypes
import os
import struct
import subprocess
import sys
import zlib
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "src")
LIB = os.path.join(SRC, "libretinafast.so")
_lib = {"path": LIB, "handle": None, "tried": None}

_U8, _F32, _F64, _I64 = (ctypes.POINTER(t) for t in (ctypes.c_uint8, ctypes.c_float, ctypes.c_double, ctypes.c_int64))
_INT, _LONG, _DBL = ctypes.c_int, ctypes.c_long, ctypes.c_double
SIGNATURES = {                                   # function: (what it returns, its arguments), as in retinafast.cpp
    "cut_disc": (None, [_U8, _INT, _INT, _INT, _U8]),
    "mask_rgb": (None, [_U8, _U8, _LONG, _U8]),
    "enhance_finish": (None, [_U8, _U8, _U8, _U8, _LONG, _U8]),
    "eight_views": (None, [_F32, _INT, _F32]),
    "heat_overlay": (None, [_U8, _F64, _LONG, _F64, _INT, _DBL, _DBL, _U8]),
    "blur_rows": (None, [_F32, _LONG, _INT, _LONG, _F32, _INT, _F32]),
    "png_rows": (None, [_U8, _INT, _INT, _U8]),
    "weighted_auc": (_DBL, [_U8, _F64, _I64, _U8, _LONG]),
}


# ---------------------------------------------------------------------------------------------------------
# Building and loading (as rig/fast_aim.py)
# ---------------------------------------------------------------------------------------------------------

def build(out=LIB, src=os.path.join(SRC, "retinafast.cpp")):
    """Compile retinafast.cpp into a shared library; returns the path, or None if there is no g++."""
    try:
        subprocess.run(["g++", "-O3", "-ffp-contract=off", "-shared", "-fPIC", "-o", out, src], check=True,
                       capture_output=True)
        return out
    except (OSError, subprocess.CalledProcessError):
        return None


def load():
    """The loaded C++ library, or None (not built, or switched off by using(None)). Remembered per path."""
    path = _lib["path"]
    if path is None:
        return None
    if _lib["tried"] == path:
        return _lib["handle"]
    _lib["tried"], _lib["handle"] = path, None
    if os.path.exists(path):
        try:
            lib = ctypes.CDLL(path)
            for name, (result, arguments) in SIGNATURES.items():
                fn = getattr(lib, name)
                fn.restype, fn.argtypes = result, arguments
            _lib["handle"] = lib
        except (OSError, AttributeError) as e:     # built for another machine, an old build, ...: use the old code
            print(f"[retinafast] {path} not usable ({e}); using numpy", flush=True)
    return _lib["handle"]


@contextlib.contextmanager
def using(path):
    """Use the library at `path` for a while (a temporary build in checks), or None = the old code only."""
    old = _lib["path"]
    _lib["path"] = path
    try:
        yield
    finally:
        _lib["path"] = old


def _p(a, kind):
    return a.ctypes.data_as(kind)


def _is_rgb(a):
    return a.dtype == np.uint8 and a.ndim == 3 and a.shape[2] == 3


# ---------------------------------------------------------------------------------------------------------
# The wrappers: numpy arrays in, a new numpy array out, or None = "run your own code"
# ---------------------------------------------------------------------------------------------------------

def cut_disc(square, floor, rotate180):
    """A square RGB picture -> black outside its inscribed circle, at least `floor` inside, turned 180 degrees."""
    lib = load()
    if lib is None or not _is_rgb(square) or square.shape[0] != square.shape[1]:
        return None
    square = np.ascontiguousarray(square)
    out = np.empty_like(square)
    lib.cut_disc(_p(square, _U8), square.shape[0], int(floor), int(rotate180), _p(out, _U8))
    return out


def mask_rgb(rgb, mask):
    """The photo where `mask` is True, black elsewhere."""
    lib = load()
    if lib is None or not _is_rgb(rgb) or mask.shape != rgb.shape[:2]:
        return None
    rgb, m = np.ascontiguousarray(rgb), np.ascontiguousarray(mask, dtype=np.uint8)
    out = np.empty_like(rgb)
    lib.mask_rgb(_p(rgb, _U8), _p(m, _U8), m.size, _p(out, _U8))
    return out


def enhance_finish(rgb, blurred, weight, mask):
    """4 * rgb - 4 * average + 128 inside `mask`, 128 outside; average = blurred / (weight / 255), weight may be None."""
    lib = load()
    if lib is None or not _is_rgb(rgb) or blurred.shape != rgb.shape or blurred.dtype != np.uint8:
        return None
    if mask.shape != rgb.shape[:2] or (weight is not None and (weight.shape != mask.shape or weight.dtype != np.uint8)):
        return None
    rgb, blurred = np.ascontiguousarray(rgb), np.ascontiguousarray(blurred)
    m = np.ascontiguousarray(mask, dtype=np.uint8)
    w = None if weight is None else np.ascontiguousarray(weight)
    out = np.empty_like(rgb)
    lib.enhance_finish(_p(rgb, _U8), _p(blurred, _U8), None if w is None else _p(w, _U8), _p(m, _U8), m.size,
                       _p(out, _U8))
    return out


def eight_views(x):
    """One photo's model input (3, S, S) float32 -> its 8 views (8, 3, S, S), in pi_screen.eight_views' order."""
    lib = load()
    if lib is None or x.dtype != np.float32 or x.ndim != 3 or x.shape[0] != 3 or x.shape[1] != x.shape[2]:
        return None
    x = np.ascontiguousarray(x)
    out = np.empty((8,) + x.shape, np.float32)
    lib.eight_views(_p(x, _F32), x.shape[1], _p(out, _F32))
    return out


def heat_mix(rgb, heat, ramp, max_alpha, gamma):
    """The heat map (H, W; 0..1) in its colours over the photo (H, W, 3)."""
    lib = load()
    if lib is None or not _is_rgb(rgb) or heat.shape != rgb.shape[:2]:
        return None
    rgb = np.ascontiguousarray(rgb)
    heat, ramp = (np.ascontiguousarray(v, dtype=np.float64) for v in (heat, ramp))
    out = np.empty_like(rgb)
    lib.heat_overlay(_p(rgb, _U8), _p(heat, _F64), heat.size, _p(ramp, _F64), len(ramp), float(max_alpha),
                     float(gamma), _p(out, _U8))
    return out


def blur(a, kernel):
    """A float32 H x W x C picture blurred with a 1-D kernel (odd length) up-down, then left-right; mirrored edges."""
    lib = load()
    half = len(kernel) // 2
    if lib is None or a.dtype != np.float32 or a.ndim != 3 or len(kernel) % 2 == 0 or min(a.shape[:2]) <= half:
        return None
    a, k = np.ascontiguousarray(a), np.ascontiguousarray(kernel, dtype=np.float32)
    h, w, c = a.shape
    down, out = np.empty_like(a), np.empty_like(a)
    lib.blur_rows(_p(a, _F32), 1, h, w * c, _p(k, _F32), half, _p(down, _F32))
    lib.blur_rows(_p(down, _F32), h, w, c, _p(k, _F32), half, _p(out, _F32))
    return out


_orders = OrderedDict()                          # the last few score lists, sorted: {their bytes: (order, new_score)}


def _sorted_once(score):
    key = score.tobytes()
    if key not in _orders:
        order = np.argsort(score, kind="stable").astype(np.int64)
        s = score[order]
        _orders[key] = order, np.r_[False, s[1:] != s[:-1]].astype(np.uint8)
        while len(_orders) > 8:
            _orders.popitem(last=False)
    _orders.move_to_end(key)
    return _orders[key]


def auc(sick, score, weight=None):
    """
    AUC with optional weights, equal to scikit-learn's roc_auc_score up to the last digits of a double. The bootstrap
    asks for the same scores with 2,000 different weights, so the sorting is done once and remembered. None (scikit-
    learn answers, or explains what is wrong) for one class only, labels that are not yes/no, or missing scores.
    """
    lib = load()
    if lib is None:
        return None
    sick, score = np.asarray(sick), np.asarray(score)
    if sick.ndim != 1 or sick.shape != score.shape or not len(sick) or sick.dtype != bool or score.dtype.kind != "f":
        return None
    score = np.ascontiguousarray(score, dtype=np.float64)
    w = np.ones(len(score)) if weight is None else np.ascontiguousarray(weight, dtype=np.float64)
    if w.shape != score.shape or not np.isfinite(score).all():
        return None
    order, new_score = _sorted_once(score)
    s = np.ascontiguousarray(sick, dtype=np.uint8)
    value = lib.weighted_auc(_p(s, _U8), _p(w, _F64), _p(order, _I64), _p(new_score, _U8), len(s))
    return value if value >= 0 else None


PNG_PIECES = 4                                   # packed at the same time: the Pi 4 has 4 cores


def save_png(img, path):
    """Save a PIL picture as PNG (lossless). Without the library, or for a picture that is not RGB: Pillow."""
    lib = load()
    if lib is None or img.mode != "RGB" or img.height < PNG_PIECES:
        img.save(path, format="PNG", compress_level=1)
        return
    rgb = np.ascontiguousarray(np.asarray(img))
    h, w = rgb.shape[:2]
    rows = np.empty((h, 1 + 3 * w), np.uint8)
    lib.png_rows(_p(rgb, _U8), w, h, _p(rows, _U8))
    edges = [h * i // PNG_PIECES for i in range(PNG_PIECES + 1)]

    def pack(i):
        # Raw deflate; every piece but the last ends on a whole byte, so the pieces simply follow each other.
        # HUFFMAN_ONLY = no search for repeats: a camera frame is noise down to its last pixel and has none.
        z = zlib.compressobj(1, zlib.DEFLATED, -15, 9, zlib.Z_HUFFMAN_ONLY)
        return z.compress(rows[edges[i]:edges[i + 1]]) + z.flush(zlib.Z_FINISH if i == PNG_PIECES - 1
                                                                 else zlib.Z_SYNC_FLUSH)

    with ThreadPoolExecutor(PNG_PIECES) as pool:   # zlib lets go of Python's lock, so the 4 really run side by side
        total = pool.submit(zlib.adler32, rows)
        pieces = list(pool.map(pack, range(PNG_PIECES)))
    data = [b"\x78\x01", *pieces, struct.pack(">I", total.result())]      # zlib's header and check sum

    def chunk(kind, parts):
        crc = zlib.crc32(kind)
        for part in parts:
            crc = zlib.crc32(part, crc)
        return [struct.pack(">I", sum(map(len, parts))), kind, *parts, struct.pack(">I", crc)]

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.writelines(chunk(b"IHDR", [struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)]))
        f.writelines(chunk(b"IDAT", data))
        f.writelines(chunk(b"IEND", []))


# ---------------------------------------------------------------------------------------------------------
# Checks and timing
# ---------------------------------------------------------------------------------------------------------

def _rig_modules():
    sys.path.insert(0, os.path.join(HERE, "rig"))
    import crop
    import pi_screen
    return crop, pi_screen


def checks():
    """{check: passed}. The C++ part runs only where g++ exists (it is built into a temporary folder, so a library
    built earlier is neither needed nor changed)."""
    import tempfile

    from PIL import Image

    import heat_overlay
    import preprocess
    import rig_sim
    crop, pi_screen = _rig_modules()
    results = {}

    with tempfile.TemporaryDirectory() as tmp:
        rng = np.random.default_rng(0)
        noise = Image.fromarray(rng.integers(0, 256, (90, 131, 3), dtype=np.uint8))
        with using(None):
            save_png(noise, os.path.join(tmp, "old.png"))
            results["retinafast: without the library every wrapper says None and photos are still saved"] = (
                cut_disc(np.zeros((4, 4, 3), np.uint8), 13, True) is None
                and auc(np.array([True, False]), np.array([1.0, 0.0])) is None
                and np.array_equal(np.asarray(Image.open(os.path.join(tmp, "old.png"))), np.asarray(noise)))
        so = build(os.path.join(tmp, "libretinafast.so"))
        if so is None:
            results["retinafast: C++ version skipped (no g++ here); the old code is used"] = True
            return results

        def both(fn):
            """(the C++ answer, the old code's answer) as arrays"""
            with using(so):
                new = np.asarray(fn())
            with using(None):
                return new, np.asarray(fn())

        def same(*calls):
            """Do all these calls give exactly the same numbers either way?"""
            return all(a.dtype == b.dtype and np.array_equal(a, b) for a, b in map(both, calls))

        with using(so):
            results["retinafast: the library loads, with every function"] = load() is not None

        # Photos: made-up rig frames, and pure noise (every value next to every other: clamps and rounding edges)
        frame = crop.synthetic_frame()
        hard = Image.fromarray(rng.integers(0, 256, (400, 500, 3), dtype=np.uint8))
        cuts = [(f, c, r, m, turn) for f, c, r in ((frame, (870, 430), 300), (frame, (100.4, 80.6), 250.3),
                                                 (hard, (250, 200), 180.5))
                for m in (0.0, 0.03) for turn in (True, False)]
        results[f"retinafast: crop_circle gives numpy's pixels ({len(cuts)} cuts, some past the frame's edge)"] = same(
            *[lambda a=a: crop.crop_circle(a[0], a[1], a[2], a[3], a[4]) for a in cuts])
        eye = crop.crop_circle(frame, (870, 430), 300)
        rough = crop.crop_circle(hard, (250, 200), 180)
        results["retinafast: preprocess_image gives numpy's pixels (3 sizes, tight mask and circle)"] = same(
            *[lambda i=i, s=s, t=t: preprocess.preprocess_image(i, s, True, t)
              for i in (eye, rough) for s in (96, 384, 512) for t in (True, False)])

        x = [rng.random((1, 3, s, s), dtype=np.float32) for s in (8, 33, 512)]
        results["retinafast: the 8 views are numpy's, in the same order"] = same(
            *[lambda v=v: pi_screen.view_batch(v) for v in x])

        photo = preprocess.preprocess_image(eye, 512, True, True)
        cams = [rng.random((16, 16)) * k for k in (0.2, 1.0, 5.0)] + [np.zeros((16, 16))]
        pairs = [both(lambda c=c, s=s: heat_overlay.overlay(photo, c, s, floor=0.5)) for c in cams for s in (1.0, None)]
        worst = max(int(np.abs(a.astype(int) - b.astype(int)).max()) for a, b in pairs)
        results[f"retinafast: heat map pictures as numpy's (at most 1 off in 255; worst {worst})"] = worst <= 1

        pic = rng.normal(100, 40, (61, 48, 3)).astype(np.float32)
        results["retinafast: rig_sim._blur gives numpy's numbers, bit for bit"] = same(
            *[lambda a=a, s=s: rig_sim._blur(a, s) for a in (pic, pic[..., :1], pic.repeat(3, 2)) for s in (0.3, 1.5, 7.0)])

        # PNG: read back by Pillow, which also checks the file's check sums
        ok = True
        for k, img in enumerate((frame, hard, noise, Image.new("RGB", (640, 480)), noise.crop((0, 0, 1, 4)),
                                 noise.crop((0, 0, 5, 2)), noise.convert("L"))):
            path = os.path.join(tmp, f"{k}.png")
            with using(so):
                save_png(img, path)
            with Image.open(path) as back:
                ok &= back.mode == img.mode and np.array_equal(np.asarray(back), np.asarray(img))
        results["retinafast: saved PNGs hold exactly the photo (7 pictures, read back with Pillow)"] = ok

        try:                                       # not on the Pi: the statistics need pandas and scikit-learn
            from sklearn.metrics import roc_auc_score

            import analyze
        except ImportError:
            results["retinafast: AUC skipped (no pandas / scikit-learn here, as on the Pi)"] = True
        else:
            # weights as the bootstrap draws them, many ties, and what must be left to scikit-learn
            sick = rng.random(900) < 0.2
            scores = [rng.normal(size=900) + sick, np.round(rng.normal(size=900) + sick, 1), np.zeros(900)]
            weights = [None, *analyze.bootstrap_weights(np.repeat(np.arange(450), 2), 20, 0), rng.random(900)]
            nan = scores[0].copy()
            nan[3] = np.nan
            with using(so):
                worst = max(abs(auc(sick, s, w) - roc_auc_score(sick, s, sample_weight=w))
                            for s in scores for w in weights)
                results["retinafast: AUC = scikit-learn's (66 cases with ties and weights, 1e-12)"] = worst < 1e-12
                results["retinafast: AUC leaves one class only, missing scores and grades 0-4 to scikit-learn"] = (
                    auc(np.zeros(900, bool), scores[0]) is None and auc(sick, scores[0], (~sick).astype(float)) is None
                    and auc(sick, nan) is None and auc(sick.astype(int) * 4, scores[0]) is None)
        _lib["tried"] = None                       # forget the temporary library
    return results


def bench(repeat=5):
    """Milliseconds of each step on this computer, old code against C++ (the middle one of `repeat` runs)."""
    import tempfile
    import time

    from PIL import Image

    import heat_overlay
    import preprocess
    crop, pi_screen = _rig_modules()
    if load() is None:
        raise SystemExit("not built here: python fast_retina.py build")
    circle = (2341, 1317), 620                     # a full camera frame with the usual sensor noise
    small = crop.synthetic_frame(w=2304, h=1296, center=(1170, 658), radius=310)
    frame = np.asarray(small.resize((4608, 2592), Image.Resampling.BILINEAR)).astype(np.int16)
    frame += np.random.default_rng(0).normal(0, 2, frame.shape).round().astype(np.int16)
    frame = Image.fromarray(frame.clip(0, 255).astype(np.uint8))
    eye = crop.crop_circle(frame, *circle)
    photo = preprocess.preprocess_image(eye, 512, True, True)
    x = pi_screen.to_input(photo, 512)[None]
    cam = np.random.default_rng(1).random((16, 16))
    steps = []
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "photo.png")
        steps += [("save the photo (PNG, 4608 x 2592)", lambda: save_png(frame, path)),
                  ("cut out the circle", lambda: crop.crop_circle(frame, *circle)),
                  ("prepare (resize, mask, enhance)", lambda: preprocess.preprocess_image(eye, 512, True, True)),
                  ("the 8 views for the model", lambda: pi_screen.view_batch(x)),
                  ("draw the heat map", lambda: heat_overlay.overlay(photo, cam, 1.0))]
        try:                                       # laptop only: the Pi has no pandas / scikit-learn
            import analyze
            import rig_sim
            rng = np.random.default_rng(2)
            sick = rng.random(5268) < 0.2
            score = rng.normal(size=5268) + 2 * sick
            boots = list(analyze.bootstrap_weights(np.repeat(np.arange(2634), 2), 100, 0))
            steps += [("AUC range, 100 of its 2,000 rounds", lambda: [analyze.auc(sick, score, w) for w in boots]),
                      ("simulate one rig photo", lambda: rig_sim.simulate(eye, np.random.default_rng(3), "typical"))]
        except ImportError:
            pass

        def middle(fn):
            times = []
            for _ in range(repeat + 1):            # the first run is a warm-up
                t0 = time.perf_counter()
                fn()
                times.append((time.perf_counter() - t0) * 1000)
            return sorted(times[1:])[repeat // 2]

        for name, fn in steps:
            with using(None):
                old = middle(fn)
            new = middle(fn)
            print(f"{old:8.1f} ms before  {new:7.1f} ms C++  ({old / new:5.1f}x)  {name}")


if __name__ == "__main__":
    import fast_retina as this                     # the copy of this file that the other modules import
    if sys.argv[1:] == ["build"]:
        print(this.build() or "no g++ found: the old code will be used")
    elif sys.argv[1:] == ["bench"]:
        this.bench()
    elif sys.argv[1:] == ["check"]:
        res = this.checks()
        for name, ok in res.items():
            print(f"{'PASS' if ok else 'FAIL'}  {name}")
        if not all(res.values()):
            sys.exit(1)
    else:
        sys.exit("usage: python fast_retina.py build | check | bench")
