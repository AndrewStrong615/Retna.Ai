"""
Rig crop: turn bench-rig frames into photos that preprocess.py can read like any fundus photo.

Why this step exists
--------------------
A normal fundus camera saves a bright eye disc on a clean black background. preprocess.py relies on that:
crop_black_border() treats EVERY pixel brighter than 10 as "eye" and crops to their bounding box. A frame
from the bench rig (Raspberry Pi camera looking through a 20 D lens at a model eye) is not like that: the
retina is a floating "aerial image" in the middle of the frame, and around it there are other bright things:
the lens rim, reflections of the LEDs in the lens surfaces (glints), and some light from the room. Fed
straight to preprocess.py, those would widen the bounding box, so the eye would land off-centre and too
small, and by a different amount in every photo.

The rig never moves between shots (camera, lens and model eye are fixed on a rail), so the aerial image sits
in the same place in every frame. So we find that circle ONCE ("calibrate"), check it by eye on a preview
picture, and then cut exactly that circle out of every frame ("crop"):

  1. calibrate: find the bright disc in one frame (or type its centre and radius), save calib.json and a
     preview with the circle drawn on it. Look at the preview before going on.
  2. crop: for every frame, cut the square around the circle, make everything outside the circle pure black,
     and turn the picture 180 degrees (an indirect-ophthalmoscope image is upside down AND left-right
     swapped, which is a 180 degree turn). Saved as PNG (no JPEG loss on top of the camera's own processing).
  3. Then the normal preprocessing, the same flags as the training photos:
       python preprocess.py --src <cropped> --dst <processed> --size 512 --enhance --tight-mask

Turning the image upright is for people looking at it: the model was trained with random flips and
rotations (data.py) and is scored in 8 orientations (tta.py), so it does not care.

Usage
-----
  python rig/crop.py calibrate --image frames/shot_001.png --out rig_calib.json
  python rig/crop.py calibrate --image frames/shot_001.png --out rig_calib.json --center 2310 1290 --radius 860
  python rig/crop.py crop --calib rig_calib.json --src frames --dst frames_cropped
  python rig/crop.py check          (CPU self-check on made-up rig frames; also run by selftest.py)

Hand-written on purpose (numpy + Pillow only, no OpenCV/scipy): Otsu threshold, erosion, connected
components and the circle estimate are each a few lines and are explained where they happen.
"""

import argparse
import json
import math
import os
import sys
from collections import deque

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fast_retina  # noqa: E402  (Alejandro's C++ for the slow step of crop_circle, numpy when not built)

CALIB_VERSION = 1
WORK_WIDTH = 240        # circle finding runs on a small copy of the frame (fast, and noise averages out)
EXTENSIONS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")
# preprocess.py counts a pixel as "eye" when its grey value is > 10. Inside the circle we lift any channel
# below this floor up to it, so that even a very dark spot at the rim still counts as eye and preprocess.py
# always finds the full circle (same geometry in every photo). Only near-black pixels change.
INSIDE_FLOOR = 13


# ---------------------------------------------------------------------------------------------------------
# Finding the circle
# ---------------------------------------------------------------------------------------------------------

def otsu_threshold(gray):
    """
    Otsu's method (1979): the grey level that best splits the picture into a dark and a bright group.

    For every possible cut t, the pixels split into "<= t" and "> t". We pick the t where the two groups'
    means are furthest apart, weighted by how many pixels each group has (the "between-class variance"
    w0 * w1 * (mean0 - mean1)^2). On a rig frame that splits the dark background from the lit disc.
    """
    hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    levels = np.arange(256)
    w0 = np.cumsum(hist)                         # pixels at or below each level
    w1 = w0[-1] - w0                             # pixels above
    s0 = np.cumsum(hist * levels)                # sum of grey values at or below
    m0 = s0 / np.maximum(w0, 1)
    m1 = (s0[-1] - s0) / np.maximum(w1, 1)
    between = w0 * w1 * (m0 - m1) ** 2
    return int(np.argmax(between))


def erode(mask, r):
    """
    Shrink a True/False mask by r pixels (same box-blur trick as eye_mask in preprocess.py): after a box
    blur, only pixels whose whole neighbourhood was True are still fully white. Thin things, like the arc
    of the lens rim or a small glint, disappear; the big disc only gets r pixels smaller.
    """
    if r <= 0:
        return mask
    padded = np.pad(mask, r + 1, constant_values=False)
    blurred = Image.fromarray(padded.astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(r))
    return (np.asarray(blurred) >= 254)[r + 1:-(r + 1), r + 1:-(r + 1)]


def largest_component(mask):
    """
    The biggest group of touching True pixels (4-neighbours), found with a breadth-first search.
    Returns a mask with only that group, or None if the mask is empty.
    """
    h, w = mask.shape
    label = np.zeros((h, w), dtype=np.int32)
    best_label, best_size, next_label = 0, 0, 0
    for y0, x0 in zip(*np.nonzero(mask)):
        if label[y0, x0]:
            continue                             # already part of a group we walked
        next_label += 1
        label[y0, x0] = next_label
        queue, size = deque([(y0, x0)]), 0
        while queue:
            y, x = queue.popleft()
            size += 1
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not label[ny, nx]:
                    label[ny, nx] = next_label
                    queue.append((ny, nx))
        if size > best_size:
            best_label, best_size = next_label, size
    return None if best_size == 0 else label == best_label


def fill_rows(mask):
    """Fill each row between its first and last True pixel, so dark spots inside the disc (vessels, a
    haemorrhage on the print) count as disc. Same idea as eye_mask in preprocess.py."""
    has = mask.any(axis=1)
    first = mask.argmax(axis=1)
    last = mask.shape[1] - 1 - mask[:, ::-1].argmax(axis=1)
    cols = np.arange(mask.shape[1])
    return has[:, None] & (cols[None, :] >= first[:, None]) & (cols[None, :] <= last[:, None])


def find_circle(img, threshold=None, open_px=2):
    """
    Estimate the aerial image's circle in one frame. Returns a dict with centre (x, y) and radius in
    FULL-RESOLUTION pixels, plus numbers that say how sure we can be.

    Steps (on a WORK_WIDTH-wide grey copy):
      1. threshold: Otsu's cut, unless one is given;
      2. erode by open_px, so thin rims and small glints fall away and the disc is no longer touching them;
      3. keep the largest connected group (the disc), fill its rows, and grow it back by open_px;
      4. centre = the group's centre of mass; radius = sqrt(area / pi), the radius of a circle with the
         same area (robust to a ragged edge, unlike the widest extent).
    "roundness" compares that radius with the group's half-width and half-height: about 1.0 for a disc;
    well below 1 means the found shape is not a disc (for example joined to the lens rim): use --center /
    --radius instead.
    """
    gray_full = img.convert("L")
    scale = WORK_WIDTH / gray_full.size[0]
    small = gray_full.resize((WORK_WIDTH, max(1, round(gray_full.size[1] * scale))), Image.Resampling.BOX)
    gray = np.asarray(small)
    t = otsu_threshold(gray) if threshold is None else int(threshold)
    bright = gray > t
    core = largest_component(erode(bright, open_px))
    if core is None:
        raise ValueError(f"nothing brighter than {t} after removing thin parts: is the frame black?")
    # Grow the core back (dilate = erode the background) and keep only bright pixels near it.
    disc = ~erode(~core, open_px) & bright
    disc = fill_rows(largest_component(disc))
    ys, xs = np.nonzero(disc)
    area = len(xs)
    r_small = math.sqrt(area / math.pi)
    half_w = (xs.max() - xs.min() + 1) / 2
    half_h = (ys.max() - ys.min() + 1) / 2
    # Pixel (i) in the small copy covers full-res pixels [i/scale, (i+1)/scale): its centre is (i+0.5)/scale.
    return {
        "center": [float((xs.mean() + 0.5) / scale), float((ys.mean() + 0.5) / scale)],
        "radius": float(r_small / scale),
        "threshold": t,
        "roundness": float(r_small / max(half_w, half_h)),
        "share_of_frame": float(area / gray.size),
    }


def draw_preview(img, center, radius, margin, path):
    """Save a small copy of the frame with the found circle (red) and the circle actually kept (green)."""
    scale = 1000 / max(img.size)
    prev = img.convert("RGB").resize((round(img.size[0] * scale), round(img.size[1] * scale)))
    d = ImageDraw.Draw(prev)
    cx, cy = center[0] * scale, center[1] * scale
    for r, colour in ((radius * scale, (255, 40, 40)), (radius * (1 - margin) * scale, (40, 255, 40))):
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=colour, width=2)
    d.line((cx - 8, cy, cx + 8, cy), fill=(255, 255, 0))
    d.line((cx, cy - 8, cx, cy + 8), fill=(255, 255, 0))
    prev.save(path)


# ---------------------------------------------------------------------------------------------------------
# Cutting the circle out of a frame
# ---------------------------------------------------------------------------------------------------------

def crop_circle(img, center, radius, margin=0.03, rotate180=True):
    """
    Cut the square around the circle (centre, radius * (1 - margin)) out of the frame, make everything
    outside the circle black, lift near-black pixels inside it to INSIDE_FLOOR, and turn it 180 degrees.

    margin drops a thin band at the circle's edge, where the aerial image is darkest and the lens rim
    can leak in. Parts of the square outside the frame are filled with black.
    """
    r = radius * (1 - margin)
    cx, cy = center
    side = max(2, int(round(2 * r)))
    left, top = int(round(cx - side / 2)), int(round(cy - side / 2))
    # Image.crop pads with black where the box leaves the frame.
    rgb = img if img.mode == "RGB" else img.convert("RGB")             # (convert would copy all 12 million pixels)
    square = np.asarray(rgb.crop((left, top, left + side, top + side)))
    fast = fast_retina.cut_disc(square, INSIDE_FLOOR, rotate180)       # src/retinafast.cpp when built; else numpy
    if fast is not None:
        return Image.fromarray(fast)
    a = square.copy()
    yy, xx = np.mgrid[:side, :side]
    c = (side - 1) / 2
    inside = (yy - c) ** 2 + (xx - c) ** 2 <= (side / 2) ** 2
    a[inside] = np.maximum(a[inside], INSIDE_FLOOR)
    a[~inside] = 0
    out = Image.fromarray(a)
    return out.rotate(180) if rotate180 else out


def list_images(folder):
    return sorted(f for f in os.listdir(folder) if f.lower().endswith(EXTENSIONS))


# ---------------------------------------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------------------------------------

def cmd_calibrate(args):
    img = Image.open(args.image)
    if args.center is not None or args.radius is not None:
        if args.center is None or args.radius is None:
            sys.exit("--center and --radius go together")
        found = {"center": [float(v) for v in args.center], "radius": float(args.radius), "method": "manual"}
    else:
        found = find_circle(img, threshold=args.threshold)
        found["method"] = "auto"
    calib = {
        "version": CALIB_VERSION,
        "frame_size": list(img.size),
        "center": found["center"],
        "radius": found["radius"],
        "margin": args.margin,
        "rotate180": not args.keep_inverted,
        "source_image": os.path.basename(args.image),
        "method": found["method"],
    }
    for k in ("threshold", "roundness", "share_of_frame"):
        if k in found:
            calib[k] = found[k]
    with open(args.out, "w") as f:
        json.dump(calib, f, indent=2)
    preview = os.path.splitext(args.out)[0] + "_preview.png"
    draw_preview(img, calib["center"], calib["radius"], args.margin, preview)
    print(f"Circle: centre ({calib['center'][0]:.0f}, {calib['center'][1]:.0f}), radius {calib['radius']:.0f} px "
          f"in a {img.size[0]}x{img.size[1]} frame ({found['method']}).")
    if "roundness" in found:
        print(f"Roundness {found['roundness']:.2f} (about 1.0 for a disc), disc covers "
              f"{100 * found['share_of_frame']:.1f}% of the frame, threshold {found['threshold']}.")
        if found["roundness"] < 0.85:
            print("WARNING: the bright shape is not round. Look at the preview; if the circle is wrong, "
                  "measure it in an image viewer and pass --center X Y --radius R.")
    print(f"Saved {args.out}. LOOK AT {preview} (red = found circle, green = kept) before cropping.")


def cmd_crop(args):
    with open(args.calib) as f:
        calib = json.load(f)
    if calib.get("version") != CALIB_VERSION:
        sys.exit(f"{args.calib}: calibration version {calib.get('version')}, this script reads {CALIB_VERSION}")
    os.makedirs(args.dst, exist_ok=True)
    record = os.path.join(args.dst, "crop.json")
    if os.path.exists(record) and not args.overwrite:
        sys.exit(f"{args.dst} already holds cropped photos (crop.json); use a new folder or --overwrite")
    names = list_images(args.src)
    if not names:
        sys.exit(f"no images in {args.src}")
    done, failed = 0, []
    for name in names:
        try:
            img = Image.open(os.path.join(args.src, name))
            if list(img.size) != calib["frame_size"]:
                # A different frame size means a different camera mode: the circle would be in the wrong place.
                raise ValueError(f"frame is {img.size[0]}x{img.size[1]}, calibration was made on "
                                 f"{calib['frame_size'][0]}x{calib['frame_size'][1]}")
            out = crop_circle(img, calib["center"], calib["radius"], calib["margin"], calib["rotate180"])
            out.save(os.path.join(args.dst, os.path.splitext(name)[0] + ".png"))
            done += 1
        except Exception as e:                   # one bad frame should not stop the folder
            failed.append(f"{name}: {e}")
    with open(record, "w") as f:
        json.dump({"calibration": calib, "calibration_file": os.path.abspath(args.calib),
                   "cropped": done, "failed": failed}, f, indent=2)
    print(f"Cropped {done} of {len(names)} frames into {args.dst}.")
    for line in failed:
        print("  FAILED", line)
    print(f"Next: python preprocess.py --src {args.dst} --dst <processed folder> --size 512 --enhance --tight-mask")


# ---------------------------------------------------------------------------------------------------------
# Self-check on made-up rig frames (no camera, no real photos)
# ---------------------------------------------------------------------------------------------------------

def synthetic_frame(w=1600, h=900, center=(870, 430), radius=300, seed=0):
    """
    A cartoon rig frame: dark noisy background, a reddish-orange disc (the aerial image) with darker
    vessels, a dark blot and a pale marker spot in its upper left, a thin bright arc of lens rim around it,
    and two LED glints outside the disc. The rim and glints are what break preprocess.py's plain crop.
    """
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    cx, cy = center
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    a = rng.normal(4, 2, (h, w, 3)).clip(0, 255)                    # sensor noise on a dark room
    disc = d <= radius
    shade = (1 - 0.45 * (d / radius) ** 2)[..., None]               # aerial image is darker at its edge
    a[disc] = (np.array([200, 95, 45]) * shade + rng.normal(0, 4, (h, w, 3)))[disc]
    for k in range(5):                                              # a few dark curved "vessels"
        ang = rng.uniform(0, 2 * np.pi)
        vessel = disc & (np.abs(np.sin(np.arctan2(yy - cy, xx - cx) - ang) * d) < 4) & (d > 40)
        a[vessel] *= 0.55
    a[(xx - (cx + 0.3 * radius)) ** 2 + (yy - (cy + 0.2 * radius)) ** 2 < 15 ** 2] = (6, 2, 2)   # blot
    a[(xx - (cx - 0.5 * radius)) ** 2 + (yy - (cy - 0.5 * radius)) ** 2 < 12 ** 2] = (250, 240, 200)  # marker
    rim = (np.abs(d - 1.35 * radius) < 2.5) & (np.arctan2(yy - cy, xx - cx) > -0.4)   # partial lens-rim arc
    a[rim] = 170
    for gx, gy in ((cx + 1.2 * radius, cy - 0.9 * radius), (cx - 1.5 * radius, cy + 0.4 * radius)):
        a[(xx - gx) ** 2 + (yy - gy) ** 2 < 9 ** 2] = 255                                # LED glints
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))


def _checks():
    """Returns {check name: passed}. Run by `python rig/crop.py check` and by selftest.py."""
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.dirname(here))
    from preprocess import crop_black_border, eye_mask, pad_to_square

    results = {}
    errors_c, errors_r = [], []
    for seed, (center, radius) in enumerate([((870, 430), 300), ((700, 470), 360), ((960, 450), 250)]):
        frame = synthetic_frame(center=center, radius=radius, seed=seed)
        found = find_circle(frame)
        errors_c.append(math.dist(found["center"], center) / radius)
        errors_r.append(abs(found["radius"] - radius) / radius)
    results["finds the aerial-image circle despite lens rim and glints (centre within 2%, radius within 3%)"] = (
        max(errors_c) < 0.02 and max(errors_r) < 0.03)

    frame = synthetic_frame()
    plain = crop_black_border(frame)
    results["shows the problem: preprocess.py's plain crop on a raw rig frame is far too wide"] = (
        plain.size[0] > 1.3 * 2 * 300)

    found = find_circle(frame)
    cropped = crop_circle(frame, found["center"], found["radius"], margin=0.03)
    a = np.asarray(cropped)
    s = a.shape[0]
    corners_black = all(a[y, x].max() == 0 for y, x in ((0, 0), (0, s - 1), (s - 1, 0), (s - 1, s - 1)))
    # The pale marker was in the disc's upper left; after the 180 degree turn it must be in the lower right.
    q = s // 2
    lower_right = a[q:, q:].astype(int).sum(axis=2) > 600
    upper_left = a[:q, :q].astype(int).sum(axis=2) > 600
    results["crop is square, black outside the circle, turned 180 degrees"] = (
        a.shape[0] == a.shape[1] and corners_black and lower_right.sum() > 100 and upper_left.sum() == 0)

    # Through the normal preprocessing steps the eye must now fill the picture, the same way every time:
    # the dark blot sits near the rim, yet the inside floor keeps it counted as eye.
    size, margin_px = 512, round(512 * 0.02)
    img = pad_to_square(crop_black_border(cropped)).resize((size, size), Image.Resampling.LANCZOS)
    share = eye_mask(img, margin=margin_px).mean()
    expected = math.pi * (size / 2 - margin_px) ** 2 / size ** 2
    results["after preprocess.py's steps the eye fills the picture (tight-mask share as expected)"] = (
        abs(share - expected) < 0.02 and abs(crop_black_border(cropped).size[0] - s) <= 2)

    manual = crop_circle(frame, (870, 430), 300, margin=0.03)
    results["manual circle (--center/--radius) gives about the same crop (size within 2%)"] = (
        abs(manual.size[0] - s) <= 0.02 * s)
    return results


def cmd_check(args):
    results = _checks()
    for name, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not all(results.values()):
        sys.exit(1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calibrate", help="find the circle once, on one frame")
    c.add_argument("--image", required=True, help="one rig frame (PNG from capture.py)")
    c.add_argument("--out", required=True, help="calibration file to write (json); a _preview.png goes next to it")
    c.add_argument("--center", type=float, nargs=2, metavar=("X", "Y"), help="type the circle instead of finding it")
    c.add_argument("--radius", type=float, help="with --center: the circle's radius in pixels")
    c.add_argument("--threshold", type=int, help="grey level for 'bright' (default: Otsu's choice)")
    c.add_argument("--margin", type=float, default=0.03, help="share of the radius dropped at the edge (0.03)")
    c.add_argument("--keep-inverted", action="store_true", help="do not turn the image 180 degrees")
    c.set_defaults(func=cmd_calibrate)
    k = sub.add_parser("crop", help="cut the calibrated circle out of every frame in a folder")
    k.add_argument("--calib", required=True)
    k.add_argument("--src", required=True, help="folder of rig frames")
    k.add_argument("--dst", required=True, help="folder for the cropped PNGs (then run preprocess.py on it)")
    k.add_argument("--overwrite", action="store_true")
    k.set_defaults(func=cmd_crop)
    t = sub.add_parser("check", help="CPU self-check on made-up rig frames")
    t.set_defaults(func=cmd_check)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
