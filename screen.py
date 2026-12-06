"""
The screener as one tool: set it up at a new clinic with UNGRADED photos, then give every
photo one of four answers:

    cannot_read    the photo does not look like one the model can read (quality gate; the
                   `reason` column says which check: unusual_eye_area, low_detail, low_quality,
                   unfamiliar)
    clear          only "healthy" is plausible for this score
    refer          only "sick" is plausible
    unsure_refer   both (or neither) are plausible, or the 8 views of the photo disagree about
                   the side of the 90%-sensitivity cutoff: send to a person

Two commands:

  setup   (once per clinic/camera)  --tta-run runs\\exp15_tta --images <a few hundred ungraded
          clinic photos, preprocessed> --out runs\\clinic_X
     1. AdaBN: a copy of the model re-measures its BatchNorm statistics on the photos
        (as adapt_site.py; no weight trained, no grade read).
     2. Quality gate. With the run's version-2 quality_ref.pt (python quality_check.py fit
        ... --eyeq-labels ... or --degrade), its limits are used as they are, all set on EyePACS
        (picture checks, the learned quality score, the healthy/sick-aware unfamiliar check);
        --gate-features says whether the gate reads the unadapted run's features (default) or
        the ADAPTED model's: on the CPU stand-in (CLAUDE.md, "Quality gate v2") adapted features
        moved the quality score so far that the EyePACS limit flagged 99% of a clinic's photos.
        --gate-limits site (default) places the quality-score and unfamiliar-photo limits on the
        set-up photos so that each flags the same share as on EyePACS validation (the fixed
        EyePACS limits flagged 16-41% of a new camera's photos on the stand-in, good ones too);
        --gate-limits eyepacs keeps them fixed. Picture checks always keep their EyePACS limits.
        Without a version-2 reference, the old "quality reset" is kept: the unfamiliar cloud is
        re-measured on the clinic's own photos with the adapted model (half the photos give the
        cloud, the other half set the limit, --quality-quantile) and the picture limits come
        from a version-1 quality_ref.pt or from the clinic photos.
     3. Everything the system chose on EyePACS VALIDATION is copied, unchanged: the score
        scale, the 90%-sensitivity cutoff and the "unsure" rule. --unsure-rule conformal
        (default): two cutoffs with at most --alpha-sick of sick validation eyes below the
        first ("clear") and at most --alpha-healthy of healthy ones above the second
        ("refer"), screening.conformal_cutoffs; a promise per class, so it does not depend on
        the clinic's disease rate. --unsure-rule band: the old band around the cutoff holding
        --unsure-share of validation eyes. Either way, 8 views disagreeing about the side of
        the cutoff also make a photo unsure.
  screen  --site runs\\clinic_X --images <photos> --out answers.csv

What this is NOT: a measurement. No grades are read. How well each part works is measured by
site_study.py (set-up methods, unsure readouts) and, once, on a sealed clinic (plan step S5).
"""

import argparse
import copy
import json
import os

import numpy as np
import pandas as pd
import torch

from adapt_site import eval_size_of, load_model, loader_for, photos_in
from analyze import validation_choices
from data import make_transforms
from external_test import adapt_batchnorm, check_recipe, source_run
from quality_check import (distance, features, fit_cloud, flags, gate_flags, gate_measures, picture_measures,
                           site_limits)
from screening import conformal_cutoffs, tiers, unsure_band, unsure_flags
from train import write_json
from tta import eight_views


@torch.no_grad()
def views_and_features(model, loader, device, use_amp):
    """Per photo: the 8 TTA view scores (8, n) and the 512 pooled features (plain view)."""
    model.eval()
    all_views, feats = [], []
    for x, _ in loader:
        x = x.to(device, non_blocking=True)
        vs = []
        for v in eight_views(x):
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=use_amp):
                vs.append(model(v.contiguous()).float().cpu())
        all_views.append(torch.stack(vs))
        h = model.stages(model.stem(x))
        feats.append(model.pool(h).flatten(1).float().cpu())
    return torch.cat(all_views, dim=1).double().numpy(), torch.cat(feats).double().numpy()


def setup(args):
    site_path = os.path.join(args.out, "site.json")
    if os.path.exists(site_path):
        raise SystemExit(f"{site_path} exists: this clinic was already set up. Use a new --out.")
    photos = photos_in(args.images)
    if len(photos) < args.min_photos:
        raise SystemExit(f"Only {len(photos)} photos; need at least {args.min_photos} (--min-photos).")
    choices = validation_choices([args.tta_run], False, False, args.target_sensitivity)
    (mean, sd), = choices["stats"]
    val_std = choices["combined"]                       # standardized validation TTA scores
    val_sick = choices["val"]["sick"].to_numpy()
    cut = float(choices["cut"])
    band = unsure_band(val_std, cut, args.unsure_share)
    t_sick, t_healthy = conformal_cutoffs(val_std, val_sick, args.alpha_sick, args.alpha_healthy)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    use_amp = device.type == "cuda"
    run = source_run(args.tta_run)
    check_recipe(run, args.images)
    ckpt = torch.load(os.path.join(run, "best.pt"), map_location=device)
    model = load_model(ckpt, device)
    size = eval_size_of(args.tta_run, ckpt)
    _, tf = make_transforms(size, ckpt["mean"], ckpt["std"])
    adapted = copy.deepcopy(model)
    if args.adabn == "on":
        adapt_batchnorm(adapted, loader_for(photos, args.images, tf, args, use_amp), device, use_amp)
    else:
        # --adabn off: keep the run's own BatchNorm statistics. For a rig fine-tune (rig_finetune.py, e.g. rig1),
        # which learned the rig with those statistics frozen, re-measuring them cost AUC on simulated rig photos
        # (0.916 -> 0.873, CLAUDE.md "Rig arm"). The set-up photos are then only used by the quality gate.
        print("AdaBN off: the model keeps its own BatchNorm statistics.")
    os.makedirs(args.out, exist_ok=True)
    torch.save(dict(ckpt, model={k: v.cpu() for k, v in adapted.state_dict().items()},
                    adapted={"from": os.path.abspath(run), "n_photos": len(photos) if args.adabn == "on" else 0,
                             "adabn": args.adabn == "on"}),
               os.path.join(args.out, "model.pt"))

    eyepacs_ref = os.path.join(run, "quality_ref.pt")
    ref0 = torch.load(eyepacs_ref, map_location="cpu") if os.path.exists(eyepacs_ref) else None
    if ref0 is not None and ref0.get("version", 1) >= 2:
        # Version-2 gate: every limit set on EyePACS (quality_check.py fit); nothing re-measured here.
        gate_net = model if args.gate_features == "plain" else adapted
        if args.gate_features == "plain":
            torch.save({k: v.cpu() for k, v in model.state_dict().items()}, os.path.join(args.out, "gate_model.pt"))
        limits = dict(ref0["limits"])
        if args.gate_limits == "site":
            f_setup, _ = features(gate_net, loader_for(photos, args.images, tf, args, use_amp), device)
            pics = np.array([picture_measures(os.path.join(args.images, f"{n}.jpg")) for n in photos["image"]])
            limits = site_limits(gate_measures(ref0, f_setup, pics[:, 0], pics[:, 1]), limits)
        torch.save(dict(ref0, limits=limits), os.path.join(args.out, "quality_site.pt"))
        gate = {"version": 2, "features": args.gate_features, "limits_from": args.gate_limits, "from": eyepacs_ref,
                "limits": limits, "probe": ref0.get("probe_info")}
    else:
        # Old "quality reset": cloud from one half of the set-up photos, limit from the other half.
        order = np.random.default_rng(args.seed).permutation(len(photos))
        half_a, half_b = photos.iloc[np.sort(order[: len(order) // 2])], photos.iloc[np.sort(order[len(order) // 2:])]
        f_a, _ = features(adapted, loader_for(half_a, args.images, tf, args, use_amp), device)
        f_b, _ = features(adapted, loader_for(half_b, args.images, tf, args, use_amp), device)
        c_mean, c_prec = fit_cloud(f_a)
        q = args.quality_quantile
        limits = {"distance_max": float(np.quantile(distance(f_b, c_mean, c_prec), 1 - q))}
        if ref0 is not None:
            limits.update({k: ref0["limits"][k] for k in ("eye_area_min", "eye_area_max", "detail_min")})
            picture_source = eyepacs_ref
        else:
            pics = np.array([picture_measures(os.path.join(args.images, f"{n}.jpg")) for n in photos["image"]])
            limits.update({"eye_area_min": float(np.quantile(pics[:, 0], q / 2)),
                           "eye_area_max": float(np.quantile(pics[:, 0], 1 - q / 2)),
                           "detail_min": float(np.quantile(pics[:, 1], q))})
            picture_source = "the set-up photos (no quality_ref.pt in the run)"
        torch.save({"mean": torch.from_numpy(c_mean), "precision": torch.from_numpy(c_prec), "limits": limits},
                   os.path.join(args.out, "quality_site.pt"))
        gate = {"version": 1, "features": "adapted", "limits": limits, "picture_limits_from": picture_source}
    photos[["image"]].to_csv(os.path.join(args.out, "setup_photos.csv"), index=False)
    write_json(site_path, {"tta_run": os.path.abspath(args.tta_run), "run": os.path.abspath(run),
                           "eval_size": int(size), "n_setup": len(photos), "scale": [float(mean), float(sd)],
                           "cutoff": cut, "unsure_rule": args.unsure_rule,
                           "tiers": {"t_sick": t_sick, "t_healthy": t_healthy, "alpha_sick": args.alpha_sick,
                                     "alpha_healthy": args.alpha_healthy},
                           "unsure_band": band, "unsure_share": args.unsure_share,
                           "gate": gate, "quality_limits": gate["limits"], "adabn": args.adabn == "on",
                           "target_sensitivity": args.target_sensitivity})
    rule = (f"tiers: clear < {t_sick:+.4f}, refer > {t_healthy:+.4f}" if args.unsure_rule == "conformal"
            else f"unsure band +-{band:.4f}")
    print(f"Set up on {len(photos)} ungraded photos: AdaBN {'done' if args.adabn == 'on' else 'off'}, quality gate version {gate['version']} "
          f"({gate['features']} features). Cutoff {cut:+.4f} and {rule} (standardized score), all from EyePACS validation.")


def screen(args):
    with open(os.path.join(args.site, "site.json")) as f:
        site = json.load(f)
    if os.path.exists(args.out):
        raise SystemExit(f"{args.out} exists; choose a new file name.")
    check_recipe(site["run"], args.images)
    table = photos_in(args.images)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    use_amp = device.type == "cuda"
    ckpt = torch.load(os.path.join(args.site, "model.pt"), map_location=device)
    model = load_model(ckpt, device)
    _, tf = make_transforms(site["eval_size"], ckpt["mean"], ckpt["std"])
    views, feats = views_and_features(model, loader_for(table, args.images, tf, args, use_amp), device, use_amp)
    mean, sd = site["scale"]
    views = (views - mean) / sd                          # each view on the validation scale
    score = views.mean(axis=0)
    cut = site["cutoff"]
    gate = site.get("gate", {"version": 1})
    q = torch.load(os.path.join(args.site, "quality_site.pt"), map_location="cpu")
    pics = np.array([picture_measures(os.path.join(args.images, f"{n}.jpg")) for n in table["image"]])
    if gate["version"] >= 2:
        if gate["features"] == "plain":                  # the gate reads the unadapted run's features
            plain = load_model(dict(ckpt, model=torch.load(os.path.join(args.site, "gate_model.pt"),
                                                           map_location=device)), device)
            feats, _ = features(plain, loader_for(table, args.images, tf, args, use_amp), device)
        fl = gate_flags(gate_measures(q, feats, pics[:, 0], pics[:, 1]), q["limits"])
    else:
        f1 = flags(distance(feats, q["mean"].numpy(), q["precision"].numpy()), pics[:, 0], pics[:, 1], q["limits"])
        fl = pd.DataFrame({"unfamiliar": f1[:, 0], "unusual_eye_area": f1[:, 1], "low_detail": f1[:, 2],
                           "low_quality": False})
        fl["ok"] = ~f1.any(axis=1)
        fl["reason"] = np.where(f1[:, 1], "unusual_eye_area", np.where(f1[:, 2], "low_detail",
                                                                       np.where(f1[:, 0], "unfamiliar", "")))
    readable = fl["ok"].to_numpy()
    disagree = unsure_flags(score, cut, 0.0, views)                  # band 0: view disagreement only
    if site.get("unsure_rule", "band") == "conformal":
        tier = tiers(score, site["tiers"]["t_sick"], site["tiers"]["t_healthy"])
        tier = np.where(disagree & (tier != "unsure"), "unsure", tier)
    else:
        unsure = unsure_flags(score, cut, site["unsure_band"], views)
        tier = np.where(unsure, "unsure", np.where(score >= cut, "refer", "clear"))
    answer = np.where(~readable, "cannot_read", np.where(tier == "unsure", "unsure_refer", tier))
    out = table[["image"]].assign(answer=answer, reason=np.where(readable, "", fl["reason"]), score=score,
                                  views_agree=~disagree, unusual_features=fl["unfamiliar"].to_numpy(),
                                  unusual_eye_area=fl["unusual_eye_area"].to_numpy(),
                                  low_detail=fl["low_detail"].to_numpy(), low_quality=np.asarray(fl["low_quality"]))
    out.to_csv(args.out, index=False)
    counts = pd.Series(answer).value_counts().reindex(["clear", "refer", "unsure_refer", "cannot_read"], fill_value=0)
    print(f"{len(out)} photos: " + ", ".join(f"{k} {v} ({v / len(out):.0%})" for k, v in counts.items())
          + f". Wrote {args.out}.")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("setup")
    a.add_argument("--tta-run", required=True, help="the model's <run>_tta folder (cutoff on validation TTA scores)")
    a.add_argument("--images", required=True, help="ungraded set-up photos from the clinic, preprocessed")
    a.add_argument("--out", required=True)
    a.add_argument("--min-photos", type=int, default=200)
    a.add_argument("--adabn", choices=["on", "off"], default="on",
                   help="re-measure BatchNorm on the set-up photos (on, default). Off for a rig fine-tune like rig1.")
    a.add_argument("--unsure-rule", choices=["conformal", "band"], default="conformal")
    a.add_argument("--alpha-sick", type=float, default=0.05, help="conformal: sick validation eyes allowed 'clear'")
    a.add_argument("--alpha-healthy", type=float, default=0.05, help="conformal: healthy validation eyes allowed 'refer'")
    a.add_argument("--unsure-share", type=float, default=0.10, help="band: validation eyes inside the band")
    a.add_argument("--gate-features", choices=["plain", "adapted"], default="plain",
                   help="version-2 gate: read the unadapted run's features or the AdaBN-adapted model's")
    a.add_argument("--gate-limits", choices=["site", "eyepacs"], default="site",
                   help="version-2 gate: quality-score and unfamiliar limits placed on the set-up photos (same share "
                        "flagged as on EyePACS validation) or kept as set on EyePACS")
    a.add_argument("--quality-quantile", type=float, default=0.01, help="old gate only (no version-2 quality_ref.pt)")
    a.add_argument("--target-sensitivity", type=float, default=0.90)
    a.add_argument("--seed", type=int, default=0)
    s = sub.add_parser("screen")
    s.add_argument("--site", required=True)
    s.add_argument("--images", required=True)
    s.add_argument("--out", required=True)
    for q in (a, s):
        q.add_argument("--batch", type=int, default=32)
        q.add_argument("--workers", type=int, default=0)
    args = p.parse_args()
    setup(args) if args.cmd == "setup" else screen(args)


if __name__ == "__main__":
    main()
