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
from analyze import validation_choices  # noqa: E402
from data import make_transforms  # noqa: E402
from screening import conformal_cutoffs  # noqa: E402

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
    build(ap.parse_args())


if __name__ == "__main__":
    main()
