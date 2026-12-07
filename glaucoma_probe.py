"""
Glaucoma arm, step 1 (GLAUCOMA_PLAN.md): how much "referable glaucoma" signal is already in a
FROZEN DR run's features? No network weight changes: the run (e.g. exp15) turns every photo into
its 512 pooled features (the numbers its last layer reads), and a hand-written ridge logistic
regression (screening.fit_logistic) learns glaucoma from them on the TRAINING patients.

Why first: it takes under an hour on the laptop GPU and tells which way to go.
  - High validation AUC: DR training already learned the optic disc; a second output on the
    same features (no extra cost on the Pi) may be enough.
  - Low AUC: DR training threw the disc signal away; a separate glaucoma network (glc1) is needed.

Rules kept: the same patient split as train.py (load_labels + split_by_patient, same
--split-seed), so a later glc1 run is compared on the SAME validation eyes. The ridge strength
is chosen on a held-out slice of TRAINING patients, not on validation. There is no test option
on purpose: the test split is touched once, at the end of the glaucoma arm.

Outputs in --out (refuses a folder that already holds results):
  probe.json            the numbers below + settings
  val_predictions.csv   image, patient, level, score, referred: analyze.py reads it, so
                        `analyze.py <out> runs\\glc1` later compares probe vs network, paired
  probe_weights.npz     the fitted regression (w, b, mu, sd)
  features_<split>.npz  cached features, so a rerun with other settings skips the GPU pass

Readouts (validation, 95% ranges by patient bootstrap):
  AUC of the probe; sensitivity at 95% specificity (the AIROGS challenge's own operating point,
  cutoff chosen on these eyes, so slightly optimistic); for comparison, the AUC of the run's own
  DR score as a glaucoma ranking (does "looks diabetic" already track glaucoma?).

Usage (laptop):
  python glaucoma_probe.py --run runs\\exp15 --labels <retina-data>\\airogs\\airogs_labels.csv
      --images <retina-data>\\airogs\\processed_512_enhanced_tight --out runs\\glc_probe
CPU checks: python glaucoma_probe.py check (also in selftest.py)
"""

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

from screening import fit_logistic, logistic_logit

L2_GRID = (1.0, 10.0, 100.0, 1000.0)
TARGET_SPEC = 0.95


# ---------------------------------------------------------------- numbers (no torch needed)

def auc(sick, score, weight=None):
    """Area under the ROC curve, written out: the chance that a random sick eye scores above a
    random healthy one (ties count half), with optional per-eye weights for the bootstrap."""
    sick = np.asarray(sick, dtype=bool)
    score = np.asarray(score, dtype=np.float64)
    w = np.ones(len(score)) if weight is None else np.asarray(weight, dtype=np.float64)
    order = np.argsort(score, kind="mergesort")
    s, k, ww = score[order], sick[order], w[order]
    # group equal scores: within a group, a sick/healthy pair counts 0.5
    starts = np.r_[0, np.flatnonzero(np.diff(s)) + 1]
    pos = np.add.reduceat(ww * k, starts)
    neg = np.add.reduceat(ww * ~k, starts)
    neg_below = np.cumsum(neg) - neg
    total = pos.sum() * neg.sum()
    return float(((pos * neg_below).sum() + 0.5 * (pos * neg).sum()) / max(total, 1e-12))


def cutoff_at_spec(sick, score, spec=TARGET_SPEC):
    """Lowest cutoff ("refer if score >= cutoff") that still clears at least `spec` of the
    healthy eyes. Lower cutoffs catch more sick eyes, so this is the most sensitive such cutoff."""
    healthy = np.sort(np.asarray(score, dtype=np.float64)[~np.asarray(sick, dtype=bool)])
    k = int(np.ceil(spec * len(healthy) - 1e-9))   # this many healthy eyes must sit BELOW the cutoff
    if k == 0:
        return float(np.min(score))                # no healthy eye needs clearing: refer everyone
    # Just above the k-th lowest healthy score: exactly the k lowest healthy eyes (and any tied
    # with the k-th) are cleared, and every eye above them is referred.
    return float(np.nextafter(healthy[k - 1], np.inf))


def sens_spec(sick, referred, weight=None):
    sick = np.asarray(sick, dtype=bool)
    referred = np.asarray(referred, dtype=bool)
    w = np.ones(len(sick)) if weight is None else np.asarray(weight, dtype=np.float64)
    return (float((w * (referred & sick)).sum() / max((w * sick).sum(), 1e-12)),
            float((w * (~referred & ~sick)).sum() / max((w * ~sick).sum(), 1e-12)))


def patient_bootstrap(patients, n_boot, seed):
    """Per round, how often each eye counts: as often as its patient was drawn."""
    codes, uniques = pd.factorize(pd.Series(patients))
    rng = np.random.default_rng(seed)
    for _ in range(n_boot):
        draw = rng.integers(0, len(uniques), size=len(uniques))
        yield np.bincount(draw, minlength=len(uniques))[codes]


def balanced_weights(y):
    """Sample weights so that both classes count equally in the fit (glaucoma is ~3% of eyes)."""
    y = np.asarray(y, dtype=bool)
    w = np.where(y, 0.5 / max(y.mean(), 1e-12), 0.5 / max(1 - y.mean(), 1e-12))
    return w


def choose_l2(X, y, patients, seed, grid=L2_GRID, inner_frac=0.2):
    """Pick the ridge strength on a held-out slice of TRAINING patients (never validation)."""
    uniq = np.array(sorted(set(patients)))
    rng = np.random.default_rng(seed)
    held = set(rng.choice(uniq, size=max(1, int(len(uniq) * inner_frac)), replace=False))
    inner = np.array([p in held for p in patients])
    results = {}
    for l2 in grid:
        fit = fit_logistic(X[~inner], y[~inner], l2=l2, sample_weight=balanced_weights(y[~inner]))
        results[l2] = auc(y[inner], logistic_logit(X[inner], fit))
    best = max(results, key=lambda k: (results[k], k))      # ties: the stronger penalty
    return best, results


def checks():
    """CPU checks on made-up numbers: AUC against brute force (with ties and weights), the
    95%-specificity cutoff against brute force, and the probe finding a planted signal."""
    rng = np.random.default_rng(0)
    ok = True
    for trial in range(30):
        n = int(rng.integers(5, 60))
        sick = rng.random(n) < 0.3
        sick[0], sick[1] = True, False
        score = rng.integers(0, 6, n).astype(float) if trial % 2 else rng.normal(size=n)
        w = rng.integers(0, 3, n).astype(float)
        w[0] = w[1] = 1
        pairs = [(i, j) for i in range(n) if sick[i] for j in range(n) if not sick[j]]
        num = sum(w[i] * w[j] * (1.0 if score[i] > score[j] else 0.5 if score[i] == score[j] else 0.0)
                  for i, j in pairs)
        den = sum(w[i] * w[j] for i, j in pairs)
        ok &= abs(auc(sick, score, w) - num / den) < 1e-12
        # cutoff: brute force over every candidate, keep the most sensitive one with spec >= 95%
        cut = cutoff_at_spec(sick, score)
        _, spec = sens_spec(sick, score >= cut)
        ok &= spec >= TARGET_SPEC - 1e-12
        cands = np.r_[np.unique(score), np.nextafter(score.max(), np.inf)]
        best = max(sens_spec(sick, score >= c)[0] for c in cands if sens_spec(sick, score >= c)[1] >= TARGET_SPEC)
        ok &= abs(sens_spec(sick, score >= cut)[0] - best) < 1e-12
    # a planted signal in 3 of 64 "features", 4% sick: the probe must find it, the noise must not
    n, d = 4000, 64
    y = rng.random(n) < 0.04
    X = rng.normal(size=(n, d))
    X[:, :3] += 1.2 * y[:, None]
    patients = np.array([f"p{i // 2}" for i in range(n)])
    l2, _ = choose_l2(X, y, patients, seed=0)
    fit = fit_logistic(X[:3000], y[:3000], l2=l2, sample_weight=balanced_weights(y[:3000]))
    a = auc(y[3000:], logistic_logit(X[3000:], fit))
    ok &= a > 0.9
    ok &= abs(auc(y[3000:], rng.normal(size=1000)) - 0.5) < 0.15
    return bool(ok)


# ---------------------------------------------------------------- the laptop run

def main():
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        ok = checks()
        print("PASS" if ok else "FAIL")
        sys.exit(0 if ok else 1)

    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--run", required=True, help="a finished DR run folder (best.pt), e.g. runs\\exp15")
    p.add_argument("--labels", required=True, help="airogs_labels.csv from convert_airogs.py")
    p.add_argument("--images", required=True, help="the preprocessed AIROGS photos (same flags as the run's)")
    p.add_argument("--out", required=True)
    p.add_argument("--split-seed", type=int, default=42, help="same as train.py's, so glc1 sees the same eyes")
    p.add_argument("--max-train-healthy", type=int, default=20000,
                   help="fit on every training eye with glaucoma + this many healthy ones (seeded), to save time")
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--n-boot", type=int, default=2000)
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args()

    import torch
    from torch.utils.data import DataLoader
    from data import load_labels, split_by_patient
    from quality_check import PhotoSet, features, load_run

    if os.path.exists(os.path.join(args.out, "probe.json")):
        raise SystemExit(f"{args.out} already holds results; use a new --out.")
    os.makedirs(args.out, exist_ok=True)

    # Refuse photos preprocessed differently from the run's own training photos.
    prep = os.path.join(args.images, "preprocess.json")
    with open(os.path.join(args.run, "config.json")) as f:
        run_prep = json.load(f).get("preprocess")
    if run_prep and os.path.exists(prep):
        with open(prep) as f:
            mine = json.load(f)
        keys = ("size", "enhance", "tight_mask", "mask_margin")
        if any(mine.get(k) != run_prep.get(k) for k in keys):
            raise SystemExit(f"Photos preprocessed with {[mine.get(k) for k in keys]}, the run's with "
                             f"{[run_prep.get(k) for k in keys]}: preprocess them the same way.")

    df = load_labels(args.labels)
    if set(df["level"]) - {0, 2}:
        raise SystemExit("Expected levels 0/2 only (convert_airogs.py's file).")
    train, val, _ = split_by_patient(df, seed=args.split_seed)     # the test part is not opened
    have = lambda part: part[part["image"].map(lambda n: os.path.exists(os.path.join(args.images, f"{n}.jpg")))]
    train, val = have(train), have(val)
    healthy = train[train["label"] == 0]
    if len(healthy) > args.max_train_healthy:
        healthy = healthy.sample(args.max_train_healthy, random_state=args.seed)
    train = pd.concat([train[train["label"] == 1], healthy]).sort_values("image")
    print(f"Fitting on {len(train)} training eyes ({int(train['label'].sum())} glaucoma); "
          f"validation {len(val)} eyes ({int(val['label'].sum())} glaucoma, {val['patient'].nunique()} patients).")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Device: {device}")
    model, tf = load_run(args.run, device)

    def feats_of(part, name):
        cache = os.path.join(args.out, f"features_{name}.npz")
        if os.path.exists(cache):
            z = np.load(cache, allow_pickle=False)
            if list(z["image"]) == list(part["image"]):
                return z["feats"], z["score"]
        loader = DataLoader(PhotoSet(part["image"], args.images, tf), batch_size=args.batch,
                            num_workers=args.workers)
        f, s = features(model, loader, device)
        np.savez(cache, image=np.array(part["image"]), feats=f, score=s)
        return f, s

    Xtr, _ = feats_of(train, "train")
    Xva, dr_score = feats_of(val, "val")
    ytr, yva = train["label"].to_numpy().astype(bool), val["label"].to_numpy().astype(bool)

    l2, inner = choose_l2(Xtr, ytr, train["patient"].to_numpy(), seed=args.seed)
    fit = fit_logistic(Xtr, ytr, l2=l2, sample_weight=balanced_weights(ytr))
    score = logistic_logit(Xva, fit)
    cut = cutoff_at_spec(yva, score)
    referred = score >= cut

    boot = {"auc": [], "dr_auc": [], "sens": [], "spec": []}
    for w in patient_bootstrap(val["patient"].to_numpy(), args.n_boot, args.seed):
        boot["auc"].append(auc(yva, score, w))
        boot["dr_auc"].append(auc(yva, dr_score, w))
        s, sp = sens_spec(yva, referred, w)
        boot["sens"].append(s)
        boot["spec"].append(sp)
    r95 = lambda v: [float(x) for x in np.percentile(v, [2.5, 97.5])]
    sens, spec = sens_spec(yva, referred)
    result = {
        "run": args.run, "labels": args.labels, "images": args.images, "split_seed": args.split_seed,
        "n_train": int(len(train)), "n_train_glaucoma": int(ytr.sum()),
        "n_val": int(len(val)), "n_val_glaucoma": int(yva.sum()), "n_val_patients": int(val["patient"].nunique()),
        "l2": l2, "l2_inner_auc": {str(k): v for k, v in inner.items()},
        "val_auc": auc(yva, score), "val_auc_95": r95(boot["auc"]),
        "val_dr_score_auc": auc(yva, dr_score), "val_dr_score_auc_95": r95(boot["dr_auc"]),
        "cutoff_at_95_spec": cut, "val_sens": sens, "val_sens_95": r95(boot["sens"]),
        "val_spec": spec, "val_spec_95": r95(boot["spec"]),
        "note": "validation only; the cutoff was chosen on these eyes, so sens/spec are slightly optimistic",
    }
    with open(os.path.join(args.out, "probe.json"), "w") as f:
        json.dump(result, f, indent=2)
    np.savez(os.path.join(args.out, "probe_weights.npz"), w=fit["w"], b=fit["b"], mu=fit["mu"], sd=fit["sd"])
    pd.DataFrame({"image": val["image"], "patient": val["patient"], "level": val["level"],
                  "score": score, "referred": referred}).to_csv(
        os.path.join(args.out, "val_predictions.csv"), index=False)

    print(f"\nRidge strength {l2} (chosen on held-out TRAINING patients: {inner})")
    print(f"Validation, {len(val)} eyes ({int(yva.sum())} glaucoma), 95% ranges by patient bootstrap:")
    print(f"  probe AUC                     {result['val_auc']:.3f}  {np.round(result['val_auc_95'], 3)}")
    print(f"  the run's DR score as ranking {result['val_dr_score_auc']:.3f}  {np.round(result['val_dr_score_auc_95'], 3)}")
    print(f"  at 95% specificity: sensitivity {sens:.1%}  {np.round(result['val_sens_95'], 3)}")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
