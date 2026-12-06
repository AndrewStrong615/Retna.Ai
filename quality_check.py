"""
"Is this a photo the model knows how to read?" The quality gate that runs BEFORE a DR score
is trusted.

Today every photo gets a DR score, even a blurry one, a photo of the wrong thing, or a
camera the model never saw. This gate (version 2, 2026-12-02) answers "cannot read" for a
photo when ANY of three independent checks fails. No grade of the checked photos is read.

  1. Picture checks (gross failures), measured on the preprocessed photo (preprocess.py makes
     the background outside the eye flat: gray 128 with --enhance, black without):
       - eye_area: share of the square covered by the eye (not background colour). A failed
         eye detection, a cropped or a non-fundus photo gives an unusual value;
       - detail: average distance from the background colour inside the eye. With --enhance
         this is the local contrast left after removing the smooth colour, so a blurred, dark
         or washed-out photo has little of it.
     Limits: the --picture-quantile (default 0.5%) tails of the run's VALIDATION photos. Kept
     loose on purpose: on SUSTech-SYSU these two measures track DISEASE (sick photos are
     smaller and softer; AUC 0.25-0.30 for "sick"), which is how the 2026-11-26 pilot's gate
     ended up sending 30 sick and 13 healthy photos to "cannot read". They are only for photos
     that are broken, not for grading quality.

  2. A learned quality score ("probe"): a ridge logistic regression (screening.fit_logistic) on
     the 512 numbers the trained network computes just before its last layer, plus the two
     picture measures (--probe-inputs, default features+pictures). Two ways to fit it:
       - with human quality labels: EyeQ (Fu et al. 2019; 28,792 EyePACS photos graded Good /
         Usable / Reject). EyeQ's photos ARE EyePACS photos, so the rules of the project apply:
         the probe learns "Reject" vs the rest on photos of the run's TRAINING patients (the
         training split and the extra labeled photos), its limit is set on photos of the run's
         VALIDATION patients, and photos of TEST patients are refused (counted, never opened);
       - without labels (--degrade): every training photo is shown twice, as it is and with a
         made-up camera fault (degrade(): blur, haze with noise, glare blobs, a bright or dark
         rim crescent, heavy JPEG), and the probe learns to tell them apart. Its limit is set
         on the clean validation photos.
     Limit (--probe-limit-on all, the default since PREREG amendment 5, 2026-12-06): the photo is
     flagged when its score is above all but --probe-quantile (5%) of ALL the validation-patient
     EyeQ photos (Good, Usable and Reject together; every clean photo with --degrade), so the
     worst 5% of normal EyePACS photos are flagged. The old rule (--probe-limit-on good) took 5%
     of the GOOD photos only; on exp15 that limit sat so low that it also flagged 54% of Usable and
     96% of Reject photos, 30% of all validation photos, so a clinic's set-up placed it at 30% too
     ("cannot read" for 3 photos in 10). Yet exp15 reads those photos well: on EyePACS validation
     its DR AUC is 0.93 on Usable + Reject photos and 0.90 on the worst 5% by this score, so a 30%
     gate sends readable photos away. The worst 5% are a quarter of the Reject photos and no Good
     or Usable one (validation numbers in CLAUDE.md, "Quality gate: amendment 5").
     Also stored: probe_flag_share, the share of ALL those validation photos beyond the limit.
     A clinic can use it instead of the fixed limit (screen.py --gate-limits site): its limit
     is then placed on its own set-up photos so that the same share of them is flagged. Why:
     on a CPU stand-in (CLAUDE.md, "Quality gate v2") the fixed limit, set on the training
     cameras, flagged about 30% of a new camera's GOOD photos; a new camera shifts the quality score
     just as it shifts the DR score. The site limit assumes the clinic's share of poor photos
     is about EyePACS's, the same kind of assumption AdaBN makes.

  3. "Unfamiliar photo": how far the photo's 512 numbers land from the training photos'
     (Mahalanobis distance; Lee et al. 2018). Version 1 measured the distance to ONE cloud
     centred on the average training photo; most training photos are healthy, so a photo full
     of lesions landed far out and was called unusual. Now the cloud has one centre for
     non-referable and one for referable training photos (the TRAINING grades are used; that
     is training data), with one shared spread, and a photo's distance is to the NEAREST
     centre (screening.fit_class_clouds). Limit: the --quantile (1%) tail of validation photos
     (class_distance_flag_share stored as for the probe; the same site option applies). On the
     stand-in this distance did NOT follow human quality labels (AUC 0.47), and version 1 flagged
     11-26% of a new camera's photos with it at a fixed limit: it is a "not a photo I know" check
     (noise, blank frames, other kinds of pictures), not a quality grade.
     The old single-cloud distance is still written (feature_distance) for comparison.

So by construction a few percent of normal EyePACS validation photos are flagged (up to
0.5 + 0.5 + 5 + 1 %); the question is how many unreadable photos are, and whether sick photos
are flagged no more often than healthy ones. gate_study.py measures exactly that on a clinic
with human quality labels (DeepDRiD's open part).

Usage:
  python quality_check.py fit --run runs\\exp15 --images %USERPROFILE%\\retina-data\\processed_512_enhanced_tight
         --eyeq-labels Label_EyeQ_train.csv Label_EyeQ_test.csv
         --eyeq-images %USERPROFILE%\\retina-data\\processed_512_enhanced_tight %USERPROFILE%\\retina-data\\processed_512_enhanced_tight_unlabeled
     (or --degrade instead of the two --eyeq flags; writes runs\\exp15\\quality_ref.pt)
  python quality_check.py check --run runs\\exp15 --images <preprocessed folder> --out quality.csv

Features come from the UNADAPTED run. At a new clinic, screen.py decides which model's
features to feed in (see its docstring); fit and check here always use the run as trained.
"""

import argparse
import os

import numpy as np
import pandas as pd
import torch
from PIL import Image, ImageFilter
from torch.utils.data import DataLoader, Dataset

from data import make_transforms
from model import build_model
from screening import class_distance, fit_class_clouds, fit_logistic, logistic_logit

SHRINK = 0.1           # how far the covariance is pulled toward a sphere (0 = not at all)
REFERABLE_FROM = 2     # grade >= 2 = referable (the same rule as everywhere in the project)
EYEQ_REJECT = 2        # EyeQ quality: 0 Good, 1 Usable, 2 Reject
EYEQ_GOOD = 0


# ---------------------------------------------------------------- made-up camera faults

def eye_mask(a, tol=6):
    """Where the eye is, on a preprocessed photo (array HxWx3): pixels away from the background
    colour. After --enhance many pixels INSIDE the eye sit near gray 128 too, so the holes are
    filled: the eye is convex, so in every row and every column everything between the first
    and the last eye pixel is eye (stray specks outside are ignored by needing 1% of the width)."""
    gray = np.median(np.stack([a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]]), axis=0)
    raw = np.abs(a - gray).max(axis=2) > tol
    h, w = raw.shape

    def span(m, axis):
        n = m.shape[1 - axis]
        idx = np.arange(m.shape[axis])
        shape = (-1, 1) if axis == 0 else (1, -1)
        enough = m.sum(axis=axis) >= max(1, n // 100)
        first = np.where(m.any(axis=axis), np.argmax(m, axis=axis), m.shape[axis])
        last = m.shape[axis] - 1 - np.argmax(np.flip(m, axis=axis), axis=axis)
        inside = (idx.reshape(shape) >= np.expand_dims(first, axis)) & (idx.reshape(shape) <= np.expand_dims(last, axis))
        return inside & np.expand_dims(enough, axis)

    return span(raw, 1) & span(raw, 0), gray


def degrade(img, rng):
    """
    A made-up camera fault on a PREPROCESSED photo (PIL image), for the label-free quality
    probe. One fault (60%) or two (40%), chosen from:
      blur      Gaussian blur, radius 0.4-1% of the photo size (defocus, cataract);
      haze      contrast cut to 30-60% around the background gray, plus pixel noise (a dim or
                hazy photo looks like this AFTER --enhance stretched it);
      glare     1-3 soft bright blobs (reflections from the cornea or lens);
      crescent  a bright band along one part of the rim (the arcs seen on DeepDRiD photos);
      shadow    a dark, flat region from one side (an eyelid, eyelashes, a small pupil);
      jpeg      re-saved as JPEG at quality 5-20.
    Sizes scale with the photo, so it works at 96 px (selftest) as at 512 px. Outside the eye
    the background colour is restored, as preprocess.py leaves it.
    """
    a = np.asarray(img.convert("RGB"), dtype=np.float32)
    h, w = a.shape[:2]
    mask, gray = eye_mask(a)
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return img
    cy, cx = ys.mean(), xs.mean()
    radius = np.sqrt(mask.mean() * h * w / np.pi)
    yy, xx = np.mgrid[0:h, 0:w]
    dist = np.hypot(yy - cy, xx - cx) / max(radius, 1)          # 0 at the centre, 1 at the rim
    angle = np.arctan2(yy - cy, xx - cx)
    faults = ["blur", "haze", "glare", "crescent", "shadow", "jpeg"]
    chosen = rng.choice(faults, size=1 if rng.random() < 0.6 else 2, replace=False)
    for f in chosen:
        if f == "blur":
            a = np.asarray(Image.fromarray(a.clip(0, 255).astype(np.uint8)).filter(
                ImageFilter.GaussianBlur(rng.uniform(0.004, 0.01) * h)), dtype=np.float32)
        elif f == "haze":
            a = gray + (a - gray) * rng.uniform(0.3, 0.6) + rng.normal(0, rng.uniform(2, 6), a.shape)
        elif f == "glare":
            for _ in range(rng.integers(1, 4)):
                r0 = np.sqrt(rng.uniform(0, 1)) * radius * 0.9
                t0 = rng.uniform(-np.pi, np.pi)
                by, bx = cy + r0 * np.sin(t0), cx + r0 * np.cos(t0)
                size = rng.uniform(0.08, 0.25) * radius
                blob = np.exp(-((yy - by) ** 2 + (xx - bx) ** 2) / (2 * size ** 2))
                a = a + rng.uniform(30, 90) * blob[..., None] * rng.uniform(0.8, 1.0, 3)
        elif f in ("crescent", "shadow"):
            width = rng.uniform(0.05, 0.25 if f == "shadow" else 0.15)
            side = np.clip(np.cos(angle - rng.uniform(-np.pi, np.pi)), 0, None) ** 2
            band = np.exp(-((1 - np.clip(dist, 0, 1)) / width) ** 2) * side
            if f == "crescent":
                a = a + rng.uniform(40, 100) * band[..., None]
            else:
                keep = 1 - band[..., None] * rng.uniform(0.7, 0.95)
                a = gray + (a - gray) * keep - rng.uniform(10, 40) * band[..., None]
        elif f == "jpeg":
            import io
            buf = io.BytesIO()
            Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(buf, format="JPEG", quality=int(rng.integers(5, 21)))
            a = np.asarray(Image.open(buf).convert("RGB"), dtype=np.float32)
    a[~mask] = gray
    return Image.fromarray(a.clip(0, 255).round().astype(np.uint8))


# ---------------------------------------------------------------- measuring photos

class PhotoSet(Dataset):
    """Preprocessed photos by name; `folders` is one folder or one per photo. With `degrade_seed`
    each photo gets its own made-up fault (seeded by its position, so a rerun is identical)."""

    def __init__(self, names, folders, tf, degrade_seed=None):
        self.names = list(names)
        self.folders = [folders] * len(self.names) if isinstance(folders, str) else list(folders)
        self.tf, self.seed = tf, degrade_seed

    def __len__(self):
        return len(self.names)

    def image(self, i):
        img = Image.open(os.path.join(self.folders[i], f"{self.names[i]}.jpg")).convert("RGB")
        if self.seed is not None:
            img = degrade(img, np.random.default_rng([self.seed, i]))
        return img

    def __getitem__(self, i):
        return self.tf(self.image(i)), 0


@torch.no_grad()
def features(model, loader, device):
    """The 512 numbers per photo that the final layer reads (after pooling, before dropout/head),
    and the model's score (plain view)."""
    model.eval()
    feats, scores = [], []
    for x, _ in loader:
        h = model.pool(model.stages(model.stem(x.to(device)))).flatten(1)
        feats.append(h.float().cpu())
        scores.append(model.head(model.dropout(h)).float().cpu().reshape(len(x), -1)[:, 0])
    return torch.cat(feats).double().numpy(), torch.cat(scores).double().numpy()


def fit_cloud(f):
    """
    Version 1's single cloud: centre and inverse covariance of the training photos' features.
      cov    = ordinary covariance of the features;
      target = a sphere with the same average spread (trace / dimensions);
      shrunk = (1 - SHRINK) * cov + SHRINK * target.
    Shrinking keeps the rarely-varying directions from getting huge weights just from noise.
    """
    mean = f.mean(axis=0)
    centred = f - mean
    cov = centred.T @ centred / max(len(f) - 1, 1)
    target = np.eye(len(mean)) * np.trace(cov) / len(mean)
    shrunk = (1 - SHRINK) * cov + SHRINK * target
    return mean, np.linalg.inv(shrunk)


def distance(f, mean, precision):
    """Mahalanobis distance: sqrt((f - mean)^T  precision  (f - mean)), one number per photo."""
    d = f - mean
    return np.sqrt(np.einsum("ij,jk,ik->i", d, precision, d).clip(min=0))


def picture_measures_array(a, tol=6):
    """eye_area and detail of one preprocessed photo given as an HxWx3 float array."""
    gray = np.median(np.stack([a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]]), axis=0)
    off_gray = np.abs(a - gray).max(axis=2)
    eye = off_gray > tol
    return float(eye.mean()), float(off_gray[eye].mean()) if eye.any() else 0.0


def picture_measures(path, tol=6):
    """
    eye_area and detail of one preprocessed photo (see the docstring). The background colour
    is read from the four corners (always outside the eye after preprocessing): gray 128 with
    --enhance, black without it.
    """
    return picture_measures_array(np.asarray(Image.open(path).convert("RGB"), dtype=np.float32), tol)


def measure(model, photos, tf, device, batch, workers):
    """Features, plain scores and picture measures of a PhotoSet (degraded ones included)."""
    loader = DataLoader(photos, batch_size=batch, num_workers=workers)
    feats, scores = features(model, loader, device)
    pics = np.array([picture_measures_array(np.asarray(photos.image(i), dtype=np.float32))
                     for i in range(len(photos))]).reshape(-1, 2)
    return feats, scores, pics[:, 0], pics[:, 1]


def load_run(run, device):
    ckpt = torch.load(os.path.join(run, "best.pt"), map_location=device)
    arch = ckpt.get("arch", {})
    model = build_model(depth=arch.get("depth", 18), pool=arch.get("pool", "avg"),
                        dropout=arch.get("dropout", 0.2)).to(device)
    model.load_state_dict(ckpt["model"])
    _, tf = make_transforms(ckpt["size"], ckpt["mean"], ckpt["std"])
    return model, tf


# ---------------------------------------------------------------- the gate

def probe_inputs(feats, eye_area, detail, pictures):
    """What the quality score reads: the 512 features, plus (pictures=True) the two picture
    measures as two more columns. The network sees each photo at its training size (512 px for
    exp15, 256 for the CPU stand-in) and pools away where things are, so the fine sharpness that
    `detail` measures on the full photo may be partly lost in the features."""
    f = np.asarray(feats, dtype=np.float64)
    if not pictures:
        return f
    return np.hstack([f, np.asarray(eye_area, dtype=np.float64).reshape(-1, 1),
                      np.asarray(detail, dtype=np.float64).reshape(-1, 1)])


def gate_measures(ref, feats, eye_area, detail):
    """Every measure of the gate for photos already measured (features from the model the
    reference expects). Returns a DataFrame with one row per photo."""
    out = pd.DataFrame({"eye_area": eye_area, "detail": detail,
                        "feature_distance": distance(feats, ref["mean"].numpy(), ref["precision"].numpy())})
    if "class_means" in ref:
        out["class_distance"] = class_distance(feats, ref["class_means"].numpy(), ref["class_precision"].numpy())
    if ref.get("probe") is not None:
        probe = {k: (v.numpy() if torch.is_tensor(v) else v) for k, v in ref["probe"].items()}
        out["quality_logit"] = logistic_logit(probe_inputs(feats, eye_area, detail, probe.get("pictures", False)), probe)
    return out


def site_limits(setup, lim):
    """
    screen.py --gate-limits site: the quality-score and unfamiliar-photo limits re-placed on a
    clinic's own set-up photos, so that each flags the same share of them as its EyePACS limit
    flagged of the validation photos (probe_flag_share, class_distance_flag_share). `setup` is
    gate_measures() of the set-up photos. The picture checks keep their EyePACS limits: they
    look at the picture itself, for broken photos, and need no re-centring.
    A photo of something else entirely (noise, a blank frame) still lands far beyond a limit
    placed this way, as long as such photos are rare among the set-up photos.
    """
    out = dict(lim)
    if "quality_logit" in setup and "probe_flag_share" in lim:
        out["probe_max_eyepacs"] = lim["probe_max"]
        out["probe_max"] = float(np.quantile(setup["quality_logit"].to_numpy(), 1 - lim["probe_flag_share"]))
    if "class_distance" in setup and "class_distance_flag_share" in lim:
        out["class_distance_max_eyepacs"] = lim["class_distance_max"]
        out["class_distance_max"] = float(np.quantile(setup["class_distance"].to_numpy(),
                                                      1 - lim["class_distance_flag_share"]))
    return out


def gate_flags(m, lim):
    """
    The three checks (version 2) as yes/no columns, plus `ok` and the first `reason`.
    A version-1 reference (no class clouds, no probe) falls back to the old rule: single-cloud
    distance + both picture measures at their old limits.
    """
    fl = pd.DataFrame(index=m.index)
    fl["unusual_eye_area"] = (m["eye_area"] < lim["eye_area_min"]) | (m["eye_area"] > lim["eye_area_max"])
    fl["low_detail"] = m["detail"] < lim["detail_min"]
    fl["low_quality"] = (m["quality_logit"] > lim["probe_max"]) if "probe_max" in lim else False
    if "class_distance_max" in lim:
        fl["unfamiliar"] = m["class_distance"] > lim["class_distance_max"]
    else:
        fl["unfamiliar"] = m["feature_distance"] > lim["distance_max"]
    order = ["unusual_eye_area", "low_detail", "low_quality", "unfamiliar"]
    fl["ok"] = ~fl[order].any(axis=1)
    first = np.full(len(fl), "", dtype=object)
    for c in reversed(order):
        first = np.where(fl[c].to_numpy(), c, first)
    fl["reason"] = first
    return fl


def flags(dist, area, detail, lim):
    """Version 1's three yes/no checks (kept for old reference files and the pilot's site files)."""
    return np.stack([dist > lim["distance_max"],
                     (area < lim["eye_area_min"]) | (area > lim["eye_area_max"]),
                     detail < lim["detail_min"]], axis=1)


def eyeq_photos(paths, folders, run):
    """
    EyeQ quality labels -> photos this run may use, by the run's own patient split:
      training patients (train_split.csv and extra_split.csv) -> "fit" (the probe learns here);
      validation patients (val_split.csv)                     -> "limit" (the limit is set here);
      test patients (test_split.csv) -> refused: counted, never opened (the test set is touched
                                        once, at the end of a run, and never for a knob).
    EyeQ names look like "10009_left.jpeg"; the photo is <folder>/10009_left.jpg in one of
    `folders` (the original training folder or the 2015 test folder).
    """
    q = pd.concat([pd.read_csv(p) for p in paths], ignore_index=True)
    if not {"image", "quality"} <= set(q.columns):
        raise SystemExit("EyeQ label files need columns image,quality (Label_EyeQ_train.csv / _test.csv).")
    q["name"] = q["image"].astype(str).str.replace(r"\.(jpeg|jpg|png)$", "", regex=True)
    q = q.drop_duplicates("name")
    q["patient"] = q["name"].str.split("_").str[0]

    def patients(split):
        path = os.path.join(run, f"{split}_split.csv")
        if not os.path.exists(path):
            return set()
        return set(pd.read_csv(path, dtype={"image": str})["image"].str.split("_").str[0])

    train_p, val_p, test_p = patients("train") | patients("extra"), patients("val"), patients("test")
    if train_p & test_p or val_p & test_p:
        raise SystemExit("The run's split files share patients; refusing to continue.")
    q["role"] = np.where(q["patient"].isin(test_p), "refused",
                         np.where(q["patient"].isin(val_p), "limit",
                                  np.where(q["patient"].isin(train_p), "fit", "not in this run")))
    where = {}
    for folder in folders:
        for f in os.listdir(folder):
            if f.lower().endswith(".jpg"):
                where.setdefault(os.path.splitext(f)[0], folder)
    q["folder"] = q["name"].map(where)
    usable = q["role"].isin(["fit", "limit"]) & q["folder"].notna()
    counts = q.groupby("role").size().to_dict()
    print(f"EyeQ labels: {len(q)} photos; by this run's split: {counts}; "
          f"{int((q['role'].isin(['fit', 'limit']) & q['folder'].isna()).sum())} without a photo. "
          f"Test-patient photos refused (never opened): {counts.get('refused', 0)}.")
    return q[usable].reset_index(drop=True)


def fit(args, device):
    ref_path = os.path.join(args.run, "quality_ref.pt")
    if os.path.exists(ref_path) and not args.overwrite:
        raise SystemExit(f"{ref_path} exists; pass --overwrite to fit again.")
    if bool(args.eyeq_labels) != bool(args.eyeq_images):
        raise SystemExit("--eyeq-labels and --eyeq-images go together.")
    if args.eyeq_labels and args.degrade:
        raise SystemExit("Choose one probe: --eyeq-labels or --degrade.")
    model, tf = load_run(args.run, device)
    split = lambda s: pd.read_csv(os.path.join(args.run, f"{s}_split.csv"), dtype={"image": str})
    train_all = split("train")
    train = train_all.sample(min(args.n, len(train_all)), random_state=0)
    val = split("val")
    val = val.sample(min(args.n, len(val)), random_state=0)
    m = lambda names, folders, seed=None: measure(model, PhotoSet(names, folders, tf, seed), tf, device,
                                                  args.batch, args.workers)

    # 3. the clouds: TRAINING photos (their grades are training data)
    f_train, _, area_train, detail_train = m(train["image"], args.images)
    mean, precision = fit_cloud(f_train)
    groups = (train["level"].to_numpy() >= REFERABLE_FROM).astype(int)
    if len(set(groups.tolist())) == 2:
        c_means, c_prec = fit_class_clouds(f_train, groups, SHRINK)
    else:                                           # a toy run with one class only: one centre
        c_means, c_prec = mean[None, :], precision
    # limits on VALIDATION pictures (their grades are never read)
    f_val, _, area_val, detail_val = m(val["image"], args.images)
    q, qp = args.quantile, args.picture_quantile
    limits = {"distance_max": float(np.quantile(distance(f_val, mean, precision), 1 - q)),
              "class_distance_max": float(np.quantile(class_distance(f_val, c_means, c_prec), 1 - q)),
              "class_distance_flag_share": q,
              "eye_area_min": float(np.quantile(area_val, qp / 2)),
              "eye_area_max": float(np.quantile(area_val, 1 - qp / 2)),
              "detail_min": float(np.quantile(detail_val, qp))}

    # Version 1's rule with its old limits (every limit at the --quantile tails), kept so
    # gate_study.py can show what the change from version 1 does on the same photos.
    limits_v1 = {"distance_max": limits["distance_max"],
                 "eye_area_min": float(np.quantile(area_val, q / 2)),
                 "eye_area_max": float(np.quantile(area_val, 1 - q / 2)),
                 "detail_min": float(np.quantile(detail_val, q))}

    # 2. the quality probe
    probe, probe_info = None, {"source": "none"}
    pics = args.probe_inputs == "features+pictures"
    if args.eyeq_labels:
        eq = eyeq_photos(args.eyeq_labels, args.eyeq_images, args.run)
        fit_rows = eq[eq["role"] == "fit"]
        fit_rows = fit_rows.sample(min(args.n_probe, len(fit_rows)), random_state=0)
        lim_rows = eq[eq["role"] == "limit"]
        if fit_rows["quality"].eq(EYEQ_REJECT).sum() < 10 or lim_rows["quality"].eq(EYEQ_GOOD).sum() < 20:
            raise SystemExit("Too few EyeQ photos in this run's training (Reject) or validation (Good) patients.")
        f_fit, _, a_fit, d_fit = m(fit_rows["name"], fit_rows["folder"])
        probe = fit_logistic(probe_inputs(f_fit, a_fit, d_fit, pics), fit_rows["quality"].to_numpy() == EYEQ_REJECT,
                             l2=args.l2)
        f_lim, _, a_lim, d_lim = m(lim_rows["name"], lim_rows["folder"])
        z = logistic_logit(probe_inputs(f_lim, a_lim, d_lim, pics), probe)
        good = lim_rows["quality"].to_numpy() == EYEQ_GOOD
        # "all": the worst --probe-quantile of every validation-patient EyeQ photo (default);
        # "good": the old rule, the worst --probe-quantile of the Good photos only (flagged 30% on exp15).
        on = z if args.probe_limit_on == "all" else z[good]
        limits["probe_max"] = float(np.quantile(on, 1 - args.probe_quantile))
        # Share of ALL validation-patient EyeQ photos (good, usable, reject) beyond the limit: the
        # rate a clinic is flagged at when its limit is set on its own photos (screen.py --probe-limit site).
        limits["probe_flag_share"] = float((z > limits["probe_max"]).mean())
        caught = {name: float((z[lim_rows["quality"].to_numpy() == k] > limits["probe_max"]).mean())
                  for k, name in enumerate(["good", "usable", "reject"]) if (lim_rows["quality"] == k).any()}
        probe_info = {"source": "eyeq", "limit_on": args.probe_limit_on, "n_fit": len(fit_rows), "n_fit_reject": int((fit_rows["quality"] == 2).sum()),
                      "n_limit": len(lim_rows), "flagged_on_validation_by_eyeq_grade": caught}
    elif args.degrade:
        f_bad, _, a_bad, d_bad = m(train["image"], args.images, seed=args.seed)
        X = np.vstack([probe_inputs(f_train, area_train, detail_train, pics), probe_inputs(f_bad, a_bad, d_bad, pics)])
        y = np.r_[np.zeros(len(f_train)), np.ones(len(f_bad))]
        probe = fit_logistic(X, y, l2=args.l2)
        z_clean = logistic_logit(probe_inputs(f_val, area_val, detail_val, pics), probe)
        limits["probe_max"] = float(np.quantile(z_clean, 1 - args.probe_quantile))
        limits["probe_flag_share"] = float((z_clean > limits["probe_max"]).mean())
        f_vb, _, a_vb, d_vb = m(val["image"], args.images, seed=args.seed + 1)
        probe_info = {"source": "degrade", "n_fit": 2 * len(train), "validation_degraded_flagged": float(
            (logistic_logit(probe_inputs(f_vb, a_vb, d_vb, pics), probe) > limits["probe_max"]).mean())}

    t = lambda a: torch.from_numpy(np.asarray(a, dtype=np.float64))
    torch.save({"version": 2, "mean": t(mean), "precision": t(precision),
                "class_means": t(c_means), "class_precision": t(c_prec),
                "probe": None if probe is None else dict({k: (t(v) if isinstance(v, np.ndarray) else v) for k, v in probe.items()},
                                                     pictures=pics),
                "probe_info": probe_info, "limits": limits, "limits_v1": limits_v1, "n_train": len(train), "n_val": len(val),
                "quantile": q, "picture_quantile": qp, "probe_quantile": args.probe_quantile, "shrink": SHRINK},
               ref_path)
    ref = torch.load(ref_path, map_location="cpu")
    fl = gate_flags(gate_measures(ref, f_val, area_val, detail_val), limits)
    print(f"Fitted on {len(train)} training photos, limits set on {len(val)} validation photos (no grades):")
    print("  " + ", ".join(f"{k} {v:.3f}" for k, v in limits.items()))
    print(f"  quality probe: {probe_info}")
    print(f"  validation photos flagged: {(~fl['ok']).mean():.1%} "
          f"(by construction up to ~{qp + q + (args.probe_quantile if probe is not None else 0):.1%})")


def check(args, device):
    ref = torch.load(os.path.join(args.run, "quality_ref.pt"), map_location="cpu")
    if os.path.exists(args.out):
        raise SystemExit(f"{args.out} exists; choose a new file name.")
    model, tf = load_run(args.run, device)
    names = sorted(os.path.splitext(f)[0] for f in os.listdir(args.images) if f.lower().endswith(".jpg"))
    f, _, area, detail = measure(model, PhotoSet(names, args.images, tf), tf, device, args.batch, args.workers)
    m = gate_measures(ref, f, area, detail)
    fl = gate_flags(m, ref["limits"])
    out = pd.concat([pd.DataFrame({"image": names}), m, fl], axis=1)
    out.to_csv(args.out, index=False)
    print(f"{len(out)} photos: {out['ok'].mean():.1%} pass | flagged: eye area {fl['unusual_eye_area'].mean():.1%}, "
          f"low detail {fl['low_detail'].mean():.1%}, low quality {np.mean(fl['low_quality']):.1%}, "
          f"unfamiliar {fl['unfamiliar'].mean():.1%}. Wrote {args.out}.")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("fit", help="measure the training photos and set the limits on validation photos")
    a.add_argument("--n", type=int, default=2000, help="photos per part (train for the clouds, val for the limits)")
    a.add_argument("--quantile", type=float, default=0.01, help="unfamiliar: share of validation photos beyond the limit")
    a.add_argument("--picture-quantile", type=float, default=0.005,
                   help="picture checks: share of validation photos beyond the limits (gross failures only)")
    a.add_argument("--probe-quantile", type=float, default=0.05,
                   help="quality probe: share of validation photos flagged (of the photos --probe-limit-on names)")
    a.add_argument("--probe-limit-on", choices=["all", "good"], default="all",
                   help="EyeQ probe: place the limit on ALL validation-patient EyeQ photos (default, PREREG "
                        "amendment 5) or on the Good ones only (old rule: flagged ~30%% of EyePACS photos)")
    a.add_argument("--eyeq-labels", nargs="+", default=None, help="EyeQ label CSVs (image,quality)")
    a.add_argument("--eyeq-images", nargs="+", default=None, help="folders holding those EyePACS photos, preprocessed")
    a.add_argument("--n-probe", type=int, default=8000, help="EyeQ photos (training patients) the probe learns from")
    a.add_argument("--degrade", action="store_true", help="label-free probe: clean vs made-up camera faults")
    a.add_argument("--l2", type=float, default=10.0, help="probe's ridge penalty (standardized features)")
    a.add_argument("--probe-inputs", choices=["features+pictures", "features"], default="features+pictures",
                   help="what the quality score reads: the 512 features plus eye area and detail, or features only")
    a.add_argument("--seed", type=int, default=0, help="--degrade: the faults' random seed")
    a.add_argument("--overwrite", action="store_true")
    c = sub.add_parser("check", help="flag photos in a folder")
    c.add_argument("--out", required=True, help="CSV to write")
    for q in (a, c):
        q.add_argument("--run", required=True, help="a finished run (fit writes quality_ref.pt into it)")
        q.add_argument("--images", required=True, help="preprocessed photos (fit: the run's own --images)")
        q.add_argument("--batch", type=int, default=32)
        q.add_argument("--workers", type=int, default=0)
    args = p.parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    fit(args, device) if args.cmd == "fit" else check(args, device)


if __name__ == "__main__":
    main()
