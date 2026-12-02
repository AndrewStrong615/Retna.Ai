"""
Does the quality gate flag the photos people call unreadable, and NOT the sick ones? And what
does the whole screener (gate + "unsure, refer" tiers) answer on a graded clinic?

Measured on a clinic whose photos carry a DR grade AND a human quality label (DeepDRiD's open
part: train + eval, 1,600 photos, "Overall quality" 0 = low, 1 = good). Nothing here is fitted
on the clinic: the gate's reference (quality_check.py fit) and the tiers' cutoffs come from the
run's own training/validation photos. The grades and quality labels only JUDGE. DeepDRiD's
sealed part is refused (it is for the final screener run).

Two ways of computing the network's numbers on the clinic photos, both reported:
  plain   the run as trained;
  adabn   the photos are split by patient into two halves (external_test.two_halves, seed 0);
          each half is measured by a copy whose BatchNorm statistics were re-measured on the
          OTHER half (AdaBN as a clinic would do it; no photo measures itself).
Plus, for "adabn", the unfamiliar-photo clouds re-fitted on the clinic (as screen.py's set-up
does): the other half's features, grouped by the adapted model's own decision (score >= cutoff,
no grade read), one half of them for the clouds and the other half for the limit.

Readouts (results.json; per-photo numbers in photos.csv):
  1. For every measure (higher = worse): AUC for "low quality" (want high) and AUC for "sick"
     (want 0.5: a gate that tracks disease is a disease detector, not a quality check), with
     95% ranges by patient bootstrap.
  2. The gate as decided, version 2 and version 1: share of photos flagged among low/good
     quality and among healthy/sick, and by reason. "v2" uses every limit as set on the run's
     validation photos; "v2_site" places the quality-score limit on the OTHER half's photos so
     that the same share is flagged as on validation (screen.py --gate-limits site); the
     same for the unfamiliar-photo limit.
  3. Does the gate remove the photos the DR model gets wrong? DR AUC and sensitivity /
     specificity at the 90%-sensitivity cutoff on passed vs flagged photos, and on good vs low
     quality photos (does quality matter to this model at all?).
  4. The screener's four answers (cannot_read / clear / unsure_refer / refer; tiers from
     screening.conformal_cutoffs on the run's validation scores), with the v2 and v2_site gates:
     how many sick photos are told "clear" (missed), how much work is left for people.

Usage (after `python quality_check.py fit --run R --images <R's photos> --degrade` or --eyeq-...):
  python gate_study.py --run R --clinic-labels deepdrid/deepdrid_labels.csv
      --clinic-images deepdrid/processed_512_enhanced_tight --out runs/gate_deepdrid_R
"""

import argparse
import copy
import json
import os

import numpy as np
import pandas as pd
import torch

from analyze import auc, bootstrap_weights, load_predictions, pick_cutoff, sens_spec
from external_test import adapt_batchnorm, check_recipe, two_halves
from quality_check import (PhotoSet, class_distance, features, fit_class_clouds, gate_flags, gate_measures,
                           load_run, measure, site_limits)
from screening import conformal_cutoffs, tier_readouts, tiers
from site_study import load_clinic
from torch.utils.data import DataLoader

# measure -> sign that makes "higher = worse" (small eye area / little detail are the bad ends;
# eye area is two-sided in the gate, but for an AUC the small end is the one that matters)
MEASURES = {"eye_area": -1, "detail": -1, "feature_distance": 1, "class_distance": 1, "quality_logit": 1,
            "clinic_distance": 1}


def boot_auc(y, s, patients, n_boot, seed):
    """AUC with a 95% range by patient bootstrap (rounds where a class is missing are skipped)."""
    y = np.asarray(y, dtype=bool)
    vals = []
    for w in bootstrap_weights(patients, n_boot, seed):
        if (w[y] > 0).any() and (w[~y] > 0).any():
            vals.append(auc(y, s, w))
    return {"auc": auc(y, s), "lo": float(np.percentile(vals, 2.5)), "hi": float(np.percentile(vals, 97.5))}


def rate(mask, within):
    within = np.asarray(within, dtype=bool)
    return float(np.asarray(mask, dtype=bool)[within].mean()) if within.any() else float("nan")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--run", required=True, help="a run with quality_ref.pt (quality_check.py fit)")
    p.add_argument("--clinic-labels", required=True, help="CSV: image, level, and the quality column")
    p.add_argument("--clinic-images", required=True)
    p.add_argument("--quality-column", default="quality")
    p.add_argument("--low-quality", type=float, nargs="+", default=[0],
                   help="values of the quality column that mean LOW quality (DeepDRiD: 0)")
    p.add_argument("--sealed", default=None, help="CSV of photos that must never be scored here")
    p.add_argument("--out", required=True)
    p.add_argument("--alpha-sick", type=float, default=0.05, help="tiers: share of sick eyes allowed 'clear'")
    p.add_argument("--alpha-healthy", type=float, default=0.05, help="tiers: share of healthy eyes allowed 'refer'")
    p.add_argument("--target-sensitivity", type=float, default=0.90)
    p.add_argument("--quantile", type=float, default=0.01, help="clinic-refit clouds: limit quantile")
    p.add_argument("--n-boot", type=int, default=500)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--batch", type=int, default=32)
    p.add_argument("--workers", type=int, default=0)
    args = p.parse_args()
    if os.path.exists(os.path.join(args.out, "results.json")):
        raise SystemExit(f"{args.out} already holds results; use a new --out.")
    os.makedirs(args.out, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    torch.manual_seed(args.seed)

    ref = torch.load(os.path.join(args.run, "quality_ref.pt"), map_location="cpu")
    if ref.get("version", 1) < 2:
        raise SystemExit("quality_ref.pt is version 1; fit it again with the current quality_check.py.")
    check_recipe(args.run, args.clinic_images)
    model, tf = load_run(args.run, device)
    val = load_predictions(args.run, "val")
    vs, vsick = val["score"].to_numpy(), val["sick"].to_numpy()
    cut = pick_cutoff(vsick, vs, args.target_sensitivity)
    t_sick, t_healthy = conformal_cutoffs(vs, vsick, args.alpha_sick, args.alpha_healthy)
    print(f"Run's validation: 90%-sensitivity cutoff {cut:+.4f}; tiers clear < {t_sick:+.4f}, refer > {t_healthy:+.4f}")

    clinic = load_clinic(args.clinic_labels, args.sealed, args.clinic_images)
    if args.quality_column not in clinic:
        raise SystemExit(f"{args.clinic_labels} has no column {args.quality_column}.")
    clinic = clinic[clinic[args.quality_column].notna()].reset_index(drop=True)
    clinic["low_q"] = clinic[args.quality_column].isin(args.low_quality)
    clinic["half"] = two_halves(clinic["patient"].to_numpy(), args.seed)
    names, sick, lowq, patients = clinic["image"], clinic["sick"].to_numpy(), clinic["low_q"].to_numpy(), clinic["patient"]
    print(f"Clinic: {len(clinic)} photos, {clinic['patient'].nunique()} patients, {sick.mean():.1%} sick, "
          f"{lowq.mean():.1%} low quality (low-quality share: healthy {rate(lowq, ~sick):.1%}, sick {rate(lowq, sick):.1%})")

    # ---- plain: the run as trained
    f0, s0, area, detail = measure(model, PhotoSet(names, args.clinic_images, tf), tf, device, args.batch, args.workers)
    variants = {"plain": {"feats": f0, "score": s0}}

    # ---- adabn: each half measured by a copy adapted on the other half
    fa, sa = np.zeros_like(f0), np.zeros_like(s0)
    refit = np.full(len(clinic), np.nan)
    other_feats = {"adabn": [None, None]}                 # each half's set-up photos, measured by its adapted copy
    rng = np.random.default_rng(args.seed)
    for h in (0, 1):
        other, this = np.flatnonzero(clinic["half"] != h), np.flatnonzero(clinic["half"] == h)
        adapted = copy.deepcopy(model)
        adapt_batchnorm(adapted, DataLoader(PhotoSet(names.iloc[other], args.clinic_images, tf),
                                            batch_size=args.batch, num_workers=args.workers), device, False)
        fa[this], sa[this] = features(adapted, DataLoader(PhotoSet(names.iloc[this], args.clinic_images, tf),
                                                          batch_size=args.batch, num_workers=args.workers), device)
        f_other, s_other = features(adapted, DataLoader(PhotoSet(names.iloc[other], args.clinic_images, tf),
                                                        batch_size=args.batch, num_workers=args.workers), device)
        # clinic-refit clouds, as screen.py's set-up: groups = the adapted model's own decision
        order = rng.permutation(len(other))
        a_idx, b_idx = order[: len(order) // 2], order[len(order) // 2:]
        grp = (s_other[a_idx] >= cut).astype(int)
        if len(set(grp.tolist())) < 2:
            grp = np.zeros_like(grp)
        means, prec = fit_class_clouds(f_other[a_idx], grp)
        lim = np.quantile(class_distance(f_other[b_idx], means, prec), 1 - args.quantile)
        refit[this] = class_distance(fa[this], means, prec) / lim       # > 1 = beyond the clinic's own limit
        other_feats["adabn"][h] = f_other
        del adapted
    variants["adabn"] = {"feats": fa, "score": sa}

    results = {"run": os.path.abspath(args.run), "clinic": {"photos": len(clinic), "patients": int(patients.nunique()),
               "sick": int(sick.sum()), "low_quality": int(lowq.sum())},
               "cutoff": cut, "tiers": {"t_sick": t_sick, "t_healthy": t_healthy, "alpha_sick": args.alpha_sick,
                                        "alpha_healthy": args.alpha_healthy},
               "probe": ref.get("probe_info"), "limits": ref["limits"], "variants": {}}
    photos = clinic[["image", "patient", "level", args.quality_column, "sick", "low_q", "half"]].copy()
    for vname, v in variants.items():
        m = gate_measures(ref, v["feats"], area, detail)
        if vname == "adabn":
            m["clinic_distance"] = refit
        fl = gate_flags(m, ref["limits"])
        fl_v1 = gate_flags(m.drop(columns=["class_distance", "quality_logit"], errors="ignore"), ref["limits_v1"])
        gates = {"v2": fl, "v1": fl_v1}
        if "class_distance_flag_share" in ref["limits"]:
            # --gate-limits site: each half's limits placed on the OTHER half (its set-up photos)
            parts = []
            for h in (0, 1):
                this, other = clinic["half"].to_numpy() == h, clinic["half"].to_numpy() != h
                f_set = other_feats[vname][h] if vname in other_feats else v["feats"][other]
                lim_h = site_limits(gate_measures(ref, f_set, area[other], detail[other]), ref["limits"])
                parts.append(gate_flags(m[this], lim_h))
            gates["v2_site"] = pd.concat(parts).loc[m.index]
        score = v["score"]
        r = {"measures": {}, "gate": {}, "dr": {}, "screener": {}}
        # 1. measures, threshold-free
        for k, sign in MEASURES.items():
            if k in m:
                r["measures"][k] = {"low_quality": boot_auc(lowq, sign * m[k].to_numpy(), patients, args.n_boot, args.seed),
                                    "sick": boot_auc(sick, sign * m[k].to_numpy(), patients, args.n_boot, args.seed)}
        # 2. the gate as decided
        for gname, g in gates.items():
            flagged = ~g["ok"].to_numpy()
            r["gate"][gname] = {"flagged": float(flagged.mean()),
                                "flagged_low_quality": rate(flagged, lowq), "flagged_good_quality": rate(flagged, ~lowq),
                                "flagged_healthy": rate(flagged, ~sick), "flagged_sick": rate(flagged, sick),
                                "sick_share_of_flagged": rate(sick, flagged),
                                "by_reason": g.loc[~g["ok"], "reason"].value_counts().to_dict()}
        if vname == "adabn":
            flagged = (~gates.get("v2_site", fl)["ok"].to_numpy()) | (refit > 1)
            r["gate"]["v2_clinic_refit"] = {"flagged": float(flagged.mean()),
                                            "flagged_low_quality": rate(flagged, lowq),
                                            "flagged_good_quality": rate(flagged, ~lowq),
                                            "flagged_healthy": rate(flagged, ~sick), "flagged_sick": rate(flagged, sick)}
        # 3. DR model on passed / flagged and on good / low quality photos
        passed = fl["ok"].to_numpy()
        for part, sel in (("all", np.ones(len(sick), bool)), ("passed", passed), ("flagged", ~passed),
                          ("good_quality", ~lowq), ("low_quality", lowq)):
            if sel.sum() >= 10 and 0 < sick[sel].sum() < sel.sum():
                se, sp = sens_spec(sick[sel], score[sel] >= cut)
                r["dr"][part] = {"photos": int(sel.sum()), "auc": auc(sick[sel], score[sel]), "sens": se, "spec": sp,
                                 "errors": float(((score[sel] >= cut) != sick[sel]).mean())}
        # 4. the screener's answers, with each version-2 gate
        tier = tiers(score, t_sick, t_healthy)
        r["screener"] = {"tiers_all_photos": tier_readouts(sick, tier)}
        for gname in [g for g in gates if g.startswith("v2")]:
            ok = gates[gname]["ok"].to_numpy()
            answer = np.where(~ok, "cannot_read", np.where(tier == "unsure", "unsure_refer", tier))
            counts = pd.Series(answer).value_counts(normalize=True).to_dict()
            r["screener"][gname] = {
                "answers": {k: float(counts.get(k, 0.0)) for k in ("clear", "refer", "unsure_refer", "cannot_read")},
                "missed_sick_told_clear": rate(answer == "clear", sick), "to_a_person": float((answer != "clear").mean()),
                "tiers_passed_photos": tier_readouts(sick[ok], tier[ok])}
            photos[f"{vname}_answer_{gname}"] = answer
        results["variants"][vname] = r
        photos = photos.join(pd.concat([m, fl], axis=1).add_prefix(vname + "_")).assign(**{f"{vname}_score": score})

        print(f"\n=== {vname} ===")
        print("  measure            AUC low quality [95%]      AUC sick [95%]   (higher = worse; sick: want 0.5)")
        for k, d in r["measures"].items():
            lq, sk = d["low_quality"], d["sick"]
            print(f"  {k:18s} {lq['auc']:.3f} [{lq['lo']:.3f}-{lq['hi']:.3f}]   {sk['auc']:.3f} [{sk['lo']:.3f}-{sk['hi']:.3f}]")
        for gname, g in r["gate"].items():
            print(f"  gate {gname:15s}: flags {g['flagged']:.1%} | low quality {g['flagged_low_quality']:.1%}, good "
                  f"{g['flagged_good_quality']:.1%} | healthy {g['flagged_healthy']:.1%}, sick {g['flagged_sick']:.1%}"
                  + (f" | {g['by_reason']}" if "by_reason" in g else ""))
        for part, d in r["dr"].items():
            print(f"  DR on {part:13s} ({d['photos']:4d}): AUC {d['auc']:.3f}, sens {d['sens']:.1%}, spec {d['spec']:.1%}, "
                  f"errors {d['errors']:.1%}")
        t = r["screener"]["tiers_all_photos"]
        print(f"  tiers, all photos: sick told clear {t['missed']:.1%}, healthy told refer {t['healthy_referred']:.1%}, "
              f"cleared {t['cleared']:.1%}, unsure {t['unsure']:.1%}")
        for gname in [g for g in r["screener"] if g.startswith("v2")]:
            s = r["screener"][gname]
            a = s["answers"]
            print(f"  screener with gate {gname}: clear {a['clear']:.1%}, refer {a['refer']:.1%}, unsure "
                  f"{a['unsure_refer']:.1%}, cannot read {a['cannot_read']:.1%} | sick told clear "
                  f"{s['missed_sick_told_clear']:.1%} | to a person {s['to_a_person']:.1%}")

    photos.to_csv(os.path.join(args.out, "photos.csv"), index=False)
    with open(os.path.join(args.out, "results.json"), "w") as f:
        json.dump(results, f, indent=2, default=float)
    print(f"\nWrote {args.out}/results.json and photos.csv")


if __name__ == "__main__":
    main()
