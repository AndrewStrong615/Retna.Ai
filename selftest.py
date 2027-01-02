"""
One command that checks the whole pipeline on a CPU in about a minute.
Run it after changing any code, before pushing:

    python selftest.py

What it checks:
  1. Threshold picking finds the best possible cutoff (compared with trying
     every cutoff), including when scores tie, as float16 GPU scores often do.
  2. The patient split: no patient in two parts, and the same split every time.
  3. The ordinal loss: cutpoints start at the base rates and always stay in order.
  4. Saving: numpy numbers are converted, so json and torch.load(weights_only=True)
     accept everything we save.
  5. End to end on tiny synthetic data, for both targets (ordinal and binary):
     make data -> preprocess -> train 2 epochs -> test. All output files exist,
     best.pt reloads safely, the saved validation predictions reproduce the logged
     AUC and specificity exactly, and a second run into the same folder is refused.
  6. Stage 2: pretrain.py leaves out validation/test patients; train.py --init loads its encoder.
  7. The switches: preprocess --tight-mask (gray outside the eye, preprocess.json
     written), and a run with --pool gem --depth 34 whose saved architecture
     heatmap.py can rebuild.

It prints PASS or FAIL for each check and exits with an error if anything failed.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd
import torch
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from data import load_labels, split_by_patient          # noqa: E402
from train import (CumulativeLogitLoss, no_skill_loss, pick_threshold,  # noqa: E402
                   safe_auc, sens_spec, to_py)

failures = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        failures.append(name)


def run(args, cwd=HERE):
    """Run one of the project's scripts with this Python; return (exit code, output)."""
    out = subprocess.run([sys.executable] + args, cwd=cwd, capture_output=True, text=True)
    return out.returncode, out.stdout + out.stderr


def test_threshold():
    rng = np.random.default_rng(0)
    bad = 0
    for case in range(150):
        n = int(rng.integers(40, 800))
        labels = rng.random(n) < 0.25
        if labels.all() or not labels.any():
            continue
        scores = rng.normal(size=n) + 1.2 * labels
        if case % 2:                                   # half the cases: float16-style ties
            scores = scores.astype(np.float16).astype(np.float32)
        thr = pick_threshold(labels, scores, 0.9)
        sens, spec = sens_spec(labels, scores, thr)
        best = max(sens_spec(labels, scores, c)[1] for c in np.unique(scores)
                   if sens_spec(labels, scores, c)[0] >= 0.9)
        bad += sens < 0.9 or spec < best - 1e-12
    check("threshold picking is optimal (150 random cases, half with ties)", bad == 0,
          f"{bad} suboptimal")


def test_split(labels_csv):
    df = load_labels(labels_csv)
    a = split_by_patient(df, seed=42)
    b = split_by_patient(df, seed=42)
    same = all(x["image"].tolist() == y["image"].tolist() for x, y in zip(a, b))
    patients = [set(part["patient"]) for part in a]
    disjoint = not (patients[0] & patients[1] or patients[0] & patients[2] or patients[1] & patients[2])
    check("patient split is repeatable and keeps both eyes of a patient together", same and disjoint)


def test_ordinal_loss():
    grades = np.array([0] * 70 + [1] * 8 + [2] * 15 + [3] * 4 + [4] * 3)
    loss = CumulativeLogitLoss(grades)
    above = np.array([(grades > k).mean() for k in range(4)])
    start_ok = np.allclose(loss.cutpoints().detach().numpy(), np.log(above / (1 - above)), atol=1e-4)
    with torch.no_grad():                              # push the gaps toward zero and negative
        loss.raw_gaps.copy_(torch.tensor([-30.0, 5.0, -30.0]))
    ordered = bool((loss.cutpoints().diff() < 0).all())
    fresh = CumulativeLogitLoss(grades)
    with torch.no_grad():
        at_zero = fresh(torch.zeros(len(grades)), torch.from_numpy(grades)).item()
    no_skill = no_skill_loss(fresh, grades, torch.device("cpu"))
    check("ordinal loss: cutpoints start at the base rates", start_ok)
    check("ordinal loss: cutpoints stay in order", ordered)
    check("ordinal loss: an untrained model sits at the no-skill loss", abs(at_zero - no_skill) < 1e-3,
          f"{at_zero:.4f} vs {no_skill:.4f}")


def test_saving(tmp):
    obj = to_py({"a": np.float64(0.5), "b": np.int64(3), "c": np.bool_(True),
                 "d": np.arange(3), "e": torch.tensor(2.5), 4: (np.float32(1.5),)})
    json.dumps(obj)
    path = os.path.join(tmp, "x.pt")
    torch.save({"w": torch.zeros(2), **obj}, path)
    loaded = torch.load(path, weights_only=True)
    check("saving: json and torch.load(weights_only=True) accept converted values",
          loaded["b"] == 3 and loaded["d"] == [0, 1, 2])


def test_end_to_end(tmp):
    data = os.path.join(tmp, "synthetic")
    code, log = run(["make_synthetic_data.py", "--out", data, "--patients", "60"])
    check("make synthetic data", code == 0, log.strip().splitlines()[-1] if log else "")
    processed = os.path.join(data, "processed_96")
    code, log = run(["preprocess.py", "--src", os.path.join(data, "raw"), "--dst", processed,
                     "--size", "96", "--workers", "2"])
    check("preprocess (the one corrupt file is expected to fail)", code == 0 and "1 images failed" in log)
    labels = os.path.join(data, "trainLabels.csv")
    test_split(labels)

    for target in ("ordinal", "binary"):
        out = os.path.join(tmp, f"run_{target}")
        args = ["train.py", "--labels", labels, "--images", processed, "--size", "96",
                "--epochs", "2", "--batch", "8", "--workers", "0", "--target", target, "--out", out]
        code, log = run(args)
        if code != 0:
            print(log[-3000:])
        check(f"[{target}] training runs to the end", code == 0 and "TEST (best epoch" in log)
        if code != 0:
            continue
        expected = ["config.json", "history.json", "best.pt", "val_predictions.csv",
                    "test_predictions.csv", "test_results.json"]
        missing = [f for f in expected if not os.path.exists(os.path.join(out, f))]
        check(f"[{target}] all output files written", not missing, f"missing {missing}" if missing else "")

        ckpt = torch.load(os.path.join(out, "best.pt"), map_location="cpu", weights_only=True)
        check(f"[{target}] best.pt reloads with weights_only=True", "loss" in ckpt and ckpt["target"] == target)

        val = pd.read_csv(os.path.join(out, "val_predictions.csv"), converters={"score": float})
        labels_v = val["level"] >= 2
        history = json.load(open(os.path.join(out, "history.json")))
        best_row = next(r for r in history if r["epoch"] == ckpt["epoch"])
        sens_v, spec_v = sens_spec(labels_v, val["score"], ckpt["threshold"])
        check(f"[{target}] saved val predictions reproduce the logged AUC and specificity",
              safe_auc(labels_v, val["score"]) == ckpt["val_auc"] == best_row["val_auc"]
              and abs(spec_v - best_row["val_specificity"]) < 1e-12)
        check(f"[{target}] the `referred` column matches the stored threshold (val)",
              (val["referred"] == (val["score"] >= ckpt["threshold"])).all() and sens_v >= 0.9)

        results = json.load(open(os.path.join(out, "test_results.json")))
        check(f"[{target}] test_results.json is complete",
              {"auc", "sensitivity", "specificity", "threshold", "best_epoch"} <= set(results))
        test = pd.read_csv(os.path.join(out, "test_predictions.csv"), converters={"score": float})
        labels_t = test["level"] >= 2
        sens_t, spec_t = sens_spec(labels_t, test["referred"], True)
        check(f"[{target}] test predictions reproduce test_results.json",
              abs(safe_auc(labels_t, test["score"]) - results["auc"]) < 1e-12
              and (sens_t, spec_t) == (results["sensitivity"], results["specificity"])
              and sens_spec(labels_t, test["score"], results["threshold"]) == (sens_t, spec_t))

        code, log = run(args)
        check(f"[{target}] a second run into the same folder is refused",
              code != 0 and "already holds results" in log)

    # Predicted 0-4 grade from the ordinal cutpoints: saved by train.py, reproduced by grade_report.py,
    # hand-written kappa equal to scikit-learn's, grade probabilities sum to 1; binary runs refused.
    from sklearn.metrics import cohen_kappa_score
    from grade_report import load_cutpoints, weighted_kappa
    run_o_dir = os.path.join(tmp, "run_ordinal")
    vo = pd.read_csv(os.path.join(run_o_dir, "val_predictions.csv"), converters={"score": float})
    lossf, _ = load_cutpoints(run_o_dir)
    with torch.no_grad():
        again = lossf.predicted_grade(torch.tensor(vo["score"].to_numpy())).numpy()
        probs = lossf.grade_probs(torch.linspace(-8, 8, 50))
        median = (probs.cumsum(dim=1) < 0.5).sum(dim=1)      # first grade where the cumulative share reaches 0.5
        direct = lossf.predicted_grade(torch.linspace(-8, 8, 50))
    rng = np.random.default_rng(0)
    t_k = rng.integers(0, 5, 300)
    p_k = np.clip(t_k + rng.integers(-2, 3, 300), 0, 4)
    code_g, log_g = run(["grade_report.py", run_o_dir, "--n-boot", "50"])
    code_gb, log_gb = run(["grade_report.py", os.path.join(tmp, "run_binary")])
    check("predicted grade: saved = recomputed, median of the grade probabilities, kappa = sklearn's, binary refused",
          (vo["predicted_grade"].to_numpy() == again).all() and torch.allclose(probs.sum(dim=1), torch.ones(50))
          and (probs >= 0).all() and torch.equal(median, direct)
          and abs(weighted_kappa(t_k, p_k) - cohen_kappa_score(t_k, p_k, weights="quadratic")) < 1e-12
          and code_g == 0 and "weighted kappa" in log_g and code_gb != 0 and "only the ordinal" in log_gb,
          (log_g or log_gb).strip().splitlines()[-1] if (log_g or log_gb) else "")

    # analyze.py on the two runs above: a single-run report and a paired comparison.
    run_o, run_b = os.path.join(tmp, "run_ordinal"), os.path.join(tmp, "run_binary")
    code1, log1 = run(["analyze.py", run_o, "--n-boot", "50"])
    code2, log2 = run(["analyze.py", run_o, run_b, "--n-boot", "50"])
    code3, log3 = run(["analyze.py", run_o, run_b, "--split", "test"])
    check("analyze.py: report, paired comparison, and refusal to compare on test",
          code1 == 0 and "Per patient" in log1 and code2 == 0 and "Verdict" in log2
          and code3 != 0 and "validation only" in log3)
    code4, log4 = run(["analyze.py", run_o, run_b, "--ensemble", "--both-eyes", "--final-test", "--n-boot", "50"])
    check("analyze.py: ensemble + both eyes, chosen on validation, applied to test once",
          code4 == 0 and "chosen w =" in log4 and "TEST SET, evaluated once" in log4)

    # TTA: the 8 orientations are 8 different exact pixel shuffles; view 1 reproduces the run;
    # validation must come first and the test eyes can be scored only once.
    sys.path.insert(0, HERE)
    from tta import eight_views
    x = torch.arange(2 * 3 * 4 * 4, dtype=torch.float32).reshape(2, 3, 4, 4)
    views = eight_views(x)
    check("tta: 8 distinct orientations that only move pixels",
          len({tuple(v.flatten().tolist()) for v in views}) == 8
          and all(torch.equal(v.flatten().sort().values, x.flatten().sort().values) for v in views))
    tta_out = os.path.join(tmp, "run_ordinal_tta")
    tta_args = ["tta.py", "--run", run_o, "--images", processed, "--workers", "0", "--out", tta_out]
    code_t0, log_t0 = run(tta_args + ["--split", "test"])
    code_v, log_v = run(tta_args)
    plain_ok = False
    if code_v == 0:
        info = json.load(open(os.path.join(tta_out, "tta.json")))
        ckpt_o = torch.load(os.path.join(run_o, "best.pt"), map_location="cpu", weights_only=True)
        plain_ok = abs(info["val_auc_plain"] - ckpt_o["val_auc"]) < 1e-9
    code_t, log_t = run(tta_args + ["--split", "test"])
    code_t2, log_t2 = run(tta_args + ["--split", "test"])
    code_v2, log_v2 = run(tta_args)
    code_a, log_a = run(["analyze.py", tta_out, "--both-eyes", "--final-test", "--n-boot", "50"])
    check("tta: view 1 reproduces the run's validation AUC", plain_ok)
    check("tta: validation first, test once, then validation is frozen",
          code_t0 != 0 and code_v == 0 and code_t == 0 and code_t2 != 0 and code_v2 != 0)
    check("tta: analyze.py reads its output (both eyes + final test)",
          code_a == 0 and "TEST SET, evaluated once" in log_a)

    # tta.py --eval-size: scores at another size into its own folder, records the size, and the
    # test pass refuses a size other than the one the validation cutoff was chosen at.
    tta_s = os.path.join(tmp, "run_ordinal_tta_s112")
    s_args = ["tta.py", "--run", run_o, "--images", processed, "--workers", "0", "--out", tta_s]
    code_s, log_s = run(s_args + ["--eval-size", "112"])
    size_ok = code_s == 0 and json.load(open(os.path.join(tta_s, "tta.json")))["eval_size"] == 112
    code_s2, _ = run(s_args + ["--split", "test", "--eval-size", "96"])
    code_s3, _ = run(s_args + ["--split", "test"])
    check("tta --eval-size: own size recorded, test pass must reuse it",
          size_ok and code_s2 != 0 and code_s3 == 0, log_s.strip().splitlines()[-1] if log_s else "")

    # --ema: the average follows d * avg + (1 - d) * live (d growing from small at the start),
    # and a run with it saves the averaged network plus the live network's best epoch.
    from train import WeightAverage
    live = torch.nn.Linear(2, 1)
    avg = WeightAverage([live], 0.5)
    start = live.weight.detach().clone()
    with torch.no_grad():
        live.weight.add_(1.0)
    avg.update([live])                                 # n = 1: d = min(0.5, 2/11) = 2/11
    want = start * 2 / 11 + live.weight.detach() * 9 / 11
    check("ema: one update gives d * average + (1 - d) * live, d = min(decay, (1+n)/(10+n))",
          torch.allclose(avg.copies[0].weight, want))
    out = os.path.join(tmp, "run_ema")
    code, log = run(["train.py", "--labels", labels, "--images", processed, "--size", "96", "--epochs", "2",
                     "--batch", "8", "--workers", "0", "--ema", "0.99", "--out", out])
    code_a, log_a = run(["analyze.py", os.path.join(out, "live"), out, "--n-boot", "50"]) if code == 0 else (1, "")
    ema_ok = code == 0 and torch.load(os.path.join(out, "best.pt"), weights_only=True)["ema"] == 0.99
    check("train.py --ema runs, saves the average, and analyze.py pairs it with the live weights",
          ema_ok and code_a == 0 and "val_auc_live" in json.load(open(os.path.join(out, "history.json")))[0],
          log.strip().splitlines()[-1] if log else "")

    # --aug strong (exp17): the camera steps give valid, different pictures; a short run trains with it.
    from data import make_transforms
    from PIL import Image as PILImage
    photo = PILImage.open(os.path.join(processed, sorted(f for f in os.listdir(processed) if f.endswith(".jpg"))[0]))
    std_tf, _ = make_transforms(96, [0.5] * 3, [0.25] * 3, (128, 128, 128), aug="standard")
    strong_tf, _ = make_transforms(96, [0.5] * 3, [0.25] * 3, (128, 128, 128), aug="strong")
    torch.manual_seed(0)
    views = [strong_tf(photo) for _ in range(20)]
    check("aug strong: right shape, finite values, every view different",
          all(v.shape == std_tf(photo).shape and torch.isfinite(v).all() for v in views)
          and len({round(float(v.sum()), 3) for v in views}) == 20)
    out = os.path.join(tmp, "run_aug")
    code, log = run(["train.py", "--labels", labels, "--images", processed, "--size", "96", "--epochs", "2",
                     "--batch", "8", "--workers", "0", "--aug", "strong", "--out", out])
    check("train.py --aug strong runs and records it in config.json",
          code == 0 and json.load(open(os.path.join(out, "config.json"))).get("aug") == "strong",
          log.strip().splitlines()[-1] if log else "")

    # --mixstyle / --quality-mix: cross-mixing photos' look, and camera faults on part of each batch.
    from model import MixStyle, build_model as _build
    from quality_mix import _checks as qm_checks
    for name, ok, detail in qm_checks():
        check(f"quality_mix.py: {name}", ok, detail)
    torch.manual_seed(0)
    net = _build(18, "gem").eval()
    keys = list(net.state_dict())
    x = torch.randn(4, 3, 64, 64)
    with torch.no_grad():
        before = net(x)
        net.mix = MixStyle(p=1.0)
        after_eval = net(x)
        net.train()
        mixed = net(x)
        net.mix = None
        plain_train = net(x)
    check("MixStyle: no weights (best.pt keys unchanged), does nothing in eval mode, mixes in training",
          list(net.state_dict()) == keys and torch.equal(before, after_eval)
          and not torch.allclose(mixed, plain_train))
    out = os.path.join(tmp, "run_mixstyle")
    code, log = run(["train.py", "--labels", labels, "--images", processed, "--size", "96", "--epochs", "2",
                     "--batch", "8", "--workers", "0", "--mixstyle", "0.5", "--quality-mix", "0.3", "--out", out])
    cfg = json.load(open(os.path.join(out, "config.json"))) if code == 0 else {}
    check("train.py --mixstyle --quality-mix runs and records both in config.json",
          code == 0 and cfg.get("mixstyle") == 0.5 and cfg.get("quality_mix") == 0.3,
          log.strip().splitlines()[-1] if log else "")
    if code == 0:
        rob = [os.path.join(tmp, "rob_a"), os.path.join(tmp, "rob_b")]
        vp = pd.read_csv(os.path.join(run_o_dir, "val_predictions.csv"))   # made-up EyeQ grades for its val eyes
        rob_eyeq = os.path.join(tmp, "rob_eyeq.csv")
        pd.DataFrame({"image": vp["image"].astype(str) + ".jpeg",
                      "quality": np.random.default_rng(1).choice([0, 1, 2], len(vp), p=[.5, .3, .2])}).to_csv(rob_eyeq)
        code_r1, log_r1 = run(["robustness.py", "score", "--run", run_o_dir, "--images", processed,
                               "--workers", "0", "--eyeq-labels", rob_eyeq, "--out", rob[0]])
        code_r2, log_r2 = run(["robustness.py", "score", "--run", out, "--images", processed,
                               "--workers", "0", "--out", rob[1]])
        code_r3, _ = run(["robustness.py", "score", "--run", out, "--images", processed, "--workers", "0",
                          "--out", rob[1]])
        code_c, log_c = run(["robustness.py", "compare", rob[0], rob[1], "--n-boot", "50"])
        res = json.load(open(os.path.join(rob[0], "robustness.json"))) if code_r1 == 0 else {}
        check("robustness.py: self-check passes, scores 9 cameras, EyeQ groups + quality gap, refuses a second scoring, compares two runs",
              code_r1 == 0 and code_r2 == 0 and code_r3 != 0 and code_c == 0
              and len(res.get("cameras", {})) == 9 and "AUC lost jpeg" in log_c
              and "lower" in res.get("eyeq", {}) and len(res.get("eyeq_gap", {}).get("range95", [])) == 2,
              (log_r1 + log_r2 + log_c).strip().splitlines()[-1])

    # Stage 2: pretraining leaves out validation/test patients, and train.py --init uses its encoder.
    pre = os.path.join(tmp, "pre")
    code, log = run(["pretrain.py", "--images", processed, "--exclude-labels", labels, "--size", "96",
                     "--epochs", "1", "--batch", "8", "--workers", "0", "--out", pre])
    check("pretrain.py runs and writes encoder.pt", code == 0 and os.path.exists(os.path.join(pre, "encoder.pt")))
    if code == 0:
        sys.path.insert(0, HERE)
        from pretrain import list_images
        _, val_p, test_p = split_by_patient(load_labels(labels), seed=42)
        paths, _, _ = list_images([processed], labels, 42)
        used = {os.path.basename(x)[:-4].split("_")[0] for x in paths}
        check("pretraining never sees validation or test patients",
              not (used & (set(val_p["patient"]) | set(test_p["patient"]))))
        out = os.path.join(tmp, "run_init")
        code, log = run(["train.py", "--labels", labels, "--images", processed, "--size", "96", "--epochs", "1",
                         "--batch", "8", "--workers", "0", "--pool", "gem", "--init",
                         os.path.join(pre, "encoder.pt"), "--out", out])
        loaded = False
        if code == 0:
            enc = torch.load(os.path.join(pre, "encoder.pt"), weights_only=True)["encoder"]
            from model import build_model
            m = build_model(18, "gem")
            m.load_state_dict(enc, strict=False)
            loaded = json.load(open(os.path.join(out, "config.json")))["init"] is not None
        check("train.py --init starts from the pretrained encoder and records it", code == 0 and loaded)

    # Gradient accumulation: --accum 2 runs (pieces of 4 images) and is recorded.
    out = os.path.join(tmp, "run_accum")
    code, log = run(["train.py", "--labels", labels, "--images", processed, "--size", "96", "--epochs", "1",
                     "--batch", "8", "--accum", "2", "--workers", "0", "--out", out])
    check("train.py --accum 2 runs and records it",
          code == 0 and json.load(open(os.path.join(out, "config.json")))["accum"] == 2)

    # Extra labeled photos (training only) and the labels authenticity check. A second synthetic
    # set gets new patient numbers (+100000), like the EyePACS test folder's own patients.
    data2 = os.path.join(tmp, "synthetic2")
    run(["make_synthetic_data.py", "--out", data2, "--patients", "30", "--seed", "1"])
    p2 = os.path.join(data2, "processed_96")
    run(["preprocess.py", "--src", os.path.join(data2, "raw"), "--dst", p2, "--size", "96", "--workers", "2"])
    renamed = os.path.join(data2, "renamed")
    os.makedirs(renamed)
    shutil.copy(os.path.join(p2, "preprocess.json"), renamed)
    new_name = lambda n: f"{int(n.split('_')[0]) + 100000}_{n.split('_')[1]}"
    lab2 = pd.read_csv(os.path.join(data2, "trainLabels.csv"))
    for n in lab2["image"]:
        if os.path.exists(os.path.join(p2, f"{n}.jpg")):
            shutil.copy(os.path.join(p2, f"{n}.jpg"), os.path.join(renamed, f"{new_name(n)}.jpg"))
    extra_csv = os.path.join(data2, "extra.csv")
    lab2.assign(image=lab2["image"].map(new_name)).to_csv(extra_csv, index=False)
    _, val_p, _ = split_by_patient(load_labels(labels), seed=42)
    bad_csv = os.path.join(data2, "extra_bad.csv")
    pd.concat([pd.read_csv(extra_csv), val_p[["image", "level"]].head(1)]).to_csv(bad_csv, index=False)
    base = ["train.py", "--labels", labels, "--images", processed, "--size", "96", "--epochs", "1",
            "--batch", "8", "--workers", "0"]
    out = os.path.join(tmp, "run_extra")
    # 2 epochs here: check_labels.py below needs a model that has learned something.
    code, log = run([a if a != "1" else "2" for a in base] + ["--extra-labels", extra_csv,
                                                              "--extra-images", renamed, "--out", out])
    same_val = code == 0 and pd.read_csv(os.path.join(out, "val_predictions.csv"))["image"].tolist() == \
        pd.read_csv(os.path.join(run_o, "val_predictions.csv"))["image"].tolist()
    extra_rec = json.load(open(os.path.join(out, "config.json")))["extra"] if code == 0 else None
    check("train.py --extra-labels: extra photos join training only, validation eyes unchanged",
          same_val and "extra:" in log and extra_rec and extra_rec[0]["n_images"] > 50)
    code_b, log_b = run(base + ["--extra-labels", bad_csv, "--extra-images", renamed,
                                "--out", os.path.join(tmp, "run_extra_bad")])
    with open(os.path.join(renamed, "preprocess.json")) as f:
        recipe = json.load(f)
    with open(os.path.join(renamed, "preprocess.json"), "w") as f:
        json.dump(dict(recipe, size=128), f)
    code_m, log_m = run(base + ["--extra-labels", extra_csv, "--extra-images", renamed,
                                "--out", os.path.join(tmp, "run_extra_mismatch")])
    with open(os.path.join(renamed, "preprocess.json"), "w") as f:
        json.dump(recipe, f)
    check("train.py --extra-labels refuses validation/test patients and differently preprocessed photos",
          code_b != 0 and "validation/test patients" in log_b and code_m != 0 and "preprocessed differently" in log_m)
    shuffled_csv = os.path.join(data2, "extra_shuffled.csv")
    sh = pd.read_csv(extra_csv)
    sh.assign(level=sh["level"].sample(frac=1, random_state=0).to_numpy()).to_csv(shuffled_csv, index=False)
    chk = ["check_labels.py", "--run", out, "--images", renamed, "--workers", "0", "--labels"]
    code_g, log_g = run(chk + [extra_csv])
    code_s, log_s = run(chk + [shuffled_csv])
    code_c, log_c = run(chk + [bad_csv])
    auc_of = lambda log: float(log.split("AUC against the file's grades:")[1].split()[0])
    check("check_labels.py: real grades score higher than shuffled ones; held-out patients refused",
          code_g == 0 and code_s == 0 and auc_of(log_g) > auc_of(log_s)
          and code_c != 0 and "validation/test patients" in log_c)

    # DDR: the converter (drops ungradable grade 5 and label lines without a photo), preprocess.py
    # with several source folders (and its refusal of duplicate names), and training with TWO
    # extra datasets at once. A fake DDR layout: DR_grading/{train,valid,test}.txt + photo folders.
    ddr = os.path.join(data2, "DR_grading")
    # Only photos that preprocess fine (the synthetic set has one deliberately corrupt file).
    raw2 = sorted(f for f in os.listdir(os.path.join(data2, "raw"))
                  if f.endswith(".jpeg") and os.path.exists(os.path.join(p2, f[:-5] + ".jpg")))
    lab2_map = dict(zip(lab2["image"], lab2["level"]))
    expected = 0
    for k, part in enumerate(("train", "valid", "test")):
        os.makedirs(os.path.join(ddr, part))
        lines = []
        for j, f in enumerate(raw2[k * 12:(k + 1) * 12]):
            name = f"{k:03d}-{j:04d}-000.jpg"            # DDR-style name: no "_", no patient number
            grade = 5 if j == 0 else lab2_map[f[:-5]]    # one ungradable photo per part
            if j != 1:                                   # one label line without its photo per part
                shutil.copy(os.path.join(data2, "raw", f), os.path.join(ddr, part, name))
            lines.append(f"{name} {grade}")
            expected += j not in (0, 1)
        with open(os.path.join(ddr, f"{part}.txt"), "w") as fh:
            fh.write("\n".join(lines) + "\n")
    ddr_csv = os.path.join(data2, "ddr_labels.csv")
    code_c, log_c = run(["convert_ddr.py", "--root", ddr, "--out", ddr_csv])
    rows = pd.read_csv(ddr_csv) if code_c == 0 else pd.DataFrame()
    check("convert_ddr.py: keeps gradable photos with a file, drops grade 5 and missing photos",
          code_c == 0 and len(rows) == expected and rows["level"].between(0, 4).all())
    ddr_proc = os.path.join(data2, "processed_ddr")
    code_p, log_p = run(["preprocess.py", "--src"] + [os.path.join(ddr, q) for q in ("train", "valid", "test")]
                        + ["--dst", ddr_proc, "--size", "96", "--workers", "2"])
    n_out = len([f for f in os.listdir(ddr_proc) if f.endswith(".jpg")]) if code_p == 0 else 0
    dup = os.path.join(data2, "dup_src")
    os.makedirs(dup)
    shutil.copy(os.path.join(ddr, "train", "000-0002-000.jpg"), dup)
    code_d, log_d = run(["preprocess.py", "--src", os.path.join(ddr, "train"), dup,
                         "--dst", os.path.join(data2, "processed_dup"), "--size", "96", "--workers", "2"])
    check("preprocess.py: several source folders into one, refuses duplicate names",
          code_p == 0 and n_out == 33 and code_d != 0 and "names must be unique" in log_d)
    out = os.path.join(tmp, "run_two_extras")
    code, log = run(base + ["--extra-labels", extra_csv, ddr_csv, "--extra-images", renamed, ddr_proc, "--out", out])
    rec = json.load(open(os.path.join(out, "config.json")))["extra"] if code == 0 else []
    check("train.py: two extra datasets at once, each recorded",
          code == 0 and len(rec) == 2 and rec[1]["n_images"] == expected and "train now" in log)

    # --source-mix: the sampler keeps every batch's mix within one photo of the shares, uses every photo of a
    # source before repeating one, and train.py records it; a wrong number of shares is refused.
    from data import SourceMixSampler
    src = np.array([0] * 100 + [1] * 300 + [2] * 40)
    smp = SourceMixSampler(src, [2, 2, 1], seed=0)
    epochs = [np.array(list(smp)) for _ in range(3)]
    quota = np.array([0.4, 0.4, 0.2]) * 32
    batch_ok = all(np.all(np.abs(np.bincount(src[e[i:i + 32]], minlength=3) - quota) <= 1)
                   for e in epochs for i in range(0, len(e) - 31, 32))
    seen = np.concatenate(epochs)
    # source 1 (300 photos, 176 slots/epoch): 528 draws over 3 epochs = every photo once, then 228 again
    reps = np.bincount(seen[src[seen] == 1], minlength=400)[100:400]
    small = np.bincount(seen[src[seen] == 2], minlength=440)[400:]      # 40 photos, 264 draws: 6-7 each
    out_mix = os.path.join(tmp, "run_mix")
    code_m, log_m = run(base + ["--extra-labels", extra_csv, ddr_csv, "--extra-images", renamed, ddr_proc,
                                "--source-mix", "0.4", "0.4", "0.2", "--out", out_mix])
    mix_rec = json.load(open(os.path.join(out_mix, "config.json")))["source_mix"] if code_m == 0 else None
    code_m2, log_m2 = run(base + ["--extra-labels", extra_csv, "--extra-images", renamed,
                                  "--source-mix", "0.4", "0.4", "0.2", "--out", os.path.join(tmp, "run_mix_bad")])
    check("train.py --source-mix: batches hold the mix, photos used evenly, recorded; wrong count refused",
          batch_ok and len(seen) == 3 * 440 and set(reps) <= {1, 2} and set(small) <= {6, 7}
          and code_m == 0 and mix_rec and np.allclose(mix_rec["shares"], [0.4, 0.4, 0.2])
          and "source mix per batch" in log_m and code_m2 != 0 and "needs 2 shares" in log_m2)

    # External test (Stage 4), on a synthetic "other hospital" in Messidor-2's file formats:
    # grades with image_id/adjudicated_* columns, a left;right pairing file, one ungradable photo.
    run_b_dir = os.path.join(tmp, "run_binary")
    tta_b = os.path.join(tmp, "run_binary_tta")
    run(["tta.py", "--run", run_b_dir, "--images", processed, "--workers", "0", "--out", tta_b])
    ext = pd.read_csv(extra_csv)
    ext["patient"] = ext["image"].str.split("_").str[0]
    ext["side"] = ext["image"].str.split("_").str[1]
    has_img = ext["image"].map(lambda n: os.path.exists(os.path.join(renamed, f"{n}.jpg")))
    # Like the real Messidor-2 file: an ungradable photo has an EMPTY grade (and DME).
    pd.DataFrame({"image_id": ext["image"] + ".png",
                  "adjudicated_dr_grade": ext["level"].where(has_img),
                  "adjudicated_dme": pd.Series(0, index=ext.index).where(has_img),
                  "adjudicated_gradable": has_img.astype(int)}).to_csv(
        os.path.join(data2, "ext_grades.csv"), index=False)
    pairs = ext.pivot(index="patient", columns="side", values="image")
    with open(os.path.join(data2, "ext_pairs.csv"), "w") as f:      # same layout as messidor-2.csv
        f.write("left;right \n" + "".join(f"{l}.png;{r}.png\n" for l, r in zip(pairs["left"], pairs["right"])))
    ext_args = ["external_test.py", "--tta-runs", tta_out, tta_b, "--images", renamed,
                "--grades", os.path.join(data2, "ext_grades.csv"), "--pairs", os.path.join(data2, "ext_pairs.csv"),
                "--n-boot", "50", "--workers", "0"]
    ext_out = os.path.join(tmp, "external")
    code_e, log_e = run(ext_args + ["--out", ext_out])
    if code_e != 0:
        print(log_e[-3000:])
    res = json.load(open(os.path.join(ext_out, "external_results.json"))) if code_e == 0 else {}
    check("external_test.py: scores once with validation choices; cautious cutoff refers at least as many",
          code_e == 0 and "EXTERNAL TEST" in log_e and res.get("n_patients") == len(pairs)
          and res["cautious"]["cutoff"] <= res["standard"]["cutoff"]
          and res["cautious"]["share_referred"] >= res["standard"]["share_referred"]
          and res["n_ungradable_excluded"] == int((~has_img).sum()))
    code_e2, log_e2 = run(ext_args + ["--out", ext_out])
    with open(os.path.join(renamed, "preprocess.json")) as f:
        recipe = json.load(f)
    with open(os.path.join(renamed, "preprocess.json"), "w") as f:
        json.dump(dict(recipe, size=128), f)
    code_e3, log_e3 = run(ext_args + ["--out", os.path.join(tmp, "external_mismatch")])
    with open(os.path.join(renamed, "preprocess.json"), "w") as f:
        json.dump(recipe, f)
    check("external_test.py refuses a second scoring and differently preprocessed photos",
          code_e2 != 0 and "already scored once" in log_e2 and code_e3 != 0 and "preprocessed with" in log_e3)

    # APTOS format (id_code, diagnosis; no pairing file): every photo is its own patient, both-eyes off.
    aptos_csv = os.path.join(data2, "aptos_grades.csv")
    ext[has_img].assign(id_code=ext["image"], diagnosis=ext["level"])[["id_code", "diagnosis"]].to_csv(
        aptos_csv, index=False)
    code_a, log_a = run(["external_test.py", "--tta-runs", tta_out, "--images", renamed, "--grades", aptos_csv,
                         "--n-boot", "50", "--workers", "0", "--out", os.path.join(tmp, "external_aptos")])
    res_a = json.load(open(os.path.join(tmp, "external_aptos", "external_results.json"))) if code_a == 0 else {}
    check("external_test.py reads APTOS grades without pairing: one photo = one patient, no both-eyes",
          code_a == 0 and "APTOS grades" in log_a and res_a.get("n_patients") == res_a.get("n_images") == int(has_img.sum())
          and res_a.get("both_eyes_w") == 0 and "macular edema" not in log_a)

    # compare_external.py: a second system on the SAME photos, compared paired; it must reproduce each
    # folder's own numbers (same --n-boot and seed) and refuse two folders that scored different photos.
    aptos_b = os.path.join(tmp, "external_aptos_b")
    run(["external_test.py", "--tta-runs", tta_b, "--images", renamed, "--grades", aptos_csv,
         "--n-boot", "50", "--workers", "0", "--out", aptos_b])
    code_c, log_c = run(["compare_external.py", os.path.join(tmp, "external_aptos"), aptos_b, "--n-boot", "50"])
    code_c2, log_c2 = run(["compare_external.py", ext_out, aptos_b, "--n-boot", "50"])
    check("compare_external.py: paired, reproduces each system's own results, refuses different photo sets",
          code_c == 0 and log_c.count("matches external_results.json") == 2 and "B - A" in log_c
          and code_c2 != 0 and "did not score the same photos" in log_c2,
          (log_c or log_c2).strip().splitlines()[-1] if (log_c or log_c2) else "")

    # AdaBN: BatchNorm statistics become the plain average of the calibration batches' statistics,
    # while every weight stays as it was and the model ends in evaluation mode.
    from external_test import adapt_batchnorm, two_halves
    torch.manual_seed(0)
    net = torch.nn.Sequential(torch.nn.Conv2d(3, 4, 3), torch.nn.BatchNorm2d(4), torch.nn.ReLU(),
                              torch.nn.Dropout(0.5))
    weights = net[0].weight.detach().clone()
    batches = [(torch.randn(8, 3, 10, 10) * 2 + 1, None) for _ in range(3)]
    with torch.no_grad():
        want = torch.stack([net[0](x).mean(dim=(0, 2, 3)) for x, _ in batches]).mean(dim=0)
    n_bn = adapt_batchnorm(net, batches, torch.device("cpu"), False)
    halves = two_halves(["a", "a", "b", "c", "c", "d", "e"], 0)
    check("adabn: statistics re-measured as the batch average, weights untouched, eval mode; halves keep patients",
          n_bn == 1 and torch.allclose(net[1].running_mean, want, atol=1e-6) and torch.equal(net[0].weight, weights)
          and not net.training and not net[3].training
          and halves[0] == halves[1] and halves[3] == halves[4] and set(halves) == {0, 1})
    adabn_out = os.path.join(tmp, "external_aptos_adabn")
    code_d, log_d = run(["external_test.py", "--tta-runs", tta_out, "--images", renamed, "--grades", aptos_csv,
                         "--n-boot", "50", "--workers", "0", "--adapt-bn", "--out", adabn_out])
    res_d = json.load(open(os.path.join(adabn_out, "external_results.json"))) if code_d == 0 else {}
    plain_scores = pd.read_csv(os.path.join(tmp, "external_aptos", "external_predictions.csv"))["score_0"]
    adabn_scores = pd.read_csv(os.path.join(adabn_out, "external_predictions.csv"))["score_0"] if code_d == 0 else None
    code_d2, log_d2 = run(["compare_external.py", os.path.join(tmp, "external_aptos"), adabn_out, "--n-boot", "50"])
    check("external_test.py --adapt-bn: both halves scored, recorded, scores change, compare_external pairs it",
          code_d == 0 and log_d.count("AdaBN:") == 2 and res_d.get("adapt_bn") == {"halves": 2, "seed": 0}
          and adabn_scores.notna().all() and not np.allclose(adabn_scores, plain_scores) and code_d2 == 0,
          (log_d or log_d2).strip().splitlines()[-1] if (log_d or log_d2) else "")

    # adapt_site.py: calibrate a "new clinic" on its ungraded photos, then screen. The cutoffs must be the
    # ones external_test.py fixed on validation for the same system (no pairing), and the screening
    # scores must be the adapted models' standardized TTA scores.
    site = os.path.join(tmp, "site_x")
    code_s, log_s = run(["adapt_site.py", "adapt", "--tta-runs", tta_out, "--images", renamed, "--out", site,
                         "--workers", "0", "--n-boot", "50", "--min-photos", "20"])
    code_s2, log_s2 = run(["adapt_site.py", "adapt", "--tta-runs", tta_out, "--images", renamed, "--out", site,
                           "--workers", "0", "--min-photos", "20"])
    code_s3, log_s3 = run(["adapt_site.py", "adapt", "--tta-runs", tta_out, "--images", renamed,
                           "--out", os.path.join(tmp, "site_small"), "--workers", "0"])
    screened = os.path.join(site, "week1.csv")
    code_s4, log_s4 = run(["adapt_site.py", "score", "--site", site, "--images", renamed, "--out", screened,
                           "--workers", "0"])
    site_ok = False
    if code_s == 0 and code_s4 == 0:
        info = json.load(open(os.path.join(site, "site.json")))
        from tta import score_eyes
        from data import FundusDataset, make_transforms
        from model import build_model
        ck = torch.load(os.path.join(site, "model_0.pt"), map_location="cpu")
        net = build_model(**ck["arch"])
        net.load_state_dict(ck["model"])
        orig = torch.load(os.path.join(run_o, "best.pt"), map_location="cpu")
        _, tf = make_transforms(ck["size"], ck["mean"], ck["std"])
        sc = pd.read_csv(screened, dtype={"image": str})
        _, tta_s = score_eyes(net, torch.utils.data.DataLoader(
            FundusDataset(sc.assign(level=0), renamed, tf), batch_size=16), torch.device("cpu"), False)
        mean_, sd_ = info["scales"][0]
        moved = any(not torch.equal(ck["model"][k], orig["model"][k]) for k in ck["model"] if "running_mean" in k)
        same_w = all(torch.equal(ck["model"][k], orig["model"][k]) for k in ck["model"]
                     if not k.endswith(("running_mean", "running_var", "num_batches_tracked")))
        site_ok = (abs(info["cutoff_standard"] - res_a["standard"]["cutoff"]) < 1e-12
                   and abs(info["cutoff_cautious"] - res_a["cautious"]["cutoff"]) < 1e-12
                   and np.allclose(sc["score"], (tta_s - mean_) / sd_, atol=1e-6) and moved and same_w
                   and (sc["referred_standard"] == (sc["score"] >= info["cutoff_standard"])).all()
                   and sc["in_calibration"].all() and info["models"][0]["bn_layers"] == 20)
    check("adapt_site.py: BatchNorm-only calibration, validation cutoffs kept, screening scores reproduce; "
          "refuses a second calibration and too few photos",
          site_ok and code_s2 != 0 and "already calibrated" in log_s2 and code_s3 != 0 and "need at least" in log_s3,
          (log_s or log_s4).strip().splitlines()[-1] if (log_s or log_s4) else "")

    # quality_check.py: fitted on training photos, limits on validation pictures; normal photos from another
    # synthetic "clinic" pass far more often than noise, blank and heavily blurred pictures.
    from PIL import ImageFilter
    odd = os.path.join(tmp, "odd_photos")
    os.makedirs(odd)
    rng_q = np.random.default_rng(0)
    normal = sorted(f for f in os.listdir(renamed) if f.endswith(".jpg"))[:8]
    bg = tuple(int(c) for c in np.asarray(Image.open(os.path.join(renamed, normal[0])).convert("RGB"))[0, 0])
    for i, n in enumerate(normal):
        Image.fromarray(rng_q.integers(0, 256, (96, 96, 3), dtype=np.uint8)).save(os.path.join(odd, f"noise_{i}.jpg"))
        Image.new("RGB", (96, 96), bg).save(os.path.join(odd, f"blank_{i}.jpg"))
        Image.open(os.path.join(renamed, n)).filter(ImageFilter.GaussianBlur(4)).save(os.path.join(odd, f"blur_{i}.jpg"))
    code_q, log_q = run(["quality_check.py", "fit", "--run", run_o, "--images", processed, "--quantile", "0.05"])
    q_odd, q_norm = os.path.join(tmp, "q_odd.csv"), os.path.join(tmp, "q_norm.csv")
    code_q2, log_q2 = run(["quality_check.py", "check", "--run", run_o, "--images", odd, "--out", q_odd])
    code_q3, log_q3 = run(["quality_check.py", "check", "--run", run_o, "--images", renamed, "--out", q_norm])
    ok_odd = pd.read_csv(q_odd)["ok"].mean() if code_q2 == 0 else 1
    ok_norm = pd.read_csv(q_norm)["ok"].mean() if code_q3 == 0 else 0
    check("quality_check.py: unusual pictures flagged, normal photos from another clinic mostly pass",
          code_q == 0 and ok_odd <= 0.1 and ok_norm >= 0.7, f"ok: odd {ok_odd:.0%}, normal {ok_norm:.0%}")

    # rescore.py: rebuilds the validation eyes, reproduces the run's own AUC, and also reads a pre-revamp
    # style checkpoint (no arch/target/val_auc; AUC from history.json); analyze.py pairs the result.
    code_r, log_r = run(["rescore.py", "--run", run_o, "--labels", labels, "--images", processed, "--workers", "0"])
    resc = os.path.join(tmp, "run_ordinal_rescored")
    rv = pd.read_csv(os.path.join(resc, "val_predictions.csv"), converters={"score": float}) if code_r == 0 else None
    ov = pd.read_csv(os.path.join(run_o, "val_predictions.csv"), converters={"score": float})
    old_run = os.path.join(tmp, "run_old_style")
    os.makedirs(old_run)
    full = torch.load(os.path.join(run_o, "best.pt"), map_location="cpu")
    torch.save({k: full[k] for k in ("model", "mean", "std", "size", "threshold", "epoch")},
               os.path.join(old_run, "best.pt"))
    shutil.copy(os.path.join(run_o, "history.json"), old_run)
    code_r2, log_r2 = run(["rescore.py", "--run", old_run, "--labels", labels, "--images", processed,
                           "--workers", "0", "--split-after-drop"])
    code_r3, log_r3 = run(["analyze.py", resc, run_b, "--n-boot", "50"])
    code_r4, log_r4 = run(["rescore.py", "--run", run_o, "--labels", labels, "--images", processed, "--workers", "0"])
    check("rescore.py: same validation eyes and AUC as the run, old-style checkpoint read, analyze pairs it, once only",
          code_r == 0 and rv["image"].tolist() == ov["image"].tolist() and np.allclose(rv["score"], ov["score"], atol=1e-6)
          and "-> matches" in log_r and code_r2 == 0 and "-> matches" in log_r2 and code_r3 == 0 and "Verdict" in log_r3
          and code_r4 != 0 and "already rescored" in log_r4,
          (log_r or log_r2).strip().splitlines()[-1] if (log_r or log_r2) else "")

    # 6. The switches.
    tight = os.path.join(data, "processed_96_tight")
    code, log = run(["preprocess.py", "--src", os.path.join(data, "raw"), "--dst", tight,
                     "--size", "96", "--enhance", "--tight-mask", "--workers", "2"])
    info = json.load(open(os.path.join(tight, "preprocess.json"))) if code == 0 else {}
    sample = sorted(f for f in os.listdir(tight) if f.endswith(".jpg"))[0] if code == 0 else None
    corner = np.asarray(Image.open(os.path.join(tight, sample)).convert("RGB"))[0, 0] if sample else [0]
    check("preprocess --tight-mask: gray outside the eye, preprocess.json written",
          code == 0 and info.get("tight_mask") is True and all(abs(int(c) - 128) <= 6 for c in corner))
    out = os.path.join(tmp, "run_gem34")
    code, log = run(["train.py", "--labels", labels, "--images", tight, "--size", "96", "--epochs", "2",
                     "--batch", "8", "--workers", "0", "--pool", "gem", "--depth", "34", "--out", out])
    if code != 0:
        print(log[-3000:])
    arch = torch.load(os.path.join(out, "best.pt"), map_location="cpu", weights_only=True).get("arch") \
        if code == 0 else None
    check("train --pool gem --depth 34 runs and saves its architecture",
          arch == {"depth": 34, "pool": "gem", "dropout": 0.2})
    if code == 0:
        code, log = run(["heatmap.py", "--run", out, "--images", tight, "--per-group", "1"])
        pngs = os.listdir(os.path.join(out, "heatmaps")) if code == 0 else []
        check("heatmap.py rebuilds a GeM / depth-34 model and writes pictures", code == 0 and len(pngs) > 0)

    # site_sim.py (E0, pretend clinics): runs, records every draw, resumes to the same file, refuses a rerun.
    # Its own, larger synthetic set: the shared one's validation half is too small to hold both classes.
    sim_data = os.path.join(tmp, "synthetic_sim")
    run(["make_synthetic_data.py", "--out", sim_data, "--patients", "300", "--seed", "1"])
    sim_img = os.path.join(sim_data, "processed_64")
    run(["preprocess.py", "--src", os.path.join(sim_data, "raw"), "--dst", sim_img, "--size", "64", "--workers", "2"])
    sim_run = os.path.join(tmp, "run_sim")
    run(["train.py", "--labels", os.path.join(sim_data, "trainLabels.csv"), "--images", sim_img, "--size", "64",
         "--epochs", "2", "--batch", "16", "--workers", "0", "--out", sim_run])
    sim = os.path.join(tmp, "e0_sim")
    sim_args = ["site_sim.py", "--run", sim_run, "--images", sim_img, "--out", sim, "--rates", "0.1", "0.4",
                "--n-setup", "10", "--draws", "2", "--n-healthy", "20", "--fake-rate", "0.1", "--batch", "8"]
    code_s, log_s = run(sim_args)
    if code_s != 0:
        print(log_s[-3000:])
    draws_ok = False
    if code_s == 0:
        d = pd.read_csv(os.path.join(sim, "draws.csv"))
        before = open(os.path.join(sim, "draws.csv")).read()
        os.remove(os.path.join(sim, "e0_results.json"))
        code_s2, log_s2 = run(sim_args)                       # resume: every draw already done
        after = open(os.path.join(sim, "draws.csv")).read()
        code_s3, log_s3 = run(sim_args)                       # finished: refused
        res = json.load(open(os.path.join(sim, "e0_results.json")))
        draws_ok = (len(d) == 3 * 2 * 2 and set(d["method"]) == {"M1", "M3"} and code_s2 == 0 and before == after
                    and code_s3 != 0 and "already holds" in log_s3 and {"H0a", "H0b", "H0c", "stop_rule"} <= set(res["verdicts"]))
    check("site_sim.py: self-check passes, every draw recorded, resume adds nothing, rerun refused, verdicts written",
          code_s == 0 and "Self-check: val AUC" in log_s and draws_ok)

    # screening.py building blocks, site_study.py (E1-E4), screen.py (the tool), grade_report from a CSV alone.
    from screening import _checks as screening_checks
    for name, ok in screening_checks().items():
        check(f"screening.py: {name}", ok)
    clinic_csv = os.path.join(tmp, "clinic.csv")
    pd.read_csv(os.path.join(sim_data, "trainLabels.csv")).to_csv(clinic_csv, index=False)
    sealed_csv = os.path.join(tmp, "sealed.csv")
    pd.DataFrame({"image": ["no_such_photo"]}).to_csv(sealed_csv, index=False)
    study = os.path.join(tmp, "study")
    study_args = ["site_study.py", "--run", sim_run, "--clinic-labels", clinic_csv, "--clinic-images", sim_img,
                  "--sealed", sealed_csv, "--out", study, "--rates", "0.1", "0.4", "--n-setup", "12", "--draws", "1",
                  "--batch", "8"]
    code_t, log_t = run(study_args)
    if code_t != 0:
        print(log_t[-3000:])
    methods = set(pd.read_csv(os.path.join(study, "draws.csv"))["method"]) if code_t == 0 else set()
    pd.DataFrame({"image": [pd.read_csv(clinic_csv)["image"].iloc[3]]}).to_csv(sealed_csv, index=False)
    code_t2, log_t2 = run(study_args[:-2] + ["--out", os.path.join(tmp, "study2")])
    check("site_study.py: every method recorded per draw, sealed photos refused",
          code_t == 0 and {"M1", "M2", "M3", "M5", "M6", "M7", "M8", "REF", "M4+0.00"} <= methods
          and code_t2 != 0 and "sealed" in log_t2)
    # clinic_suite.py: one command over several clinics, shared validation pass, summary tables, resume.
    suite = os.path.join(tmp, "suite")
    suite_args = ["clinic_suite.py", "--run", sim_run, "--val-images", sim_img, "--out", suite,
                  "--add", "synthA", clinic_csv, sim_img, "12", "--add", "synthB", clinic_csv, sim_img, "10",
                  "--rates", "0.1", "0.4", "--draws", "1", "--batch", "8", "--tent-batch", "8"]
    code_c, log_c = run(suite_args)
    if code_c != 0:
        print(log_c[-3000:])
    summ = pd.read_csv(os.path.join(suite, "summary.csv")) if code_c == 0 else None
    code_c2, log_c2 = run(suite_args)                       # both clinics finished: skipped, summary rebuilt
    check("clinic_suite.py: every clinic x method x rate summarized, validation scored once, finished clinics skipped",
          code_c == 0 and set(summ["clinic"]) == {"synthA", "synthB"} and {"M0", "M6", "M7", "REF"} <= set(summ["method"])
          and log_c.count("Validation scores from") == 1 and os.path.exists(os.path.join(suite, "summary.md"))
          and code_c2 == 0 and log_c2.count("finished earlier") == 2)
    code_u, log_u = run(["tta.py", "--run", sim_run, "--images", sim_img, "--workers", "0"])
    site = os.path.join(tmp, "site_screen")
    answers = os.path.join(tmp, "answers.csv")
    code_u2, log_u2 = run(["screen.py", "setup", "--tta-run", sim_run + "_tta", "--images", sim_img, "--out", site,
                           "--min-photos", "20"])
    code_u3, log_u3 = run(["screen.py", "screen", "--site", site, "--images", sim_img, "--out", answers])
    ans = pd.read_csv(answers) if code_u3 == 0 else None
    check("screen.py: set-up with ungraded photos, four answers per photo, unsure only near the cutoff or on disagreement",
          code_u == 0 and code_u2 == 0 and code_u3 == 0
          and set(ans["answer"]) <= {"clear", "refer", "unsure_refer", "cannot_read"}
          and ((ans["answer"] == "clear") <= ans["views_agree"]).all())

    # Quality gate version 2 (2026-12-02): the label-free probe (--degrade), the EyeQ-style probe (test-split
    # patients refused, never opened), gate_study.py on a clinic with quality labels, and screen.py with the
    # version-2 gate and the conformal three-answer rule.
    q_args = ["quality_check.py", "fit", "--run", sim_run, "--images", sim_img, "--degrade", "--n", "200"]
    code_v, log_v = run(q_args)
    if code_v != 0:
        print(log_v[-3000:])
    ref_v = torch.load(os.path.join(sim_run, "quality_ref.pt"), map_location="cpu") if code_v == 0 else {}
    code_v2, log_v2 = run(q_args)                                   # refused: the reference exists
    eq_run = os.path.join(tmp, "run_sim_eyeq")
    os.makedirs(eq_run)
    for f in ("best.pt", "config.json", "train_split.csv", "val_split.csv", "test_split.csv"):
        shutil.copy(os.path.join(sim_run, f), eq_run)
    eq = pd.concat([pd.read_csv(os.path.join(sim_run, f"{s}_split.csv")).assign(split=s) for s in ("train", "val", "test")])
    eq_csv = os.path.join(tmp, "eyeq_labels.csv")
    pd.DataFrame({"image": eq["image"] + ".jpeg", "quality": np.random.default_rng(0).choice([0, 1, 2], len(eq), p=[.5, .3, .2]),
                  "DR_grade": eq["level"]}).to_csv(eq_csv)          # EyeQ's layout: an unnamed index column first
    code_v3, log_v3 = run(["quality_check.py", "fit", "--run", eq_run, "--images", sim_img, "--eyeq-labels", eq_csv,
                           "--eyeq-images", sim_img, "--n", "200"])
    ref_e = torch.load(os.path.join(eq_run, "quality_ref.pt"), map_location="cpu") if code_v3 == 0 else {}
    n_test = int((eq["split"] == "test").sum())
    check("quality_check.py v2: label-free probe and EyeQ probe fitted, test-split photos refused, refit refused",
          code_v == 0 and ref_v.get("version") == 2 and ref_v["probe_info"]["source"] == "degrade"
          and "probe_max" in ref_v["limits"] and "class_distance_max" in ref_v["limits"]
          and code_v2 != 0 and "--overwrite" in log_v2
          and code_v3 == 0 and ref_e["probe_info"]["source"] == "eyeq"
          and f"Test-patient photos refused (never opened): {n_test}" in log_v3,
          (log_v or "").strip().splitlines()[-1] if log_v else "")
    gclinic = os.path.join(tmp, "gate_clinic.csv")
    gl = pd.read_csv(clinic_csv)
    gl.assign(quality=np.random.default_rng(1).integers(0, 2, len(gl))).to_csv(gclinic, index=False)
    gate_out = os.path.join(tmp, "gate_study")
    code_w, log_w = run(["gate_study.py", "--run", sim_run, "--clinic-labels", gclinic, "--clinic-images", sim_img,
                         "--out", gate_out, "--n-boot", "20", "--batch", "16"])
    if code_w != 0:
        print(log_w[-3000:])
    gres = json.load(open(os.path.join(gate_out, "results.json"))) if code_w == 0 else {}
    gph = pd.read_csv(os.path.join(gate_out, "photos.csv")) if code_w == 0 else None
    code_w2, log_w2 = run(["gate_study.py", "--run", sim_run, "--clinic-labels", gclinic, "--clinic-images", sim_img,
                           "--out", gate_out, "--n-boot", "20"])
    check("gate_study.py: plain and AdaBN gates judged against quality labels, every photo answered, rerun refused",
          code_w == 0 and set(gres["variants"]) == {"plain", "adabn"}
          and len(gph) == gres["clinic"]["photos"] == sum(os.path.exists(os.path.join(sim_img, f"{n}.jpg")) for n in gl["image"])
          and {"quality_logit", "class_distance"} <= set(gres["variants"]["plain"]["measures"])
          and "clinic_distance" in gres["variants"]["adabn"]["measures"]
          and set(gph["adabn_answer_v2_site"]) <= {"clear", "refer", "unsure_refer", "cannot_read"}
          and code_w2 != 0 and "already holds" in log_w2)
    site2, answers2 = os.path.join(tmp, "site_screen_v2"), os.path.join(tmp, "answers_v2.csv")
    code_x, log_x = run(["screen.py", "setup", "--tta-run", sim_run + "_tta", "--images", sim_img, "--out", site2,
                         "--min-photos", "20"])
    code_x2, log_x2 = run(["screen.py", "screen", "--site", site2, "--images", sim_img, "--out", answers2])
    if code_x != 0 or code_x2 != 0:
        print((log_x + log_x2)[-3000:])
    ans2 = pd.read_csv(answers2, keep_default_na=False) if code_x2 == 0 else None
    site2_json = json.load(open(os.path.join(site2, "site.json"))) if code_x == 0 else {}
    tiers_ok = False
    if ans2 is not None:
        t = site2_json["tiers"]
        readable = ans2["answer"] != "cannot_read"
        clear, refer = ans2["answer"] == "clear", ans2["answer"] == "refer"
        tiers_ok = (((ans2.loc[clear, "score"] < t["t_sick"]) & ans2.loc[clear, "views_agree"]).all()
                    and (ans2.loc[refer, "score"] > t["t_healthy"]).all()
                    and (ans2.loc[~readable, "reason"] != "").all() and (ans2.loc[readable, "reason"] == "").all())
    check("screen.py: version-2 gate (plain features, site quality limit) and conformal tiers; reasons for cannot_read",
          code_x == 0 and code_x2 == 0 and site2_json["gate"]["version"] == 2 and site2_json["unsure_rule"] == "conformal"
          and tiers_ok)
    study_t = pd.read_csv(os.path.join(study, "draws.csv")) if code_t == 0 else pd.DataFrame()
    check("site_study.py: conformal tier readouts recorded for every method",
          code_t == 0 and {"tier_missed", "tier_cleared", "tier_unsure"} <= set(study_t.columns)
          and study_t["tier_missed"].notna().all() and "Three answers" in open(os.path.join(suite, "summary.md")).read())
    only_csv = os.path.join(tmp, "csv_only")
    os.makedirs(only_csv)
    shutil.copy(os.path.join(sim_run, "val_predictions.csv"), only_csv)
    code_g1, log_g1 = run(["grade_report.py", sim_run, "--n-boot", "50"])
    code_g2, log_g2 = run(["grade_report.py", only_csv, "--n-boot", "50"])
    check("grade_report.py: from the predictions file alone, same kappa as with best.pt",
          code_g1 == 0 and code_g2 == 0 and log_g1.splitlines()[-1] == log_g2.splitlines()[-1]
          and "quadratic weighted kappa" in log_g2)


def test_vit():
    from vit import _checks
    for name, ok in _checks().items():
        check(f"vit.py (Stage 2b): {name}", ok)


def test_rig():
    """The bench-rig scripts (rig/): crop on made-up rig frames, capture logic with a pretend camera, light safety."""
    sys.path.insert(0, os.path.join(HERE, "rig"))
    import capture as rig_capture
    import crop as rig_crop
    import light_safety
    import pi_screen
    for module, label in ((rig_crop, "rig/crop.py"), (rig_capture, "rig/capture.py"),
                          (light_safety, "rig/light_safety.py"), (pi_screen, "rig/pi_screen.py")):
        for name, ok in module._checks().items():
            check(f"{label}: {name}", ok)
    import aetheris_ui
    for name, ok in aetheris_ui.checks().items():
        check(f"rig/aetheris_ui.py: {name}", ok)
    import device_test
    for name, ok in device_test._checks().items():
        check(f"rig/device_test.py: {name}", ok)
    import focus_live
    for name, ok in focus_live._checks().items():
        check(f"rig/focus_live.py: {name}", ok)
    import results_web
    for name, ok in results_web.checks().items():
        check(f"rig/results_web.py: {name}", ok)
    import esp32_screens
    for name, ok in esp32_screens.checks().items():
        check(f"rig/esp32_screens.py: {name}", ok)


def test_rig_model():
    """Rig simulator (print, LED, lens, glare, sensor, crop -> real preprocessing) and the rig fine-tune tool."""
    import rig_finetune
    import rig_sim
    check("rig_sim.py: simulator checks", rig_sim.checks())
    check("rig_finetune.py: teacher/student fine-tune, eval with AdaBN, teacher untouched", rig_finetune.checks())
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "rig"))
    import export_model
    import print_sheets
    import rig_screen
    check("rig/print_sheets.py: true-size sheets, set-up vs scored prints, exclusions", print_sheets.checks())
    # the handheld's optics: the ray tracer against answers known another way (hardware/optics.py)
    sys.path.insert(0, os.path.join(HERE, "hardware"))
    import optics
    check("hardware/optics.py: ray tracer agrees with textbook answers", optics.checks())
    check("rig/export_model.py: TorchScript and ONNX give PyTorch's scores", export_model.checks())
    import pi_bundle
    check("rig/pi_bundle.py: the Pi path (numpy + ONNX) gives the PyTorch tools' scores, gate and answers",
          pi_bundle.checks())
    import heatmap
    check("heatmap.py: hand-written Grad-CAM = PyTorch's backpropagation, 8 views turned back, colours",
          heatmap.checks())
    import lesion_head
    check("lesion_head.py: masks follow their photo, metrics, the head learns on a frozen network, test scored once",
          lesion_head.checks())
    import compare_answers
    check("rig/compare_answers.py: answers vs known grades, counted per class", compare_answers.checks())
    import improve_loop
    check("rig/improve_loop.py: splits for good, corrections, what to grade, the seven gates, sign-off, sealed report",
          all(ok for _, ok in improve_loop.checks()))
    check("rig/rig_screen.py: print ids from frame names", rig_screen.print_id("S017_2") == "S017"
          and rig_screen.print_id("U3_a") == "U3_a" and rig_screen.print_id("x") == "x")


def test_glaucoma():
    import convert_airogs
    import glaucoma_probe
    check("convert_airogs.py: eyes joined into patients by fellow eye, names split by patient, RG = level 2",
          convert_airogs.checks())
    check("glaucoma_probe.py: AUC and 95%-specificity cutoff match brute force, probe finds a planted signal",
          glaucoma_probe.checks())
    import duplicate_check
    check("duplicate_check.py: nearest match = brute force, fellow-eye yardstick, flipped copies found",
          duplicate_check.checks())


def main():
    test_threshold()
    test_glaucoma()
    test_vit()
    test_rig()
    test_rig_model()
    test_ordinal_loss()
    with tempfile.TemporaryDirectory() as tmp:
        test_saving(tmp)
        test_end_to_end(tmp)
    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED: {failures}")
        sys.exit(1)
    print("All checks passed.")


if __name__ == "__main__":
    main()
