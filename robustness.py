"""
How well does a finished run hold up when photo quality drops? Validation eyes only.

    python robustness.py score --run runs\\exp15 --images ...\\processed_512_enhanced_tight
        [--eyeq-labels ...\\Label_EyeQ_train.csv ...\\Label_EyeQ_test.csv] --out runs\\exp15_robust
    python robustness.py compare runs\\exp15_robust runs\\exp18_robust

`score` scores the run's own validation eyes (the eyes in its val_predictions.csv) once as they
are and once under each FIXED made-up camera fault:
  - the seven faults of quality_mix.py at fixed middle strengths (quality_mix.FIXED): blur,
    lowres, haze, glare, crescent, shadow, jpeg; each photo gets the same fault every time (its
    random positions come from the photo's own seed);
  - "e0": the fixed fake camera registered for E0 in PREREG.md (gamma 1.3, blur 1.0, JPEG 40).
and, with EyeQ's labels (Fu et al. 2019: Good / Usable / Reject for EyePACS photos), splits the
CLEAN scores by EyeQ quality: real poor photos, not made-up ones. EyeQ rows of training or test
patients are never used: only names in the run's val_predictions.csv are scored, and the run's
test patients are checked to be absent.

Readouts per camera and per EyeQ group: AUC, and sensitivity / specificity / share referred at
ONE cutoff, the 90%-sensitivity cutoff of the clean scores (as a clinic would have fixed it).
With EyeQ labels it also prints the run's own "quality gap": AUC on Good photos minus AUC on
Usable + Reject photos, with a 95% range by patient bootstrap. PREREG amendment 4b uses exp15's
gap to decide whether exp18 is trained at all (range above 0 and gap >= 0.015).
Plain view (no TTA), float32. Self-check first: the clean AUC must match the run's own
val_predictions.csv within 0.002 (GPU mixed precision vs float32), else it stops.

`compare A B` pairs two `score` folders on the same eyes (same split) and resamples PATIENTS
(2000 times) to give 95% ranges for B - A: AUC per camera and per EyeQ group, the AUC LOST under
each camera (clean minus faulty), and specificity at each run's own clean cutoff.

A caution that matters for reading it: a model trained with --quality-mix has seen these fault
TYPES (at random strengths), so its fake-camera numbers partly measure "learned what it was
shown". The EyeQ groups (real poor photos, never made up) are the fair test of quality
robustness, and the E0 camera is the fair one for MixStyle alone.

Nothing here chooses a threshold or trains anything; it reads validation photos only.
"""

import argparse
import json
import warnings
import os
import zlib

import numpy as np
import pandas as pd
import torch
from PIL import Image
from torch.utils.data import DataLoader, Dataset

from analyze import REFERABLE_FROM, auc, bootstrap_weights, pick_cutoff, sens_spec
from model import build_model
from quality_mix import FAULTS, FIXED, apply_fault, eye_geometry
from site_sim import fake_camera

CAMERAS = ("clean",) + FAULTS + ("e0",)
EYEQ_NAMES = {0: "good", 1: "usable", 2: "reject"}


class CameraPhotos(Dataset):
    """Validation photos, resized like train.py's eval transform, then passed through one camera."""

    def __init__(self, names, folder, size, mean, std, camera, seed):
        self.names, self.folder, self.size, self.camera, self.seed = names, folder, size, camera, seed
        self.mean = torch.tensor(mean, dtype=torch.float32).view(3, 1, 1)
        self.std = torch.tensor(std, dtype=torch.float32).view(3, 1, 1)

    def __len__(self):
        return len(self.names)

    def __getitem__(self, i):
        img = Image.open(os.path.join(self.folder, f"{self.names[i]}.jpg")).convert("RGB")
        if img.size != (self.size, self.size):
            img = img.resize((self.size, self.size), Image.BILINEAR)   # transforms.Resize's default
        if self.camera == "e0":
            img = fake_camera(img)
        x = torch.from_numpy(np.asarray(img, dtype=np.float32).copy()).permute(2, 0, 1)
        if self.camera in FAULTS:
            rng = np.random.default_rng([self.seed, zlib.crc32(self.names[i].encode()), FAULTS.index(self.camera)])
            x = apply_fault(x, self.camera, eye_geometry(x), FIXED[self.camera], lambda: float(rng.random()))
        return (x / 255 - self.mean) / self.std


@torch.no_grad()
def scores(model, loader, device):
    model.eval()
    return np.concatenate([model(x.to(device)).float().cpu().numpy() for x in loader]).astype(np.float64)


def eyeq_quality(paths, names):
    """EyeQ grade (0 good, 1 usable, 2 reject) per validation name, NaN where EyeQ has no label."""
    q = pd.concat([pd.read_csv(p) for p in paths], ignore_index=True)
    if not {"image", "quality"} <= set(q.columns):
        raise SystemExit("EyeQ label files need columns image,quality (Label_EyeQ_train.csv / _test.csv).")
    q["name"] = q["image"].astype(str).str.replace(r"\.(jpeg|jpg|png)$", "", regex=True)
    q = q.drop_duplicates("name").set_index("name")["quality"]
    return pd.Series(names).map(q).to_numpy(dtype=float)


def readout(sick, score, cut):
    """AUC, sensitivity, specificity, share referred at a fixed cutoff."""
    referred = score >= cut
    sens, spec = sens_spec(sick, referred)
    a = auc(sick, score) if 0 < sick.sum() < len(sick) else float("nan")
    return {"n": int(len(sick)), "n_sick": int(sick.sum()), "auc": a, "sensitivity": sens,
            "specificity": spec, "referred": float(referred.mean())}


def score_cmd(args):
    out_json = os.path.join(args.out, "robustness.json")
    if os.path.exists(out_json):
        raise SystemExit(f"{out_json} exists: this run was already checked here.")
    val = pd.read_csv(os.path.join(args.run, "val_predictions.csv"), dtype={"image": str, "patient": str},
                      converters={"score": float})
    test_split = os.path.join(args.run, "test_split.csv")
    if os.path.exists(test_split):
        test_p = set(pd.read_csv(test_split, dtype={"image": str})["image"].str.split("_").str[0])
        if test_p & set(val["patient"]):
            raise SystemExit("val_predictions.csv shares patients with the run's test split; refusing.")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ckpt = torch.load(os.path.join(args.run, "best.pt"), map_location=device)
    arch = ckpt.get("arch", {})
    model = build_model(depth=arch.get("depth", 18), pool=arch.get("pool", "avg"),
                        dropout=arch.get("dropout", 0.2)).to(device)
    model.load_state_dict(ckpt["model"])
    names = val["image"].tolist()
    sick = val["level"].to_numpy() >= REFERABLE_FROM
    workers = args.workers if args.workers is not None else min(8, os.cpu_count() or 1)

    table = val[["image", "patient", "level"]].copy()
    table["sick"] = sick
    for cam in CAMERAS:
        ds = CameraPhotos(names, args.images, ckpt["size"], ckpt["mean"], ckpt["std"], cam, args.seed)
        table[f"score_{cam}"] = scores(model, DataLoader(ds, batch_size=args.batch, num_workers=workers), device)
        print(f"  scored {len(names)} validation eyes: {cam}")
        if cam == "clean":
            own, mine = auc(sick, val["score"].to_numpy()), auc(sick, table["score_clean"].to_numpy())
            corr = float(np.corrcoef(val["score"], table["score_clean"])[0, 1])
            print(f"  self-check: AUC {mine:.4f} vs the run's own {own:.4f}, score correlation {corr:.4f}")
            if abs(mine - own) > 0.002 or corr < 0.999:
                raise SystemExit("Self-check FAILED: wrong --images folder or a different preprocessing.")
    clean = table["score_clean"].to_numpy()
    cut = pick_cutoff(sick, clean, args.target_sensitivity)
    result = {"run": os.path.abspath(args.run), "images": os.path.abspath(args.images), "device": str(device),
              "epoch": ckpt.get("epoch"), "seed": args.seed, "cutoff": cut, "fixed_faults": FIXED,
              "e0_camera": "gamma 1.3, blur 1.0, JPEG 40 (site_sim.fake_camera)", "cameras": {}}
    print(f"\n{'camera':10s} {'AUC':>7s} {'lost':>7s} {'sens':>7s} {'spec':>7s} {'referred':>9s} {'median shift':>13s}")
    for cam in CAMERAS:
        s = table[f"score_{cam}"].to_numpy()
        r = readout(sick, s, cut)
        r["median_score_shift"] = float(np.median(s - clean))
        result["cameras"][cam] = r
        print(f"{cam:10s} {r['auc']:7.4f} {result['cameras']['clean']['auc'] - r['auc']:+7.4f} "
              f"{r['sensitivity']:7.1%} {r['specificity']:7.1%} {r['referred']:9.1%} {r['median_score_shift']:+13.3f}")
    if args.eyeq_labels:
        table["eyeq"] = eyeq_quality(args.eyeq_labels, names)
        result["eyeq"] = {}
        print(f"\nEyeQ quality (clean scores; {int(table['eyeq'].notna().sum())} of {len(table)} validation "
              "eyes have an EyeQ label)")
        groups = {**{v: table["eyeq"] == k for k, v in EYEQ_NAMES.items()},
                  "lower": table["eyeq"].isin([1, 2])}
        for gname, m in groups.items():
            m = m.to_numpy()
            if m.sum() == 0:
                continue
            r = readout(sick[m], clean[m], cut)
            result["eyeq"][gname] = r
            print(f"  {gname:7s} n {r['n']:5d} ({r['n_sick']:4d} sick)  AUC {r['auc']:.4f}  "
                  f"sens {r['sensitivity']:.1%}  spec {r['specificity']:.1%}")
        # The quality gap of THIS run: AUC on Good photos minus AUC on lower-quality (Usable + Reject)
        # photos, with a patient-bootstrap 95% range. It answers "is this model fragile on real poor
        # photos at all?" (PREREG amendment 4b: exp18 is only trained if the gap is real).
        good, lower = (table["eyeq"] == 0).to_numpy(), table["eyeq"].isin([1, 2]).to_numpy()
        if 0 < sick[good].sum() < good.sum() and 0 < sick[lower].sum() < lower.sum():
            gap = result["eyeq"]["good"]["auc"] - result["eyeq"]["lower"]["auc"]
            draws = []
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                for w in bootstrap_weights(table["patient"].to_numpy(), 2000, args.seed):
                    g, l = good & (w > 0), lower & (w > 0)
                    if 0 < sick[g].sum() < g.sum() and 0 < sick[l].sum() < l.sum():
                        draws.append(auc(sick[g], clean[g], w[g]) - auc(sick[l], clean[l], w[l]))
            lo, hi = np.percentile(draws, [2.5, 97.5])
            result["eyeq_gap"] = {"good_minus_lower_auc": gap, "range95": [float(lo), float(hi)],
                                  "n_resamples": len(draws)}
            print(f"  quality gap (AUC good - lower): {gap:+.4f}   95% range [{lo:+.4f}, {hi:+.4f}]")
    os.makedirs(args.out, exist_ok=True)
    table.to_csv(os.path.join(args.out, "robustness_scores.csv"), index=False)
    with open(out_json, "w") as f:
        json.dump(result, f, indent=2)
    print(f"\nWrote {args.out}. Compare two runs: python robustness.py compare <A> <B>")


def compare_cmd(args):
    tabs, cuts = [], []
    for folder in (args.a, args.b):
        t = pd.read_csv(os.path.join(folder, "robustness_scores.csv"), dtype={"image": str, "patient": str})
        with open(os.path.join(folder, "robustness.json")) as f:
            cuts.append(json.load(f)["cutoff"])
        tabs.append(t.set_index("image").sort_index())
    a, b = tabs
    if list(a.index) != list(b.index):
        raise SystemExit("The two folders scored different eyes (different splits?): no paired comparison.")
    sick, patients = a["sick"].to_numpy(bool), a["patient"].to_numpy()
    rows = []                                         # (label, function of (table, cutoff, weights) -> number)
    for cam in CAMERAS:
        rows.append((f"AUC {cam}", lambda t, c, w, cam=cam: auc(sick, t[f"score_{cam}"].to_numpy(), w)))
    for cam in CAMERAS[1:]:
        rows.append((f"AUC lost {cam}", lambda t, c, w, cam=cam: auc(sick, t["score_clean"].to_numpy(), w)
                     - auc(sick, t[f"score_{cam}"].to_numpy(), w)))
    for cam in CAMERAS:
        rows.append((f"spec {cam}", lambda t, c, w, cam=cam: sens_spec(sick, t[f"score_{cam}"].to_numpy() >= c, w)[1]))
        rows.append((f"sens {cam}", lambda t, c, w, cam=cam: sens_spec(sick, t[f"score_{cam}"].to_numpy() >= c, w)[0]))
    if "eyeq" in a and "eyeq" in b:
        q = a["eyeq"].to_numpy()
        for gname, m in {**{v: q == k for k, v in EYEQ_NAMES.items()}, "lower": np.isin(q, [1, 2])}.items():
            if 0 < sick[m].sum() < m.sum():
                rows.append((f"AUC eyeq {gname}", lambda t, c, w, m=m: auc(
                    sick[m], t["score_clean"].to_numpy()[m], None if w is None else w[m])))
    warnings.filterwarnings("ignore", message=".*samples in y_true.*")   # same reason, said once below
    point = {lab: (f(a, cuts[0], None), f(b, cuts[1], None)) for lab, f in rows}
    boots = {lab: [] for lab, _ in rows}
    for w in bootstrap_weights(patients, args.n_boot, args.seed):
        for lab, f in rows:
            try:
                boots[lab].append(f(b, cuts[1], w) - f(a, cuts[0], w))
            except ValueError:                        # a resample without both classes in a small group
                pass
    print(f"A = {args.a}\nB = {args.b}\n{len(a)} validation eyes, {len(set(patients))} patients, "
          f"{args.n_boot} patient resamples. 'lost' = clean AUC minus faulty AUC (smaller = sturdier).\n")
    print(f"{'readout':22s} {'A':>8s} {'B':>8s} {'B - A':>8s}  95% range         B better in")
    out = {}
    for lab, _ in rows:
        va, vb = point[lab]
        d = np.array(boots[lab])
        d = d[np.isfinite(d)]                        # small groups: resamples missing a class give no AUC
        if len(d) == 0:
            continue
        lo, hi = np.percentile(d, [2.5, 97.5])
        better = float(np.mean(d < 0)) if lab.startswith("AUC lost") else float(np.mean(d > 0))
        out[lab] = {"a": va, "b": vb, "diff": vb - va, "low": float(lo), "high": float(hi), "b_better": better}
        print(f"{lab:22s} {va:8.4f} {vb:8.4f} {vb - va:+8.4f}  [{lo:+.4f}, {hi:+.4f}]  {better:6.0%}")
    print("(Ranges use only the resamples where both sick and healthy eyes were drawn.)")
    if "AUC eyeq lower" in out:
        r = out["AUC eyeq lower"]
        print(f"\nReal poorer photos (EyeQ usable + reject): B - A AUC {r['diff']:+.4f} [{r['low']:+.4f}, "
              f"{r['high']:+.4f}]: {'range above 0' if r['low'] > 0 else 'range not above 0'}")
    if args.out:
        with open(args.out, "w") as f:
            json.dump({"a": os.path.abspath(args.a), "b": os.path.abspath(args.b), "n_boot": args.n_boot,
                       "readouts": out}, f, indent=2)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score", help="score a run's validation eyes clean and under fixed faults")
    s.add_argument("--run", required=True)
    s.add_argument("--images", required=True, help="the run's preprocessed training folder (validation photos)")
    s.add_argument("--eyeq-labels", nargs="+", default=None, help="Label_EyeQ_train.csv Label_EyeQ_test.csv")
    s.add_argument("--out", required=True)
    s.add_argument("--target-sensitivity", type=float, default=0.90)
    s.add_argument("--seed", type=int, default=0, help="the faults' fixed per-photo seed (keep 0 to pair runs)")
    s.add_argument("--batch", type=int, default=32)
    s.add_argument("--workers", type=int, default=None)
    c = sub.add_parser("compare", help="paired comparison of two score folders")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--n-boot", type=int, default=2000)
    c.add_argument("--seed", type=int, default=0)
    c.add_argument("--out", default=None, help="also write the numbers to this JSON file")
    args = p.parse_args()
    score_cmd(args) if args.cmd == "score" else compare_cmd(args)


if __name__ == "__main__":
    main()
