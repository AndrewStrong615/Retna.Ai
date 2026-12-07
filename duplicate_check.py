"""
Glaucoma arm, step 4 (GLAUCOMA_PLAN.md): are any AIROGS validation/test photos the SAME photo as one of
our Kaggle 2015 EyePACS photos? Both sets come from the EyePACS screening program, so a few people
could be in both. exp15 trained on some of those photos (DR grades only) and pre1 pretrained on them,
so a glaucoma network started from exp15 would have "seen" such a photo before it is used to judge it.
Leaving them out keeps the glaucoma validation and test fair.

How (no grades read):
  1. Every photo -> the run's 512 pooled features, scaled to length 1 (direction only).
  2. For each AIROGS validation/test photo, the most similar EyePACS photo (cosine similarity, the dot
     product of two length-1 vectors: 1 = identical direction).
  3. A yardstick from photos known to be DIFFERENT: the two eyes of the same EyePACS patient (as alike
     as two different photos get: same person, same camera, same day). The similarity cutoff is
     their 99.9th percentile, or `--min-cos` if higher.
  4. Pairs above the cutoff are compared pixel by pixel (64x64 grey thumbnails, correlation), in all 8
     turns/flips of the square, since a duplicate may be stored mirrored or rotated. A pair counts as
     a duplicate if the best correlation is >= `--min-corr` (0.97).

Outputs in --out: candidates.csv (every pair above the cutoff, with both numbers), duplicates.csv
(column image: the AIROGS photos to leave out), check.json (counts, cutoffs, yardstick).
To leave them out WITHOUT changing the split: move their preprocessed files into another folder
(`--move-to`). train.py and glaucoma_probe.py split all labelled patients first and then drop eyes
whose photo is missing, so every other eye keeps its split.

Usage (laptop):
  python duplicate_check.py --run runs\\exp15 --labels <airogs>\\airogs_labels.csv
      --images <airogs>\\processed_512_enhanced_tight
      --eyepacs <retina-data>\\processed_512_enhanced_tight <retina-data>\\processed_512_enhanced_tight_unlabeled
      --out runs\\glc_dupes [--move-to <airogs>\\duplicates_removed]
CPU checks: python duplicate_check.py check (also in selftest.py)
"""

import argparse
import json
import os
import shutil
import sys

import numpy as np
import pandas as pd
from PIL import Image


def unit(f):
    """Scale each row to length 1, so a dot product is the cosine of the angle between two rows."""
    f = np.asarray(f, dtype=np.float32)
    return f / np.maximum(np.linalg.norm(f, axis=1, keepdims=True), 1e-12)


def nearest(a, b, chunk=2048):
    """For each row of a (length-1 rows), the index and cosine of the most similar row of b.
    Done in chunks so a 30k x 90k comparison never builds the whole table in memory."""
    idx = np.empty(len(a), dtype=np.int64)
    cos = np.empty(len(a), dtype=np.float32)
    for s in range(0, len(a), chunk):
        sim = a[s:s + chunk] @ b.T
        idx[s:s + chunk] = sim.argmax(axis=1)
        cos[s:s + chunk] = sim[np.arange(len(sim)), idx[s:s + chunk]]
    return idx, cos


def fellow_cosines(names, feats):
    """Cosine between the two eyes of each patient named '<patient>_left/right' (the yardstick)."""
    pos = {n: i for i, n in enumerate(names)}
    pairs = [(pos[f"{p}_left"], pos[f"{p}_right"]) for p in {n.split("_")[0] for n in names}
             if f"{p}_left" in pos and f"{p}_right" in pos]
    if not pairs:
        return np.array([])
    i, j = np.array(pairs).T
    return (feats[i] * feats[j]).sum(axis=1)


def thumb(path, size=64):
    """A small grey copy, centred and scaled to spread 1, for pixel correlation."""
    a = np.asarray(Image.open(path).convert("L").resize((size, size), Image.Resampling.BILINEAR), dtype=np.float64)
    a -= a.mean()
    return a / max(a.std(), 1e-9)


def eight(a):
    """The 8 turns/flips of a square picture."""
    out = []
    for k in range(4):
        r = np.rot90(a, k)
        out += [r, r[:, ::-1]]
    return out


def best_corr(t1, t2):
    """Highest pixel correlation between thumbnail t1 and any of t2's 8 turns/flips."""
    return float(max((t1 * v).mean() for v in eight(t2)))


def checks():
    """CPU checks: nearest() against brute force, the yardstick pairing, and best_corr finding a
    flipped/turned copy while two different pictures stay low."""
    rng = np.random.default_rng(0)
    a, b = unit(rng.normal(size=(50, 16))), unit(rng.normal(size=(300, 16)))
    idx, cos = nearest(a, b, chunk=7)
    full = a @ b.T
    ok = (idx == full.argmax(axis=1)).all() and np.allclose(cos, full.max(axis=1), atol=1e-6)
    names = ["1_left", "1_right", "2_left", "3_right", "3_left"]
    f = unit(rng.normal(size=(5, 8)))
    fc = fellow_cosines(names, f)
    ok &= len(fc) == 2 and np.allclose(sorted(fc), sorted([f[0] @ f[1], f[3] @ f[4]]), atol=1e-6)
    pic = rng.normal(size=(64, 64))
    pic = (pic - pic.mean()) / pic.std()
    other = rng.normal(size=(64, 64))
    other = (other - other.mean()) / other.std()
    ok &= best_corr(pic, np.rot90(pic, 3)[:, ::-1]) > 0.999
    ok &= best_corr(pic, other) < 0.2
    return bool(ok)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        ok = checks()
        print("PASS" if ok else "FAIL")
        sys.exit(0 if ok else 1)
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--run", required=True, help="the run whose features are compared, e.g. runs\\exp15")
    p.add_argument("--labels", required=True, help="airogs_labels.csv")
    p.add_argument("--images", required=True, help="preprocessed AIROGS photos")
    p.add_argument("--eyepacs", nargs="+", required=True, help="preprocessed Kaggle 2015 EyePACS folders")
    p.add_argument("--out", required=True)
    p.add_argument("--split-seed", type=int, default=42, help="train.py's, to find the validation/test eyes")
    p.add_argument("--min-cos", type=float, default=0.97, help="lowest similarity cutoff, whatever the yardstick says")
    p.add_argument("--min-corr", type=float, default=0.97, help="pixel correlation for a duplicate")
    p.add_argument("--move-to", default=None, help="move the duplicates' preprocessed AIROGS files here")
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()

    import torch
    from torch.utils.data import DataLoader
    from data import load_labels, split_by_patient
    from quality_check import PhotoSet, features, load_run

    if os.path.exists(os.path.join(args.out, "check.json")):
        raise SystemExit(f"{args.out} already holds results; use a new --out.")
    os.makedirs(args.out, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model, tf = load_run(args.run, device)

    def feats(names, folders):
        loader = DataLoader(PhotoSet(names, folders, tf), batch_size=args.batch, num_workers=args.workers)
        return unit(features(model, loader, device)[0])

    df = load_labels(args.labels)
    _, val, test = split_by_patient(df, seed=args.split_seed)
    a = pd.concat([val, test])
    a = a[a["image"].map(lambda n: os.path.exists(os.path.join(args.images, f"{n}.jpg")))]
    b_names, b_dirs = [], []
    for d in args.eyepacs:
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".jpg"):
                b_names.append(fn[:-4])
                b_dirs.append(d)
    print(f"AIROGS validation + test photos: {len(a)}; EyePACS photos: {len(b_names)}; device {device}")
    fa = feats(a["image"].tolist(), args.images)
    fb = feats(b_names, b_dirs)

    fellow = fellow_cosines(b_names, fb)
    cut = max(args.min_cos, float(np.percentile(fellow, 99.9)) if len(fellow) else args.min_cos)
    idx, cos = nearest(fa, fb)
    cand = np.flatnonzero(cos >= cut)
    rows = []
    for i in cand:
        j = idx[i]
        corr = best_corr(thumb(os.path.join(args.images, f"{a['image'].iloc[i]}.jpg")),
                         thumb(os.path.join(b_dirs[j], f"{b_names[j]}.jpg")))
        rows.append({"image": a["image"].iloc[i], "eyepacs": b_names[j], "cos": float(cos[i]), "corr": corr,
                     "duplicate": corr >= args.min_corr})
    cands = pd.DataFrame(rows, columns=["image", "eyepacs", "cos", "corr", "duplicate"])
    cands.to_csv(os.path.join(args.out, "candidates.csv"), index=False)
    dupes = cands[cands["duplicate"]][["image"]]
    dupes.to_csv(os.path.join(args.out, "duplicates.csv"), index=False)
    info = {"run": args.run, "n_airogs_val_test": int(len(a)), "n_eyepacs": len(b_names),
            "fellow_eye_pairs": int(len(fellow)),
            "fellow_cos_percentiles": {str(q): float(np.percentile(fellow, q)) for q in (50, 99, 99.9)} if len(fellow) else {},
            "cos_cutoff": cut, "min_corr": args.min_corr, "n_candidates": int(len(cands)),
            "n_duplicates": int(len(dupes)), "moved_to": args.move_to}
    with open(os.path.join(args.out, "check.json"), "w") as f:
        json.dump(info, f, indent=2)
    print(json.dumps(info, indent=2))
    if args.move_to and len(dupes):
        os.makedirs(args.move_to, exist_ok=True)
        for n in dupes["image"]:
            shutil.move(os.path.join(args.images, f"{n}.jpg"), os.path.join(args.move_to, f"{n}.jpg"))
        print(f"Moved {len(dupes)} photos to {args.move_to}; every other eye keeps its split.")


if __name__ == "__main__":
    main()
