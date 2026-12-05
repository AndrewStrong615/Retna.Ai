"""
Pack the EXACT EyePACS photos that the cloud needs for exp15's laptop jobs, into tar files small
enough to drag into the project chat. Nothing is scored here; no test photo is packed.

Why: the cloud has the exp15 run files but not the EyePACS photos (they live only on the laptop).
The four jobs read these photos and no others:
  part "val"      all 5,268 validation photos (val_split.csv):
                  clinic_suite.py (its validation self-check), robustness.py score, rig_finetune.py
                  validate, and quality_check.py fit (2,000 of them for the limits, plus every
                  validation-patient EyeQ photo for the quality-score limit).
  part "quality"  quality_check.py fit only:
                  the 2,000 training photos it samples for the two centres (train_split.csv,
                  pandas sample, random_state 0), and the 8,000 EyeQ photos of TRAINING patients
                  its quality score learns from (random_state 0). This list is made by calling
                  a copy of quality_check.eyeq_photos on the laptop's folders, so it is the same
                  8,000 the laptop would have used, even if some photo were missing there.
EyeQ photos of TEST patients are never opened (eyeq_photos refuses them), as in quality_check.py.

Each tar keeps the folder names (processed_512_enhanced_tight/..., ..._unlabeled/...) and the
folders' preprocess.json, so the cloud can check the preprocessing like the laptop does.
manifest.json (in the first tar and next to the tars) lists every file and the 8,000 in order.

Usage on the laptop (PowerShell), from the repo folder; defaults are the laptop's paths:
    git show origin/claude/project-thread-6qtvto:pack_eyepacs_subset.py | .\\.venv\\Scripts\\python.exe -
Writes %USERPROFILE%\\retina-data\\cloud_upload\\eyepacs_*.tar (each at most --max-mb).
"""

import argparse
import json
import os
import sys
import tarfile

import numpy as np
import pandas as pd


# A copy of quality_check.eyeq_photos (repo version of 2026-12-05), so this script needs no other
# repo file: the laptop's checkout may be older than quality_check.py. Keep the two identical.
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


# MD5 of the EyeQ label files the cloud has (identical to github.com/HzFu/EyeQ data/).
EYEQ_MD5 = {"Label_EyeQ_train.csv": "b682c36cbce65666fdc6f6970e180dc7",
            "Label_EyeQ_test.csv": "aaffe5731ff61868b85ce2ec1978807f"}
HOME = os.path.expanduser("~")
DATA = os.path.join(HOME, "retina-data")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", default=os.path.join("runs", "exp15"))
    p.add_argument("--images", default=os.path.join(DATA, "processed_512_enhanced_tight"))
    p.add_argument("--unlabeled", default=os.path.join(DATA, "processed_512_enhanced_tight_unlabeled"))
    p.add_argument("--eyeq-labels", nargs=2, default=[os.path.join(DATA, "data", "Label_EyeQ_train.csv"),
                                                      os.path.join(DATA, "data", "Label_EyeQ_test.csv")])
    p.add_argument("--out", default=os.path.join(DATA, "cloud_upload"))
    p.add_argument("--max-mb", type=float, default=250, help="largest tar size, in MB")
    # The same numbers as quality_check.py fit's defaults (--n 2000, --n-probe 8000).
    p.add_argument("--n", type=int, default=2000)
    p.add_argument("--n-probe", type=int, default=8000)
    args = p.parse_args()

    # The EyeQ label files may sit elsewhere under retina-data: look for them there once.
    found = {}
    for root, _, files in (os.walk(DATA) if not all(map(os.path.exists, args.eyeq_labels)) else []):
        for f in files:
            if f in ("Label_EyeQ_train.csv", "Label_EyeQ_test.csv"):
                found.setdefault(f, os.path.join(root, f))
    args.eyeq_labels = [e if os.path.exists(e) else found.get(os.path.basename(e), e) for e in args.eyeq_labels]
    # Still missing: download EyeQ's public label files (github.com/HzFu/EyeQ, data/), checked
    # byte for byte against the copies the cloud uses (same MD5).
    for i, e in enumerate(args.eyeq_labels):
        name = os.path.basename(e)
        if os.path.exists(e) or name not in EYEQ_MD5:
            continue
        import hashlib
        import urllib.request
        url = "https://raw.githubusercontent.com/HzFu/EyeQ/master/data/" + name
        print(f"{name} not on this computer: downloading {url}")
        data = urllib.request.urlopen(url, timeout=60).read()
        if hashlib.md5(data).hexdigest() != EYEQ_MD5[name]:
            raise SystemExit(f"{name} from GitHub differs from the cloud's copy; stopping.")
        e = os.path.join(DATA, "data", name)
        os.makedirs(os.path.dirname(e), exist_ok=True)
        with open(e, "wb") as fh:
            fh.write(data)
        args.eyeq_labels[i] = e
    for path in [args.run, args.images, args.unlabeled, *args.eyeq_labels]:
        if not os.path.exists(path):
            raise SystemExit(f"Not found: {path}  (pass the right path with the matching --option)")
    if os.path.isdir(args.out) and os.listdir(args.out):
        raise SystemExit(f"{args.out} is not empty; empty it or pass another --out.")
    os.makedirs(args.out, exist_ok=True)

    split = lambda s: pd.read_csv(os.path.join(args.run, f"{s}_split.csv"), dtype={"image": str})
    val = split("val")
    train2000 = split("train").sample(args.n, random_state=0)["image"]          # quality_check.fit, line for line
    eq = eyeq_photos(args.eyeq_labels, [args.images, args.unlabeled], args.run)
    fit_rows = eq[eq["role"] == "fit"]
    fit_rows = fit_rows.sample(min(args.n_probe, len(fit_rows)), random_state=0)
    lim_rows = eq[eq["role"] == "limit"]
    if not set(lim_rows["name"]) <= set(val["image"]):
        raise SystemExit("Some validation-patient EyeQ photos are not in val_split.csv: different split?")

    # (folder, name) pairs, validation first so its tars can be sent (and used) first.
    folder_of = {args.images: "processed_512_enhanced_tight", args.unlabeled: "processed_512_enhanced_tight_unlabeled"}
    parts = {"val": [(args.images, n) for n in val["image"]]}
    seen = set(val["image"])
    quality = [(args.images, n) for n in train2000 if n not in seen]
    seen |= set(train2000)
    quality += [(f, n) for f, n in zip(fit_rows["folder"], fit_rows["name"]) if n not in seen]
    parts["quality"] = quality

    missing = [os.path.join(f, n + ".jpg") for files in parts.values() for f, n in files
               if not os.path.exists(os.path.join(f, n + ".jpg"))]
    if missing:
        raise SystemExit(f"{len(missing)} photos missing, e.g. {missing[:3]}")

    manifest = {"run": os.path.abspath(args.run), "n_val": len(val), "n_train_sample": len(train2000),
                "eyeq_fit_available": int((eq["role"] == "fit").sum()), "eyeq_limit": len(lim_rows),
                "eyeq_fit_sample_in_order": fit_rows["name"].tolist(),
                "files": {k: [f"{folder_of[f]}/{n}.jpg" for f, n in v] for k, v in parts.items()}}
    man_path = os.path.join(args.out, "manifest.json")
    with open(man_path, "w") as fh:
        json.dump(manifest, fh)

    limit = args.max_mb * 1e6
    written = []
    for part, files in parts.items():
        k, size, tar = 0, 0.0, None
        for f, n in files:
            src = os.path.join(f, n + ".jpg")
            b = os.path.getsize(src)
            if tar is None or size + b > limit:
                if tar is not None:
                    tar.close()
                k += 1
                path = os.path.join(args.out, f"eyepacs_{part}_{k}.tar")
                tar, size = tarfile.open(path, "w"), 0.0
                written.append(path)
                if len(written) == 1:                # the first tar also carries the manifest and recipes
                    tar.add(man_path, arcname="manifest.json")
                    for folder, name in folder_of.items():
                        pj = os.path.join(folder, "preprocess.json")
                        if os.path.exists(pj):
                            tar.add(pj, arcname=f"{name}/preprocess.json")
            tar.add(src, arcname=f"{folder_of[f]}/{n}.jpg")
            size += b
        tar.close()
    total = sum(os.path.getsize(w) for w in written) / 1e6
    print(f"EyePACS photos: {len(parts['val'])} validation + {len(parts['quality'])} for the quality fit "
          f"(training patients only), {total:.0f} MB in {len(written)} tars:")
    for w in written:
        print(f"  {w}  ({os.path.getsize(w) / 1e6:.0f} MB)")
    print("Drag every eyepacs_*.tar into the project chat (the eyepacs_val_* ones first).")


if __name__ == "__main__":
    main()
