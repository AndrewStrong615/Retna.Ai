r"""
Where the lens, camera and LED go in the handheld (model eye only), worked out by tracing light rays.

    python hardware/optics.py             # the report: positions, field of view, blur, light, glare
    python hardware/optics.py --f 48 --clear 32      # your own lens: focal length and clear glass width (mm)
    python hardware/optics.py check       # quick checks of the ray tracer itself

numpy only, and no CAD: handheld_case.py takes its positions from `place()` here.

The light path (z runs from the model eye to the camera, the hand lens is at 0):

    print )( model-eye lens = pupil      hand lens          floating image        camera + LED
      |---- 20 mm ----|------- a --------|------- f --------|------ focus --------|
                                         |------------------ b -------------------|

Two things must happen at once, and they fix every distance:
  1. PUPIL RELAY. The hand lens must image the camera's opening AND the LED into the eye's small pupil, or the
     view goes dark: 1/a + 1/b = 1/f. The LED and the camera's opening then appear in the pupil b/a times smaller,
     side by side. If they are too far apart, one of them misses the pupil.
  2. FOCUS. The hand lens also makes a floating picture of the print, f behind itself. The camera looks at that
     picture from b - f away, and the Camera Module 3 cannot focus nearer than about 10 cm.

What this can and cannot show: the lens SHAPES are assumed (a smooth, symmetric, aspheric hand lens and a simple
two-sided model-eye lens), the camera's own lens is treated as perfect, and nothing here knows about dirt, dust, a badly
printed picture or a shaky hand beyond the numbers put in. Only a real photo proves the picture.
"""

import argparse
import math

import numpy as np

# ---- Camera Module 3, standard lens (published: 4.74 mm, f/1.8, focus from 10 cm, 4608 x 2592 of 1.4 um) ----
CAM_F, CAM_FNUM, CAM_PIXEL, CAM_NEAR = 4.74, 1.8, 0.0014, 100.0
CAM_PUPIL = CAM_F / CAM_FNUM            # 2.63 mm: the opening the light goes through
CAM_FPX = CAM_F / CAM_PIXEL             # focal length in pixels
# ---- model eye (the bench practice eye): a 20 mm lens with the print 20 mm behind it ----
EYE_F, EYE_PUPIL = 20.0, 5.5            # EYE_PUPIL is an assumption: MEASURE the hole
LED_DIA = 5.0
GLASS = 1.523                           # crown glass


# =============================================================================
# 1. The thin-lens answer (what the case uses)
# =============================================================================

def place(f, b, near=CAM_NEAR):
    """Lens -> eye pupil distance `a` for a lens of focal length f with the camera b behind it, and the
    distance the camera has to focus at."""
    a = 1.0 / (1.0 / f - 1.0 / b)
    return {"a": a, "focus": b - f, "ok": b - f >= near, "relay": b / a}


def spacing_limit(relay, pupil=EYE_PUPIL, led=LED_DIA):
    """Largest camera-centre -> LED-centre distance (at the camera) for which both still fit completely in
    the eye's pupil, when the pupil is centred between them."""
    return relay * pupil - (led + CAM_PUPIL) / 2


def split(h, led=LED_DIA):
    """Share out the spacing h: how far the camera and the LED sit from the optical axis, so that their OUTER edges
    are equally far out (the LED is wider, so it sits closer to the axis)."""
    cam = h / 2 + (led - CAM_PUPIL) / 4
    return cam, h - cam


# =============================================================================
# 2. The ray tracer: straight lines, Snell's law at each glass surface
# =============================================================================

def surface(z0, radius, conic=0.0):
    """One lens surface: vertex at z0; radius > 0 means its centre lies on the +z side."""
    return z0, 1.0 / radius, conic


def hit(P, D, s):
    """Where rays P + tD meet a conic surface, and the surface's normal there. NaN for a miss."""
    z0, c, k = s
    p = P - np.array([0, 0, z0])
    with np.errstate(invalid="ignore", divide="ignore"):
        t0 = -p[:, 2] / D[:, 2]                              # first go to the plane touching the vertex...
        p = p + t0[:, None] * D
    A = c * (D[:, 0] ** 2 + D[:, 1] ** 2 + (1 + k) * D[:, 2] ** 2)
    B = c * (p[:, 0] * D[:, 0] + p[:, 1] * D[:, 1] + (1 + k) * p[:, 2] * D[:, 2]) - D[:, 2]
    C = c * (p[:, 0] ** 2 + p[:, 1] ** 2 + (1 + k) * p[:, 2] ** 2) - 2 * p[:, 2]
    with np.errstate(invalid="ignore", divide="ignore"):
        root = np.sqrt(B * B - A * C)
        t = t0 - C / (B + np.where(B > 0, 1, -1) * root)    # ...then to the crossing nearest to it
    X = P + t[:, None] * D
    q = X - np.array([0, 0, z0])
    N = np.stack([-c * q[:, 0], -c * q[:, 1], 1 - c * (1 + k) * q[:, 2]], 1)
    return X, N / np.linalg.norm(N, axis=1, keepdims=True)


def refract(D, N, n1, n2):
    cos = (D * N).sum(1)
    N = N * np.sign(cos)[:, None]
    cos, m = np.abs(cos), n1 / n2
    with np.errstate(invalid="ignore"):
        return m * D + (np.sqrt(1 - m * m * (1 - cos ** 2)) - m * cos)[:, None] * N


def reflect(D, N):
    return D - 2 * (D * N).sum(1)[:, None] * N


def unit(v):
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def two_sided(f, clear, z, edge=2.0, n=GLASS, conic=0.0):
    """A symmetric lens of focal length f centred on z: (eye-side surface, camera-side surface)."""
    R = 2 * f * (n - 1)
    for _ in range(30):                                      # thickness and radius depend on each other
        x = (clear / 2) ** 2 / R
        t = edge + 2 * x / (1 + math.sqrt(max(0.05, 1 - (1 + conic) * (clear / 2) ** 2 / R ** 2)))
        g = n - 1                                            # lensmaker: 1/f = g(2/R) - g^2 t / (n R^2)
        R = f * g * (1 + math.sqrt(1 - t / (n * f)))
    return surface(z - t / 2, R, conic), surface(z + t / 2, -R, conic)


def through(P, D, pair, clear, n=GLASS):
    """Rays through a lens (from either side). Rays outside its clear width become NaN."""
    order = pair if np.nansum(D[:, 2]) > 0 else pair[::-1]
    for s, (n1, n2) in zip(order, ((1.0, n), (n, 1.0))):
        X, N = hit(P, D, s)
        X = np.where((np.hypot(X[:, 0], X[:, 1]) <= clear / 2)[:, None], X, np.nan)
        P, D = X, refract(D, N, n1, n2)
    return P, D


def disc(n, radius):
    """n points spread evenly over a disc (sunflower pattern)."""
    i = np.arange(n) + 0.5
    r, t = radius * np.sqrt(i / n), i * math.pi * (3 - math.sqrt(5))
    return np.stack([r * np.cos(t), r * np.sin(t)], 1)


class Bench:
    """One complete arrangement, ready to trace."""

    def __init__(self, f, clear, b, h, a=None, pupil=EYE_PUPIL, led=LED_DIA, eye_shift=(0.0, 0.0), conic=None,
                 offsets=None):
        self.f, self.clear, self.b, self.h, self.led, self.pupil = f, clear, b, h, led, pupil
        self.a = place(f, b)["a"] if a is None else a
        cam, up = split(h, led) if offsets is None else offsets     # both measured from the axis
        self.cam = np.array([0.0, -cam, b])
        self.led_at = np.array([0.0, up, b])
        self.shift = np.array([eye_shift[0], eye_shift[1], 0.0])
        self.conic = best_conic(f, clear, b) if conic is None else conic
        self.lens = two_sided(f, clear, 0.0, conic=self.conic)
        self.eye = two_sided(EYE_F, 12.0, 0.0, edge=1.0)     # in the eye's own frame: its lens is the pupil
        # the print sits where the eye lens focuses parallel light close to the axis
        P, D = through(np.array([[0.05, 0, 30.0]]), np.array([[0, 0, -1.0]]), self.eye, 12.0)
        self.print_z = (P[0, 2] - P[0, 0] / D[0, 0] * D[0, 2])

    def to_print(self, P, D):
        """Rays from the camera's side -> hand lens -> pupil -> print. Returns the spots on the print (NaN =
        lost) and where each ray crossed the pupil."""
        P, D = through(P, D, self.lens, self.clear)
        P = P - np.array([0, 0, -self.a]) - self.shift       # into the eye's frame
        at = P - (P[:, 2] / D[:, 2])[:, None] * D
        P = np.where((np.hypot(at[:, 0], at[:, 1]) <= self.pupil / 2)[:, None], P, np.nan)
        P, D = through(P, D, self.eye, 12.0)
        t = (self.print_z - P[:, 2]) / D[:, 2]
        return P + t[:, None] * D, at

    def camera_rays(self, tx, ty, focus, n=80):
        """The bundle of rays the camera collects for one picture direction (tx, ty = slopes)."""
        o = disc(n, CAM_PUPIL / 2)
        P = np.column_stack([o, np.zeros(n)]) + self.cam
        aim = self.cam + focus * np.array([tx, ty, -1.0])
        return P, unit(aim - P)

    def blur(self, fields, focus):
        """Blur on the print (rms radius, mm) and share of the camera's opening that sees it, per picture
        direction. `fields` are slopes from the camera to points on the floating image."""
        out = []
        for tx, ty in fields:
            X, _ = self.to_print(*self.camera_rays(tx, ty, focus))
            good = np.isfinite(X[:, 0])
            if good.sum() < 4:
                out.append((np.nan, 0.0, np.nan, np.nan))
                continue
            c = X[good].mean(0)
            out.append((math.sqrt(((X[good] - c) ** 2).sum(1).mean()), good.mean(), c[0], c[1]))
        return np.array(out)

    def autofocus(self, fields):
        """The camera distance setting with the least blur over the picture (what a good autofocus finds)."""
        best = (1e9, 0)
        for d in np.linspace(0.90, 1.10, 41) * (self.b - self.f):
            r = self.blur(fields, d)
            s = np.nanmean(r[:, 0] ** 2) if np.isfinite(r[:, 0]).any() else 1e9
            best = min(best, (s, d))
        return best[1]

    def field(self, focus):
        """Half-width of the print that the picture shows (mm) and the slope at its edge: sideways, where camera
        and LED offsets do not matter."""
        s = np.linspace(0, 0.4, 161)
        r = self.blur([(x, -self.cam[1] / self.b) for x in s], focus)
        seen = np.where(r[:, 1] > 0.5)[0]
        return (abs(r[seen[-1], 2]), s[seen[-1]]) if len(seen) else (0.0, 0.0)

    def led_light(self, n=6000):
        """Share of the light that the LED sends through the hand lens which gets through the pupil, and how even
        the light on the print is (edge of the seen field / centre)."""
        rng = np.random.default_rng(0)
        o = disc(n, self.led / 2)[rng.permutation(n)]
        q = disc(n, self.clear / 2 * 0.98)
        P = np.column_stack([o, np.zeros(n)]) + self.led_at
        X, at = self.to_print(P, unit(np.column_stack([q, np.zeros(n)]) - P))
        ok = np.isfinite(X[:, 0])
        aimed = np.isfinite(at[:, 0])
        r = np.hypot(X[ok, 0] - self.shift[0], X[ok, 1] - self.shift[1])
        if ok.sum() < 200:
            return ok.sum() / max(1, aimed.sum()), 0.0
        edge = np.quantile(r, 0.98)
        inner, outer = (r < edge * 0.5).sum() / 0.25, (r > edge * 0.8).sum() / 0.36
        return ok.sum() / aimed.sum(), outer / max(inner, 1)

    def ghosts(self, n=241):
        """Mirror reflections of the LED off the two faces of the hand lens and the front of the eye lens, as the camera
        sees them: for each a list of (how far from the picture's centre, as a share of the picture's radius; share
        of the picture's area). Traced backwards: camera -> face -> does it meet the LED?"""
        edge = (self.clear / 2) / self.b
        g = np.linspace(-edge, edge, n)
        tx, ty = [v.ravel() for v in np.meshgrid(g, g + self.cam[1] / -self.b)]
        D = unit(np.column_stack([tx, ty, -np.ones_like(tx)]))
        P = np.repeat(self.cam[None], len(D), 0)
        front, back = self.lens[1], self.lens[0]
        inside = lambda X: np.hypot(X[:, 0], X[:, 1]) <= self.clear / 2

        def meets_led(X, Dr):
            at = X + ((self.b - X[:, 2]) / Dr[:, 2])[:, None] * Dr
            return (np.hypot(at[:, 0] - self.led_at[0], at[:, 1] - self.led_at[1]) <= self.led / 2) & (Dr[:, 2] > 0)

        X, N = hit(P, D, front)
        found = {"lens, camera side": inside(X) & meets_led(X, reflect(D, N))}
        Di = refract(D, N, 1.0, GLASS)
        X2, N2 = hit(X, Di, back)
        Dr = reflect(Di, N2)
        X3, N3 = hit(X2, Dr, front)
        found["lens, eye side"] = inside(X) & inside(X2) & meets_led(X3, refract(Dr, N3, GLASS, 1.0))
        # the shiny front of the eye lens: out through the hand lens, mirror, back through the hand lens
        P1, D1 = through(P, D, self.lens, self.clear)
        off = np.array([0, 0, -self.a]) + self.shift
        X4, N4 = hit(P1 - off, D1, self.eye[1])
        ok = np.hypot(X4[:, 0], X4[:, 1]) <= self.pupil / 2
        X4 = np.where(ok[:, None], X4, np.nan)
        P5, D5 = through(X4 + off, reflect(D1, N4), self.lens, self.clear)
        found["eye lens, front"] = meets_led(P5, D5)
        rad = np.hypot(tx, ty + self.cam[1] / self.b) / edge
        area = (rad <= 1).sum()
        return {k: (float(rad[m].mean()) if m.any() else None, m.sum() / area) for k, m in found.items()}


_conic = {}


def best_conic(f, clear, b):
    """Real 20 D / 30 D lenses are aspheric so that light from the whole lens meets in the pupil. The real shape is
    secret, so pick the single shape number that does this best."""
    key = (round(f, 2), round(clear, 2), round(b, 1))
    if key not in _conic:
        a, r = place(f, b)["a"], np.linspace(0.5, clear / 2 * 0.97, 24)
        best = (1e9, 0)
        for k in np.linspace(-6, 1, 141):
            pair = two_sided(f, clear, 0.0, conic=k)
            P = np.repeat(np.array([[0, 0, b]], float), len(r), 0)
            X, D = through(P, unit(np.column_stack([r, 0 * r, 0 * r - 0.0]) - P), pair, clear)
            t = (-a - X[:, 2]) / D[:, 2]
            miss = np.nanmean((X[:, 0] + t * D[:, 0]) ** 2) + 1e3 * np.isnan(D[:, 0]).mean()
            best = min(best, (miss, k))
        _conic[key] = best[1]
    return _conic[key]


# =============================================================================
# 3. The report
# =============================================================================

def study(f, clear, b, h, **kw):
    """Everything worth comparing about one arrangement, as a dict."""
    B = Bench(f, clear, b, h, **kw)
    edge = clear / 2 / b
    y0 = B.cam[1] / -b
    fields = [(0, y0)] + [(edge * q * math.cos(t), y0 + edge * q * math.sin(t))
                          for q in (0.4, 0.75) for t in np.arange(0, 2 * math.pi, math.pi / 3)]
    focus = B.autofocus(fields)
    r = B.blur(fields, focus)
    half, slope = B.field(focus)
    led, even = B.led_light()
    px = 2 * slope * CAM_FPX
    um = 2 * half * 1000 / px if px else float("nan")
    return {"a": B.a, "b": b, "focus": focus, "h": h, "field_mm": 2 * half,
            "field_deg": 2 * math.degrees(math.atan(half / EYE_F)), "px": px, "um_per_px": um,
            "blur_mid_um": r[0, 0] * 1000, "blur_edge_um": float(np.nanmean(r[7:, 0])) * 1000 if np.isfinite(r[7:, 0]).any() else float("nan"),
            "camera_open": float(np.mean(r[:, 1])), "led_in": led, "even": even, "ghosts": B.ghosts()}


LENSES = {                                   # focal length, clear glass, camera distance
    "20 D, 38 mm ring (andrew's)": (50.0, 34.0, 160.0),
    "20 D, full size": (50.0, 48.0, 160.0),
    "25 mm, 38 mm ring (if so)": (25.4, 34.0, 135.0),
    "28 D": (35.7, 39.0, 142.0),
    "30 D, full size": (33.3, 41.0, 135.0),
}


def light_budget(relay, led_mcd=15000 * 9 / 20, polar=0.40, polar2=0.42, lens_t=0.90, paper=0.5, iso=100):
    """A rough exposure time: LED brightness (Adafruit 754 catalogue value scaled to the board's 9 mA) through a
    polarizer, relayed into the pupil, onto the print, back through the second polarizer. Seconds at `iso`."""
    L = led_mcd / 1000 / (math.pi * (LED_DIA / 2000) ** 2)                       # cd/m2 at the LED
    spot = LED_DIA / relay / 2
    lux = L * polar * lens_t * math.pi * spot ** 2 / EYE_F ** 2                  # on the print
    seen = lux * paper / math.pi * lens_t * polar2 * 0.5 / 0.5 * 0.5             # half the scattered light is lost
    return {"lux": lux, "nits": seen, "seconds": 12.5 * CAM_FNUM ** 2 / (seen * iso)}


def room_for_error(f, clear, b, h):
    """How far (mm) the eye can sit off-centre, in the worst direction, before the camera or the LED loses half
    its light at the pupil."""
    worst = 9.0
    for ux, uy in ((1, 0), (0, 1), (0, -1)):
        for d in np.arange(0.25, 6, 0.25):
            s = study(f, clear, b, h, eye_shift=(ux * d, uy * d))
            if min(s["camera_open"], s["led_in"]) < 0.5:
                worst = min(worst, d)
                break
    return worst


def glare_ratio(relay, polar_leak=1 / 300, paper=0.5):
    """Brightness of a lens reflection of the LED / brightness of the print next to it: (without, with) crossed
    polarizers. One glass face mirrors ~4%; cheap film lets ~1/300 of polarized light through when crossed (a guess)."""
    spot = LED_DIA / relay / 2
    print_part = math.pi * spot ** 2 / EYE_F ** 2 * paper / math.pi
    return 0.043 / print_part, 0.043 * polar_leak / (print_part * 0.5)


def shake_blur(f, seconds, deg_per_s=2.0):
    """Smear of the picture in camera pixels when the hand turns the device this fast during the exposure."""
    return math.radians(deg_per_s) * f * seconds


def report(lenses, h):
    print("Rays traced from the camera and the LED, through the hand lens and the pupil, to the print.\n")
    print(f"{'lens':30s} {'eye':>5s} {'cam':>5s} {'focus':>6s} {'print seen':>15s} {'px across':>9s} "
          f"{'blur mid/edge':>14s} {'camera':>7s} {'LED in':>7s} {'max gap':>8s}")
    for name, (f, clear, b) in lenses.items():
        s = study(f, clear, b, h)
        gap = spacing_limit(b / s["a"])
        print(f"{name:30s} {s['a']:5.0f} {b:5.0f} {s['focus']:6.0f} {s['field_mm']:6.1f} mm {s['field_deg']:3.0f} deg "
              f"{s['px']:9.0f} {s['blur_mid_um']:5.0f}/{s['blur_edge_um']:3.0f} um {s['camera_open']:7.0%} "
              f"{s['led_in']:7.0%} {gap:5.1f} mm")
        for k, (r, share) in s["ghosts"].items():
            print(f"{'':32s}reflection, {k}: " +
                  ("not in the picture" if r is None else f"{r:.0%} out from the centre, {share:.2%} of the picture"))
        e = light_budget(b / s["a"])
        raw, crossed = glare_ratio(b / s["a"])
        smear = shake_blur(f, e["seconds"]) / s["focus"] * CAM_FPX
        print(f"{'':32s}eye may be {room_for_error(f, clear, b, h):.1f} mm off-centre; about {e['seconds'] * 1000:.0f} ms at ISO 100 "
              f"(rough), hand shake smears {smear:.1f} px")
        print(f"{'':32s}a lens reflection is {raw:.0f}x as bright as the print, {crossed:.1f}x with crossed polarizers")

    name, (f, clear, b) = next(iter(lenses.items()))
    print(f"\nCamera-to-LED distance ({name}): share of each one's light that gets through the pupil")
    for hh in (6, 7, 8, 9, 10, 12, 14):
        s = study(f, clear, b, hh)
        print(f"  {hh:4.0f} mm   camera {s['camera_open']:5.0%}   LED {s['led_in']:5.0%}")
    print(f"\nIf the eye is off to the side ({name}, {h:.0f} mm gap):")
    for e in (0, 0.5, 1.0, 1.5, 2.0):
        s1, s2 = study(f, clear, b, h, eye_shift=(e, 0)), study(f, clear, b, h, eye_shift=(0, e))
        print(f"  {e:3.1f} mm sideways: camera {s1['camera_open']:4.0%}, LED {s1['led_in']:4.0%}    "
              f"{e:3.1f} mm up: camera {s2['camera_open']:4.0%}, LED {s2['led_in']:4.0%}")
    print(f"\nIf the eye is nearer or farther than planned ({name}):")
    a0 = place(f, b)["a"]
    for d in (-10, -6, -3, 0, 3, 6, 10):
        s = study(f, clear, b, h, a=a0 + d)
        print(f"  {d:+4d} mm: camera {s['camera_open']:4.0%}, LED {s['led_in']:4.0%}, print seen {s['field_mm']:4.1f} mm")


def checks():
    """The tracer against answers known another way. True if all agree."""
    bad = []

    def ok(what, got, want, tol):
        print(f"  {'ok ' if abs(got - want) <= tol else 'BAD'} {what}: {got:.3f} (expected {want:.3f})")
        if abs(got - want) > tol:
            bad.append(what)
    pair = two_sided(50.0, 48.0, 0.0)
    P, D = through(np.array([[0.05, 0, 40.0]]), np.array([[0, 0, -1.0]]), pair, 48)
    ok("focal length of a traced 50 mm lens", abs(0.05 / D[0, 0] * D[0, 2]), 50, 0.05)
    N = np.array([[0, 0, 1.0]])
    d = refract(np.array([[math.sin(0.5), 0, math.cos(0.5)]]), N, 1.0, 1.5)
    ok("Snell's law", 1.5 * d[0, 0], math.sin(0.5), 1e-9)
    ok("a mirror returns the angle", reflect(np.array([[0.6, 0, -0.8]]), N)[0, 2], 0.8, 1e-9)
    p = place(50, 160)
    ok("relay distance", 1 / p["a"] + 1 / 160, 1 / 50, 1e-12)
    B = Bench(50, 34, 160, 8)
    half, slope = B.field(110)
    ok("print seen agrees with straight-line geometry", half, EYE_F * 17 / p["a"], 0.6)
    fine = spacing_limit(p["relay"])
    ok("nothing is lost inside the spacing limit", study(50, 34, 160, fine - 1.2)["camera_open"], 1, 0.03)
    ok("the old case (camera centred, LED 14 mm up): LED light into the pupil", study(50, 34, 160, 14, offsets=(0, 14))["led_in"], 0, 0.01)
    return not bad


def main():
    ap = argparse.ArgumentParser(description="Where the lens, camera and LED go (model eye only)")
    ap.add_argument("what", nargs="?", choices=["report", "check"], default="report")
    ap.add_argument("--f", type=float, help="your lens's focal length, mm (20 D = 50)")
    ap.add_argument("--clear", type=float, help="its clear glass width, mm")
    ap.add_argument("--cam", type=float, default=160.0, help="lens to camera, mm")
    ap.add_argument("--gap", type=float, default=8.0, help="camera centre to LED centre, mm")
    a = ap.parse_args()
    if a.what == "check":
        raise SystemExit(0 if checks() else "optics check failed")
    lenses = dict(LENSES)
    if a.f:
        lenses = {f"your lens, f {a.f:g}": (a.f, a.clear or 34.0, a.cam), **LENSES}
    report(lenses, a.gap)


if __name__ == "__main__":
    main()
