"""
Variance of the Laplacian (the focus measure of capture.sharpness), from Alejandro's C++ version (src/sharpness.cpp)
when it has been built, else from numpy. Both give the same number (checked by `python rig/fast_sharpness.py check`
and by rig/aetheris_ui.py check when a C++ compiler is there).

Why C++ here: auto-capture's burst measures every full-resolution frame (a 4608 x 2592 photo) before keeping the
sharpest. numpy makes several big temporary arrays for the Laplacian; the C++ loop walks the pixels once with no
copies. It matters most on the Pi 4's slow memory.

Build once (on the Pi, or any Linux / macOS computer with g++):

    g++ -O2 -shared -fPIC -o src/libsharpness.so src/sharpness.cpp

(the .so is not in git: it is built per machine). `python rig/fast_sharpness.py build` runs that command.
"""

import ctypes
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
LIB = os.path.join(SRC, "libsharpness.so")
_lib = {"fn": None, "tried": None}


def build(out=LIB, src=os.path.join(SRC, "sharpness.cpp")):
    """Compile sharpness.cpp into a shared library; returns the path, or None if there is no g++."""
    try:
        subprocess.run(["g++", "-O2", "-shared", "-fPIC", "-o", out, src], check=True, capture_output=True)
        return out
    except (OSError, subprocess.CalledProcessError):
        return None


def load(path=LIB):
    """The C++ function, or None (not built). Remembered after the first call for the same path."""
    if _lib["tried"] == path:
        return _lib["fn"]
    _lib["tried"], _lib["fn"] = path, None
    if os.path.exists(path):
        try:
            lib = ctypes.CDLL(path)
            fn = lib.laplacian_variance
            fn.restype = ctypes.c_double
            fn.argtypes = [ctypes.POINTER(ctypes.c_float), ctypes.c_int, ctypes.c_int, ctypes.c_double]
            _lib["fn"] = fn
        except OSError as e:                      # built for another machine, ...: fall back to numpy
            print(f"[sharpness] {path} not usable ({e}); using numpy", flush=True)
    return _lib["fn"]


def numpy_sharpness(gray, centre_share=1.0):
    """The same measure in numpy (capture.sharpness's code; centre_share 1.0 = the whole picture)."""
    g = np.asarray(gray, dtype=np.float32)
    h, w = g.shape
    ch, cw = int(h * centre_share / 2), int(w * centre_share / 2)
    c = g[h // 2 - ch:h // 2 + ch, w // 2 - cw:w // 2 + cw]
    lap = 4 * c[1:-1, 1:-1] - c[:-2, 1:-1] - c[2:, 1:-1] - c[1:-1, :-2] - c[1:-1, 2:]
    return float(lap.astype(np.float64).var())


def sharpness(gray, centre_share=1.0, lib=LIB):
    """Variance of the Laplacian of a grey picture (2-D array) on its centre `centre_share`."""
    fn = load(lib)
    g = np.ascontiguousarray(gray, dtype=np.float32)
    if fn is None or g.shape[0] < 4 or g.shape[1] < 4:
        return numpy_sharpness(g, centre_share)
    return float(fn(g.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), g.shape[0], g.shape[1], float(centre_share)))


def checks():
    """{check: passed}. The C++ part runs only where g++ exists (it is built into a temporary folder)."""
    import tempfile
    rng = np.random.default_rng(0)
    pic = rng.random((240, 320)).astype(np.float32) * 255
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        so = build(os.path.join(tmp, "libsharpness.so"))
        if so is None:
            results["sharpness: C++ version skipped (no g++ here); numpy used"] = True
        else:
            pairs = [(numpy_sharpness(p, s), sharpness(p, s, lib=so))
                     for p in (pic, pic[:101, :77]) for s in (1.0, 0.4)]
            results["sharpness: src/sharpness.cpp gives numpy's number (4 pictures, 1e-6 relative)"] = all(
                abs(a - b) <= 1e-6 * max(1.0, abs(a)) for a, b in pairs)
            _lib["tried"] = None                  # forget the temporary library
    return results


if __name__ == "__main__":
    if sys.argv[1:] == ["build"]:
        print(build() or "no g++ found: numpy will be used")
    else:
        for name, ok in checks().items():
            print(f"{'PASS' if ok else 'FAIL'}  {name}")
