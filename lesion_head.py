"""
Points of interest, v0 (device arm; separate from the DR paper and PREREG.md): lesion marks on a FROZEN network.

The screener answers "refer or not" and can show a heat map of where it looked (heatmap.py). A heat map is a
blur: it does not say WHAT was seen. This file adds a small "lesion head" that marks the four kinds of lesion a
grader looks for in diabetic retinopathy:

    MA  microaneurysms: tiny red dots, the earliest sign        HE  haemorrhages: red blots
    EX  hard exudates: sharp yellow deposits                    SE  soft exudates: pale "cotton wool" spots

How it works
    A finished run's network (stem + 4 stages) stays FROZEN: no weight of it changes, so the DR score, the quality
    gate and every answer stay exactly what they were. The head only READS the four stages' feature maps
    (1/4, 1/8, 1/16 and 1/32 of the photo), brings them to one size (a small "feature pyramid": the coarse maps
    know what is in the eye, the fine maps know where), and draws one map per lesion kind on a grid of
    4 x 4 pixel cells (128 x 128 cells for a 512 px photo): "is there a lesion of this kind in this cell?".
    About 100,000 weights, next to the network's 11.2 million; it trains on a CPU in about an hour.

Data
    Outlines drawn by graders, from DDR's lesion set (Li et al. 2019, Information Sciences 501; 757 photos, its own
    split: 383 train / 149 valid / 225 test). Licence CC BY-NC-SA 4.0: research use, NOT commercial; cite the
    paper. Photos go through preprocess.py's own steps (512, enhance, tight mask) and each mask is cut with the
    box its photo was cut with, so marks and photo stay aligned.

Rules kept
    - Training photos train, validation photos choose (best epoch, mark cutoffs), test photos are scored ONCE
      (`eval --split test` refuses a second time).
    - Caveat written into every result: DDR's grading photos were training data for exp14/exp15, and the lesion
      photos come from the same collection, so the frozen network may have seen these photos WITH THEIR GRADE
      (never with lesion outlines). Numbers on DDR are therefore a little optimistic; an untouched lesion set
      (IDRiD's segmentation part) is the honest test, once it is available here.
    - A visual aid on a bench demo, never a diagnosis and never a claim that a photo without marks is healthy.

Commands
    python lesion_head.py prepare --src <DDR>/lesion_segmentation --dst <data>
    python lesion_head.py train   --run runs/rig1 --data <data> --out runs/poi1     (run again after an interruption:
                                                                                     it continues after the last epoch)
    python lesion_head.py eval    --head runs/poi1 --data <data> --split val        (test: once)
    python lesion_head.py show    --head runs/poi1 --data <data> --out sheet.png    (validation photos)
    python lesion_head.py check                                                     (CPU checks, also in selftest)
"""

import argparse
import csv
import hashlib
import json
import os
import time
from multiprocessing import Pool

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image
from torch.utils.data import DataLoader, Dataset

from analyze import auc
from heat_overlay import MARK_WORDS, dilate, mark_rings
from heatmap import analytic_cam, load_run
from preprocess import black_border_box, preprocess_image
from quality_mix import QualityMix

KINDS = ["MA", "HE", "EX", "SE"]
KIND_WORDS = MARK_WORDS         # the words and colours live in heat_overlay.py, which the Pi shares
STRIDE = 4                      # one cell of the map = 4 x 4 pixels of the processed photo (the first stage's size)
SPLITS = {"train": "train", "val": "val", "valid": "val", "test": "test", "tet": "test"}   # DDR spells "tet"
CAVEAT = ("DDR photos: the frozen network may have seen them with their grade (exp14/exp15 training data), "
          "never with lesion outlines; numbers are a little optimistic.")


# ---------------------------------------------------------------------------------------------------------
# 1. Data: photo + masks -> processed photo + one small map per lesion kind
# ---------------------------------------------------------------------------------------------------------

def prepare_pair(img, masks, size, mask_margin=0.02):
    """
    A raw photo (PIL) and its lesion masks (2-D arrays the photo's size, > 0 = lesion) ->
    (processed photo as preprocess.py makes it, targets uint8 (kinds, size/4, size/4): 1 = a lesion touches the cell).

    The photo's steps are: cut the black border, pad to a square, resize. The masks take the same three steps with
    the same box. A cell counts as lesion if ANY lesion pixel falls in it (not "most of it"): a microaneurysm is a
    few pixels wide and would vanish under an ordinary resize.
    """
    img = img.convert("RGB")
    box = black_border_box(img) or (0, 0) + img.size
    photo = preprocess_image(img, size, True, True, mask_margin)
    left, top, right, bottom = box
    w, h = right - left, bottom - top
    side = max(w, h)
    ox, oy = (side - w) // 2, (side - h) // 2                  # pad_to_square's offsets
    grid = size // STRIDE
    targets = []
    for m in masks:
        m = np.asarray(m)
        if m.shape[:2] != (img.size[1], img.size[0]):
            raise ValueError(f"mask {m.shape[:2]} is not the photo's size {(img.size[1], img.size[0])}")
        canvas = np.zeros((side, side), dtype=np.float32)
        canvas[oy:oy + h, ox:ox + w] = (m[top:bottom, left:right] > 0)
        # BOX = the plain average over each cell's pixels, so "> 0" means: at least one lesion pixel in the cell.
        cells = np.asarray(Image.fromarray(canvas, mode="F").resize((grid, grid), Image.Resampling.BOX))
        targets.append(cells > 1e-6)
    return photo, np.stack(targets).astype(np.uint8)


def _prepare_one(job):
    photo_path, mask_paths, dst_stem, size = job
    try:
        masks = []
        for p in mask_paths:
            m = np.asarray(Image.open(p))
            masks.append(m if m.ndim == 2 else m.max(axis=2))
        photo, targets = prepare_pair(Image.open(photo_path), masks, size)
        photo.save(dst_stem + ".jpg", quality=95)              # as preprocess.py saves training photos
        np.save(dst_stem + ".npy", targets)
        return [os.path.basename(dst_stem)] + [int(t.sum()) for t in targets]
    except Exception as e:
        return f"{photo_path}: {e}"


def cmd_prepare(args):
    """DDR's lesion_segmentation folder -> <dst>/<split>/<name>.jpg + .npy, index.csv, preprocess.json."""
    if os.path.exists(os.path.join(args.dst, "index.csv")):
        raise SystemExit(f"{args.dst} already holds prepared photos; use a new folder.")
    jobs, rows = [], []
    for split_dir in sorted(os.listdir(os.path.join(args.src, "images"))):
        split = SPLITS.get(split_dir)
        if split is None:
            continue
        ann = next((d for d in os.listdir(os.path.join(args.src, "annotations")) if SPLITS.get(d) == split), None)
        if ann is None:
            raise SystemExit(f"no annotations folder for split {split_dir}")
        os.makedirs(os.path.join(args.dst, split), exist_ok=True)
        for f in sorted(os.listdir(os.path.join(args.src, "images", split_dir))):
            stem = os.path.splitext(f)[0]
            masks = []
            for k in KINDS:
                folder = os.path.join(args.src, "annotations", ann, k)
                hit = [m for m in (stem + ".tif", stem + ".png") if os.path.exists(os.path.join(folder, m))]
                if not hit:
                    raise SystemExit(f"{split_dir}/{f}: no {k} mask (every photo needs all {len(KINDS)} masks)")
                masks.append(os.path.join(folder, hit[0]))
            jobs.append((os.path.join(args.src, "images", split_dir, f), masks,
                         os.path.join(args.dst, split, stem), args.size))
            rows.append(split)
    print(f"{len(jobs)} photos, {args.workers} workers")
    with Pool(args.workers) as pool:
        done = pool.map(_prepare_one, jobs, chunksize=4)
    errors = [d for d in done if isinstance(d, str)]
    if errors:
        raise SystemExit("failed:\n" + "\n".join(errors[:20]))
    with open(os.path.join(args.dst, "index.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["split", "image"] + [f"cells_{k}" for k in KINDS])
        for split, d in zip(rows, done):
            w.writerow([split] + d)
    with open(os.path.join(args.dst, "preprocess.json"), "w") as f:
        json.dump({"size": args.size, "enhance": True, "tight_mask": True, "mask_margin": 0.02,
                   "n_images": len(jobs), "n_failed": 0, "stride": STRIDE, "kinds": KINDS,
                   "source": os.path.abspath(args.src)}, f, indent=2)
    for split in ("train", "val", "test"):
        part = [d for s, d in zip(rows, done) if s == split]
        with_kind = [sum(1 for d in part if d[1 + i] > 0) for i in range(len(KINDS))]
        print(f"  {split:5s} {len(part):4d} photos; photos with " +
              ", ".join(f"{k} {n}" for k, n in zip(KINDS, with_kind)))


def read_index(data, split):
    with open(os.path.join(data, "index.csv")) as f:
        return [r["image"] for r in csv.DictReader(f) if r["split"] == split]


def sym(t, k):
    """One of the 8 symmetries of a square (k = 0..7; 0 = unchanged) of a tensor (..., H, W): the same turn or flip
    applied to a photo and to its map keeps them aligned exactly, cell for cell (no interpolation)."""
    if k >= 4:
        t = t.transpose(-1, -2)
    if k & 1:
        t = t.flip(-1)
    if k & 2:
        t = t.flip(-2)
    return t


class LesionPhotos(Dataset):
    """Prepared photos of one split: (normalized photo (3, S, S), targets (kinds, S/4, S/4) float, name)."""

    def __init__(self, data, split, ckpt, augment=False, seed=0):
        from data import make_transforms
        self.dir = os.path.join(data, split)
        self.names = read_index(data, split)
        _, self.tf = make_transforms(ckpt["size"], ckpt["mean"], ckpt["std"])      # the run's own eval transform
        self.augment = augment
        self.rng = np.random.default_rng(seed)

    def __len__(self):
        return len(self.names)

    def __getitem__(self, i):
        name = self.names[i]
        x = self.tf(Image.open(os.path.join(self.dir, name + ".jpg")).convert("RGB"))
        y = torch.from_numpy(np.load(os.path.join(self.dir, name + ".npy"))).float()
        if self.augment:
            k = int(self.rng.integers(8))
            x, y = sym(x, k).contiguous(), sym(y, k).contiguous()
        return x, y, name


# ---------------------------------------------------------------------------------------------------------
# 2. The head
# ---------------------------------------------------------------------------------------------------------

def stage_features(model, x):
    """The frozen network's feature maps after each of its 4 stages (1/4, 1/8, 1/16, 1/32 of the photo)."""
    x = model.stem(x)
    feats = []
    for stage in model.stages:
        x = stage(x)
        feats.append(x)
    return feats


class LesionHead(nn.Module):
    """
    Four feature maps in, one map of logits per lesion kind out (at the first stage's size).

    lateral : a 1x1 convolution per stage brings its 64 / 128 / 256 / 512 maps to the same `width` maps.
    top-down: starting from the coarsest stage, each map is enlarged 2x (bilinear) and ADDED to the next finer
              one, so every cell ends up with "what is around here" (coarse) and "exactly where" (fine).
    smooth  : two 3x3 convolutions mix the sum; a 1x1 convolution gives one logit per kind.
    (A small feature pyramid, Lin et al. 2017, written out with plain PyTorch blocks.)
    """

    def __init__(self, in_widths=(64, 128, 256, 512), width=48, kinds=len(KINDS)):
        super().__init__()
        self.lateral = nn.ModuleList([nn.Conv2d(c, width, kernel_size=1) for c in in_widths])
        self.smooth = nn.Sequential(
            nn.Conv2d(width, width, kernel_size=3, padding=1, bias=False), nn.BatchNorm2d(width), nn.ReLU(inplace=True),
            nn.Conv2d(width, width, kernel_size=3, padding=1, bias=False), nn.BatchNorm2d(width), nn.ReLU(inplace=True),
        )
        self.out = nn.Conv2d(width, kinds, kernel_size=1)

    def forward(self, feats):
        y = self.lateral[-1](feats[-1])
        for i in range(len(feats) - 2, -1, -1):
            y = F.interpolate(y, size=feats[i].shape[-2:], mode="bilinear", align_corners=False)
            y = y + self.lateral[i](feats[i])
        return self.out(self.smooth(y))


def lesion_loss(logits, y):
    """
    Two parts, added:
      - cross-entropy per cell (the usual yes/no loss). Lesion cells are rare (well under 1% of cells), so on its
        own it is satisfied by answering "no" nearly everywhere;
      - Dice loss per kind: 1 - 2 * overlap / (predicted area + true area), which only looks at the lesion cells
        and so keeps the rare "yes" cells from being ignored.
    """
    bce = F.binary_cross_entropy_with_logits(logits, y)
    p = torch.sigmoid(logits)
    overlap = (p * y).sum(dim=(0, 2, 3))
    dice = 1 - (2 * overlap + 1) / (p.sum(dim=(0, 2, 3)) + y.sum(dim=(0, 2, 3)) + 1)
    return bce + dice.mean()


# ---------------------------------------------------------------------------------------------------------
# 3. Measuring
# ---------------------------------------------------------------------------------------------------------

def average_precision(y, s):
    """
    Area under the precision-recall curve, the usual lesion-segmentation metric (IDRiD, DDR): walk down the cells
    from the highest score; at each true lesion cell note the precision so far (true / all above); average those.
    1.0 = every lesion cell ranked above every other cell; a random ranking gives the share of lesion cells.
    """
    y = np.asarray(y).ravel() > 0
    if not y.any():
        return float("nan")
    order = np.argsort(-np.asarray(s).ravel(), kind="stable")
    y = y[order]
    precision = np.cumsum(y) / np.arange(1, len(y) + 1)
    return float(precision[y].mean())


def block_max(a, f):
    """(..., H, W) -> (..., H/f, W/f): the largest value in each f x f block."""
    h, w = a.shape[-2:]
    return a.reshape(a.shape[:-2] + (h // f, f, w // f, f)).max(axis=(-3, -1))


def best_f1_cutoff(y, s):
    """The logit cutoff with the best F1 (balance of precision and recall) on these cells, and that F1."""
    y = np.asarray(y).ravel() > 0
    if not y.any():
        return float("inf"), float("nan")
    s = np.asarray(s).ravel()
    order = np.argsort(-s, kind="stable")
    hits = np.cumsum(y[order])
    n = np.arange(1, len(y) + 1)
    f1 = 2 * hits / (n + y.sum())                       # = 2 TP / (predicted + true)
    i = int(f1.argmax())
    return float(s[order][i]), float(f1[i])


def precision_recall(y, s, cutoff):
    y = np.asarray(y).ravel() > 0
    pred = np.asarray(s).ravel() >= cutoff
    tp = int((pred & y).sum())
    return (tp / max(int(pred.sum()), 1), tp / max(int(y.sum()), 1))


def measure(logits, truth, cams=None, cutoffs=None, n_boot=2000, seed=0):
    """
    logits (N, K, G, G), truth (N, K, G, G) 0/1 [, cams (N, h, w): the network's Grad-CAM heat maps] -> dict.

    Per lesion kind:
      ap        average precision over all cells of all photos (see average_precision); `base` = share of lesion cells
      photo_auc can the map's highest value tell photos WITH this kind from photos without it?
      pointing  on photos that have this kind: does the map's single strongest cell lie on a lesion of this kind
                (or within one cell of it)?
      precision / recall at the mark cutoff (if given; chosen on validation)
    All kinds together, against the heat map (only with cams): on photos with any lesion, does the strongest spot
    lie in a block that holds a lesion? Both maps are judged on the heat map's own coarse grid (h x w blocks), so
    the comparison is like for like; the difference comes with a 95% range from resampling photos.
    """
    truth = np.asarray(truth) > 0
    n, k, g, _ = truth.shape
    near = dilate(truth)
    out = {"n_photos": n, "kinds": {}}
    for j, kind in enumerate(KINDS[:k]):
        has = truth[:, j].any(axis=(1, 2))
        flat = logits[:, j].reshape(n, -1)
        top = flat.argmax(axis=1)
        hit = near[:, j].reshape(n, -1)[np.arange(n), top]
        row = {"photos_with": int(has.sum()), "base": float(truth[:, j].mean()),
               "ap": average_precision(truth[:, j], logits[:, j]),
               "photo_auc": float(auc(has, flat.max(axis=1))) if 0 < has.sum() < n else float("nan"),
               "pointing": float(hit[has].mean()) if has.any() else float("nan")}
        if cutoffs is not None:
            row["cutoff"] = float(cutoffs[j])
            row["precision"], row["recall"] = precision_recall(truth[:, j], logits[:, j], cutoffs[j])
        out["kinds"][kind] = row
    out["mean_ap"] = float(np.nanmean([r["ap"] for r in out["kinds"].values()]))
    if cams is not None:
        f = g // cams.shape[-1]
        truth_blocks = block_max(truth.any(axis=1), f).reshape(n, -1)
        any_has = truth_blocks.any(axis=1)
        probs = 1 / (1 + np.exp(-logits.astype(np.float64)))
        head_top = block_max(probs.max(axis=1), f).reshape(n, -1).argmax(axis=1)
        cam_top = cams.reshape(n, -1).argmax(axis=1)
        head_hit = truth_blocks[np.arange(n), head_top][any_has].astype(float)
        cam_hit = truth_blocks[np.arange(n), cam_top][any_has].astype(float)
        rng = np.random.default_rng(seed)
        idx = rng.integers(0, len(head_hit), size=(n_boot, len(head_hit)))
        diff = head_hit[idx].mean(axis=1) - cam_hit[idx].mean(axis=1)
        out["strongest_spot_on_a_lesion"] = {
            "photos_with_any_lesion": int(any_has.sum()), "blocks_per_side": int(cams.shape[-1]),
            "chance": float(truth_blocks[any_has].mean()),
            "lesion_head": float(head_hit.mean()), "heat_map": float(cam_hit.mean()),
            "difference": float(head_hit.mean() - cam_hit.mean()),
            "difference_95": [float(np.quantile(diff, 0.025)), float(np.quantile(diff, 0.975))]}
    return out


@torch.no_grad()
def predict(model, head, loader):
    """Every photo of the loader -> (logits (N, K, G, G) float32, truth (N, K, G, G) uint8, heat maps, names)."""
    model.eval()
    head.eval()
    logits, truth, cams, names = [], [], [], []
    for x, y, name in loader:
        feats = stage_features(model, x)
        logits.append(head(feats).float().numpy())
        cams.append(analytic_cam(model, feats[-1]).numpy())
        truth.append(y.numpy().astype(np.uint8))
        names += list(name)
    return np.concatenate(logits), np.concatenate(truth), np.concatenate(cams), names


def print_measures(m, title):
    print(f"\n{title} ({m['n_photos']} photos)")
    print(f"  {'kind':4s} {'photos':>6s} {'cells':>8s} {'AP':>6s} {'photo AUC':>9s} {'pointing':>8s}"
          + ("  precision / recall at the mark cutoff" if "precision" in next(iter(m["kinds"].values())) else ""))
    for kind, r in m["kinds"].items():
        line = (f"  {kind:4s} {r['photos_with']:6d} {r['base']:8.4%} {r['ap']:6.3f} {r['photo_auc']:9.3f} "
                f"{r['pointing']:8.1%}")
        if "precision" in r:
            line += f"  {r['precision']:.1%} / {r['recall']:.1%}"
        print(line)
    print(f"  mean AP {m['mean_ap']:.3f}")
    s = m.get("strongest_spot_on_a_lesion")
    if s:
        print(f"  strongest spot on a lesion ({s['photos_with_any_lesion']} photos with a lesion, "
              f"{s['blocks_per_side']}x{s['blocks_per_side']} blocks, chance {s['chance']:.1%}): "
              f"lesion head {s['lesion_head']:.1%}, heat map {s['heat_map']:.1%}, "
              f"difference {s['difference']:+.1%} [{s['difference_95'][0]:+.1%}, {s['difference_95'][1]:+.1%}]")


# ---------------------------------------------------------------------------------------------------------
# 4. Training
# ---------------------------------------------------------------------------------------------------------

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check_preprocess(data, ckpt):
    with open(os.path.join(data, "preprocess.json")) as f:
        prep = json.load(f)
    if prep.get("size") != ckpt["size"] or not prep.get("enhance") or not prep.get("tight_mask"):
        raise SystemExit(f"{data} was prepared differently from the run's training photos "
                         f"(need size {ckpt['size']}, enhance, tight mask).")
    return prep


def load_head(folder, model=None):
    """<folder>/lesion_head.pt -> (head in eval mode, its saved dict)."""
    saved = torch.load(os.path.join(folder, "lesion_head.pt"), map_location="cpu", weights_only=True)
    head = LesionHead(tuple(saved["in_widths"]), saved["width"], len(saved["kinds"]))
    head.load_state_dict(saved["head"])
    head.eval()
    return head, saved


def train_head(model, head, train_loader, val_loader, epochs, lr, log=print, last_path=None, settings=None,
               faults=None):
    """The training loop. Returns (best state dict, best epoch, history). The network `model` is never changed:
    it runs in eval mode with gradients off; only `head`'s weights are trained.
    faults: None, or quality_mix.QualityMix: some training photos of every batch get a made-up camera fault
    (glare, blur, haze, ...) while their lesion maps stay as they are, so the head learns that a glare spot is
    not a lesion and that a lesion under haze still is one. Validation photos are never changed.
    last_path: a file rewritten after every epoch; if it exists (an interrupted run with the same `settings`),
    training continues after its last finished epoch instead of starting over."""
    model.eval()
    for p in model.parameters():
        p.requires_grad_(False)
    opt = torch.optim.AdamW(head.parameters(), lr=lr, weight_decay=1e-4)
    warm = len(train_loader)                                   # first epoch: learning rate climbs from 0
    best, best_state, best_epoch, history, start = -1.0, None, 0, [], 1
    if last_path and os.path.exists(last_path):
        last = torch.load(last_path, map_location="cpu", weights_only=True)
        if last["settings"] != settings:
            raise SystemExit(f"{last_path} is an unfinished run with other settings ({last['settings']}); "
                             f"use them again, or --overwrite to start over.")
        head.load_state_dict(last["head"])
        opt.load_state_dict(last["opt"])
        best, best_state, best_epoch, history = last["best"], last["best_state"], last["best_epoch"], last["history"]
        start = len(history) + 1
        log(f"continuing an interrupted run after epoch {start - 1} (best so far: epoch {best_epoch})")
    steps, step = epochs * len(train_loader), (start - 1) * len(train_loader)
    for epoch in range(start, epochs + 1):
        t0 = time.time()
        head.train()
        total = 0.0
        for x, y, _ in train_loader:
            # warm-up, then a cosine fall to zero (as train.py does)
            scale = (step + 1) / warm if step < warm else 0.5 * (1 + np.cos(np.pi * (step - warm) / max(steps - warm, 1)))
            for group in opt.param_groups:
                group["lr"] = float(lr * scale)
            with torch.no_grad():
                feats = stage_features(model, x if faults is None else faults(x))
            loss = lesion_loss(head(feats), y)
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += loss.item()
            step += 1
        logits, truth, _, _ = predict(model, head, val_loader)
        val_loss = float(lesion_loss(torch.from_numpy(logits), torch.from_numpy(truth).float()))
        aps = [average_precision(truth[:, j], logits[:, j]) for j in range(truth.shape[1])]
        mean_ap = float(np.nanmean(aps))
        history.append({"epoch": epoch, "train_loss": total / len(train_loader), "val_loss": val_loss,
                        "val_ap": dict(zip(KINDS, aps)), "val_mean_ap": mean_ap, "seconds": time.time() - t0})
        mark = ""
        if mean_ap > best:
            best, best_epoch, mark = mean_ap, epoch, "  <- best"
            best_state = {k: v.clone() for k, v in head.state_dict().items()}
        log(f"epoch {epoch:3d}  train loss {total / len(train_loader):.4f}  val loss {val_loss:.4f}  val AP "
            + " ".join(f"{k} {a:.3f}" for k, a in zip(KINDS, aps)) + f"  mean {mean_ap:.3f}"
            f"  {time.time() - t0:.0f} s{mark}")
        if last_path:
            torch.save({"settings": settings, "head": head.state_dict(), "opt": opt.state_dict(), "best": best,
                        "best_state": best_state, "best_epoch": best_epoch, "history": history}, last_path + ".part")
            os.replace(last_path + ".part", last_path)
    return best_state, best_epoch, history


def cmd_train(args):
    if os.path.exists(os.path.join(args.out, "lesion_head.pt")) and not args.overwrite:
        raise SystemExit(f"{args.out} already holds a lesion head; use a new folder or --overwrite.")
    torch.manual_seed(args.seed)
    ckpt, model = load_run(args.run, "cpu")
    check_preprocess(args.data, ckpt)
    train = LesionPhotos(args.data, "train", ckpt, augment=True, seed=args.seed)
    val = LesionPhotos(args.data, "val", ckpt)
    print(f"run {args.run}: frozen. {len(train)} training photos, {len(val)} validation photos "
          f"(test photos are not opened here).")
    in_widths = tuple(stage[-1].bn2.num_features for stage in model.stages)
    head = LesionHead(in_widths, args.width)
    # Start every cell at "almost surely no lesion" (the kinds' real share of cells), so the first steps are not
    # spent pushing 99% of the cells down from 50%.
    share = np.mean([np.load(os.path.join(train.dir, n + ".npy")).mean(axis=(1, 2)) for n in train.names], axis=0)
    share = np.clip(share, 1e-5, 0.5)                          # a kind with no cell at all must not give -infinity
    with torch.no_grad():
        head.out.bias.copy_(torch.log(torch.tensor(share / (1 - share), dtype=torch.float32)))
    print(f"head: {sum(p.numel() for p in head.parameters()):,} weights; lesion cells in training: "
          + ", ".join(f"{k} {s:.3%}" for k, s in zip(KINDS, share)))
    train_loader = DataLoader(train, batch_size=args.batch, shuffle=True, num_workers=args.workers, drop_last=True)
    val_loader = DataLoader(val, batch_size=args.batch, num_workers=args.workers)
    os.makedirs(args.out, exist_ok=True)
    last_path = os.path.join(args.out, "last.pt")
    if args.overwrite and os.path.exists(last_path):
        os.remove(last_path)
    settings = {k: getattr(args, k) for k in ("epochs", "batch", "lr", "width", "seed", "quality_mix")}
    settings["run_sha256"] = sha256(os.path.join(args.run, "best.pt"))
    # --quality-mix 0 (default): no fault is drawn and no random number used, so training is as before.
    faults = QualityMix(args.quality_mix, ckpt["mean"], ckpt["std"]) if args.quality_mix > 0 else None
    state, epoch, history = train_head(model, head, train_loader, val_loader, args.epochs, args.lr,
                                       last_path=last_path, settings=settings, faults=faults)
    head.load_state_dict(state)
    logits, truth, cams, _ = predict(model, head, val_loader)
    cutoffs = [best_f1_cutoff(truth[:, j], logits[:, j])[0] for j in range(len(KINDS))]
    m = measure(logits, truth, cams, cutoffs)
    print_measures(m, f"Validation, best epoch {epoch}")
    best_pt = os.path.join(args.run, "best.pt")
    torch.save({"head": state, "in_widths": list(in_widths), "width": args.width, "kinds": KINDS, "stride": STRIDE,
                "size": int(ckpt["size"]), "run": os.path.abspath(args.run), "run_sha256": sha256(best_pt),
                "epoch": epoch, "val_mean_ap": m["mean_ap"], "mark_cutoffs": [float(c) for c in cutoffs],
                "torch": str(torch.__version__)}, os.path.join(args.out, "lesion_head.pt"))
    with open(os.path.join(args.out, "history.json"), "w") as f:
        json.dump(history, f, indent=2)
    with open(os.path.join(args.out, "config.json"), "w") as f:
        json.dump({**vars(args), "n_train": len(train), "n_val": len(val), "cell_share": dict(zip(KINDS, map(float, share))),
                   "caveat": CAVEAT}, f, indent=2)
    with open(os.path.join(args.out, "val_results.json"), "w") as f:
        json.dump({"split": "val", "epoch": epoch, "caveat": CAVEAT, **m}, f, indent=2)
    os.remove(last_path)
    print(f"\nSaved {args.out}/lesion_head.pt (mark cutoffs chosen on validation). {CAVEAT}")


def open_head(args):
    head, saved = load_head(args.head)
    run = args.run or saved["run"]
    ckpt, model = load_run(run, "cpu")
    if sha256(os.path.join(run, "best.pt")) != saved["run_sha256"]:
        raise SystemExit(f"{run}/best.pt is not the network this head was trained on (sha256 differs).")
    check_preprocess(args.data, ckpt)
    return model, head, saved, ckpt


def cmd_eval(args):
    out = os.path.join(args.head, f"{args.split}_results.json")
    if args.split == "test" and os.path.exists(out):
        raise SystemExit(f"{out} exists: the test photos were already scored once with this head.")
    model, head, saved, ckpt = open_head(args)
    loader = DataLoader(LesionPhotos(args.data, args.split, ckpt), batch_size=args.batch)
    logits, truth, cams, _ = predict(model, head, loader)
    m = measure(logits, truth, cams, saved["mark_cutoffs"])
    print_measures(m, f"{args.split}, head from epoch {saved['epoch']} (cutoffs from validation)")
    with open(out, "w") as f:
        json.dump({"split": args.split, "epoch": saved["epoch"], "caveat": CAVEAT, **m}, f, indent=2)
    print(f"\nWrote {out}. {CAVEAT}")


# ---------------------------------------------------------------------------------------------------------
# 5. Pictures
# ---------------------------------------------------------------------------------------------------------

def cmd_show(args):
    if args.split == "test":
        raise SystemExit("show draws validation (or training) photos only.")
    model, head, saved, ckpt = open_head(args)
    data = LesionPhotos(args.data, args.split, ckpt)
    rng = np.random.default_rng(args.seed)
    picks = sorted(rng.choice(len(data), min(args.n, len(data)), replace=False).tolist())
    tile = 384
    sheet = Image.new("RGB", (3 * tile, len(picks) * tile), (20, 20, 20))
    for r, i in enumerate(picks):
        x, y, name = data[i]
        with torch.no_grad():
            logits = head(stage_features(model, x[None]))[0].numpy()
        photo = Image.open(os.path.join(data.dir, name + ".jpg")).convert("RGB")
        pred = logits >= np.asarray(saved["mark_cutoffs"])[:, None, None]
        for c, im in enumerate([photo, mark_rings(photo, y.numpy() > 0, KINDS), mark_rings(photo, pred, KINDS)]):
            sheet.paste(im.resize((tile, tile), Image.Resampling.LANCZOS), (c * tile, r * tile))
    sheet.save(args.out)
    print(f"Wrote {args.out}: photo | graders' outlines | lesion head. "
          + ", ".join(f"{k} = {KIND_WORDS[k]}" for k in KINDS))


# ---------------------------------------------------------------------------------------------------------
# 6. Checks (CPU, about half a minute; also run by selftest.py)
# ---------------------------------------------------------------------------------------------------------

def checks():
    import tempfile
    from model import build_model
    ok = True

    def check(name, good, detail=""):
        nonlocal ok
        print(f"  {'ok  ' if good else 'FAIL'} {name}" + (f"  ({detail})" if detail else ""))
        ok = ok and bool(good)

    rng = np.random.default_rng(0)

    # 1. Geometry: a photo with a black frame; a mask square at a known place must land on the right cells.
    w, h = 640, 400
    yy, xx = np.mgrid[:h, :w]
    disc = (xx - 330) ** 2 + (yy - 200) ** 2 < 180 ** 2
    raw = np.zeros((h, w, 3), dtype=np.uint8)
    raw[disc] = rng.integers(60, 200, size=(int(disc.sum()), 3))
    mask = np.zeros((h, w), dtype=np.uint8)
    mask[150:160, 300:312] = 255
    photo, targets = prepare_pair(Image.fromarray(raw), [mask, np.zeros_like(mask)], 256)
    cols = np.where(disc.any(axis=0))[0]
    rows = np.where(disc.any(axis=1))[0]
    side = max(cols[-1] - cols[0] + 1, rows[-1] - rows[0] + 1)
    to_cell = (256 / side) / STRIDE
    x0 = (300 - cols[0] + (side - (cols[-1] - cols[0] + 1)) // 2) * to_cell
    y0 = (150 - rows[0] + (side - (rows[-1] - rows[0] + 1)) // 2) * to_cell
    ys, xs = np.where(targets[0])
    check("masks follow their photo through crop, pad and resize",
          photo.size == (256, 256) and targets.shape == (2, 64, 64) and len(ys) > 0 and targets[1].sum() == 0
          and abs(xs.min() - int(x0)) <= 1 and abs(ys.min() - int(y0)) <= 1
          and abs(xs.max() - int(x0 + 12 * to_cell)) <= 1 and abs(ys.max() - int(y0 + 10 * to_cell)) <= 1,
          f"cells x {xs.min()}-{xs.max()}, y {ys.min()}-{ys.max()}; expected from x {x0:.1f}, y {y0:.1f}")
    one = np.zeros((h, w), dtype=np.uint8)
    one[200, 330] = 1                                          # a single lesion pixel must survive
    check("a one-pixel lesion still marks a cell", prepare_pair(Image.fromarray(raw), [one], 256)[1].sum() >= 1)

    # 2. Metrics against known answers.
    y = rng.random(5000) < 0.03
    s = rng.normal(size=5000) + 2 * y
    try:
        from sklearn.metrics import average_precision_score
        ref = average_precision_score(y, s)
    except ImportError:                                        # brute force: precision at every lesion cell
        ref = np.mean([(y & (s >= t)).sum() / (s >= t).sum() for t in s[y]])
    check("average precision = the reference value", abs(average_precision(y, s) - ref) < 1e-9)
    cut, f1 = best_f1_cutoff(y, s)
    brute = max(2 * (y & (s >= t)).sum() / ((s >= t).sum() + y.sum()) for t in s)
    check("mark cutoff = the best F1 by brute force", abs(f1 - brute) < 1e-12)
    t = np.zeros((1, 6, 6), dtype=bool)
    t[0, 2, 3] = True
    check("'within one cell' covers the 8 neighbours", dilate(t).sum() == 9 and dilate(t)[0, 1:4, 2:5].all())
    a = torch.arange(64.0).reshape(1, 8, 8)
    views = [sym(a, k) for k in range(8)]
    pooled = [F.max_pool2d(sym(a, k)[None], 2)[0] for k in range(8)]
    check("the 8 turns/flips differ and move a photo and its map together",
          len({tuple(v.flatten().tolist()) for v in views}) == 8
          and all(torch.equal(pooled[k], sym(F.max_pool2d(a[None], 2)[0], k)) for k in range(8)))

    # 3. A tiny end-to-end run: made-up "photos" with two kinds of spots on a frozen random network.
    torch.manual_seed(0)
    with tempfile.TemporaryDirectory() as tmp:
        size = 96
        for split, n in (("train", 24), ("val", 8), ("test", 4)):
            os.makedirs(os.path.join(tmp, "data", split))
        rows = []
        for split, n in (("train", 24), ("val", 8), ("test", 4)):
            for i in range(n):
                img = np.full((size, size, 3), 128, dtype=np.float32) + rng.normal(0, 6, (size, size, 3))
                tg = np.zeros((len(KINDS), size // STRIDE, size // STRIDE), dtype=np.uint8)
                for kind, colour in ((1, (-70, -70, -70)), (2, (90, 90, 10))):       # dark blots, yellow dots
                    for _ in range(int(rng.integers(1, 4))):
                        cy, cx = rng.integers(8, size - 8, 2)
                        r = 5 if kind == 1 else 3
                        spot = (np.mgrid[:size, :size][0] - cy) ** 2 + (np.mgrid[:size, :size][1] - cx) ** 2 <= r * r
                        img[spot] += colour
                        tg[kind] |= block_max(spot, STRIDE).astype(np.uint8)
                Image.fromarray(img.clip(0, 255).astype(np.uint8)).save(os.path.join(tmp, "data", split, f"p{i}.jpg"), quality=95)
                np.save(os.path.join(tmp, "data", split, f"p{i}.npy"), tg)
                rows.append([split, f"p{i}"] + [int(t.sum()) for t in tg])
        with open(os.path.join(tmp, "data", "index.csv"), "w", newline="") as f:
            csv.writer(f).writerows([["split", "image"] + [f"cells_{k}" for k in KINDS]] + rows)
        with open(os.path.join(tmp, "data", "preprocess.json"), "w") as f:
            json.dump({"size": size, "enhance": True, "tight_mask": True}, f)
        run = os.path.join(tmp, "run")
        os.makedirs(run)
        net = build_model(18, "gem")
        torch.save({"model": net.state_dict(), "arch": {"depth": 18, "pool": "gem", "dropout": 0.2}, "size": size,
                    "mean": [0.5, 0.5, 0.5], "std": [0.1, 0.1, 0.1]}, os.path.join(run, "best.pt"))
        ckpt, model = load_run(run, "cpu")
        before = {k: v.clone() for k, v in model.state_dict().items()}
        probe = torch.randn(2, 3, size, size)
        with torch.no_grad():
            score_before = model(probe)
        out = os.path.join(tmp, "poi")
        args = argparse.Namespace(run=run, data=os.path.join(tmp, "data"), out=out, epochs=12, batch=8, lr=3e-3,
                                  quality_mix=0.0,
                                  width=16, seed=0, workers=0, overwrite=False)
        import contextlib
        import io
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            cmd_train(args)
        with open(os.path.join(out, "history.json")) as f:
            hist = json.load(f)
        with open(os.path.join(out, "val_results.json")) as f:
            val = json.load(f)
        check("the head learns the made-up spots (loss falls, AP far above chance)",
              hist[-1]["train_loss"] < 0.8 * hist[0]["train_loss"]
              and all(val["kinds"][k]["ap"] > 5 * val["kinds"][k]["base"] for k in ("HE", "EX")),
              f"loss {hist[0]['train_loss']:.2f} -> {hist[-1]['train_loss']:.2f}; AP HE {val['kinds']['HE']['ap']:.2f} "
              f"(chance {val['kinds']['HE']['base']:.3f}), EX {val['kinds']['EX']['ap']:.2f}")
        # An interrupted run: 5 of the 12 epochs, "stopped", then the same command again finishes the other 7.
        out2 = os.path.join(tmp, "poi_resumed")
        args2 = argparse.Namespace(**{**vars(args), "out": out2})
        loaders = [DataLoader(LesionPhotos(args.data, sp, ckpt, augment=sp == "train"), batch_size=8,
                              shuffle=sp == "train", drop_last=sp == "train") for sp in ("train", "val")]
        settings = {k: getattr(args, k) for k in ("epochs", "batch", "lr", "width", "seed", "quality_mix")}
        settings["run_sha256"] = sha256(os.path.join(run, "best.pt"))
        os.makedirs(out2)

        class Stop(Exception):
            pass

        def stop_after_5(line):
            if line.startswith("epoch   5"):
                raise Stop

        torch.manual_seed(0)
        part = LesionHead(width=16)
        try:
            train_head(model, part, *loaders, 12, 3e-3, log=stop_after_5, last_path=os.path.join(out2, "last.pt"),
                       settings=settings)
        except Stop:
            pass
        with contextlib.redirect_stdout(log):
            cmd_train(args2)
        with open(os.path.join(out2, "history.json")) as f:
            hist2 = json.load(f)
        other_settings = False
        torch.save({"settings": {**settings, "lr": 1.0}}, os.path.join(out2, "last.pt"))
        os.remove(os.path.join(out2, "lesion_head.pt"))
        try:
            with contextlib.redirect_stdout(log):
                cmd_train(args2)
        except SystemExit:
            other_settings = True
        check("an interrupted run continues after its last finished epoch; other settings are refused",
              [h["epoch"] for h in hist2] == list(range(1, 13)) and "continuing an interrupted run after epoch 4"
              in log.getvalue() and not os.path.exists(os.path.join(out2, "lesion_head.pt")) and other_settings)
        with torch.no_grad():
            same_score = torch.equal(model(probe), score_before)
        check("the network is untouched: every weight and its score identical after training the head",
              same_score and all(torch.equal(v, model.state_dict()[k]) for k, v in before.items()))
        head, saved = load_head(out)
        with torch.no_grad():
            shape = tuple(head(stage_features(model, probe)).shape)
        check("the head reloads (weights_only) and draws kinds x S/4 x S/4 maps",
              shape == (2, len(KINDS), size // STRIDE, size // STRIDE) and len(saved["mark_cutoffs"]) == len(KINDS))
        # --quality-mix: half of every training batch gets a made-up camera fault; the lesion maps stay.
        out3 = os.path.join(tmp, "poi_faults")
        with contextlib.redirect_stdout(io.StringIO()):
            cmd_train(argparse.Namespace(**{**vars(args), "out": out3, "epochs": 2, "quality_mix": 0.5}))
        with open(os.path.join(out3, "config.json")) as f:
            cfg3 = json.load(f)
        torch.manual_seed(1)
        xb = next(iter(loaders[0]))[0]
        changed = (QualityMix(0.5, ckpt["mean"], ckpt["std"])(xb) != xb).flatten(1).any(dim=1)
        check("--quality-mix: half of a batch gets a camera fault, the run trains and records it",
              int(changed.sum()) == 4 and cfg3["quality_mix"] == 0.5
              and os.path.exists(os.path.join(out3, "lesion_head.pt")))
        ev = argparse.Namespace(head=out, data=args.data, split="test", batch=8, run=None)
        refused = False
        with contextlib.redirect_stdout(log):
            cmd_eval(ev)
            try:
                cmd_eval(ev)
            except SystemExit:
                refused = True
        check("test photos are scored once, a second time is refused",
              refused and os.path.exists(os.path.join(out, "test_results.json")))
        with contextlib.redirect_stdout(log):
            cmd_show(argparse.Namespace(head=out, data=args.data, split="val", n=3, seed=0, run=None,
                                        out=os.path.join(tmp, "sheet.png")))
        check("the picture sheet is written", os.path.getsize(os.path.join(tmp, "sheet.png")) > 1000)
        other = os.path.join(tmp, "other")
        os.makedirs(other)
        torch.save({"model": build_model(18, "gem").state_dict(), "arch": ckpt["arch"], "size": size,
                    "mean": ckpt["mean"], "std": ckpt["std"]}, os.path.join(other, "best.pt"))
        wrong = False
        try:
            open_head(argparse.Namespace(head=out, data=args.data, run=other))
        except SystemExit:
            wrong = True
        check("a head is refused on a network it was not trained on", wrong)
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="DDR lesion_segmentation folder -> processed photos + cell maps")
    p.add_argument("--src", required=True)
    p.add_argument("--dst", required=True)
    p.add_argument("--size", type=int, default=512)
    p.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    p = sub.add_parser("train", help="train a lesion head on a frozen run")
    p.add_argument("--run", required=True, help="a finished run folder (best.pt); it is not changed")
    p.add_argument("--data", required=True, help="folder from `prepare`")
    p.add_argument("--out", required=True)
    p.add_argument("--epochs", type=int, default=30)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--lr", type=float, default=1e-3)
    p.add_argument("--width", type=int, default=48)
    p.add_argument("--quality-mix", type=float, default=0.0,
                   help="share of every training batch that gets ONE made-up camera fault (quality_mix.py: glare, "
                        "blur, haze, ...), lesion maps unchanged; 0 = off. For photos from the rig.")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--workers", type=int, default=0)
    p.add_argument("--overwrite", action="store_true")
    for name in ("eval", "show"):
        p = sub.add_parser(name)
        p.add_argument("--head", required=True, help="folder from `train`")
        p.add_argument("--data", required=True)
        p.add_argument("--run", default=None, help="the head's run, if it moved (checked by sha256)")
        p.add_argument("--split", default="val", choices=["train", "val", "test"])
        if name == "eval":
            p.add_argument("--batch", type=int, default=8)
        else:
            p.add_argument("--out", required=True)
            p.add_argument("--n", type=int, default=8)
            p.add_argument("--seed", type=int, default=0)
    sub.add_parser("check", help="CPU checks")
    args = ap.parse_args()
    if args.cmd == "check":
        raise SystemExit(0 if checks() else 1)
    {"prepare": cmd_prepare, "train": cmd_train, "eval": cmd_eval, "show": cmd_show}[args.cmd](args)


if __name__ == "__main__":
    main()
