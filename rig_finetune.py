"""
Rig-ready fine-tune: a COPY of a finished run (exp15) learns to give the same answer on bench-rig photos
(rig_sim.py) as the original gives on the clean photo. The original run is never changed.

The idea (knowledge distillation, Hinton et al. 2015, used here for robustness: "self-distillation under
corruption"): the frozen original model is the TEACHER. For every training photo it scores the CLEAN version once
(plain view) and that score becomes the target. The STUDENT starts as an exact copy of the teacher and sees, every
step, the clean photo AND a rig version of the same photo; both must land on the teacher's clean score:

    loss = (student(clean) - teacher(clean))^2  +  (student(rig) - teacher(clean))^2   [+ an optional grade term]

  - the first term keeps the student where the teacher was on clean photos (so it does not forget EyePACS);
  - the second teaches it that glare, warm light, a soft lens edge, print texture and sensor noise do not change
    the answer.
No grades are needed, which is why photos from OUTSIDE the clinic study can be used (JSIEC, FIVES), so none of the
study's photos are touched. With `--labels` (e.g. on the laptop with EyePACS training grades) the ordinal grade loss
on the rig view is added too, with the teacher's cutpoints frozen.

A stronger teacher (device plan, phase 4; both switches off by default = the behaviour above):
  --teacher-views 8        the target is the teacher's average over the 8 orientations of the photo (tta.py's views,
                           worth +0.002 to +0.007 AUC on every model tried), so the student learns in ONE view what
                           the teacher needs eight for.
  --teacher-both-eyes W    the target is blended with the same person's OTHER eye: (1 - W) x own + W x fellow, the
                           blend analyze.py --both-eyes uses at scoring time (W = 0.40 on every system so far). The
                           student still sees one eye; the fellow eye only makes the target a steadier label.

Choices, and why:
  - BatchNorm statistics are FROZEN (layers kept in eval mode). With small CPU batches they would be measured
    noisily, and at the rig they are re-measured anyway (AdaBN in screen.py setup). Their scale/shift weights
    still train.
  - Low learning rate (1e-4, a tenth of exp15's peak), short warm-up, cosine to zero, a FIXED number of epochs and
    the LAST epoch is saved: nothing is chosen by looking at the evaluation photos. A 10% "dev" slice of the
    training photos only reports how well the student copies the teacher (clean and rig), for watching the run.
  - The cutoff stored in best.pt is the teacher's (chosen on EyePACS validation for the TEACHER). It is marked as
    not re-chosen; `validate` re-picks it on EyePACS validation (laptop) before the student is used to screen.

Commands
--------
  train     python rig_finetune.py train --teacher runs\\exp15 --clean <preprocessed clean photos>
                --rig <rig_sim.py output> --names train_names.csv --out runs\\rig1
  eval      python rig_finetune.py eval --models runs\\exp15 runs\\rig1 --labels eval_labels.csv
                --clean <clean photos> --rig <rig typical> <rig harsh> --out runs\\rig1_eval [--adabn]
            Paired comparison on the SAME photos: AUC clean and on each rig set, the score shift and spread the rig
            causes, sens/spec on rig photos at the cutoff each model gets on the clean photos. Bootstrap by patient
            (column `patient`, else each photo its own patient).
  validate  python rig_finetune.py validate --run runs\\rig1 --labels runs\\exp15\\val_predictions.csv
                --images <EyePACS processed_512_enhanced_tight>
            EyePACS VALIDATION only (laptop): scores the validation eyes, picks the 90%-sensitivity cutoff there,
            writes val_predictions.csv and puts the cutoff and val AUC into best.pt, so tta.py / screen.py /
            adapt_site.py can use the run like any other.
  check     CPU self-check on made-up photos (also in selftest.py).

This is a SEPARATE ARM (the rig), not part of PREREG.md: it never replaces exp15 in the clinic study or the paper,
and the clinic study's photos (DeepDRiD, SUSTech, Paraguay, IDRiD, APTOS, Messidor-2) are not used for it.
"""

import argparse
import copy
import json
import math
import os
import random
import sys
import time

import numpy as np
import pandas as pd
import torch
from PIL import Image
from sklearn.metrics import roc_auc_score
from torch.utils.data import DataLoader, Dataset

import fast_retina  # Alejandro's C++ for wauc(), scikit-learn when not built
from data import make_transforms
from model import build_model
from train import CumulativeLogitLoss, pick_threshold, save_predictions, sens_spec, write_json

REFERABLE_FROM = 2


# ---------------------------------------------------------------------------------------------- loading

def load_run(path, device):
    """A run folder or a best.pt -> (model in eval mode, its loss module with the cutpoints, checkpoint dict)."""
    ckpt_path = os.path.join(path, "best.pt") if os.path.isdir(path) else path
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    if ckpt.get("target", "ordinal") != "ordinal":
        raise SystemExit(f"{ckpt_path}: only ordinal runs are supported (the grade cutpoints are kept).")
    arch = ckpt.get("arch", {})
    model = build_model(depth=arch.get("depth", 18), pool=arch.get("pool", "avg"),
                        dropout=arch.get("dropout", 0.2)).to(device)
    model.load_state_dict(ckpt["model"])
    model.eval()
    loss_fn = CumulativeLogitLoss(np.arange(5)).to(device)      # any grades: the cutpoints are loaded next
    loss_fn.load_state_dict(ckpt["loss"])
    return model, loss_fn, ckpt, ckpt_path


def rig_files(rig_dir, name):
    """All rig versions of one photo in a rig_sim.py folder: <name>__r0.jpg, <name>__r1.jpg, ..."""
    out, k = [], 0
    while os.path.exists(os.path.join(rig_dir, f"{name}__r{k}.jpg")):
        out.append(os.path.join(rig_dir, f"{name}__r{k}.jpg"))
        k += 1
    return out


def blend_fellow(names, scores, w):
    """The both-eyes teacher: each eye's target becomes (1 - w) x its own score + w x the score of the same person's
    OTHER eye. Names are `<patient>_left` / `<patient>_right`, as in EyePACS. An eye whose fellow eye is not among
    the photos keeps its own score. Returns (targets, how many eyes were blended)."""
    by_name = dict(zip(names, scores))
    out, n = np.array(scores, dtype=np.float64), 0
    for i, name in enumerate(names):
        patient, _, side = name.rpartition("_")
        other = {"left": "right", "right": "left"}.get(side)
        if other and f"{patient}_{other}" in by_name:
            out[i] = (1 - w) * scores[i] + w * by_name[f"{patient}_{other}"]
            n += 1
    return out, n


class PairDataset(Dataset):
    """(clean view, rig view, teacher target, grade) per photo; a random rig version each time it is drawn."""

    def __init__(self, names, clean_dir, rig_dir, targets, grades, transform):
        self.names, self.clean_dir, self.targets, self.grades, self.tf = names, clean_dir, targets, grades, transform
        self.rigs = [rig_files(rig_dir, n) for n in names]

    def __len__(self):
        return len(self.names)

    def __getitem__(self, i):
        clean = Image.open(os.path.join(self.clean_dir, f"{self.names[i]}.jpg")).convert("RGB")
        rig = Image.open(random.choice(self.rigs[i])).convert("RGB")
        return (self.tf(clean), self.tf(rig), torch.tensor(self.targets[i], dtype=torch.float32),
                torch.tensor(self.grades[i], dtype=torch.long))


class PlainDataset(Dataset):
    def __init__(self, paths, transform):
        self.paths, self.tf = paths, transform

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        return self.tf(Image.open(self.paths[i]).convert("RGB"))


def score_paths(model, paths, tf, device, batch=32, workers=0, views=1):
    """Scores for a list of photo files. views=8: average over the 8 orientations of a square (as tta.py)."""
    loader = DataLoader(PlainDataset(paths, tf), batch_size=batch, num_workers=workers)
    out = []
    model.eval()
    with torch.no_grad():
        for x in loader:
            x = x.to(device)
            if views == 1:
                out.append(model(x).float().view(-1).cpu())
            else:
                s = 0
                for flip in (False, True):
                    xf = x.flip(-1) if flip else x
                    for k in range(4):
                        s = s + model(torch.rot90(xf, k, dims=(-2, -1))).float().view(-1)
                out.append((s / 8).cpu())
    return torch.cat(out).numpy().astype(np.float64)


def freeze_batchnorm_stats(model):
    """BatchNorm layers use their saved mean/variance (eval mode) while the rest trains; returns how many."""
    bns = [m for m in model.modules() if isinstance(m, torch.nn.BatchNorm2d)]
    for bn in bns:
        bn.eval()
    return len(bns)


# ---------------------------------------------------------------------------------------------- train

def train_cmd(args):
    torch.manual_seed(args.seed)
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.set_num_threads(args.threads or torch.get_num_threads())
    device = torch.device("cuda" if torch.cuda.is_available() and not args.cpu else "cpu")
    if os.path.exists(os.path.join(args.out, "best.pt")) and not args.overwrite:
        raise SystemExit(f"{args.out} already holds a fine-tuned model; use another --out or --overwrite.")
    os.makedirs(args.out, exist_ok=True)
    teacher, loss_fn, ckpt, ckpt_path = load_run(args.teacher, device)
    for p in loss_fn.parameters():
        p.requires_grad_(False)                                   # the grade cutpoints stay the teacher's

    # Which photos: every name with a clean photo AND at least one rig version.
    names = pd.read_csv(args.names, dtype={"image": str})["image"].tolist()
    have = [n for n in names if os.path.exists(os.path.join(args.clean, f"{n}.jpg")) and rig_files(args.rig, n)]
    if len(have) < len(names):
        print(f"  {len(names) - len(have)} of {len(names)} names have no clean or rig photo; left out.")
    grades = {}
    if args.labels:
        lab = pd.read_csv(args.labels, dtype={"image": str})
        grades = dict(zip(lab["image"], lab["level"]))
        have = [n for n in have if n in grades]
    rng = np.random.default_rng(args.seed)
    order = rng.permutation(len(have))
    n_dev = max(1, int(round(args.dev_share * len(have))))
    dev = [have[i] for i in order[:n_dev]]
    train = [have[i] for i in order[n_dev:]]
    print(f"Device: {device} | teacher {ckpt_path} (epoch {ckpt.get('epoch')}) | "
          f"{len(train)} training photos, {len(dev)} dev photos (watching only)")

    size = ckpt["size"]
    train_tf, eval_tf = make_transforms(size, ckpt["mean"], ckpt["std"], background=tuple(ckpt.get("background", (128,) * 3)))

    # Teacher targets: each CLEAN photo scored once (plain view, or the 8-view average with --teacher-views 8),
    # then optionally blended with the fellow eye's score (--teacher-both-eyes).
    start = time.time()
    t_all = score_paths(teacher, [os.path.join(args.clean, f"{n}.jpg") for n in train + dev], eval_tf, device,
                        batch=args.batch, workers=args.workers, views=args.teacher_views)
    n_blended = 0
    if args.teacher_both_eyes > 0:
        t_all, n_blended = blend_fellow(train + dev, t_all, args.teacher_both_eyes)
    target = dict(zip(train + dev, t_all))
    print(f"Teacher scored {len(t_all)} clean photos in {(time.time() - start) / 60:.1f} min "
          f"({args.teacher_views} view{'s' if args.teacher_views > 1 else ''}"
          + (f", {n_blended} eyes blended with their fellow eye, w = {args.teacher_both_eyes}" if n_blended else "")
          + f"; score mean {t_all.mean():+.2f}, sd {t_all.std():.2f})")

    student = copy.deepcopy(teacher)
    for p in teacher.parameters():
        p.requires_grad_(False)
    params = [p for p in student.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=args.lr, weight_decay=args.wd)
    ds = PairDataset(train, args.clean, args.rig, [target[n] for n in train],
                     [int(grades.get(n, -1)) for n in train], train_tf)
    loader = DataLoader(ds, batch_size=args.batch, shuffle=True, drop_last=True, num_workers=args.workers,
                        persistent_workers=args.workers > 0)
    steps = args.epochs * len(loader)
    warm = min(args.warmup, max(1, steps // 10))

    def lr_at(step):                                           # linear warm-up, then cosine down to zero
        if step < warm:
            return args.lr * (step + 1) / warm
        return args.lr * 0.5 * (1 + math.cos(math.pi * (step - warm) / max(1, steps - warm)))

    dev_clean = [os.path.join(args.clean, f"{n}.jpg") for n in dev]
    dev_rig = [rig_files(args.rig, n)[0] for n in dev]
    dev_t = np.array([target[n] for n in dev])

    def dev_report(model):
        c = score_paths(model, dev_clean, eval_tf, device, batch=args.batch, workers=args.workers)
        r = score_paths(model, dev_rig, eval_tf, device, batch=args.batch, workers=args.workers)
        return {"dev_mse_clean": float(((c - dev_t) ** 2).mean()), "dev_mse_rig": float(((r - dev_t) ** 2).mean()),
                "dev_shift_rig": float((r - dev_t).mean())}

    history = [{"epoch": 0, **dev_report(teacher)}]
    print(f"  epoch 0 (the teacher's plain view against the targets): dev error clean {history[0]['dev_mse_clean']:.3f}, "
          f"rig {history[0]['dev_mse_rig']:.3f}, rig shift {history[0]['dev_shift_rig']:+.3f}")
    step = 0
    for epoch in range(1, args.epochs + 1):
        student.train()
        n_bn = freeze_batchnorm_stats(student)
        t0, sums, n_seen = time.time(), {"clean": 0.0, "rig": 0.0, "grade": 0.0}, 0
        for xc, xr, t, g in loader:
            for group in opt.param_groups:
                group["lr"] = lr_at(step)
            xc, xr, t, g = xc.to(device), xr.to(device), t.to(device), g.to(device)
            s = student(torch.cat([xc, xr])).float().view(-1)          # one pass for both views
            sc, sr = s[: len(t)], s[len(t):]
            l_clean = ((sc - t) ** 2).mean()
            l_rig = ((sr - t) ** 2).mean()
            loss = l_clean + args.rig_weight * l_rig
            l_grade = torch.zeros((), device=device)
            if args.labels and args.label_weight > 0:
                l_grade = loss_fn(sr, g)                 # the loss takes one score per photo (a flat list)
                loss = loss + args.label_weight * l_grade
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            step += 1
            n_seen += len(t)
            sums["clean"] += l_clean.item() * len(t)
            sums["rig"] += l_rig.item() * len(t)
            sums["grade"] += l_grade.item() * len(t)
        row = {"epoch": epoch, "lr_end": lr_at(step - 1), "minutes": (time.time() - t0) / 60,
               "img_per_s": 2 * n_seen / max(time.time() - t0, 1e-9),
               "train_mse_clean": sums["clean"] / n_seen, "train_mse_rig": sums["rig"] / n_seen,
               **({"train_grade_loss": sums["grade"] / n_seen} if args.labels else {}),
               **dev_report(student)}
        history.append(row)
        write_json(os.path.join(args.out, "history.json"), history)
        print(f"  epoch {epoch}: train error clean {row['train_mse_clean']:.3f} rig {row['train_mse_rig']:.3f} | "
              f"dev clean {row['dev_mse_clean']:.3f} rig {row['dev_mse_rig']:.3f} shift {row['dev_shift_rig']:+.3f} | "
              f"{row['minutes']:.1f} min, {row['img_per_s']:.1f} img/s")

    # Save the LAST epoch in train.py's best.pt layout (nothing chosen on any evaluation photo).
    info = {"teacher": os.path.abspath(ckpt_path), "teacher_epoch": ckpt.get("epoch"),
            "teacher_val_auc": ckpt.get("val_auc"), "clean": os.path.abspath(args.clean),
            "rig": os.path.abspath(args.rig), "names": os.path.abspath(args.names),
            "labels": os.path.abspath(args.labels) if args.labels else None, "n_train": len(train), "n_dev": len(dev),
            "epochs": args.epochs, "batch": args.batch, "lr": args.lr, "wd": args.wd, "warmup_steps": warm,
            "rig_weight": args.rig_weight, "label_weight": args.label_weight if args.labels else 0.0,
            "teacher_views": args.teacher_views, "teacher_both_eyes": args.teacher_both_eyes,
            "teacher_eyes_blended": n_blended,
            "batchnorm_stats": f"frozen ({n_bn} layers)", "seed": args.seed, "device": str(device),
            "torch": str(torch.__version__)}   # plain text: a TorchVersion object would stop weights_only loading (tta.py, screen.py)
    rig_json = os.path.join(args.rig, "rig_sim.json")
    if os.path.exists(rig_json):
        with open(rig_json) as f:
            info["rig_sim"] = {k: v for k, v in json.load(f).items() if k in ("sim_version", "strength", "variants", "seed")}
    torch.save({"model": student.state_dict(), "loss": loss_fn.state_dict(), "target": "ordinal",
                "pos_weight": ckpt.get("pos_weight"), "arch": ckpt.get("arch"), "mean": ckpt["mean"],
                "std": ckpt["std"], "size": size, "background": ckpt.get("background"),
                # The teacher's cutoff, NOT re-chosen for the student: `validate` re-picks it on EyePACS validation.
                "threshold": ckpt["threshold"], "threshold_from": "teacher (not re-chosen)",
                "epoch": args.epochs, "val_auc": float("nan"), "ema": 0.0, "rig_finetune": info},
               os.path.join(args.out, "best.pt"))
    # config.json: the teacher's (so preprocessing checks and split seeds carry over) + this fine-tune.
    teacher_cfg = os.path.join(os.path.dirname(ckpt_path), "config.json")
    cfg = {}
    if os.path.exists(teacher_cfg):
        with open(teacher_cfg) as f:
            cfg = json.load(f)
    cfg["rig_finetune"] = info
    write_json(os.path.join(args.out, "config.json"), cfg)
    print(f"Saved {args.out}/best.pt (last epoch), history.json and config.json. Teacher unchanged: {ckpt_path}")


# ---------------------------------------------------------------------------------------------- eval

def bootstrap_rows(patients, n_boot, seed):
    codes, uniques = pd.factorize(pd.Series(patients))
    rng = np.random.default_rng(seed)
    for _ in range(n_boot):
        draw = rng.integers(0, len(uniques), size=len(uniques))
        yield np.bincount(draw, minlength=len(uniques))[codes]


def wauc(sick, score, w=None):
    fast = fast_retina.auc(sick, score, w)            # src/retinafast.cpp when it is built; else scikit-learn
    return fast if fast is not None else float(roc_auc_score(sick, score, sample_weight=w))


def adabn_scores(model, paths, halves, tf, device, args):
    """AdaBN as the rig would use it (screen.py setup): each half is scored by a copy whose BatchNorm statistics
    were re-measured on the OTHER half's photos (plain view, no grades), as external_test.py --adapt-bn."""
    from external_test import adapt_batchnorm
    out = np.zeros(len(paths))
    for h in (0, 1):
        m = copy.deepcopy(model)
        other = [p for p, k in zip(paths, halves) if k != h]
        loader = DataLoader(PlainDataset(other, tf), batch_size=args.batch, num_workers=args.workers)
        adapt_batchnorm(m, ((x, None) for x in loader), device, False)
        idx = np.where(halves == h)[0]
        out[idx] = score_paths(m, [paths[i] for i in idx], tf, device, args.batch, args.workers, args.views)
    return out


def eval_cmd(args):
    torch.set_num_threads(args.threads or torch.get_num_threads())
    device = torch.device("cuda" if torch.cuda.is_available() and not args.cpu else "cpu")
    if os.path.exists(os.path.join(args.out, "eval_results.json")):
        raise SystemExit(f"{args.out} already holds results; each comparison is run once.")
    os.makedirs(args.out, exist_ok=True)
    lab = pd.read_csv(args.labels, dtype={"image": str})
    if "sick" not in lab:
        lab["sick"] = (lab["level"] >= REFERABLE_FROM).astype(int)
    if "patient" not in lab:
        lab["patient"] = lab["image"]
    if "set" not in lab:
        lab["set"] = "all"
    conds = {"clean": [os.path.join(args.clean, f"{n}.jpg") for n in lab["image"]]}
    for d in args.rig:
        tag = os.path.basename(os.path.normpath(d))
        conds[tag] = [rig_files(d, n)[0] if rig_files(d, n) else None for n in lab["image"]]
    keep = np.ones(len(lab), bool)
    for c, paths in conds.items():
        keep &= np.array([p is not None and os.path.exists(p) for p in paths])
    if not keep.all():
        print(f"  {(~keep).sum()} photos lack a clean or rig version; left out.")
    lab = lab[keep].reset_index(drop=True)
    conds = {c: [p for p, k in zip(paths, keep) if k] for c, paths in conds.items()}
    sick = lab["sick"].to_numpy().astype(bool)
    halves = None
    if args.adabn:
        from external_test import two_halves
        halves = two_halves(lab["patient"].tolist(), 0)

    scores, names = {}, []
    for path in args.models:
        model, _, ckpt, ckpt_path = load_run(path, device)
        name = os.path.basename(os.path.normpath(path)).replace("best.pt", "") or path
        names.append(name)
        _, tf = make_transforms(ckpt["size"], ckpt["mean"], ckpt["std"])
        for c, paths in conds.items():
            t0 = time.time()
            scores[(name, c)] = score_paths(model, paths, tf, device, args.batch, args.workers, args.views)
            print(f"  {name} on {c}: {len(paths)} photos in {(time.time() - t0) / 60:.1f} min")
            if args.adabn and c != "clean":
                scores[(name, c + "+adabn")] = adabn_scores(model, paths, halves, tf, device, args)
                print(f"  {name} on {c} with AdaBN (halves)")
    cond_names = list(conds) + ([c + "+adabn" for c in conds if c != "clean"] if args.adabn else [])

    table = lab[["image", "patient", "set", "level", "sick"]].copy()
    for (m, c), s in scores.items():
        table[f"{m}|{c}"] = s
    table.to_csv(os.path.join(args.out, "eval_scores.csv"), index=False)

    results = {"n_photos": int(len(lab)), "n_sick": int(sick.sum()), "views": args.views, "models": names,
               "conditions": cond_names, "per_set": {}, "paired": {}}
    sets = ["all"] + sorted(set(lab["set"])) if lab["set"].nunique() > 1 else ["all"]
    lines = []
    for st in sets:
        idx = np.ones(len(lab), bool) if st == "all" else (lab["set"] == st).to_numpy()
        if sick[idx].all() or (~sick[idx]).all():
            continue
        res = {}
        lines.append(f"\n=== {st}: {idx.sum()} photos, {sick[idx].sum()} sick ===")
        lines.append(f"{'model':<10} {'condition':<24} {'AUC':>6} {'shift':>7} {'spread':>7} {'corr':>5} "
                     f"{'sens@clean cut':>15} {'spec@clean cut':>15} {'referred':>9}")
        for m in names:
            clean = scores[(m, "clean")][idx]
            cut = pick_threshold(sick[idx], clean, 0.90)     # 90% sens on the CLEAN photos (a readout, not a choice)
            for c in cond_names:
                s = scores[(m, c)][idx]
                se, sp = sens_spec(sick[idx], s, cut)
                d = s - clean
                r = {"auc": wauc(sick[idx], s), "shift": float(d.mean()), "spread": float(d.std()),
                     "corr": float(np.corrcoef(clean, s)[0, 1]), "sens_at_clean_cut": se, "spec_at_clean_cut": sp,
                     "referred_at_clean_cut": float((s >= cut).mean())}
                res[f"{m}|{c}"] = r
                lines.append(f"{m:<10} {c:<24} {r['auc']:6.3f} {r['shift']:+7.2f} {r['spread']:7.2f} {r['corr']:5.2f} "
                             f"{se:15.1%} {sp:15.1%} {r['referred_at_clean_cut']:9.1%}")
        results["per_set"][st] = res
        # Paired bootstrap: every other model minus the first (the baseline), per condition; and within each model,
        # rig minus clean (how much AUC the rig costs).
        pat = lab["patient"].to_numpy()[idx]
        boots = {}
        for w in bootstrap_rows(pat, args.n_boot, 0):
            for c in cond_names:
                a = wauc(sick[idx], scores[(names[0], c)][idx], w)
                for m in names[1:]:
                    boots.setdefault((m, c), []).append(wauc(sick[idx], scores[(m, c)][idx], w) - a)
                for m in names:
                    if c != "clean":
                        boots.setdefault((m, c, "cost"), []).append(
                            wauc(sick[idx], scores[(m, c)][idx], w) - wauc(sick[idx], scores[(m, "clean")][idx], w))
        lines.append(f"paired 95% ranges ({args.n_boot} resamples by patient):")
        pr = {}
        for key, vals in boots.items():
            lo, hi = np.percentile(vals, [2.5, 97.5])
            if len(key) == 2:
                m, c = key
                point = res[f"{m}|{c}"]["auc"] - res[f"{names[0]}|{c}"]["auc"]
                label = f"AUC {m} - {names[0]} on {c}"
            else:
                m, c, _ = key
                point = res[f"{m}|{c}"]["auc"] - res[f"{m}|clean"]["auc"]
                label = f"AUC lost by {m} on {c} (vs its clean)"
            pr[label] = {"diff": float(point), "lo": float(lo), "hi": float(hi),
                         "share_above_0": float(np.mean(np.array(vals) > 0))}
            lines.append(f"  {label:<55} {point:+.4f} [{lo:+.4f}, {hi:+.4f}]")
        results["paired"][st] = pr
    text = "\n".join(lines)
    print(text)
    with open(os.path.join(args.out, "eval_report.txt"), "w") as f:
        f.write(text + "\n\nshift = mean(rig score - clean score) per photo; spread = its SD (0 = the rig changes "
                       "nothing); corr = correlation of clean and rig scores; sens/spec/referred at each model's own "
                       "90%-sensitivity cutoff on the CLEAN photos of the same set.\n")
    write_json(os.path.join(args.out, "eval_results.json"), results)
    print(f"\nWrote {args.out}/eval_results.json, eval_report.txt, eval_scores.csv")


# ---------------------------------------------------------------------------------------------- validate

def validate_cmd(args):
    device = torch.device("cuda" if torch.cuda.is_available() and not args.cpu else "cpu")
    ckpt_path = os.path.join(args.run, "best.pt")
    model, loss_fn, ckpt, _ = load_run(args.run, device)
    if "rig_finetune" not in ckpt:
        raise SystemExit(f"{ckpt_path} is not a rig fine-tune; its cutoff was already chosen by train.py.")
    if ckpt.get("threshold_from") == "validation" and not args.overwrite:
        raise SystemExit(f"{ckpt_path} already has its validation cutoff; validation is done once.")
    eyes = pd.read_csv(args.labels, dtype={"image": str, "patient": str})[["image", "patient", "level"]]
    _, tf = make_transforms(ckpt["size"], ckpt["mean"], ckpt["std"])
    s = score_paths(model, [os.path.join(args.images, f"{n}.jpg") for n in eyes["image"]], tf, device,
                    args.batch, args.workers)
    sick = eyes["level"].to_numpy() >= REFERABLE_FROM
    thr = pick_threshold(sick, s, 0.90)
    auc = wauc(sick, s)
    se, sp = sens_spec(sick, s, thr)
    save_predictions(os.path.join(args.run, "val_predictions.csv"), eyes, s, thr, loss_fn, device)
    ckpt.update({"threshold": float(thr), "threshold_from": "validation", "val_auc": float(auc)})
    torch.save(ckpt, ckpt_path)
    print(f"EyePACS validation ({len(eyes)} eyes): AUC {auc:.4f} (teacher {ckpt['rig_finetune'].get('teacher_val_auc')})"
          f" | cutoff {thr:+.4f}: sens {se:.1%}, spec {sp:.1%}\nWrote {args.run}/val_predictions.csv; best.pt updated."
          f"\nCompare with the teacher: python analyze.py runs\\exp15 {args.run} --noise-floor 0.007")


# ---------------------------------------------------------------------------------------------- check

def checks():
    """Made-up photos: the student must start identical to the teacher, learn to close the rig gap, and leave the
    teacher file untouched."""
    import tempfile
    from rig_sim import _cartoon_eye, preprocess_like_training, simulate
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"  [{'ok' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    torch.manual_seed(0)
    with tempfile.TemporaryDirectory() as tmp:
        clean_dir, rig_dir, run = (os.path.join(tmp, d) for d in ("clean", "rig", "teacher"))
        for d in (clean_dir, rig_dir, run):
            os.makedirs(d)
        names = []
        for i in range(12):
            raw = _cartoon_eye(400, seed=i)
            n = f"p{i:02d}"
            names.append(n)
            preprocess_like_training(raw, 64).save(os.path.join(clean_dir, f"{n}.jpg"), quality=95)
            for k in range(2):
                rig, _ = simulate(raw, np.random.default_rng(100 * i + k), "harsh")
                preprocess_like_training(rig, 64).save(os.path.join(rig_dir, f"{n}__r{k}.jpg"), quality=95)
        pd.DataFrame({"image": names}).to_csv(os.path.join(tmp, "names.csv"), index=False)
        model = build_model(18, "gem", 0.2)
        loss_fn = CumulativeLogitLoss(np.array([0, 0, 1, 2, 3, 4]))
        torch.save({"model": model.state_dict(), "loss": loss_fn.state_dict(), "target": "ordinal",
                    "arch": {"depth": 18, "pool": "gem", "dropout": 0.2}, "mean": [0.5] * 3, "std": [0.1] * 3,
                    "size": 64, "background": [128] * 3, "threshold": 0.0, "epoch": 1, "val_auc": 0.5},
                   os.path.join(run, "best.pt"))
        before = open(os.path.join(run, "best.pt"), "rb").read()
        out = os.path.join(tmp, "student")
        ns = argparse.Namespace(teacher=run, clean=clean_dir, rig=rig_dir, names=os.path.join(tmp, "names.csv"),
                                out=out, labels=None, label_weight=0.0, rig_weight=1.0, epochs=3, batch=4,
                                lr=3e-3, wd=0.0, warmup=2, dev_share=0.25, seed=0, workers=0, threads=0, cpu=True,
                                overwrite=False, teacher_views=1, teacher_both_eyes=0.0)
        train_cmd(ns)
        hist = json.load(open(os.path.join(out, "history.json")))
        check("epoch 0 is the teacher itself (dev error on clean photos = 0)", hist[0]["dev_mse_clean"] < 1e-8)
        check(f"training lowers the rig error ({hist[1]['train_mse_rig']:.4f} -> {hist[-1]['train_mse_rig']:.4f})",
              hist[-1]["train_mse_rig"] < hist[1]["train_mse_rig"])
        ck = torch.load(os.path.join(out, "best.pt"))     # weights_only (the default), as tta.py and screen.py load it
        check("best.pt has train.py's layout, marked as a rig fine-tune with the teacher's cutoff not re-chosen",
              {"model", "loss", "arch", "mean", "std", "size", "threshold"} <= set(ck)
              and ck["threshold_from"].startswith("teacher") and "rig_finetune" in ck)
        check("cutpoints are the teacher's", all(torch.equal(ck["loss"][k], loss_fn.state_dict()[k]) for k in ck["loss"]))
        check("teacher file untouched", open(os.path.join(run, "best.pt"), "rb").read() == before)
        try:
            train_cmd(ns)
            check("refuses to overwrite a finished fine-tune", False)
        except SystemExit:
            check("refuses to overwrite a finished fine-tune", True)
        # The stronger teacher: fellow-eye blend by hand, then a run with 8 views + both eyes.
        b, n_b = blend_fellow(["7_left", "7_right", "9_left", "odd"], np.array([1.0, 3.0, 5.0, 2.0]), 0.4)
        check("both-eyes targets: 0.6 own + 0.4 fellow; an eye without its fellow keeps its score",
              np.allclose(b, [1.8, 2.2, 5.0, 2.0]) and n_b == 2)
        pairs = [f"{i // 2}_{'left' if i % 2 == 0 else 'right'}" for i in range(12)]
        for old_name, new_name in zip(names, pairs):              # the same photos under EyePACS-style names
            os.rename(os.path.join(clean_dir, f"{old_name}.jpg"), os.path.join(clean_dir, f"{new_name}.jpg"))
            for k in range(2):
                os.rename(os.path.join(rig_dir, f"{old_name}__r{k}.jpg"), os.path.join(rig_dir, f"{new_name}__r{k}.jpg"))
        names = pairs
        pd.DataFrame({"image": names}).to_csv(os.path.join(tmp, "names.csv"), index=False)
        strong = argparse.Namespace(**{**vars(ns), "out": os.path.join(tmp, "student_strong"), "epochs": 1,
                                       "teacher_views": 8, "teacher_both_eyes": 0.4})
        train_cmd(strong)
        info = torch.load(os.path.join(strong.out, "best.pt"))["rig_finetune"]
        h0 = json.load(open(os.path.join(strong.out, "history.json")))[0]
        check("8-view + both-eyes teacher: recorded in best.pt, all 12 eyes blended, targets differ from the plain view",
              info["teacher_views"] == 8 and info["teacher_both_eyes"] == 0.4 and info["teacher_eyes_blended"] == 12
              and h0["dev_mse_clean"] > 1e-8)
        lab = pd.DataFrame({"image": names, "level": [0, 2] * 6})
        lab.to_csv(os.path.join(tmp, "lab.csv"), index=False)
        # With grades (--labels): the grade loss on the rig view is added. (Until 2026-12-22 no check ran this
        # path, and it crashed on the first step: the loss was handed a column instead of a flat list of scores.)
        graded = argparse.Namespace(**{**vars(ns), "out": os.path.join(tmp, "student_graded"), "epochs": 1,
                                       "labels": os.path.join(tmp, "lab.csv"), "label_weight": 1.0})
        train_cmd(graded)
        hg = json.load(open(os.path.join(graded.out, "history.json")))[-1]
        check(f"with grades: the grade loss is computed and finite ({hg.get('train_grade_loss', float('nan')):.3f})",
              np.isfinite(hg.get("train_grade_loss", float("nan"))) and hg["train_grade_loss"] > 0)
        ev = argparse.Namespace(models=[run, out], labels=os.path.join(tmp, "lab.csv"), clean=clean_dir, rig=[rig_dir],
                                out=os.path.join(tmp, "eval"), views=1, adabn=True, n_boot=50, batch=4, workers=0,
                                threads=0, cpu=True)
        eval_cmd(ev)
        res = json.load(open(os.path.join(tmp, "eval", "eval_results.json")))
        r = res["per_set"]["all"]
        check("eval: teacher and student scored clean, rig and rig+AdaBN",
              {"teacher|clean", "student|clean", "teacher|rig", "student|rig+adabn"} <= set(r))
        check("eval: paired ranges written for student - teacher and for each model's rig cost",
              "AUC student - teacher on rig" in res["paired"]["all"]
              and "AUC lost by teacher on rig (vs its clean)" in res["paired"]["all"])
    print("rig_finetune checks:", "all passed" if ok else "SOME FAILED")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train")
    t.add_argument("--teacher", required=True, help="finished run folder (or its best.pt); never changed")
    t.add_argument("--clean", required=True, help="clean photos, preprocessed like the teacher's (512, enhance, tight)")
    t.add_argument("--rig", required=True, help="rig_sim.py make output for the same photos")
    t.add_argument("--names", required=True, help="CSV with an 'image' column: the training photos")
    t.add_argument("--labels", default=None, help="optional image,level CSV: adds the grade loss on the rig view")
    t.add_argument("--label-weight", type=float, default=1.0)
    t.add_argument("--rig-weight", type=float, default=1.0)
    t.add_argument("--teacher-views", type=int, choices=[1, 8], default=1,
                   help="8 = the target is the teacher's 8-view average (default 1 = plain view)")
    t.add_argument("--teacher-both-eyes", type=float, default=0.0, metavar="W",
                   help="blend each target with the fellow eye's: (1 - W) own + W fellow (default 0 = off)")
    t.add_argument("--out", required=True)
    t.add_argument("--epochs", type=int, default=6)
    t.add_argument("--batch", type=int, default=16)
    t.add_argument("--lr", type=float, default=1e-4)
    t.add_argument("--wd", type=float, default=0.01)
    t.add_argument("--warmup", type=int, default=50, help="warm-up steps")
    t.add_argument("--dev-share", type=float, default=0.10)
    t.add_argument("--seed", type=int, default=0)
    t.add_argument("--overwrite", action="store_true")
    e = sub.add_parser("eval")
    e.add_argument("--models", nargs="+", required=True, help="run folders; the FIRST is the baseline")
    e.add_argument("--labels", required=True, help="CSV: image, level (or sick), optional patient and set")
    e.add_argument("--clean", required=True)
    e.add_argument("--rig", nargs="+", required=True, help="one or more rig_sim.py folders of the same photos")
    e.add_argument("--out", required=True)
    e.add_argument("--views", type=int, choices=[1, 8], default=1)
    e.add_argument("--adabn", action="store_true", help="also score rig photos after AdaBN on the other half")
    e.add_argument("--n-boot", type=int, default=2000)
    v = sub.add_parser("validate")
    v.add_argument("--run", required=True)
    v.add_argument("--labels", required=True, help="the teacher's val_predictions.csv (image, patient, level)")
    v.add_argument("--images", required=True)
    v.add_argument("--overwrite", action="store_true")
    for p in (t, e, v):
        p.add_argument("--workers", type=int, default=0)
        p.add_argument("--threads", type=int, default=0)
        p.add_argument("--cpu", action="store_true")
    for p in (e, v):
        p.add_argument("--batch", type=int, default=32)
    sub.add_parser("check")
    args = ap.parse_args()
    {"train": train_cmd, "eval": eval_cmd, "validate": validate_cmd}.get(args.cmd, lambda a: sys.exit(0 if checks() else 1))(args)


if __name__ == "__main__":
    main()
