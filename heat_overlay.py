"""
Drawing a heat map ("where did the model look?") over a photo, with numpy + Pillow only.

Shared by heatmap.py (laptop / cloud, PyTorch: paper figures) and rig/pi_screen.py + rig/aetheris (the Raspberry Pi,
no PyTorch: the result screen). The heat map itself is Grad-CAM (heatmap.py explains it): a small grid of numbers,
16 x 16 at 512 px, one per 32 x 32-pixel patch of the photo, >= 0, higher = more evidence FOR referable DR there.

This file only turns that grid into a picture:

  unview(cams)          the 8 views of tta.py / pi_screen.eight_views turn the photo; their heat maps are turned
                        back here so all 8 line up with the original photo, then averaged (combine_views).
  upsample(cam, size)   the 16 x 16 grid stretched to the photo's size (bilinear, like heatmap.py's interpolate).
  colours(heat)         0..1 -> a dark-purple -> red -> orange -> pale-yellow ramp (hand-written, no matplotlib).
  overlay(photo, cam, scale)
                        the photo with the heat on top. `scale` FIXES what counts as "full heat" (chosen once per
                        model on EyePACS validation, see heatmap.py / rig/pi_bundle.py heatmap), so a photo with
                        little evidence stays nearly uncoloured instead of being stretched to its own peak. Low heat
                        is see-through, so the photo stays readable under it.

A heat map shows where the evidence the model USED sits, at the size of a 32 x 32-pixel patch. It is a visual aid:
not a lesion detector, not proof that the model is right, and not a localisation claim.
"""

import numpy as np
from PIL import Image

import fast_retina  # Alejandro's C++ for overlay(), numpy when not built

# The colour ramp: (position 0..1, R, G, B). Dark purple at the low end (only reached when it is already
# see-through), then red, orange, and yellow at full heat. Reads on the orange-red of a fundus photo and on
# the device's near-black screen alike.
RAMP = np.array([
    [0.00, 40, 10, 70],
    [0.30, 120, 20, 110],
    [0.55, 215, 40, 60],
    [0.80, 250, 140, 30],
    [1.00, 255, 225, 90],
], dtype=np.float64)


def unview(cams):
    """
    Heat maps of the 8 views (8, h, w), in pi_screen.eight_views / tta.eight_views order:
        x, flipped left-right, flipped up-down, both, then the same four of the transposed photo
    -> the same 8 maps turned back to the ORIGINAL photo's orientation.
    A flip undoes itself; for the transposed views the flip is undone first, then the transpose.
    """
    cams = np.asarray(cams)
    if cams.shape[0] != 8:
        raise ValueError(f"expected 8 views, got {cams.shape[0]}")
    flips = [lambda a: a, lambda a: a[:, ::-1], lambda a: a[::-1, :], lambda a: a[::-1, ::-1]]
    out = [flips[k](cams[k]) for k in range(4)] + [flips[k](cams[4 + k]).T for k in range(4)]
    return np.stack([np.ascontiguousarray(a) for a in out])


def combine_views(cams):
    """(1, h, w) or (8, h, w) heat maps of one photo -> one (h, w) map in the photo's orientation (8 views: mean of
    the turned-back maps; the 8-view score is the mean of the 8 view scores, so its evidence is the mean too)."""
    cams = np.asarray(cams, dtype=np.float64)
    if cams.ndim == 2:
        return cams
    if cams.shape[0] == 1:
        return cams[0]
    return unview(cams).mean(axis=0)


def upsample(cam, size):
    """(h, w) grid -> (size, size) with bilinear interpolation (Pillow, float). Half-pixel centres, as torch's
    F.interpolate(mode="bilinear", align_corners=False) that heatmap.py uses; values differ from it only by a
    rounding-level amount at the edges."""
    img = Image.fromarray(np.asarray(cam, dtype=np.float32), mode="F")
    return np.asarray(img.resize((size, size), Image.Resampling.BILINEAR), dtype=np.float64)


def colours(heat):
    """Heat in 0..1 (any shape) -> RGB uint8 (shape + (3,)) along RAMP."""
    h = np.clip(np.asarray(heat, dtype=np.float64), 0, 1)
    out = np.empty(h.shape + (3,))
    for c in range(3):
        out[..., c] = np.interp(h, RAMP[:, 0], RAMP[:, c + 1])
    return out.round().astype(np.uint8)


def heat_of(cam, scale, floor=None):
    """Grid -> 0..1 heat (1 = full heat).
    scale > 0: a FIXED scale.  floor > 0 (and no scale): the map's own peak, but at least `floor`, so a map with
    little evidence is not stretched up to full heat.  Neither: the map's own peak (the old heatmap.py behaviour:
    every photo shows some red, even with almost no evidence)."""
    cam = np.maximum(np.asarray(cam, dtype=np.float64), 0)
    if scale and scale > 0:
        s = float(scale)
    else:
        s = max(float(cam.max()), float(floor or 0.0))
    return np.clip(cam / (s + 1e-12), 0, 1)


def overlay(photo, cam, scale, max_alpha=0.7, gamma=0.8, floor=None):
    """
    The photo (PIL, any square size) with the heat map on top -> PIL RGB of the same size.
    Opacity grows with the heat (heat ** gamma * max_alpha), so low evidence leaves the photo almost untouched and
    full heat is clearly coloured while the photo still shows through.
    """
    photo = photo.convert("RGB")
    size = photo.size[0]
    cam = np.asarray(cam, dtype=np.float64)
    heat = heat_of(upsample(cam, size) if cam.shape[0] != size else cam, scale, floor=floor)
    fast = fast_retina.heat_mix(np.asarray(photo), heat, RAMP, max_alpha, gamma)     # src/retinafast.cpp when built
    if fast is not None:
        return Image.fromarray(fast)
    a = (heat ** gamma * max_alpha)[..., None]
    base = np.asarray(photo, dtype=np.float64)
    mixed = (1 - a) * base + a * colours(heat).astype(np.float64)
    return Image.fromarray(mixed.clip(0, 255).round().astype(np.uint8))


# Lesion marks (lesion_head.py; the Pi draws them from the bundle's marks file). One colour per kind, chosen to stand
# out on the grey-green processed photos and from each other.
MARK_COLOURS = {"MA": (0, 230, 255), "HE": (255, 60, 60), "EX": (255, 225, 0), "SE": (255, 120, 255)}
MARK_WORDS = {"MA": "microaneurysms", "HE": "haemorrhages", "EX": "hard exudates", "SE": "soft exudates"}


def dilate(t):
    """Each True cell also covers its 8 neighbours (t: (..., H, W) bool)."""
    p = np.pad(t, [(0, 0)] * (t.ndim - 2) + [(1, 1), (1, 1)])
    h, w = t.shape[-2:]
    out = np.zeros_like(t)
    for dy in range(3):
        for dx in range(3):
            out |= p[..., dy:dy + h, dx:dx + w]
    return out


def mark_rings(photo, cells, kinds, scale=1, thick=1):
    """
    A processed photo (PIL) with each kind's marked cells (K, G, G bool, in `kinds` order) ringed in its colour.
    The ring is drawn one cell AROUND the marked cells, never on top of them, so the lesion itself stays visible.
    `thick`: the ring's width in cells (1 for full-size pictures; 2 for the device's small screen).
    """
    img = photo.convert("RGB")
    if scale != 1:
        img = img.resize((img.width * scale, img.height * scale), Image.Resampling.BILINEAR)
    a = np.asarray(img).copy()
    f = a.shape[0] // cells.shape[-1]
    for j, kind in enumerate(kinds):
        c = np.asarray(cells[j]).astype(bool)
        outer = dilate(c)
        for _ in range(thick):
            outer = dilate(outer)
        ring = outer & ~dilate(c)
        a[np.kron(ring, np.ones((f, f), dtype=bool))] = MARK_COLOURS[kind]
    return Image.fromarray(a)


def legend(width, height=6):
    """A small horizontal colour bar (PIL RGB), low heat on the left, for captions and the device screen."""
    row = colours(np.linspace(0, 1, width))
    return Image.fromarray(np.repeat(row[None], height, axis=0))


def checks():
    """CPU checks (numpy only; also run by selftest.py through heatmap.py check)."""
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"  [{'ok' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    rng = np.random.default_rng(0)
    base = rng.random((6, 6))
    d = base.T
    views = np.stack([base, base[:, ::-1], base[::-1, :], base[::-1, ::-1], d, d[:, ::-1], d[::-1, :], d[::-1, ::-1]])
    back = unview(views)
    check("unview turns all 8 views back onto the photo", all(np.array_equal(b, base) for b in back))
    check("combine_views of 8 identical turned-back maps = the map", np.allclose(combine_views(views), base))
    up = upsample(np.arange(16, dtype=float).reshape(4, 4), 32)
    check("upsample keeps the range and the size", up.shape == (32, 32) and up.min() >= 0 and up.max() <= 15)
    c = colours(np.array([0.0, 0.5, 1.0]))
    check("colour ramp: dark at 0, yellow at 1", c[0].sum() < 150 and c[2][0] == 255 and c[2][1] > 200)
    photo = Image.fromarray(np.full((64, 64, 3), 100, np.uint8))
    cold = overlay(photo, np.zeros((2, 2)), 1.0)
    check("no evidence = the photo unchanged", np.array_equal(np.asarray(cold), np.asarray(photo)))
    hot = np.asarray(overlay(photo, np.array([[0.0, 0.0], [0.0, 5.0]]), 1.0), dtype=float)
    check("evidence colours its own corner, not the opposite one", np.abs(hot[-1, -1] - 100).sum() > 100
          and np.abs(hot[0, 0] - 100).sum() < 1)
    weak = np.full((2, 2), 0.05)
    check("floor: a strong map fills to full heat, a weak one stays faint",
          np.isclose(heat_of(np.array([[0, 3.0]]), None, floor=1.0).max(), 1)
          and np.isclose(heat_of(weak, None, floor=1.0).max(), 0.05))
    check("fixed scale: a weak map stays faint", np.abs(np.asarray(overlay(photo, np.full((2, 2), 0.05), 1.0),
                                                                   dtype=float) - 100).max() < 15)
    cells = np.zeros((2, 16, 16), dtype=bool)
    cells[0, 8, 8] = True
    ringed = np.asarray(mark_rings(photo, cells, ["HE", "EX"]))
    changed = (ringed != 100).any(axis=2)
    check("lesion marks: a ring in the kind's colour around the cell, the cell itself and the rest untouched",
          tuple(ringed[8 * 4 - 6, 8 * 4]) == MARK_COLOURS["HE"] and not changed[28:40, 28:40].any()
          and changed.sum() == (25 - 9) * 16 and np.array_equal(np.asarray(mark_rings(photo, cells[1:], ["EX"])),
                                                              np.asarray(photo)))
    return ok


if __name__ == "__main__":
    import sys
    good = checks()
    print("heat_overlay checks:", "all passed" if good else "SOME FAILED")
    sys.exit(0 if good else 1)
