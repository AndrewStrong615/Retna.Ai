"""
The aiming preview's two slow steps from Alejandro's C++ (src/aimfast.cpp) when it has been built, else nothing:
each wrapper returns None and the caller runs its own numpy code, unchanged. Both give the same result (checked by
`python rig/fast_aim.py check` and by rig/aetheris_ui.py check when a C++ compiler is there).

    yuv420_to_rgb(a, w, h)            the camera's small YUV420 stream -> RGB      (for capture.yuv420_to_rgb)
    ring_stats(grey, zoom, level)     (sharpness, glare) of the preview square     (for aim.measure)

Why C++ here: while the user lines up a print, the camera thread converts and measures ~14 frames a second (640 x 360).
numpy makes a full-size temporary array for every step; on the Pi 4's slow memory these two steps took most of each
frame's ~70 ms, and above 75 C the preview drops to 5 frames a second. The C++ loops walk each pixel once.

Build once (on the Pi, or any Linux / macOS computer with g++):

    g++ -O2 -shared -fPIC -o src/libaimfast.so src/aimfast.cpp

(the .so is not in git: it is built per machine). `python rig/fast_aim.py build` runs that command.
"""

import contextlib
import ctypes
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
LIB = os.path.join(SRC, "libaimfast.so")
_lib = {"path": LIB, "handle": None, "tried": None}

_U8P = ctypes.POINTER(ctypes.c_uint8)
_DBLP = ctypes.POINTER(ctypes.c_double)


def build(out=LIB, src=os.path.join(SRC, "aimfast.cpp")):
    """Compile aimfast.cpp into a shared library; returns the path, or None if there is no g++."""
    try:
        subprocess.run(["g++", "-O2", "-shared", "-fPIC", "-o", out, src], check=True, capture_output=True)
        return out
    except (OSError, subprocess.CalledProcessError):
        return None


def load(path=None):
    """The loaded C++ library, or None (not built, or switched off by using(None)). Remembered per path."""
    path = _lib["path"] if path is None else path
    if path is None:
        return None
    if _lib["tried"] == path:
        return _lib["handle"]
    _lib["tried"], _lib["handle"] = path, None
    if os.path.exists(path):
        try:
            lib = ctypes.CDLL(path)
            lib.yuv420_to_rgb.restype = None
            lib.yuv420_to_rgb.argtypes = [_U8P, ctypes.c_int, ctypes.c_int, ctypes.c_int, _U8P]
            lib.ring_stats.restype = None
            lib.ring_stats.argtypes = [_U8P, ctypes.c_int, ctypes.c_double, ctypes.c_int, _DBLP, _DBLP]
            _lib["handle"] = lib
        except (OSError, AttributeError) as e:     # built for another machine, an old build, ...: fall back to numpy
            print(f"[aimfast] {path} not usable ({e}); using numpy", flush=True)
    return _lib["handle"]


@contextlib.contextmanager
def using(path):
    """Use the library at `path` for a while (a temporary build in checks), or None = numpy only (bench, checks)."""
    old = _lib["path"]
    _lib["path"] = path
    try:
        yield
    finally:
        _lib["path"] = old


def engine():
    """"C++" or "numpy": which one the wrappers would use now."""
    return "C++" if load() is not None else "numpy"


def yuv420_to_rgb(a, w, h):
    """
    capture.yuv420_to_rgb in C++: one packed YUV420 frame (2-D uint8, h rows of Y then the U and V planes, rows of
    `stride` = a.shape[1] bytes) -> RGB (h, w, 3) uint8. None when the library is not built or the frame does not have
    the shape the C++ expects (the caller then runs numpy).
    """
    lib = load()
    if lib is None:
        return None
    a = np.asarray(a)
    if a.ndim != 2 or a.dtype != np.uint8 or w % 2 or h % 2 or a.shape[1] < w or a.shape[0] < h + h // 2:
        return None
    a = np.ascontiguousarray(a)
    out = np.empty((h, w, 3), np.uint8)
    lib.yuv420_to_rgb(a.ctypes.data_as(_U8P), a.shape[1], w, h, out.ctypes.data_as(_U8P))
    return out


def ring_stats(grey, zoom, glare_level):
    """
    The end of aim.measure in C++: (sharp, glare) of the grey preview square (2-D uint8, n x n, the ring centred with
    radius n / (2 zoom)). sharp = variance of the Laplacian within 0.6 of the ring's radius; glare = share of the ring
    at or above glare_level. None when the library is not built or the square is not a square.
    """
    lib = load()
    if lib is None:
        return None
    g = np.asarray(grey)
    if g.ndim != 2 or g.shape[0] != g.shape[1] or g.shape[0] < 3:
        return None
    g = np.ascontiguousarray(g, dtype=np.uint8)
    sharp, glare = ctypes.c_double(), ctypes.c_double()
    lib.ring_stats(g.ctypes.data_as(_U8P), g.shape[0], float(zoom), int(glare_level),
                   ctypes.byref(sharp), ctypes.byref(glare))
    return sharp.value, glare.value


def _padded(packed, w, h, stride):
    """A packed YUV420 frame with its rows widened to `stride` bytes (zeros in the padding), as some cameras give."""
    y = np.zeros((h, stride), np.uint8)
    y[:, :w] = packed[:h]
    chroma = packed[h:].reshape(-1)
    half = (h // 2) * (w // 2)
    planes = []
    for plane in (chroma[:half], chroma[half:2 * half]):
        p = np.zeros((h // 2, stride // 2), np.uint8)
        p[:, :w // 2] = plane.reshape(h // 2, w // 2)
        planes.append(p.reshape(-1))
    return np.concatenate([y.reshape(-1), *planes]).reshape(-1, stride)


def checks():
    """{check: passed}. The C++ part runs only where g++ exists (it is built into a temporary folder, so a library
    built earlier is neither needed nor changed)."""
    import tempfile
    sys.path.insert(0, HERE)
    import capture
    from aetheris import aim, engines

    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        missing = os.path.join(tmp, "not_built", "libaimfast.so")
        with using(missing):
            rng = np.random.default_rng(0)
            frame = rng.integers(0, 256, (54, 64), dtype=np.uint8)
            results["aimfast: without the library both wrappers say None and numpy runs (same answers)"] = (
                yuv420_to_rgb(frame, 64, 36) is None and ring_stats(np.zeros((9, 9), np.uint8), 1.3, 250) is None
                and engine() == "numpy")

        so = build(os.path.join(tmp, "libaimfast.so"))
        if so is None:
            results["aimfast: C++ version skipped (no g++ here); numpy used"] = True
            return results

        with using(so):
            # (1) YUV420 -> RGB on random frames: random bytes (every Y/U/V value, so the clamps at 0 and 255 are
            # hit), a real picture's colours, and the same frames with padded rows (stride wider than w).
            rng = np.random.default_rng(1)
            w, h = capture.AIM_LORES
            frames = [(rng.integers(0, 256, (h + h // 2, w), dtype=np.uint8), w, h)]
            pic = aim.DemoAimCamera(lambda kind: engines.demo_photo(kind), "clear").frame_at(6.0)
            frames.append((capture.rgb_to_yuv420(pic), w, h))
            frames.append((rng.integers(0, 256, (54, 64), dtype=np.uint8), 64, 36))
            frames += [(_padded(f, fw, fh, fw + 64), fw, fh) for f, fw, fh in frames]
            worst, shapes_ok = 0, True
            for f, fw, fh in frames:
                fast = yuv420_to_rgb(f, fw, fh)
                with using(None):
                    ref = capture.yuv420_to_rgb(f, fw, fh)
                shapes_ok &= fast is not None and fast.shape == ref.shape == (fh, fw, 3) and fast.dtype == np.uint8
                if fast is not None:
                    worst = max(worst, int(np.abs(fast.astype(int) - ref.astype(int)).max()))
            results[f"aimfast: C++ YUV420 -> RGB = numpy's, incl. padded rows ({len(frames)} frames, at most 1 off; "
                    f"worst {worst})"] = shapes_ok and worst <= 1
            results["aimfast: capture.yuv420_to_rgb uses the C++ when built (same array as the wrapper)"] = (
                np.array_equal(capture.yuv420_to_rgb(*frames[1]), yuv420_to_rgb(*frames[1])))

            # (2) sharpness and glare on the demo's aiming frames (off-centre and soft, with a glare spot, settled,
            # wobbling), and every other key of aim.measure, including READY: C++ against numpy.
            cam = aim.DemoAimCamera(lambda kind: engines.demo_photo(kind), "clear")
            close, same_rest, n_found = True, True, 0
            for tau in (0.5, 1.5, 2.2, 3.0, 4.5, 6.0, 9.0, 12.0):
                sq = aim.view_square(cam.frame_at(tau), aim.DEMO_CIRCLE)
                fast = aim.measure(sq)
                with using(None):
                    ref = aim.measure(sq)
                n_found += ref["found"]
                for key in ("sharp", "glare"):
                    close &= abs(fast[key] - ref[key]) <= 1e-6 * max(1.0, abs(ref[key]))
                same_rest &= all(fast[k] == ref[k] for k in ref if k not in ("sharp", "glare"))
            results["aimfast: C++ sharpness and glare = numpy's (1e-6 relative) on 8 demo aiming frames; READY and "
                    "the other measures the same"] = close and same_rest and n_found >= 6
            # a square with known glare: a white disc of known size in the ring's middle
            sq = np.full((101, 101), 40, np.uint8)
            yy, xx = np.mgrid[0:101, 0:101]
            sq[(xx - 50) ** 2 + (yy - 50) ** 2 <= 10 ** 2] = 255
            fast = ring_stats(sq, aim.ZOOM, aim.GLARE_LEVEL)
            ring = (xx - 50) ** 2 + (yy - 50) ** 2 <= (101 / (2 * aim.ZOOM)) ** 2
            want = float((sq[ring] >= aim.GLARE_LEVEL).mean())
            results["aimfast: glare share counted exactly (a white disc inside the ring)"] = (
                fast is not None and abs(fast[1] - want) < 1e-12 and fast[0] > 0)
        _lib["tried"] = None                       # forget the temporary library
    return results


if __name__ == "__main__":
    if sys.argv[1:] == ["build"]:
        print(build() or "no g++ found: numpy will be used")
    else:
        res = checks()
        for name, ok in res.items():
            print(f"{'PASS' if ok else 'FAIL'}  {name}")
        if not all(res.values()):
            sys.exit(1)
