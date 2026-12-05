"""
Made-up camera faults on whole batches, for training a DR model that holds up when photo
quality varies (train.py --quality-mix), and the same faults at FIXED strengths for checking
a finished model (robustness.py).

Why a new file, when data.py has --aug strong (exp17)? Three lessons from exp17:
  1. It changed EVERY training photo (each step with its own chance), and EyePACS validation
     fell by 0.006. Here only a fixed share of each batch gets a fault and the rest stay
     clean, so every batch MIXES clean and faulty photos of the same kind of eyes: the
     network sees, side by side, that a fault does not change the grade.
  2. It ran on the CPU in the image-loading helpers, and loading became the limit (~30% of
     the time waiting for data). These faults run on the GPU, on the batch, after loading.
  3. It imitated cameras in general (gamma, colour jitter). These are the faults that make a
     photo POOR: the same list as quality_check.degrade() (blur, haze with noise, glare, a
     bright rim crescent, a dark shadow from one side, heavy JPEG) plus a low-resolution
     camera, but milder, so lesions mostly stay visible and the grade stays true.

Each fault works on a PREPROCESSED photo (after --enhance, gray 128 around the eye), as the
network sees it, and the background outside the eye is put back, as preprocess.py leaves it.
Everything is hand-written with plain tensor operations, including the JPEG step (8x8 cosine
transform and the standard quantization tables), so it runs on the GPU.

Run `python quality_mix.py` for its CPU checks (also part of selftest.py).
"""

import math

import torch
import torch.nn.functional as F

FAULTS = ("blur", "lowres", "haze", "glare", "crescent", "shadow", "jpeg")

# Fixed strengths for robustness.py: the middle of each training range, so a check is neither
# trivially easy nor beyond what the model was shown. (The glare positions come from each
# photo's own fixed random seed.)
FIXED = {
    "blur": {"sigma": 0.004},                   # x photo size: 2 px at 512 px
    "lowres": {"factor": 0.6},                  # shrink to 60%, stretch back
    "haze": {"contrast": 0.6, "noise": 4.0},
    "glare": {"blobs": 2, "strength": 60.0},
    "crescent": {"width": 0.10, "strength": 70.0},
    "shadow": {"width": 0.15, "keep": 0.6, "dark": 15.0},
    "jpeg": {"quality": 30},
}


# ---------------------------------------------------------------- where the eye is

def eye_geometry(img, tol=6.0):
    """
    img: one photo, 3 x H x W, values 0-255. Returns (mask H x W bool, gray (3,), centre y, centre x,
    radius). The background colour is the median of the 4 corners (after colour jitter it is
    no longer exactly 128). The eye is the pixels away from that colour, with the holes filled:
    the eye is convex, so in every row and every column everything between the first and the
    last eye pixel is eye (a running maximum from both sides finds "between").
    """
    corners = torch.stack([img[:, 0, 0], img[:, 0, -1], img[:, -1, 0], img[:, -1, -1]])
    gray = corners.median(dim=0).values
    raw = ((img - gray[:, None, None]).abs().amax(dim=0) > tol).float()

    def between(m, dim):
        from_start = m.cummax(dim=dim).values
        from_end = m.flip(dim).cummax(dim=dim).values.flip(dim)
        return (from_start > 0) & (from_end > 0)

    mask = between(raw, 1) & between(raw, 0)
    h, w = mask.shape
    if mask.sum() < 10:                          # nothing found: treat the whole photo as eye
        mask = torch.ones_like(mask)
    ys, xs = torch.nonzero(mask, as_tuple=True)
    cy, cx = ys.float().mean().item(), xs.float().mean().item()
    radius = math.sqrt(mask.sum().item() / math.pi)
    return mask, gray, cy, cx, radius


# ---------------------------------------------------------------- the faults

def gaussian_blur(img, sigma):
    """Separable Gaussian blur (rows, then columns), edges padded by reflection."""
    if sigma < 0.3:
        return img
    r = int(math.ceil(3 * sigma))
    t = torch.arange(-r, r + 1, dtype=img.dtype, device=img.device)
    k = torch.exp(-t ** 2 / (2 * sigma ** 2))
    k = k / k.sum()
    x = F.pad(img[None], (r, r, r, r), mode="reflect")
    x = F.conv2d(x, k.view(1, 1, 1, -1).repeat(3, 1, 1, 1), groups=3)
    x = F.conv2d(x, k.view(1, 1, -1, 1).repeat(3, 1, 1, 1), groups=3)
    return x[0]


def low_resolution(img, factor):
    """A cheaper sensor: shrink (averaging neighbours, antialias) and stretch back."""
    h, w = img.shape[1:]
    small = F.interpolate(img[None], size=(max(8, round(h * factor)), max(8, round(w * factor))),
                          mode="bilinear", align_corners=False, antialias=True)
    return F.interpolate(small, size=(h, w), mode="bilinear", align_corners=False)[0]


# The standard JPEG quantization tables (ITU T.81, Annex K): how coarsely each of the 64
# cosine patterns of an 8x8 block is stored. Fine patterns (bottom right) are stored coarsely.
_LUMA = [[16, 11, 10, 16, 24, 40, 51, 61], [12, 12, 14, 19, 26, 58, 60, 55],
         [14, 13, 16, 24, 40, 57, 69, 56], [14, 17, 22, 29, 51, 87, 80, 62],
         [18, 22, 37, 56, 68, 109, 103, 77], [24, 35, 55, 64, 81, 104, 113, 92],
         [49, 64, 78, 87, 103, 121, 120, 101], [72, 92, 95, 98, 112, 100, 103, 99]]
_CHROMA = [[17, 18, 24, 47, 99, 99, 99, 99], [18, 21, 26, 66, 99, 99, 99, 99],
           [24, 26, 56, 99, 99, 99, 99, 99], [47, 66, 99, 99, 99, 99, 99, 99]] + [[99] * 8] * 4


def _dct_matrix(device, dtype):
    """D such that D @ block @ D.T is the 8x8 cosine transform JPEG uses (orthonormal)."""
    k = torch.arange(8, dtype=dtype, device=device)[:, None]
    n = torch.arange(8, dtype=dtype, device=device)[None, :]
    d = torch.cos(math.pi * (2 * n + 1) * k / 16) * math.sqrt(2 / 8)
    d[0] = math.sqrt(1 / 8)
    return d


def jpeg_like(img, quality):
    """
    JPEG compression written out, so it runs on the GPU: RGB -> brightness + two colour channels
    (YCbCr), colour at half resolution (4:2:0), each channel cut into 8x8 blocks, each block
    turned into 64 cosine-pattern weights, each weight rounded to a step from the quality-scaled
    table (this rounding is the loss: blocky 8x8 edges, smeared colour), then everything back.
    Differs from a real JPEG file only in rounding details (checked against Pillow below).
    """
    q = int(min(max(quality, 1), 100))
    scale = 5000 / q if q < 50 else 200 - 2 * q
    r, g, b = img[0], img[1], img[2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = 128 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b
    h, w = y.shape
    d = _dct_matrix(img.device, img.dtype)

    def code(ch, table):
        hh, ww = ch.shape
        ph, pw = (-hh) % 8, (-ww) % 8
        x = F.pad(ch[None, None], (0, pw, 0, ph), mode="replicate")[0, 0]
        nh, nw = x.shape[0] // 8, x.shape[1] // 8
        blocks = x.reshape(nh, 8, nw, 8).permute(0, 2, 1, 3) - 128
        step = ((torch.tensor(table, dtype=img.dtype, device=img.device) * scale + 50) // 100).clamp(1, 255)
        coef = torch.round(d @ blocks @ d.T / step) * step
        back = (d.T @ coef @ d + 128).permute(0, 2, 1, 3).reshape(nh * 8, nw * 8)
        return back[:hh, :ww]

    def half(ch):                                # 4:2:0: colour stored at half size
        small = F.avg_pool2d(ch[None, None], 2, ceil_mode=True)[0, 0]
        small = code(small, _CHROMA)
        return F.interpolate(small[None, None], scale_factor=2, mode="nearest")[0, 0, :h, :w]

    y, cb, cr = code(y, _LUMA), half(cb) - 128, half(cr) - 128
    return torch.stack([y + 1.402 * cr, y - 0.344136 * cb - 0.714136 * cr, y + 1.772 * cb]).clamp(0, 255)


def _polar(geo, h, w, device):
    """Distance from the eye's centre (0 at the centre, 1 at the rim) and angle, per pixel."""
    _, _, cy, cx, radius = geo
    yy = torch.arange(h, device=device, dtype=torch.float32)[:, None]
    xx = torch.arange(w, device=device, dtype=torch.float32)[None, :]
    dist = torch.sqrt((yy - cy) ** 2 + (xx - cx) ** 2) / max(radius, 1.0)
    return yy, xx, dist, torch.atan2(yy - cy, xx - cx)


def apply_fault(img, name, geo, params, rand):
    """
    One fault on one photo (3 x H x W, 0-255). params: the fault's strengths (FIXED or drawn by
    random_params). rand(): a number from 0 to 1, for positions (glare) and noise seeds.
    """
    mask, gray, cy, cx, radius = geo
    h, w = img.shape[1:]
    g = gray[:, None, None]
    if name == "blur":                           # defocus, a cataract
        out = gaussian_blur(img, params["sigma"] * h)
    elif name == "lowres":                       # a lower-resolution camera
        out = low_resolution(img, params["factor"])
    elif name == "haze":                         # a dim or hazy photo after --enhance stretched it
        gen = torch.Generator(device=img.device).manual_seed(int(rand() * 2 ** 31))
        noise = torch.randn(img.shape, generator=gen, device=img.device) * params["noise"]
        out = g + (img - g) * params["contrast"] + noise
    elif name == "glare":                        # reflections from the cornea or lens
        yy, xx, _, _ = _polar(geo, h, w, img.device)
        out = img.clone()
        for _ in range(int(params["blobs"])):
            r0, t0 = math.sqrt(rand()) * radius * 0.9, (rand() * 2 - 1) * math.pi
            by, bx = cy + r0 * math.sin(t0), cx + r0 * math.cos(t0)
            size = (0.08 + 0.17 * rand()) * radius
            blob = torch.exp(-((yy - by) ** 2 + (xx - bx) ** 2) / (2 * size ** 2))
            out = out + params["strength"] * blob[None]
    elif name in ("crescent", "shadow"):         # a bright arc on the rim / a dark side (eyelid, small pupil)
        _, _, dist, angle = _polar(geo, h, w, img.device)
        side = torch.cos(angle - (rand() * 2 - 1) * math.pi).clamp(min=0) ** 2
        band = torch.exp(-((1 - dist.clamp(0, 1)) / params["width"]) ** 2) * side
        if name == "crescent":
            out = img + params["strength"] * band[None]
        else:
            keep = 1 - band[None] * (1 - params["keep"])
            out = g + (img - g) * keep - params["dark"] * band[None]
    elif name == "jpeg":                         # heavy compression, a photo re-saved many times
        out = jpeg_like(img.clamp(0, 255), params["quality"])
    else:
        raise ValueError(f"unknown fault {name!r}")
    out = torch.where(mask[None], out, g.expand_as(out))    # outside the eye: background again
    return out.clamp(0, 255)


def random_params(name, rand):
    """Training strengths: milder than quality_check.degrade() (which must look clearly broken),
    so lesions mostly stay visible and the photo's grade stays true."""
    u = lambda lo, hi: lo + (hi - lo) * rand()                       # noqa: E731
    return {
        "blur": lambda: {"sigma": u(0.002, 0.006)},                  # 1-3 px at 512 px
        "lowres": lambda: {"factor": u(0.4, 0.8)},
        "haze": lambda: {"contrast": u(0.45, 0.8), "noise": u(2, 6)},
        "glare": lambda: {"blobs": 1 + int(rand() * 3), "strength": u(30, 90)},
        "crescent": lambda: {"width": u(0.05, 0.15), "strength": u(40, 100)},
        "shadow": lambda: {"width": u(0.05, 0.25), "keep": u(0.4, 0.8), "dark": u(5, 25)},
        "jpeg": lambda: {"quality": int(u(20, 61))},
    }[name]()


class QualityMix:
    """
    train.py --quality-mix SHARE: in every training batch, round(SHARE x batch size) photos,
    picked at random, each get ONE fault (picked at random, random strength); the others stay
    clean. Works on the normalized batch on the GPU: undo the normalization, add the fault,
    normalize again. The grade is not touched.

    Random numbers come from torch's own generator (seeded by train.py --seed), so a run can
    be repeated. With SHARE 0 nothing is drawn and the batch is returned untouched.
    """

    def __init__(self, share, mean, std):
        self.share = share
        self.mean = torch.tensor(mean, dtype=torch.float32).view(1, 3, 1, 1)
        self.std = torch.tensor(std, dtype=torch.float32).view(1, 3, 1, 1)

    def __call__(self, x):
        n = int(round(self.share * x.size(0)))
        if n <= 0:
            return x
        rand = lambda: torch.rand(1).item()                          # noqa: E731
        pick = torch.randperm(x.size(0))[:n].to(x.device)
        mean, std = self.mean.to(x.device), self.std.to(x.device)
        img = (x[pick].float() * std + mean) * 255
        for j in range(n):
            name = FAULTS[int(torch.randint(len(FAULTS), (1,)).item())]
            img[j] = apply_fault(img[j], name, eye_geometry(img[j]), random_params(name, rand), rand)
        x = x.clone()
        x[pick] = ((img / 255 - mean) / std).to(x.dtype)
        return x


# ---------------------------------------------------------------- CPU checks

def _checks():
    """Run with `python quality_mix.py`; selftest.py runs them too. Returns a list of (name, ok, detail)."""
    import io

    import numpy as np
    from PIL import Image

    out = []
    # A cartoon preprocessed photo: gray 128 background, an eye disc with vessels-like stripes and spots.
    h = w = 128
    yy, xx = np.mgrid[0:h, 0:w]
    disc = (yy - 64) ** 2 + (xx - 64) ** 2 < 56 ** 2
    a = np.full((h, w, 3), 128.0)
    pattern = 128 + 40 * np.sin(xx / 3.0)[..., None] * np.array([1.0, 0.6, 0.3]) + 20 * np.cos(yy / 5.0)[..., None]
    a[disc] = pattern[disc]
    img = torch.tensor(a, dtype=torch.float32).permute(2, 0, 1)

    mask, gray, cy, cx, radius = eye_geometry(img)
    out.append(("eye found: centre and radius", abs(cy - 64) < 1.5 and abs(cx - 64) < 1.5 and abs(radius - 56) < 2,
                f"centre ({cy:.1f}, {cx:.1f}), radius {radius:.1f}"))

    rng = np.random.default_rng(0)
    rand = lambda: float(rng.random())                               # noqa: E731
    bad = []
    for name in FAULTS:
        geo = eye_geometry(img)
        f = apply_fault(img, name, geo, FIXED[name], rand)
        changed = (f - img).abs().mean().item()
        outside = (f[:, ~geo[0]] - 128).abs().max().item()
        if f.shape != img.shape or not torch.isfinite(f).all() or changed < 0.1 or outside > 0.01:
            bad.append(f"{name}: changed {changed:.2f}, outside {outside:.2f}")
    out.append(("every fault changes the eye, leaves the background gray", not bad, "; ".join(bad)))

    # The hand-written JPEG against Pillow's real one, at the same quality.
    u8 = img.round().clamp(0, 255).byte().permute(1, 2, 0).numpy()
    buf = io.BytesIO()
    Image.fromarray(u8).save(buf, format="JPEG", quality=30)
    pil = torch.tensor(np.asarray(Image.open(buf).convert("RGB")), dtype=torch.float32).permute(2, 0, 1)
    mine = jpeg_like(img.round(), 30)
    to_pil, to_orig, mine_loss = (mine - pil).abs().mean().item(), (pil - img).abs().mean().item(), \
        (mine - img).abs().mean().item()
    out.append(("hand-written JPEG matches Pillow's (closer to it than either is to the original)",
                to_pil < 0.6 * to_orig and abs(mine_loss - to_orig) < 0.5 * to_orig,
                f"mean |mine - Pillow| {to_pil:.2f}, Pillow's own loss {to_orig:.2f}, mine {mine_loss:.2f}"))
    out.append(("JPEG at quality 100 is near lossless", (jpeg_like(img.round(), 100) - img.round()).abs().mean().item() < 1.0, ""))

    # The batch version: the share of photos changed, the others bit-identical, the shape kept.
    mean, std = (0.5, 0.5, 0.5), (0.08, 0.08, 0.05)
    norm = (img / 255 - torch.tensor(mean).view(3, 1, 1)) / torch.tensor(std).view(3, 1, 1)
    batch = norm[None].repeat(10, 1, 1, 1)
    torch.manual_seed(0)
    mixed = QualityMix(0.3, mean, std)(batch)
    diff = (mixed - batch).flatten(1).abs().amax(dim=1)
    out.append(("QualityMix 0.3: exactly 3 of 10 photos changed, the rest untouched",
                int((diff > 1e-4).sum()) == 3 and int((diff == 0).sum()) == 7 and mixed.shape == batch.shape,
                f"changed {int((diff > 1e-4).sum())}"))
    out.append(("QualityMix 0: the batch itself comes back", QualityMix(0.0, mean, std)(batch) is batch, ""))
    return out


if __name__ == "__main__":
    failed = 0
    for name, ok, detail in _checks():
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
        failed += not ok
    raise SystemExit(1 if failed else 0)
