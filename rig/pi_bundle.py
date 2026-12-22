"""
Pack a finished run into a folder the Raspberry Pi can use without PyTorch (rig/pi_screen.py reads it), and CHECK on
real photos that the Pi's numpy + ONNX Runtime path gives the same numbers as the project's PyTorch tools.

Runs on the laptop (or a cloud session): it needs PyTorch. Nothing is trained or re-chosen here; every number is
copied from what the run already chose on EyePACS validation, as screen.py setup does:

  model.onnx   the network, input `image` (N, 3, S, S) RGB 0..1 after preprocessing (normalization inside), TWO outputs:
               `score` (N,) the raw score and `features` (N, 512) the pooled features the quality gate reads (the
               plain-view features, as screen.py --gate-features plain). One view per call: the Pi makes the 8 views
               itself (numpy flips/turns) when the bundle says views = 8.
  gate.npz     the version-2 quality gate of THIS run (quality_check.py fit --run R ...): class centres + covariance for
               "unfamiliar", the single cloud (kept for the record), the learned quality score's weights.
  bundle.json  size, preprocessing flags (from the run's config.json), the score scale (validation mean, sd), the
               90%-sensitivity cutoff and the conformal tier cutoffs (screening.conformal_cutoffs, alpha 0.05 each),
               the gate's EyePACS limits, hashes, and the check below.

Views and cutoffs come together: with `--tta-run R_tta` (tta.py's validation folder) the cutoffs are chosen on 8-view
scores and the Pi scores 8 views (~8x the time); without it they are chosen on the plain-view val_predictions.csv of
the run and the Pi scores one view. Never mix: a cutoff chosen on one kind of score does not fit the other.

The check (`--images`, e.g. EyePACS validation photos, already preprocessed): the same photos through
  (a) the project's own PyTorch code: data.py's eval transform, the model (8 views by tta.eight_views), the
      quality_check.py measures (features(), picture_measures(), gate_measures(), gate_flags()) and screen.py's rule;
  (b) rig/pi_screen.py with model.onnx.
It writes bundle_check.csv and stops (exit 1) if any score differs by more than --tol (score units), any gate
measure by more than a small tolerance, or any answer differs.

  python rig/pi_bundle.py build --run runs\\rig1 --images %USERPROFILE%\\retina-data\\processed_512_enhanced_tight --out bundles\\rig1
  python rig/pi_bundle.py build --run runs\\rig1 --tta-run runs\\rig1_tta --images ... --out bundles\\rig1_8view
  python rig/pi_bundle.py check        (CPU self-check on a random network and made-up photos; also in selftest.py)

Heat maps ("where the model looked", heatmap.py's Grad-CAM) for an EXISTING bundle, without touching it:
  python rig/pi_bundle.py heatmap --bundle bundles\rig1 --run runs\rig1 --images <EyePACS val processed>
adds two files and changes nothing else (model.onnx, bundle.json, gate.npz and every rig set-up stay valid):
  model_cam.onnx  the same network as model.onnx with a THIRD output `cam` (N, h, w): the Grad-CAM map, worked out
                  inside the same pass (heatmap.analytic_cam: no gradients needed), so it costs no extra model run.
  heatmap.json    its sha256, the model.onnx it belongs to, the colour floor and scale (heatmap.FLOOR_RULE and
                  SCALE_RULE on --scale-photos random validation eyes of the run: display only, they decide
                  nothing) and the check: on --n-check
                  photos, model_cam.onnx's score and features = model.onnx's (so answers cannot change), and its maps
                  (1 and 8 views, as pi_screen makes them) = PyTorch's own backpropagation Grad-CAM (heatmap.GradCAM).
  It refuses a bundle that already has heatmap.json, and stops (exit 1, nothing written) if a check fails.
Copy both files into the bundle folder on the Pi (every copy of that bundle: 1-view and 8-view folders alike).

Both eyes (analyze.py --both-eyes on the device) for an EXISTING bundle:
  python rig/pi_bundle.py both-eyes --bundle bundles\rig1_8view --val runs\rig1_tta
writes a `both_eyes` block into bundle.json: the fellow-eye weight w, the 90%-sensitivity cutoff and the conformal
tier cutoffs of the BLENDED score, chosen on the same validation scores as the bundle's own cutoff (any other folder
is refused), plus the validation gain and a check that pi_screen.pair_up gives analyze.py's blended score on every
validation eye. model.onnx and gate.npz stay as they are (no new rig set-up). No PyTorch model is loaded.

Then copy the bundle folder to the Pi (USB stick or scp) and run rig/pi_screen.py setup there.
"""

import argparse
import datetime
import json
import os
import sys
import time

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import pi_screen  # noqa: E402
from adapt_site import eval_size_of, load_model  # noqa: E402
from analyze import auc, bootstrap_weights, validation_choices  # noqa: E402
from data import make_transforms  # noqa: E402
from screening import conformal_cutoffs  # noqa: E402
import heat_overlay  # noqa: E402
import heatmap as hm_tools  # noqa: E402

EXTENSIONS = (".jpg", ".jpeg", ".png")


class ScoreAndFeatures(nn.Module):
    """The network with its input normalization built in; returns the score AND the pooled features (one pass)."""

    def __init__(self, model, mean, std):
        super().__init__()
        self.model = model.eval()
        self.register_buffer("mean", torch.tensor(mean, dtype=torch.float32).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor(std, dtype=torch.float32).view(1, 3, 1, 1))

    def forward(self, image):
        x = (image - self.mean) / self.std                       # = transforms.Normalize(mean, std)
        h = self.model.pool(self.model.stages(self.model.stem(x))).flatten(1)   # quality_check.features()
        score = self.model.head(self.model.dropout(h)).squeeze(1)              # = model(x) in eval mode
        return score, h


class ScoreFeaturesCam(ScoreAndFeatures):
    """ScoreAndFeatures plus the Grad-CAM map of each image (heatmap.analytic_cam), from the same pass."""

    def forward(self, image):
        x = (image - self.mean) / self.std
        acts = self.model.stages(self.model.stem(x))
        h = self.model.pool(acts).flatten(1)
        score = self.model.head(self.model.dropout(h)).squeeze(1)
        return score, h, hm_tools.analytic_cam(self.model, acts)


def gate_arrays(ref):
    """quality_ref.pt (torch tensors) -> plain numpy arrays for gate.npz."""
    t = lambda v: v.numpy() if torch.is_tensor(v) else np.asarray(v)      # noqa: E731
    out = {"mean": t(ref["mean"]), "precision": t(ref["precision"]),
           "class_means": t(ref["class_means"]), "class_precision": t(ref["class_precision"])}
    if ref.get("probe") is not None:
        p = ref["probe"]
        out.update({"probe_w": t(p["w"]), "probe_b": np.float64(float(p["b"])), "probe_mu": t(p["mu"]),
                    "probe_sd": t(p["sd"]), "probe_pictures": np.bool_(bool(p.get("pictures", False)))})
    return out


def build(args):
    if os.path.exists(os.path.join(args.out, "bundle.json")):
        raise SystemExit(f"{args.out} already holds a bundle; use a new --out.")
    ckpt = torch.load(os.path.join(args.run, "best.pt"), map_location="cpu")
    model = load_model(ckpt, torch.device("cpu")).eval()
    size = eval_size_of(args.tta_run, ckpt) if args.tta_run else int(ckpt["size"])
    with open(os.path.join(args.run, "config.json")) as f:
        prep = json.load(f).get("preprocess")
    if not prep:
        raise SystemExit(f"{args.run}/config.json has no `preprocess` record: cannot tell how its photos were made.")
    prep = {"size": int(prep["size"]), "enhance": bool(prep["enhance"]), "tight_mask": bool(prep.get("tight_mask")),
            "mask_margin": prep.get("mask_margin")}

    ref_path = args.quality_ref or os.path.join(args.run, "quality_ref.pt")
    if not os.path.exists(ref_path):
        raise SystemExit(f"No quality gate at {ref_path}. Fit it first: python quality_check.py fit --run {args.run} "
                         f"... (the gate must read THIS run's features).")
    ref = torch.load(ref_path, map_location="cpu", weights_only=False)
    if ref.get("version", 1) < 2:
        raise SystemExit(f"{ref_path} is a version-1 gate (it sent sick prints to 'retake' in tests); fit version 2.")
    probe = ref.get("probe_info") or {}
    if probe.get("source") == "eyeq" and probe.get("limit_on", "good") != "all":
        # Fitted before PREREG amendment 5: its EyePACS quality limit flags ~30% of photos. pi_screen.py setup
        # overrides the share with --quality-share (default 0.05), but `--gate-limits eyepacs` would use this limit.
        print(f"NOTE: {ref_path} places the quality limit on EyeQ Good photos only (old rule, flags "
              f"{ref['limits'].get('probe_flag_share', float('nan')):.0%} of EyePACS photos). Refit with "
              f"quality_check.py fit (default --probe-limit-on all) for a 5% limit.")

    # Everything chosen on EyePACS validation, exactly as screen.py setup does.
    choices_from = args.tta_run or args.run
    choices = validation_choices([choices_from], False, False, args.target_sensitivity)
    (mean, sd), = choices["stats"]
    t_sick, t_healthy = conformal_cutoffs(choices["combined"], choices["val"]["sick"].to_numpy(),
                                          args.alpha_sick, args.alpha_healthy)
    views = 8 if args.tta_run else 1

    os.makedirs(args.out, exist_ok=True)
    onnx_path = os.path.join(args.out, "model.onnx")
    wrapped = ScoreAndFeatures(model, ckpt["mean"], ckpt["std"]).eval()
    with torch.no_grad():
        torch.onnx.export(wrapped, (torch.rand(2, 3, size, size),), onnx_path, input_names=["image"],
                          output_names=["score", "features"], opset_version=args.opset, dynamo=False,
                          dynamic_axes={"image": {0: "batch"}, "score": {0: "batch"}, "features": {0: "batch"}})
    np.savez(os.path.join(args.out, "gate.npz"), **gate_arrays(ref))
    bundle = {
        "version": pi_screen.BUNDLE_VERSION, "model_file": "model.onnx", "model_sha256": pi_screen.sha256(onnx_path),
        "size": int(size), "views": views, "prep": prep,
        "scale": [float(mean), float(sd)], "cutoff": float(choices["cut"]),
        "tiers": {"t_sick": float(t_sick), "t_healthy": float(t_healthy), "alpha_sick": args.alpha_sick,
                  "alpha_healthy": args.alpha_healthy},
        "unsure_rule": "conformal", "target_sensitivity": args.target_sensitivity,
        "choices_from": os.path.abspath(choices_from) + ("  (8-view TTA validation scores)" if args.tta_run
                                                         else "  (plain-view val_predictions.csv)"),
        "gate": {"version": 2, "from": os.path.abspath(ref_path), "limits": ref["limits"],
                 "probe": ref.get("probe_info"), "features": "plain (the run as trained)"},
        "run": os.path.abspath(args.run), "checkpoint_sha256": pi_screen.sha256(os.path.join(args.run, "best.pt")),
        "arch": ckpt.get("arch"), "rig_finetune": ckpt.get("rig_finetune") is not None,
        "made": datetime.datetime.now().isoformat(timespec="seconds"), "torch": str(torch.__version__),
        "note": "bench rig with prints in a model eye; not a diagnosis, never for a real person's eye",
    }
    with open(os.path.join(args.out, "bundle.json"), "w") as f:
        json.dump(bundle, f, indent=2)
    print(f"Bundle in {args.out}: {views}-view model at {size} px, cutoff {bundle['cutoff']:+.4f}, tiers clear < "
          f"{t_sick:+.4f} / refer > {t_healthy:+.4f} (standardized score; chosen on {bundle['choices_from']}).")
    if args.images:
        result = check_bundle(args.out, args.run, ref, args.images, args.n_check, args.seed, args.tol, args.batch)
        bundle["check"] = result
        with open(os.path.join(args.out, "bundle.json"), "w") as f:
            json.dump(bundle, f, indent=2)
        if not result["passed"]:
            print("FAILED: the Pi path does not reproduce the PyTorch tools (see bundle_check.csv).")
            sys.exit(1)
    return bundle


@torch.no_grad()
def check_bundle(folder, run, ref, images, n_check, seed, tol, batch):
    """The same preprocessed photos through the PyTorch tools and through rig/pi_screen.py; see the docstring."""
    from quality_check import features, gate_flags, gate_measures, picture_measures
    from tta import eight_views
    bundle = pi_screen.load_bundle(folder)
    ckpt = torch.load(os.path.join(run, "best.pt"), map_location="cpu")
    model = load_model(ckpt, torch.device("cpu")).eval()
    _, tf = make_transforms(bundle["size"], ckpt["mean"], ckpt["std"])
    names = sorted(f for f in os.listdir(images) if f.lower().endswith(EXTENSIONS))
    rng = np.random.default_rng(seed)
    names = sorted(rng.choice(names, size=min(n_check, len(names)), replace=False).tolist())
    mean, sd = bundle["scale"]
    site = {k: bundle[k] for k in ("cutoff", "tiers")}

    # (a) PyTorch: the project's own code.
    t0 = time.perf_counter()
    xs = [tf(Image.open(os.path.join(images, n)).convert("RGB")) for n in names]
    views_t, feats_t = [], []
    for i in range(0, len(xs), batch):
        x = torch.stack(xs[i:i + batch])
        vs = eight_views(x) if bundle["views"] == 8 else [x]
        views_t.append(torch.stack([model(v.contiguous()) for v in vs]).double().numpy())
        f, _ = features(model, [(x, None)], torch.device("cpu"))
        feats_t.append(f)
    views_t, feats_t = (np.concatenate(views_t, axis=1) - mean) / sd, np.concatenate(feats_t)
    pics = np.array([picture_measures(os.path.join(images, n)) for n in names])
    m_t = gate_measures(ref, feats_t, pics[:, 0], pics[:, 1])
    fl_t = gate_flags(m_t, ref["limits"])
    ans_t, score_t, _ = pi_screen.decide(views_t, fl_t["ok"].to_numpy(), site)
    sec_torch = (time.perf_counter() - t0) / len(names)

    # (b) The Pi path: numpy + ONNX Runtime, photo by photo as on the Pi.
    t0 = time.perf_counter()
    onnx_model = pi_screen.open_model(bundle)
    views_p, feats_p, pics_p = [], [], []
    for n in names:
        img = Image.open(os.path.join(images, n)).convert("RGB")
        v, f = pi_screen.score_photo(onnx_model, pi_screen.to_input(img, bundle["size"]), bundle["views"])
        views_p.append((v - mean) / sd)
        feats_p.append(f)
        pics_p.append(pi_screen.picture_measures_array(np.asarray(img, dtype=np.float32)))
    views_p, feats_p, pics_p = np.stack(views_p, axis=1), np.stack(feats_p), np.array(pics_p)
    m_p = pi_screen.gate_measures(bundle["gate_ref"], feats_p, pics_p[:, 0], pics_p[:, 1])
    fl_p = pi_screen.gate_flags(m_p, bundle["gate"]["limits"])
    ans_p, score_p, _ = pi_screen.decide(views_p, fl_p["ok"], site)
    sec_pi = (time.perf_counter() - t0) / len(names)

    diffs = {"score_std_units": float(np.abs(views_p - views_t).max()),
             "score_raw_units": float(np.abs(views_p - views_t).max() * sd),
             "features": float(np.abs(feats_p - feats_t).max()),
             "eye_area": float(np.abs(pics_p[:, 0] - pics[:, 0]).max()),
             "detail": float(np.abs(pics_p[:, 1] - pics[:, 1]).max()),
             "class_distance": float(np.abs(m_p["class_distance"] - m_t["class_distance"].to_numpy()).max())}
    if "quality_logit" in m_t:
        diffs["quality_logit"] = float(np.abs(m_p["quality_logit"] - m_t["quality_logit"].to_numpy()).max())
    same = {"gate_ok": int((fl_p["ok"] == fl_t["ok"].to_numpy()).sum()), "answer": int((ans_p == ans_t).sum())}
    pd.DataFrame({"image": names, "score_torch": score_t, "score_pi": score_p, "answer_torch": ans_t,
                  "answer_pi": ans_p, "gate_ok_torch": fl_t["ok"].to_numpy(), "gate_ok_pi": fl_p["ok"],
                  "class_distance_torch": m_t["class_distance"].to_numpy(), "class_distance_pi": m_p["class_distance"],
                  "quality_logit_torch": m_t["quality_logit"].to_numpy() if "quality_logit" in m_t else np.nan,
                  "quality_logit_pi": m_p.get("quality_logit", np.full(len(names), np.nan))}).to_csv(
        os.path.join(folder, "bundle_check.csv"), index=False)
    passed = (diffs["score_raw_units"] <= tol and diffs["eye_area"] < 1e-9 and diffs["detail"] < 1e-6
              and diffs["class_distance"] < 0.01 and diffs.get("quality_logit", 0) < 0.01
              and same["gate_ok"] == len(names) and same["answer"] == len(names))
    counts = pd.Series(ans_p).value_counts().to_dict()
    print(f"Checked on {len(names)} photos: largest difference Pi vs PyTorch: score {diffs['score_raw_units']:.1e} "
          f"(raw units), features {diffs['features']:.1e}, class distance {diffs['class_distance']:.1e}, quality score "
          f"{diffs.get('quality_logit', float('nan')):.1e}; same gate decision {same['gate_ok']}/{len(names)}, same "
          f"answer {same['answer']}/{len(names)} ({counts}). CPU s/photo: PyTorch {sec_torch:.2f}, Pi path {sec_pi:.2f}.")
    return {"photos": len(names), "images": os.path.abspath(images), "max_abs_diff": diffs, "same": same,
            "tolerance": tol, "passed": bool(passed), "answers_pi": {k: int(v) for k, v in counts.items()},
            "seconds_per_photo_this_cpu": {"pytorch": sec_torch, "pi_path": sec_pi}}


def add_heatmap(args):
    """`heatmap`: model_cam.onnx + heatmap.json for an existing bundle (see the docstring). Returns heatmap.json."""
    bundle = pi_screen.load_bundle(args.bundle)
    hm_path = os.path.join(args.bundle, "heatmap.json")
    if os.path.exists(hm_path):
        raise SystemExit(f"{args.bundle} already has a heat-map file (heatmap.json).")
    ckpt_path = os.path.join(args.run, "best.pt")
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    model = load_model(ckpt, torch.device("cpu")).eval()
    same_ckpt = pi_screen.sha256(ckpt_path) == bundle.get("checkpoint_sha256")
    if not same_ckpt:
        print(f"NOTE: {ckpt_path} is not byte-identical to the checkpoint the bundle was built from; the check below "
              f"decides whether the weights are the same.")
    size = int(bundle["size"])
    val = pd.read_csv(os.path.join(args.run, "val_predictions.csv"), converters={"score": float})
    have = {os.path.splitext(f)[0] for f in os.listdir(args.images) if f.lower().endswith(EXTENSIONS)}
    val = val[val["image"].astype(str).isin(have)]
    if len(val) < args.n_check:
        raise SystemExit(f"Only {len(val)} of the run's validation photos are in {args.images}.")

    # The colour scale, on the run's own validation eyes (plain view, the run's own size).
    scale, scale_info = hm_tools.measure_scale(model, ckpt, val, args.images, args.scale_photos, args.seed)

    tmp_path = os.path.join(args.bundle, "model_cam.onnx.part")
    wrapped = ScoreFeaturesCam(model, ckpt["mean"], ckpt["std"]).eval()
    with torch.no_grad():
        torch.onnx.export(wrapped, (torch.rand(2, 3, size, size),), tmp_path, input_names=["image"],
                          output_names=["score", "features", "cam"], opset_version=args.opset, dynamo=False,
                          dynamic_axes={"image": {0: "batch"}, "score": {0: "batch"}, "features": {0: "batch"},
                                        "cam": {0: "batch"}})
    try:
        check = check_heatmap(bundle, tmp_path, model, ckpt, val, args, scale)
    except BaseException:
        os.remove(tmp_path)
        raise
    if not check["passed"]:
        os.remove(tmp_path)
        print("FAILED: the heat-map model does not reproduce model.onnx / PyTorch's Grad-CAM; nothing written.")
        sys.exit(1)
    final = os.path.join(args.bundle, "model_cam.onnx")
    os.replace(tmp_path, final)
    info = {"version": 1, "model_file": "model_cam.onnx", "sha256": pi_screen.sha256(final),
            "base_model_sha256": bundle["model_sha256"], "outputs": ["score", "features", "cam"],
            "method": "Grad-CAM (Selvaraju et al. 2017) on the last stage, gradient worked out by hand for the "
                      "pooling + linear head (heatmap.analytic_cam); 8 views: maps turned back and averaged",
            "grid": list(check["grid"]), "size": size, "scale": scale, "floor": scale_info["floor"],
            "colour_rule": "each map to its own peak, but at least `floor` (" + hm_tools.FLOOR_RULE + "); `scale` ("
                           + hm_tools.SCALE_RULE + ") is kept for a fixed-scale display",
            "scale_info": scale_info,
            "run": os.path.abspath(args.run), "checkpoint_sha256": pi_screen.sha256(ckpt_path),
            "checkpoint_same_as_bundle": same_ckpt, "check": check,
            "made": datetime.datetime.now().isoformat(timespec="seconds"), "torch": str(torch.__version__),
            "note": "display only: where the evidence the model used sits; not a lesion detector, not a diagnosis"}
    with open(hm_path, "w") as f:
        json.dump(info, f, indent=2)
    print(f"Heat-map file added to {args.bundle}: model_cam.onnx + heatmap.json (colour floor "
          f"{scale_info['floor']:.4g}, fixed scale {scale:.4g}).")
    return info


@torch.no_grad()
def check_heatmap(bundle, cam_path, model, ckpt, val, args, scale):
    """On args.n_check validation photos: model_cam.onnx vs model.onnx (score, features) and vs PyTorch's
    backpropagation Grad-CAM (1 view and 8 views, as pi_screen makes them)."""
    rng = np.random.default_rng(args.seed + 1)
    names = sorted(rng.choice(val["image"].astype(str).to_numpy(), size=args.n_check, replace=False).tolist())
    base = pi_screen.open_model(bundle)
    cam_model = pi_screen.OnnxModel(cam_path, cam=True)
    gc_model = load_model(ckpt, torch.device("cpu")).eval()
    gc = hm_tools.GradCAM(gc_model)
    _, tf = make_transforms(bundle["size"], ckpt["mean"], ckpt["std"])
    d_score = d_feat = d_cam1 = d_cam8 = 0.0
    sec_base = sec_cam = 0.0
    grid = None
    for k, n in enumerate(names):
        path = next(os.path.join(args.images, n + e) for e in EXTENSIONS if os.path.exists(os.path.join(args.images, n + e)))
        img = Image.open(path).convert("RGB")
        x = pi_screen.to_input(img, bundle["size"])
        t0 = time.perf_counter()
        s0, f0 = pi_screen.score_photo(base, x, 1)
        t1 = time.perf_counter()
        s1, f1, c1 = pi_screen.score_photo_cam(cam_model, x, 1)
        sec_base += t1 - t0
        sec_cam += time.perf_counter() - t1
        d_score, d_feat = max(d_score, float(np.abs(s1 - s0).max())), max(d_feat, float(np.abs(f1 - f0).max()))
        xt = tf(img).unsqueeze(0)
        ref1, _ = gc.raw(xt)
        grid = ref1.shape
        d_cam1 = max(d_cam1, float(np.abs(c1 - ref1).max()) / scale)
        if k < args.n_check_8:                    # 8 views: the slow part (8 backward passes per photo in PyTorch)
            _, _, c8 = pi_screen.score_photo_cam(cam_model, x, 8)
            ref8 = heat_overlay.combine_views(np.stack([gc.raw(v.contiguous())[0] for v in hm_tools.eight_views(xt)]))
            d_cam8 = max(d_cam8, float(np.abs(c8 - ref8).max()) / scale)
    passed = d_score <= args.tol and d_feat <= 1e-3 and d_cam1 <= 1e-3 and d_cam8 <= 1e-3
    print(f"Heat-map check on {len(names)} validation photos ({min(args.n_check_8, len(names))} with 8 views): "
          f"model_cam.onnx vs model.onnx score {d_score:.1e}, features {d_feat:.1e}; map vs PyTorch Grad-CAM "
          f"{d_cam1:.1e} (1 view), {d_cam8:.1e} (8 views) of full heat. CPU s/photo (1 view): model.onnx "
          f"{sec_base / len(names):.2f}, model_cam.onnx {sec_cam / len(names):.2f}. {'PASSED' if passed else 'FAILED'}")
    return {"photos": len(names), "photos_8_views": min(args.n_check_8, len(names)), "images": os.path.abspath(args.images),
            "max_abs_diff": {"score_vs_model_onnx": d_score, "features_vs_model_onnx": d_feat,
                             "cam_vs_pytorch_1view_of_scale": d_cam1, "cam_vs_pytorch_8views_of_scale": d_cam8},
            "seconds_per_photo_this_cpu": {"model_onnx": sec_base / len(names), "model_cam_onnx": sec_cam / len(names)},
            "grid": list(grid), "tolerance_score": args.tol, "passed": bool(passed)}


def add_both_eyes(args):
    """
    `both-eyes`: write the fellow-eye blend's numbers into an EXISTING bundle's bundle.json (block `both_eyes`).

    Everything is chosen on the validation scores the bundle's own cutoffs came from (`--val`: the run folder for
    a 1-view bundle, its tta.py folder for an 8-view one), exactly as `analyze.py --both-eyes` does:
    the weight w (best validation AUC on the grid 0..0.5), the 90%-sensitivity cutoff of the BLENDED score and the
    conformal tier cutoffs of the blended score (a blended score has another spread, so the single-photo cutoffs
    do not fit it). model.onnx and gate.npz are not touched, so a rig that is set up needs no new set-up.
    Then the Pi's own code (pi_screen.pair_up) blends every validation pair and must give analyze.py's scores.
    """
    path = os.path.join(args.bundle, "bundle.json")
    with open(path) as f:
        bundle = json.load(f)
    if bundle.get("both_eyes") and not args.redo:
        raise SystemExit(f"{args.bundle} already has a both_eyes block (--redo to write it again).")
    # The folder must be the one the bundle's cutoff came from: a cutoff chosen on 1-view scores does not fit
    # 8-view scores (and the other way round), and the same holds for the blend.
    alone = validation_choices([args.val], False, False, bundle["target_sensitivity"])
    (mean, sd), = alone["stats"]
    if not np.allclose([mean, sd, alone["cut"]], bundle["scale"] + [bundle["cutoff"]], atol=1e-6):
        raise SystemExit(f"{args.val} is not the validation folder this bundle's cutoff came from (bundle: scale "
                         f"{bundle['scale']}, cutoff {bundle['cutoff']:+.4f}; this folder: {[mean, sd]}, "
                         f"{alone['cut']:+.4f}). Bundle says: {bundle.get('choices_from')}.")
    both = validation_choices([args.val], False, True, bundle["target_sensitivity"], verbose=True)
    val, sick = both["val"], both["val"]["sick"].to_numpy()
    if not both["w"]:
        raise SystemExit("The best weight on validation is 0: the fellow eye does not help this run. Nothing written.")
    tr = bundle["tiers"]
    t_sick, t_healthy = conformal_cutoffs(both["combined"], sick, tr["alpha_sick"], tr["alpha_healthy"])
    diffs = np.array([auc(sick, both["combined"], wt) - auc(sick, alone["combined"], wt)
                      for wt in bootstrap_weights(val["patient"], args.n_boot, args.seed)])
    spec = lambda score, cut: float((score[~sick.astype(bool)] < cut).mean())            # noqa: E731
    block = {
        "w": both["w"], "cutoff": float(both["cut"]),
        "tiers": {"t_sick": float(t_sick), "t_healthy": float(t_healthy), "alpha_sick": tr["alpha_sick"],
                  "alpha_healthy": tr["alpha_healthy"]},
        "chosen_on": os.path.abspath(args.val), "views": bundle["views"],
        "validation": {"eyes": int(len(val)), "auc_alone": float(auc(sick, alone["combined"])),
                       "auc_both": float(auc(sick, both["combined"])),
                       "auc_gain_95_range": [float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5))],
                       "specificity_alone": spec(alone["combined"], alone["cut"]),
                       "specificity_both": spec(both["combined"], both["cut"]),
                       "note": "w is picked on these eyes, so the gain is a little optimistic; clean EyePACS "
                               "photos, not rig photos"},
        "made": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    # The Pi's own blend on every validation eye (one "view" each: the folder holds the mean score per eye).
    std = (val["score_0"].to_numpy() - mean) / sd
    rows = []
    for name, patient in zip(val["image"], val["patient"]):
        person, eye = pi_screen.person_eye(str(name))
        rows.append(dict({c: "" for c in pi_screen.PAIR_COLUMNS}, frame=str(name), person=str(patient), eye=eye,
                         answer="clear"))
    pairs = pi_screen.pair_up(rows, {r["frame"]: np.array([v]) for r, v in zip(rows, std)}, block)
    paired = np.array([r["pair_with"] != "" for r in rows])
    pi_score = np.array([r["pair_score"] if r["pair_with"] else np.nan for r in rows], dtype=float)
    diff = float(np.nanmax(np.abs(pi_score - both["combined"]))) if paired.any() else float("nan")
    # Same side of the cutoff, leaving out eyes that sit ON it: the rows hold scores rounded to 5 decimals (as
    # answers.csv does), and the cutoff is itself one validation eye's score.
    judged = paired & (np.abs(both["combined"] - block["cutoff"]) > 1e-5)
    same_side = int(((pi_score >= block["cutoff"]) == (both["combined"] >= block["cutoff"]))[judged].sum())
    block["check"] = {"pairs": len(pairs), "eyes_paired": int(paired.sum()), "max_abs_score_diff": diff,
                      "same_side_of_cutoff": f"{same_side}/{int(judged.sum())}",
                      "passed": bool(paired.any() and diff <= 1e-5 and same_side == int(judged.sum()))}
    v = block["validation"]
    print(f"Both eyes for {args.bundle} ({bundle['views']}-view scores, {v['eyes']} validation eyes): w = "
          f"{block['w']:.2f}, AUC {v['auc_alone']:.4f} -> {v['auc_both']:.4f} (gain 95% range "
          f"{v['auc_gain_95_range'][0]:+.4f} to {v['auc_gain_95_range'][1]:+.4f}), specificity at "
          f"{bundle['target_sensitivity']:.0%} sensitivity {v['specificity_alone']:.1%} -> {v['specificity_both']:.1%}.")
    print(f"Blended cutoff {block['cutoff']:+.4f}, tiers clear < {t_sick:+.4f} / refer > {t_healthy:+.4f}. Pi blend "
          f"= analyze.py on {block['check']['eyes_paired']} eyes of {len(pairs)} pairs: largest difference "
          f"{diff:.1e}, same side of the cutoff {block['check']['same_side_of_cutoff']}.")
    if not block["check"]["passed"]:
        print("FAILED: the Pi's blend does not reproduce analyze.py --both-eyes. Nothing written.")
        sys.exit(1)
    bundle["both_eyes"] = block
    with open(path, "w") as f:
        json.dump(bundle, f, indent=2)
    print(f"Wrote the both_eyes block into {path} (model.onnx and gate.npz unchanged: no new rig set-up needed).")
    return block


def checks():
    """CPU self-check: a random network + a fitted toy gate, bundled and compared with the PyTorch tools."""
    import tempfile
    from contextlib import redirect_stdout
    from io import StringIO
    from model import build_model
    from screening import fit_class_clouds, fit_logistic
    from quality_check import fit_cloud
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"  [{'ok' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    torch.manual_seed(0)
    rng = np.random.default_rng(0)
    with tempfile.TemporaryDirectory() as tmp:
        run = os.path.join(tmp, "run")
        os.makedirs(run)
        net = build_model(18, "gem", 0.2)
        net.train()
        with torch.no_grad():                 # non-trivial BatchNorm statistics and head, as a trained network has
            for _ in range(3):
                net(torch.rand(4, 3, 64, 64))
            for m in net.modules():
                if isinstance(m, nn.BatchNorm2d):
                    m.weight.uniform_(0.5, 1.5)
            net.head.weight.normal_(0, 1)
        net.eval()
        mean, std = [0.5, 0.5, 0.5], [0.1, 0.1, 0.1]
        torch.save({"model": net.state_dict(), "arch": {"depth": 18, "pool": "gem", "dropout": 0.2}, "size": 64,
                    "mean": mean, "std": std, "threshold": 0.0}, os.path.join(run, "best.pt"))
        with open(os.path.join(run, "config.json"), "w") as f:
            json.dump({"preprocess": {"size": 64, "enhance": True, "tight_mask": True, "mask_margin": 0.02}}, f)
        # Made-up "preprocessed" photos: grey background, a bright disc with noise (so picture measures are real).
        img_dir = os.path.join(tmp, "photos")
        os.makedirs(img_dir)
        yy, xx = np.mgrid[:64, :64]
        disc = (yy - 31.5) ** 2 + (xx - 31.5) ** 2 < 28 ** 2
        for i in range(40):
            a = np.full((64, 64, 3), 128.0)
            a[disc] = 128 + rng.normal(0, 10 + i, (disc.sum(), 3))
            Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(os.path.join(img_dir, f"{i}_left.jpg"), quality=95)
        names = sorted(os.listdir(img_dir))
        # val_predictions.csv from the network itself (so the cutoffs are the run's own), half "sick".
        _, tf = make_transforms(64, mean, std)
        with torch.no_grad():
            s = net(torch.stack([tf(Image.open(os.path.join(img_dir, n)).convert("RGB")) for n in names])).numpy()
        sick = s > np.median(s)
        pd.DataFrame({"image": [n[:-4] for n in names], "patient": [n.split("_")[0] for n in names],
                      "level": np.where(sick, 2, 0), "score": s, "referred": sick}).to_csv(os.path.join(run, "val_predictions.csv"),
                                                                        index=False)
        # A version-2 gate fitted on these photos' features (toy numbers, real code).
        from quality_check import features as q_features
        f, _ = q_features(net, [(torch.stack([tf(Image.open(os.path.join(img_dir, n)).convert("RGB"))
                                              for n in names]), None)], torch.device("cpu"))
        cm, cp = fit_class_clouds(f, sick.astype(int))
        m0, p0 = fit_cloud(f)
        from quality_check import picture_measures, probe_inputs
        pm = np.array([picture_measures(os.path.join(img_dir, n)) for n in names])
        probe = fit_logistic(probe_inputs(f, pm[:, 0], pm[:, 1], True), np.arange(len(f)) % 3 == 0, l2=10.0)
        tt = lambda v: torch.from_numpy(np.asarray(v, dtype=np.float64))          # noqa: E731
        torch.save({"version": 2, "mean": tt(m0), "precision": tt(p0), "class_means": tt(cm), "class_precision": tt(cp),
                    "probe": dict({k: (tt(v) if isinstance(v, np.ndarray) else v) for k, v in probe.items()},
                                  pictures=True),
                    "limits": {"eye_area_min": 0.1, "eye_area_max": 0.9, "detail_min": 12.0, "probe_max": 0.0,
                               "probe_flag_share": 0.3, "class_distance_max": float(np.quantile(
                                   np.linalg.norm(f - f.mean(0), axis=1), 0.9)), "class_distance_flag_share": 0.1,
                               "distance_max": 1e9}}, os.path.join(run, "quality_ref.pt"))
        for views, tta_run in ((1, None), (8, None)):
            if views == 8:                     # a pretend tta folder: same scores, tta.json with the size
                tta_run = os.path.join(tmp, "run_tta")
                os.makedirs(tta_run)
                pd.read_csv(os.path.join(run, "val_predictions.csv")).to_csv(
                    os.path.join(tta_run, "val_predictions.csv"), index=False)
                with open(os.path.join(tta_run, "tta.json"), "w") as fh:
                    json.dump({"eval_size": 64}, fh)
            ns = argparse.Namespace(run=run, tta_run=tta_run, quality_ref=None, out=os.path.join(tmp, f"b{views}"),
                                    images=img_dir, n_check=40, seed=0, tol=1e-3, batch=16, opset=17,
                                    alpha_sick=0.05, alpha_healthy=0.05, target_sensitivity=0.9)
            with redirect_stdout(StringIO()):
                b = build(ns)
            c = b["check"]
            check(f"{views}-view bundle: Pi path (numpy + ONNX) = PyTorch tools on 40 photos (score diff "
                  f"{c['max_abs_diff']['score_raw_units']:.1e}, same answers {c['same']['answer']}/40, gate "
                  f"{c['same']['gate_ok']}/40)", c["passed"] and b["views"] == views)
            answers = set(c["answers_pi"])
            check(f"{views}-view: the check sees more than one kind of answer ({sorted(answers)})", len(answers) >= 2)
        try:
            with redirect_stdout(StringIO()):
                build(ns)
            check("refuses a folder that already holds a bundle", False)
        except SystemExit:
            check("refuses a folder that already holds a bundle", True)
        # Heat maps for the 8-view bundle: model_cam.onnx = model.onnx + a Grad-CAM output equal to PyTorch's.
        hns = argparse.Namespace(bundle=os.path.join(tmp, "b8"), run=run, images=img_dir, scale_photos=40, seed=0,
                                 n_check=12, n_check_8=3, tol=1e-3, opset=17)
        with redirect_stdout(StringIO()):
            info = add_heatmap(hns)
        c = info["check"]
        check(f"heatmap: model_cam.onnx gives model.onnx's scores ({c['max_abs_diff']['score_vs_model_onnx']:.1e}) and "
              f"PyTorch's Grad-CAM ({c['max_abs_diff']['cam_vs_pytorch_1view_of_scale']:.1e} / "
              f"{c['max_abs_diff']['cam_vs_pytorch_8views_of_scale']:.1e} of full heat, 1 / 8 views)",
              c["passed"] and info["scale"] > 0)
        b8 = pi_screen.load_bundle(hns.bundle)
        hmodel = pi_screen.open_heat_model(b8)
        check("heatmap: pi_screen opens the heat-map model; the bundle itself is unchanged",
              hmodel is not None and hmodel.cam and b8["model_sha256"] == pi_screen.sha256(
                  os.path.join(hns.bundle, "model.onnx")) and pi_screen.open_heat_model(
                  pi_screen.load_bundle(os.path.join(tmp, "b1"))) is None)
        try:
            with redirect_stdout(StringIO()):
                add_heatmap(hns)
            check("heatmap: refuses a bundle that already has one", False)
        except SystemExit:
            check("heatmap: refuses a bundle that already has one", True)
        # Both eyes: needs only bundle.json and validation scores, so this check makes its own: 300 people whose
        # disease is shared by both eyes (as DR mostly is), each eye's score = the person's level + its own noise.
        ev, eb = os.path.join(tmp, "eyes_val"), os.path.join(tmp, "eyes_bundle")
        os.makedirs(ev), os.makedirs(eb)
        level = rng.normal(0, 1, 300)
        t = pd.DataFrame({"image": [f"{k}_{side}" for k in range(300) for side in ("left", "right")],
                          "patient": np.repeat(np.arange(300), 2), "level": np.repeat(np.where(level > 0.8, 2, 0), 2),
                          "score": np.repeat(level, 2) + rng.normal(0, 1, 600)})
        t.assign(referred=t["score"] > 0).to_csv(os.path.join(ev, "val_predictions.csv"), index=False)
        alone = validation_choices([ev], False, False, 0.9)
        for name in ("model.onnx", "gate.npz"):
            with open(os.path.join(eb, name), "wb") as fh:
                fh.write(name.encode())
        with open(os.path.join(eb, "bundle.json"), "w") as fh:
            json.dump({"views": 1, "scale": [float(v) for v in alone["stats"][0]], "cutoff": float(alone["cut"]),
                       "tiers": {"alpha_sick": 0.05, "alpha_healthy": 0.05}, "target_sensitivity": 0.9}, fh)
        bns = argparse.Namespace(bundle=eb, val=ev, n_boot=50, seed=0, redo=False)
        before = [pi_screen.sha256(os.path.join(eb, name)) for name in ("model.onnx", "gate.npz")]
        with redirect_stdout(StringIO()):
            blk = add_both_eyes(bns)
        c, v = blk["check"], blk["validation"]
        with open(os.path.join(eb, "bundle.json")) as fh:
            saved = json.load(fh)["both_eyes"]
        check(f"both-eyes: w = {blk['w']:.2f}, AUC {v['auc_alone']:.3f} -> {v['auc_both']:.3f}; the Pi's blend = "
              f"analyze.py --both-eyes on {c['eyes_paired']} eyes ({c['max_abs_score_diff']:.1e}); model and gate "
              f"files unchanged", c["passed"] and c["pairs"] == 300 and 0 < blk["w"] <= 0.5
              and v["auc_both"] > v["auc_alone"] and saved["cutoff"] == blk["cutoff"]
              and before == [pi_screen.sha256(os.path.join(eb, name)) for name in ("model.onnx", "gate.npz")])
        other = os.path.join(tmp, "other_val")             # the same eyes with other scores = another run's folder
        os.makedirs(other)
        t.assign(score=t["score"] * 2 + 1, referred=True).to_csv(os.path.join(other, "val_predictions.csv"), index=False)
        for name, kw in (("a bundle that already has the block", {}),
                         ("a validation folder the bundle's cutoff did not come from", {"redo": True, "val": other})):
            try:
                with redirect_stdout(StringIO()):
                    add_both_eyes(argparse.Namespace(**dict(vars(bns), **kw)))
                check(f"both-eyes refuses {name}", False)
            except SystemExit:
                check(f"both-eyes refuses {name}", True)
        os.remove(os.path.join(run, "quality_ref.pt"))
        try:
            with redirect_stdout(StringIO()):
                build(argparse.Namespace(**dict(vars(ns), out=os.path.join(tmp, "b_nogate"), tta_run=None)))
            check("refuses a run without its own version-2 quality gate", False)
        except SystemExit:
            check("refuses a run without its own version-2 quality gate", True)
    print("pi_bundle checks:", "all passed" if ok else "SOME FAILED")
    return ok


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        sys.exit(0 if checks() else 1)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="pack a run for the Pi and check it")
    b.add_argument("--run", required=True, help="run folder: best.pt, config.json, val_predictions.csv, quality_ref.pt")
    b.add_argument("--tta-run", default=None, help="its tta.py validation folder: 8-view cutoffs, the Pi scores 8 views")
    b.add_argument("--quality-ref", default=None, help="default <run>/quality_ref.pt (must be fitted on THIS run)")
    b.add_argument("--out", required=True)
    b.add_argument("--images", default=None, help="preprocessed photos for the check (e.g. EyePACS validation)")
    b.add_argument("--n-check", type=int, default=64)
    b.add_argument("--seed", type=int, default=0)
    b.add_argument("--tol", type=float, default=1e-3, help="largest allowed score difference (raw score units)")
    b.add_argument("--batch", type=int, default=16)
    b.add_argument("--opset", type=int, default=17)
    b.add_argument("--alpha-sick", type=float, default=0.05)
    b.add_argument("--alpha-healthy", type=float, default=0.05)
    b.add_argument("--target-sensitivity", type=float, default=0.90)
    h = sub.add_parser("heatmap", help="add a heat-map file (model_cam.onnx + heatmap.json) to an existing bundle")
    h.add_argument("--bundle", required=True, help="bundle folder made by `build`")
    h.add_argument("--run", required=True, help="the run it was built from (best.pt, val_predictions.csv)")
    h.add_argument("--images", required=True, help="the run's preprocessed photos (its validation eyes are used)")
    h.add_argument("--scale-photos", type=int, default=400, help="validation eyes for the colour scale")
    h.add_argument("--n-check", type=int, default=32)
    h.add_argument("--n-check-8", type=int, default=6, help="of those, checked with 8 views too (slow in PyTorch)")
    h.add_argument("--seed", type=int, default=0)
    h.add_argument("--tol", type=float, default=1e-3, help="largest allowed score difference vs model.onnx")
    h.add_argument("--opset", type=int, default=17)
    e = sub.add_parser("both-eyes", help="add the fellow-eye blend's numbers (w, cutoffs) to an existing bundle")
    e.add_argument("--bundle", required=True, help="bundle folder made by `build`")
    e.add_argument("--val", required=True, help="the validation folder the bundle's cutoff came from: the run "
                                                "(1-view bundle) or its tta.py folder (8-view bundle)")
    e.add_argument("--n-boot", type=int, default=2000, help="patient resamples for the gain's 95%% range")
    e.add_argument("--seed", type=int, default=0)
    e.add_argument("--redo", action="store_true", help="write the block again over an existing one")
    args = ap.parse_args()
    {"heatmap": add_heatmap, "both-eyes": add_both_eyes, "build": build}[args.cmd](args)


if __name__ == "__main__":
    main()
