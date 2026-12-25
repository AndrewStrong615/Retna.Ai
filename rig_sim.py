"""
Bench-rig simulator: turn an ordinary fundus photo into what the low-cost bench rig would see when it
photographs a matte PRINT of that photo inside a model eye, then preprocess it exactly like every other photo.

Why
---
The rig (see rig/crop.py and the build guide) is: Raspberry Pi Camera Module 3, a cheap double-aspheric 20D
lens, one warm-white LED behind polarizer film, and a matte print of a fundus photo inside a model eye. Every
part of that chain changes the picture in its own way, and none of it is what EyePACS cameras do:

  print        a matte inkjet print cannot show deep black or bright white (the tones are squeezed), colours
               lose some saturation, and the paper adds a fine fibrous texture and ink grain.
  light        one LED lights the field unevenly (brighter on one side), and a warm-white LED with the camera's
               white balance locked gives a warm (orange) colour cast.
  lens         a cheap 20D lens is sharp in the middle and softer towards the edge, darkens the edge
               (vignetting) and splits colours slightly at the edge (lateral chromatic aberration).
  reflections  the polarizer removes most of the LED's reflections off the lens surfaces, but not all: a few
               bright, partly saturated spots (glare) remain, often one near the centre (the axial reflex),
               plus a faint overall haze (veiling glare) that lowers contrast.
  sensor       a small phone-type sensor adds noise (more in bright areas: shot noise).
  crop         rig/crop.py cuts out the calibrated circle of the aerial image; its field of view is not exactly
               the photo's circle, and the calibration can be a little off-centre. (The 180 degree turn that
               crop.py undoes is not simulated: it cancels out.)

The faults are applied to the RAW photo (before preprocessing), in the order light travels, and the result
then goes through preprocess.py's own functions (crop black border, pad, resize, tight mask, --enhance), the
same steps the real rig photos will go through. That matters: --enhance subtracts the local average colour,
which removes most of the colour cast and the slow vignetting but NOT glare spots, edge blur, noise or paper
texture (it even multiplies fine texture by 4). Simulating before preprocessing gets that right without
having to guess what survives.

What this is NOT: a measurement of the real rig. The ranges below are educated guesses for this hardware;
once real rig photos exist, compare their look (and robustness.py-style readouts) with these and adjust.

Usage
-----
  python rig_sim.py make --src <raw photo folders...> --dst <out folder> --variants 3 --seed 0
        writes <name>__r<k>.jpg for k = 0..variants-1 (512 px, enhance, tight mask), plus rig_sim.json
  python rig_sim.py make --src ... --dst ... --variants 1 --strength typical --seed 1000
        fixed-strength versions for checking a model (strength: mild / typical / harsh / random)
  python rig_sim.py frames --src <raw folders...> --names key.csv --dst <out folder> --strength typical --seed 1000
        full-size pretend CAMERA FRAMES (4608x2592, the disc turned 180 degrees, lens rim and LED glints around it)
        for the Pi's own chain: rig/crop.py calibrate, rig/pi_screen.py setup/screen and capture.py --fake
  python rig_sim.py preview --image photo.jpg --out preview.png      raw -> rig, side by side
  python rig_sim.py check                                             CPU self-check (also in selftest.py)

Hand-written with numpy + Pillow only, like preprocess.py.
"""

import argparse
import json
import math
import os
import sys
from multiprocessing import Pool

import numpy as np
from PIL import Image

import fast_retina  # Alejandro's C++ for _blur(), numpy when not built
from preprocess import crop_black_border, eye_mask, enhance, pad_to_square

SIM_VERSION = 1
WORK = 1024             # the rig is simulated at 1024 px (finer than 512, so grain and blur are realistic)
EXTENSIONS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")

# Ranges per strength. "random" draws each knob from the full mild..harsh range (training); the fixed
# strengths use the middle of their own band, with only positions/noise random (checking a model).
# Each entry: (mild, harsh). "typical" is the midpoint.
RANGES = {
    "black":      (0.04, 0.12),   # darkest tone the print can show, as a share of white (matte ink)
    "white":      (0.95, 0.82),   # brightest tone (paper white seen through the optics)
    "desat":      (0.05, 0.30),   # share of colour lost in printing (mixed towards grey)
    "texture":    (0.008, 0.035), # paper fibre texture, multiplicative, relative amplitude
    "grain":      (1.0, 4.0),     # ink grain, grey levels (additive, per pixel at print scale)
    "warm_r":     (1.05, 1.30),   # red gain from the warm LED with locked white balance
    "warm_b":     (0.92, 0.65),   # blue gain
    "uneven":     (0.05, 0.30),   # brightness slope across the field from a single LED
    "vignette":   (0.15, 0.55),   # light lost at the edge of the field (1 - v * r^2)
    "blur_mid":   (0.4, 1.2),     # lens blur at the centre, px at 512 px
    "blur_edge":  (1.0, 3.5),     # extra blur at the edge of the field, px at 512 px
    "chroma":     (0.001, 0.006), # lateral chromatic aberration: red/blue image scale difference
    "glare_n":    (1, 3),         # number of residual reflection spots
    "glare_peak": (50.0, 170.0),  # their brightness (grey levels added at the peak; clipped = saturated)
    "glare_size": (0.02, 0.07),   # their radius, share of the field radius
    "veil":       (3.0, 25.0),    # veiling glare: flat haze added everywhere, grey levels
    "noise":      (0.4, 1.8),     # sensor shot noise (sigma = sqrt(noise * level))
    "fov":        (1.00, 0.86),   # field of view of the aerial image / the photo's eye circle radius
    "offset":     (0.00, 0.03),   # crop calibration error, share of the radius
}
STRENGTHS = ("mild", "typical", "harsh", "random")


def draw_params(rng, strength="random"):
    """Pick one value per knob. 'random' = anywhere in the range (training)."""
    p = {}
    for k, (lo, hi) in RANGES.items():
        if strength == "random":
            t = rng.uniform(0, 1)
        else:
            centre = {"mild": 0.15, "typical": 0.5, "harsh": 0.85}[strength]
            t = float(np.clip(centre + rng.uniform(-0.1, 0.1), 0, 1))   # a little spread around the band
        v = lo + t * (hi - lo)
        p[k] = int(round(v)) if k == "glare_n" else float(v)
    return p


# ---------------------------------------------------------------------------------------------- helpers

def _blur(a, sigma):
    """
    Gaussian blur of a float H x W x C array, hand-written: a 1-D Gaussian kernel run along the rows, then
    along the columns (a 2-D Gaussian splits into two 1-D passes). Edges padded by reflection. Kept in float,
    so nothing is rounded between the simulation steps.
    """
    if sigma < 0.25:
        return a
    half = max(1, int(math.ceil(3 * sigma)))
    x = np.arange(-half, half + 1, dtype=np.float32)
    k = np.exp(-x ** 2 / (2 * sigma ** 2))
    k /= k.sum()
    fast = fast_retina.blur(a, k)                     # src/retinafast.cpp when it is built; else the numpy below
    if fast is not None:
        return fast
    out = a
    for axis in (0, 1):
        pad = [(0, 0)] * out.ndim
        pad[axis] = (half, half)
        p = np.pad(out, pad, mode="reflect")
        acc = np.zeros_like(out)
        n = out.shape[axis]
        for i, w in enumerate(k):                      # sum of shifted copies, each times its kernel weight
            acc += w * (p[i:i + n] if axis == 0 else p[:, i:i + n])
        out = acc
    return out


def _scale_channel(ch, factor, cy, cx):
    """Magnify one channel by `factor` about (cy, cx) (bilinear), for lateral chromatic aberration."""
    img = Image.fromarray(ch.astype(np.float32), mode="F")
    # Pillow's affine transform maps OUTPUT pixel (x, y) to INPUT (a*x + b*y + c, d*x + e*y + f).
    inv = 1.0 / factor
    data = (inv, 0, cx - inv * cx, 0, inv, cy - inv * cy)
    return np.asarray(img.transform(img.size, Image.Transform.AFFINE, data, resample=Image.Resampling.BILINEAR))


# ---------------------------------------------------------------------------------------------- the rig

def simulate(img, rng, strength="random", params=None):
    """
    img: a RAW fundus photo (PIL RGB, any size, black around the eye as cameras save it).
    Returns (rig photo as PIL RGB, the parameters used): square, the field-of-view circle with black outside,
    like rig/crop.py's output. Feed it to preprocess_like_training() next.
    """
    p = params if params is not None else draw_params(rng, strength)
    img = pad_to_square(crop_black_border(img)).resize((WORK, WORK), Image.Resampling.LANCZOS)
    a = np.asarray(img, dtype=np.float32)
    n = WORK
    c0 = (n - 1) / 2
    yy, xx = np.mgrid[:n, :n].astype(np.float32)
    # The eye circle of the source photo, from its non-black pixels (same test as preprocess.py).
    inside_src = eye_mask(img, margin=0)
    r_eye = math.sqrt(max(inside_src.sum(), 1) / math.pi)
    r = np.hypot(yy - c0, xx - c0) / r_eye            # 0 at the centre, 1 at the photo's eye edge
    px = n / 512                                       # blur/noise sizes are given at 512 px

    # 1. The print. Tones squeezed between ink black and paper white, a little colour lost. Outside the
    #    photo's eye circle the print is plain ink black (not camera black), as a printed photo would be.
    lum = a.mean(axis=2, keepdims=True)
    a = a + p["desat"] * (lum - a)
    a = 255 * (p["black"] + (p["white"] - p["black"]) * a / 255)
    # Paper fibres: smooth random field (blurred noise) that scales brightness by a few percent.
    fib = _blur(rng.standard_normal((n, n, 1)).repeat(3, axis=2).astype(np.float32), 1.5 * px)
    fib /= fib.std() + 1e-6
    a = a * (1 + p["texture"] * fib)
    a = a + p["grain"] * rng.standard_normal(a.shape).astype(np.float32)        # ink grain, per pixel

    # 2. The light: one LED (uneven, warm) and the lens's vignetting.
    theta = rng.uniform(0, 2 * math.pi)
    slope = 1 + p["uneven"] * ((xx - c0) * math.cos(theta) + (yy - c0) * math.sin(theta)) / r_eye
    vign = np.clip(1 - p["vignette"] * np.minimum(r, 1.3) ** 2, 0.05, 1)
    light = (slope * vign)[..., None]
    gains = np.array([p["warm_r"], 1.0, p["warm_b"]], dtype=np.float32)
    a = a * light * gains * rng.uniform(0.85, 1.1)                               # plus an exposure error

    # 3. The cheap lens: sharp centre, softer edge (blend between two blur levels by radius), colour fringes.
    sharp = _blur(a, p["blur_mid"] * px)
    soft = _blur(a, (p["blur_mid"] + p["blur_edge"]) * px)
    w = np.clip(r, 0, 1)[..., None] ** 2
    a = (1 - w) * sharp + w * soft
    a[..., 0] = _scale_channel(a[..., 0], 1 + p["chroma"], c0, c0)
    a[..., 2] = _scale_channel(a[..., 2], 1 - p["chroma"], c0, c0)

    # 4. Reflections the polarizer did not remove: a few bright spots (one often near the centre), warm-
    #    white like the LED, plus a flat haze. They are added light, so they wash out what is under them.
    for i in range(p["glare_n"]):
        if i == 0 and rng.uniform() < 0.6:
            gr, gt = rng.uniform(0, 0.15), rng.uniform(0, 2 * math.pi)          # axial reflex
        else:
            gr, gt = rng.uniform(0.1, 0.75), rng.uniform(0, 2 * math.pi)
        gy, gx = c0 + gr * r_eye * math.sin(gt), c0 + gr * r_eye * math.cos(gt)
        size = p["glare_size"] * r_eye * rng.uniform(0.6, 1.4)
        peak = p["glare_peak"] * rng.uniform(0.6, 1.2)
        blob = np.exp(-((yy - gy) ** 2 + (xx - gx) ** 2) / (2 * size ** 2))
        a = a + (peak * blob)[..., None] * np.array([1.0, 0.95, 0.85], dtype=np.float32)
    a = a + p["veil"] * np.array([1.0, 0.95, 0.85], dtype=np.float32)

    # 5. The sensor: shot noise grows with brightness, plus a little read noise; saved as 8-bit.
    a = np.clip(a, 0, 255)
    a = a + np.sqrt(p["noise"] * a + 1.0) * rng.standard_normal(a.shape).astype(np.float32)
    a = np.clip(a, 0, 255)

    # 6. rig/crop.py: the calibrated field-of-view circle, black outside, maybe slightly off-centre.
    off = p["offset"] * r_eye
    ot = rng.uniform(0, 2 * math.pi)
    fy, fx = c0 + off * math.sin(ot), c0 + off * math.cos(ot)
    fov_r = p["fov"] * r_eye
    outside = (yy - fy) ** 2 + (xx - fx) ** 2 > fov_r ** 2
    a[outside] = 0
    # crop.py lifts near-black pixels inside the circle to a floor of 13, so preprocess.py sees the full circle.
    a[~outside] = np.maximum(a[~outside], 13)
    return Image.fromarray(a.astype(np.uint8)), p


def preprocess_like_training(img, size=512, mask_margin=0.02):
    """preprocess.py's steps for --size 512 --enhance --tight-mask (same functions, same order)."""
    img = pad_to_square(crop_black_border(img))
    img = img.resize((size, size), Image.Resampling.LANCZOS)
    mask = eye_mask(img, margin=round(size * mask_margin))
    return enhance(img, mask)


# ---------------------------------------------------------------------------------------------- make

def _job(job):
    src, dst_paths, seeds, strength, size = job
    try:
        raw = Image.open(src).convert("RGB")
        made = []
        for dst, seed in zip(dst_paths, seeds):
            rng = np.random.default_rng(seed)
            rig, p = simulate(raw, rng, strength)
            preprocess_like_training(rig, size).save(dst, quality=95)    # same JPEG quality as preprocess.py
            made.append({"file": os.path.basename(dst), "seed": seed, **p})
        return made, None
    except Exception as e:                                   # a corrupt photo: report, carry on
        return [], f"{src}: {e}"


def list_photos(folders):
    """name -> path for every photo in the folders (name = file name without extension), refusing duplicates."""
    found = {}
    for folder in folders:
        for f in sorted(os.listdir(folder)):
            stem, ext = os.path.splitext(f)
            if ext.lower() in EXTENSIONS:
                if stem in found:
                    raise SystemExit(f"Duplicate photo name {stem} in {folder} and {os.path.dirname(found[stem])}.")
                found[stem] = os.path.join(folder, f)
    return found


def make_cmd(args):
    os.makedirs(args.dst, exist_ok=True)
    info_path = os.path.join(args.dst, "rig_sim.json")
    if os.path.exists(info_path) and not args.overwrite:
        raise SystemExit(f"{args.dst} already holds rig photos (rig_sim.json); use another --dst or --overwrite.")
    photos = list_photos(args.src)
    if args.names:
        import pandas as pd
        wanted = set(pd.read_csv(args.names, dtype={"image": str})["image"])
        missing = wanted - set(photos)
        if missing:
            print(f"  {len(missing)} names in {args.names} have no photo (e.g. {sorted(missing)[:3]}); skipped.")
        photos = {k: v for k, v in photos.items() if k in wanted}
    jobs = []
    for i, (name, path) in enumerate(sorted(photos.items())):
        # One seed per photo and variant, from --seed: the same command always makes the same photos.
        seeds = [args.seed * 1_000_003 + i * 101 + k for k in range(args.variants)]
        dsts = [os.path.join(args.dst, f"{name}__r{k}.jpg") for k in range(args.variants)]
        jobs.append((path, dsts, seeds, args.strength, args.size))
    print(f"Simulating the rig on {len(jobs)} photos x {args.variants} variant(s), strength {args.strength} ...")
    rows, failed = [], []
    with Pool(args.workers) as pool:
        for k, (made, err) in enumerate(pool.imap_unordered(_job, jobs, chunksize=4), 1):
            rows += made
            if err:
                failed.append(err)
            if k % 200 == 0:
                print(f"  {k}/{len(jobs)}")
    import pandas as pd
    pd.DataFrame(rows).sort_values("file").to_csv(os.path.join(args.dst, "rig_params.csv"), index=False)
    with open(info_path, "w") as f:
        json.dump({"sim_version": SIM_VERSION, "strength": args.strength, "variants": args.variants,
                   "seed": args.seed, "n_photos": len(jobs), "n_failed": len(failed), "failed": failed[:50],
                   "src": [os.path.abspath(s) for s in args.src], "ranges": RANGES,
                   # the same keys as preprocess.json, so checks that compare preprocessing still work
                   "preprocess": {"size": args.size, "enhance": True, "tight_mask": True, "mask_margin": 0.02}},
                  f, indent=2)
    print(f"Done: {len(rows)} rig photos in {args.dst} ({len(failed)} photos failed).")


# ---------------------------------------------------------------------------------------------- frames

FRAME_SIZE = (4608, 2592)   # Camera Module 3 full sensor, as rig/capture.py shoots (capture.FULL_SIZE)


def to_frame(rig, rng, size=FRAME_SIZE, radius=620, center=None):
    """
    simulate()'s rig photo (square, black outside its field-of-view circle) -> a full camera frame as the Pi saves
    it, for testing the Pi's OWN chain (rig/crop.py -> preprocess.py -> model) instead of rig_sim's shortcut:

      - the aerial-image disc always at the same place and size (the rig does not move between prints), so ONE
        `rig/crop.py calibrate` fits every frame, as at the real rig;
      - turned 180 degrees: the indirect image is upside down, and crop.py turns it back;
      - a dark, slightly noisy room around it, a thin partial arc of lens rim and two LED glints: the things
        crop.py's calibration must ignore (preprocess.py's plain crop would count them as eye).

    The disc is found from the photo itself (pixels above 0: simulate() lifts everything inside the field of view
    to >= 13), so its centre and radius in the frame do not depend on the photo's shape or the crop offset.
    """
    w, h = size
    cx, cy = center if center is not None else (w // 2 + 37, h // 2 + 21)     # a little off the sensor centre
    a = np.asarray(rig)
    inside = a.max(axis=2) > 0
    ys, xs = np.nonzero(inside)
    my, mx = ys.mean(), xs.mean()
    r = math.sqrt(inside.sum() / math.pi)
    disc = rig.crop((round(mx - r), round(my - r), round(mx + r), round(my + r)))   # PIL pads with black
    disc = disc.resize((2 * radius, 2 * radius), Image.Resampling.LANCZOS).rotate(180)
    d = np.asarray(disc, dtype=np.float32)
    yy, xx = np.mgrid[:2 * radius, :2 * radius].astype(np.float32)
    d[np.hypot(yy - radius + 0.5, xx - radius + 0.5) > radius] = 0                 # crisp edge after resizing

    # The room: sensor noise on black (low, so the JPEG stays small), then the disc pasted in.
    frame = np.clip(rng.normal(3.0, 0.6, (h, w, 3)), 0, 255).astype(np.float32)
    y0, x0 = cy - radius, cx - radius
    sub = frame[y0:y0 + 2 * radius, x0:x0 + 2 * radius]
    frame[y0:y0 + 2 * radius, x0:x0 + 2 * radius] = np.where(d > 0, d, sub)

    # Lens rim: a thin arc ~1.35 radii out, over part of the circle, plus two small LED glints outside the disc.
    # Worked out on a box around the disc only (the full frame is 12 million pixels).
    pad = int(1.7 * radius)
    by0, bx0 = max(cy - pad, 0), max(cx - pad, 0)
    by1, bx1 = min(cy + pad, h), min(cx + pad, w)
    gy, gx = np.mgrid[by0:by1, bx0:bx1].astype(np.float32)
    dist = np.hypot(gy - cy, gx - cx)
    ang = np.arctan2(gy - cy, gx - cx)
    start = rng.uniform(-math.pi, math.pi)
    rim = (np.abs(dist - 1.35 * radius) < 3) & (np.mod(ang - start, 2 * math.pi) < rng.uniform(2.0, 4.0))
    box = frame[by0:by1, bx0:bx1]
    box[rim] = rng.uniform(110, 170)
    for _ in range(2):
        t, rr = rng.uniform(-math.pi, math.pi), rng.uniform(1.15, 1.6) * radius
        gyc, gxc = cy + rr * math.sin(t), cx + rr * math.cos(t)
        box[np.hypot(gy - gyc, gx - gxc) < rng.uniform(6, 12)] = 255
    return Image.fromarray(np.clip(frame, 0, 255).astype(np.uint8))


def _frame_job(job):
    src, dst, seed, strength, size, radius, quality = job
    try:
        rng = np.random.default_rng(seed)
        rig, p = simulate(Image.open(src).convert("RGB"), rng, strength)
        frame = to_frame(rig, rng, size, radius)
        if dst.lower().endswith(".png"):
            frame.save(dst)
        else:
            frame.save(dst, quality=quality)
        return {"file": os.path.basename(dst), "seed": seed, **p}, None
    except Exception as e:
        return None, f"{src}: {e}"


def frames_cmd(args):
    """Pretend camera frames from RAW photos, named <frame>.<ext> from the key CSV (columns image [, frame])."""
    import pandas as pd
    os.makedirs(args.dst, exist_ok=True)
    info_path = os.path.join(args.dst, "frames.json")
    if os.path.exists(info_path) and not args.overwrite:
        raise SystemExit(f"{args.dst} already holds frames (frames.json); use another --dst or --overwrite.")
    photos = list_photos(args.src)
    key = pd.read_csv(args.names, dtype=str)
    if "frame" not in key:
        key["frame"] = key["image"] + "_1"          # pi_screen.py reads the print id as the part before "_<n>"
    missing = sorted(set(key["image"]) - set(photos))
    if missing:
        raise SystemExit(f"{len(missing)} names in {args.names} have no photo (e.g. {missing[:3]}).")
    if key["frame"].duplicated().any():
        raise SystemExit("The key's frame names must be unique.")
    jobs = [(photos[im], os.path.join(args.dst, f"{fr}.{args.format}"), args.seed * 1_000_003 + i * 101,
             args.strength, tuple(args.frame_size), args.radius, args.quality)
            for i, (im, fr) in enumerate(zip(key["image"], key["frame"]))]
    print(f"Making {len(jobs)} camera frames ({args.frame_size[0]}x{args.frame_size[1]}, disc radius {args.radius} px, "
          f"rig strength {args.strength}) ...")
    rows, failed = [], []
    with Pool(args.workers) as pool:
        for k, (row, err) in enumerate(pool.imap(_frame_job, jobs, chunksize=2), 1):
            if err:
                failed.append(err)
            else:
                rows.append(row)
            if k % 50 == 0 or k == len(jobs):
                print(f"  {k}/{len(jobs)}", flush=True)
    pd.DataFrame(rows).to_csv(os.path.join(args.dst, "rig_params.csv"), index=False)
    with open(info_path, "w") as f:
        json.dump({"sim_version": SIM_VERSION, "strength": args.strength, "seed": args.seed, "n_frames": len(rows),
                   "n_failed": len(failed), "failed": failed[:50], "frame_size": list(args.frame_size),
                   "radius": args.radius, "format": args.format, "src": [os.path.abspath(s) for s in args.src],
                   "names": os.path.abspath(args.names), "ranges": RANGES}, f, indent=2)
    print(f"Done: {len(rows)} frames in {args.dst} ({len(failed)} failed).")


def preview_cmd(args):
    raw = Image.open(args.image).convert("RGB")
    rng = np.random.default_rng(args.seed)
    tiles = [preprocess_like_training(raw)]
    labels = ["clean (preprocessed)"]
    for s in ("mild", "typical", "harsh"):
        rig, _ = simulate(raw, rng, s)
        tiles += [rig.resize((512, 512)), preprocess_like_training(rig)]
        labels += [f"rig {s}: camera", f"rig {s}: preprocessed"]
    sheet = Image.new("RGB", (512 * 4, 512 * 2), (0, 0, 0))
    sheet.paste(pad_to_square(crop_black_border(raw)).resize((512, 512)), (0, 0))
    sheet.paste(tiles[0], (0, 512))
    for j in range(3):
        sheet.paste(tiles[1 + 2 * j], (512 * (j + 1), 0))
        sheet.paste(tiles[2 + 2 * j], (512 * (j + 1), 512))
    sheet.save(args.out)
    print(f"Wrote {args.out}: top = raw photo, then the rig camera (mild, typical, harsh); bottom = preprocessed.")


# ---------------------------------------------------------------------------------------------- checks

def _cartoon_eye(n=800, seed=0):
    """A made-up fundus photo: orange disc on black, a bright optic disc, dark vessels, red dots."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:n, :n]
    c = n / 2
    r = np.hypot(yy - c, xx - c)
    a = np.zeros((n, n, 3), np.float32)
    inside = r < 0.45 * n
    a[inside] = (190, 90, 40)
    a[np.hypot(yy - c, xx - 0.7 * n) < 0.06 * n] = (250, 220, 150)              # optic disc
    for k in range(8):                                                           # vessels: dark lines
        t = k * math.pi / 4
        d = np.abs((yy - c) * math.cos(t) - (xx - 0.7 * n) * math.sin(t))
        a[(d < 3) & inside] *= 0.6
    for _ in range(20):                                                          # small red dots
        y, x = rng.uniform(0.3 * n, 0.7 * n, 2)
        a[np.hypot(yy - y, xx - x) < 4] = (120, 20, 10)
    return Image.fromarray(a.astype(np.uint8))


def checks():
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"  [{'ok' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    raw = _cartoon_eye()
    rng = np.random.default_rng(0)
    clean = np.asarray(preprocess_like_training(raw), dtype=np.float32)
    rig, p = simulate(raw, rng, "typical")
    rig_a = np.asarray(rig, dtype=np.float32)
    out = np.asarray(preprocess_like_training(rig), dtype=np.float32)
    check("rig photo is square, 8-bit, black outside the field of view", rig.size == (WORK, WORK)
          and rig_a[0, 0].max() == 0 and rig_a[WORK // 2, WORK // 2].min() >= 13)
    grey = Image.fromarray(np.where(np.asarray(raw) > 0, 128, 0).astype(np.uint8))   # same disc, plain grey
    g = np.asarray(simulate(grey, np.random.default_rng(0), "typical")[0], dtype=np.float32)
    centre = g[WORK // 2 - 50:WORK // 2 + 50, WORK // 2 - 50:WORK // 2 + 50]
    check("warm cast: a grey eye comes out redder than blue", centre[..., 0].mean() > centre[..., 2].mean() + 5)
    check("preprocessed rig photo has the training format (512 px, grey 128 outside)",
          out.shape == (512, 512, 3) and np.abs(out[0, 0] - 128).max() < 1)
    # Same eye: with the field of view and crop exactly on the photo's circle (no zoom), the preprocessed rig
    # photo must still line up with the clean one.
    p0 = dict(p, fov=1.0, offset=0.0)
    aligned = np.asarray(preprocess_like_training(simulate(raw, np.random.default_rng(0), params=p0)[0]), np.float32)
    corr = np.corrcoef(clean[..., 1].ravel(), aligned[..., 1].ravel())[0, 1]
    check(f"still the same eye: correlation with the clean preprocessed photo {corr:.2f} > 0.3", corr > 0.3)
    check("but changed: mean absolute difference > 2 grey levels", np.abs(clean - out).mean() > 2)
    # Deterministic: same seed, same photo.
    again, _ = simulate(raw, np.random.default_rng(0), "typical")
    check("same seed -> identical rig photo", np.array_equal(np.asarray(again), rig_a))
    # Strengths are ordered: harsh changes the preprocessed photo more than mild (average of 3 seeds).
    diffs = {}
    for s in ("mild", "harsh"):
        d = []
        for seed in range(3):
            o = np.asarray(preprocess_like_training(simulate(raw, np.random.default_rng(seed), s)[0]), np.float32)
            d.append(np.abs(clean - o).mean())
        diffs[s] = float(np.mean(d))
    check(f"harsh changes more than mild ({diffs['harsh']:.1f} vs {diffs['mild']:.1f} grey levels)",
          diffs["harsh"] > diffs["mild"])
    rs = draw_params(np.random.default_rng(1), "random")
    check("random parameters stay inside their ranges",
          all(min(lo, hi) - 1e-9 <= rs[k] <= max(lo, hi) + 1e-9 for k, (lo, hi) in RANGES.items()))
    # frames: the disc lands where asked, turned 180 degrees, and rig/crop.py's calibration finds it.
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "rig"))
    from crop import find_circle
    fr = to_frame(rig, np.random.default_rng(0), size=(1600, 900), radius=250, center=(820, 440))
    found = find_circle(fr)
    fa = np.asarray(fr, dtype=np.float32)
    check(f"frames: crop.py finds the disc (centre {found['center'][0]:.0f},{found['center'][1]:.0f}, radius "
          f"{found['radius']:.0f}; asked 820,440 r 250)", math.dist(found["center"], (820, 440)) < 8
          and abs(found["radius"] - 250) < 12 and fr.size == (1600, 900) and fa[5, 5].max() < 20)
    print("rig_sim checks:", "all passed" if ok else "SOME FAILED")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make", help="simulate the rig on a folder of RAW photos, then preprocess")
    m.add_argument("--src", nargs="+", required=True, help="folder(s) of RAW fundus photos (not preprocessed)")
    m.add_argument("--dst", required=True)
    m.add_argument("--names", default=None, help="optional CSV with an 'image' column: only these photos")
    m.add_argument("--variants", type=int, default=1, help="rig versions per photo (different random draws)")
    m.add_argument("--strength", choices=STRENGTHS, default="random")
    m.add_argument("--seed", type=int, default=0)
    m.add_argument("--size", type=int, default=512)
    m.add_argument("--workers", type=int, default=os.cpu_count())
    m.add_argument("--overwrite", action="store_true")
    fr = sub.add_parser("frames", help="full-size pretend camera frames for the Pi's own chain (crop.py, pi_screen.py)")
    fr.add_argument("--src", nargs="+", required=True, help="folder(s) of RAW fundus photos (not preprocessed)")
    fr.add_argument("--names", required=True, help="CSV with column 'image' (photo name without extension) and "
                    "optionally 'frame' (output name, e.g. S001_1; default <image>_1)")
    fr.add_argument("--dst", required=True)
    fr.add_argument("--strength", choices=STRENGTHS, default="typical")
    fr.add_argument("--seed", type=int, default=1000)
    fr.add_argument("--frame-size", type=int, nargs=2, default=list(FRAME_SIZE), metavar=("W", "H"))
    fr.add_argument("--radius", type=int, default=620, help="disc radius in the frame, px")
    fr.add_argument("--format", choices=["jpg", "png"], default="jpg", help="jpg keeps downloads small")
    fr.add_argument("--quality", type=int, default=92, help="JPEG quality")
    fr.add_argument("--workers", type=int, default=os.cpu_count())
    fr.add_argument("--overwrite", action="store_true")
    v = sub.add_parser("preview", help="one photo: raw, rig camera and preprocessed, at 3 strengths")
    v.add_argument("--image", required=True)
    v.add_argument("--out", required=True)
    v.add_argument("--seed", type=int, default=0)
    sub.add_parser("check", help="CPU self-check")
    args = ap.parse_args()
    if args.cmd == "make":
        make_cmd(args)
    elif args.cmd == "frames":
        frames_cmd(args)
    elif args.cmd == "preview":
        preview_cmd(args)
    else:
        sys.exit(0 if checks() else 1)


if __name__ == "__main__":
    main()
