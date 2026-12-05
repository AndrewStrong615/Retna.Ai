"""
Export a finished model (e.g. rig1) to TorchScript and ONNX for the handheld, and CHECK that the exported files give
the same scores as the PyTorch model on real preprocessed photos.

Why: the handheld (Pi 5) should not need this repo's Python code to run the network. TorchScript (`model.ts`) runs
with PyTorch alone (`torch.jit.load`), ONNX (`model.onnx`) with ONNX Runtime, a small library that also runs on
phones and other boards. Both files hold the SAME weights; nothing is trained or re-chosen here.

What goes in, what comes out (the same for both files):
  input  `image`: float32, shape (N, 3, S, S), RGB in 0..1, i.e. a photo after `preprocess.py --size S --enhance
         --tight-mask` (and, for rig frames, `rig/crop.py crop` first), resized to S x S, as torchvision's ToTensor
         gives it. The normalization by the training photos' mean/std is INSIDE the exported file.
  output `score`: float32, shape (N,): the raw score (higher = more likely referable DR), the same number
         val_predictions.csv calls `score`; refer when score >= `threshold` in export.json.
With `--views 8` the file averages the 8 flips/turns inside (as tta.py does; 8x the compute). Note: tta.py's folders
choose their cutoff on standardized 8-view scores; export.json keeps the checkpoint's own plain-view cutoff, and
says so. A clinic set-up with `rig/rig_screen.py` remains the way to place cutoffs at a new rig.

  python rig/export_model.py --checkpoint runs\\rig1\\best.pt --images <preprocessed photos> --out runs\\rig1_export
  python rig/export_model.py check        (CPU self-check on a random network; also in selftest.py)

Writes model.ts, model.onnx, export.json (input/output spec, size, cutoff, cutpoints, checks, timings) and
export_check.csv (every checked photo: PyTorch, TorchScript and ONNX scores). Refuses a folder that already holds
an export, and stops (exit 1) if any file differs from PyTorch by more than --tol score units on any photo.
"""

import argparse
import hashlib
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
sys.path.insert(0, os.path.dirname(HERE))
from adapt_site import load_model  # noqa: E402
from data import make_transforms  # noqa: E402

EXTENSIONS = (".png", ".jpg", ".jpeg", ".tif", ".tiff")


class Deployable(nn.Module):
    """The network with its input normalization (and optionally the 8-view average) built in."""

    def __init__(self, model, mean, std, views=1):
        super().__init__()
        self.model = model.eval()
        self.register_buffer("mean", torch.tensor(mean, dtype=torch.float32).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor(std, dtype=torch.float32).view(1, 3, 1, 1))
        self.views = views

    def forward(self, image):
        x = (image - self.mean) / self.std                     # = transforms.Normalize(mean, std)
        if self.views == 1:
            return self.model(x)
        d = x.transpose(2, 3)                                  # the 8 symmetries of a square (tta.eight_views)
        views = [x, x.flip(3), x.flip(2), x.flip([2, 3]), d, d.flip(3), d.flip(2), d.flip([2, 3])]
        return torch.stack([self.model(v.contiguous()) for v in views]).mean(0)


def photo_tensor(path, size):
    """A preprocessed photo as the exported file expects it: RGB 0..1, (3, S, S). Same steps as data.py's eval_tf
    minus Normalize (which is inside the file)."""
    _, tf = make_transforms(size, [0.0, 0.0, 0.0], [1.0, 1.0, 1.0])     # Resize + ToTensor, normalize by 0/1
    return tf(Image.open(path).convert("RGB"))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def export(args):
    if os.path.exists(os.path.join(args.out, "export.json")):
        raise SystemExit(f"{args.out} already holds an export; use a new --out.")
    torch.manual_seed(0)
    ckpt = torch.load(args.checkpoint, map_location="cpu")
    model = load_model(ckpt, torch.device("cpu"))
    size = args.size or ckpt["size"]
    wrapped = Deployable(model, ckpt["mean"], ckpt["std"], args.views).eval()

    names = sorted(f for f in os.listdir(args.images) if f.lower().endswith(EXTENSIONS))
    if not names:
        raise SystemExit(f"No photos in {args.images}.")
    rng = np.random.default_rng(args.seed)
    names = sorted(rng.choice(names, size=min(args.n_check, len(names)), replace=False).tolist())
    x = torch.stack([photo_tensor(os.path.join(args.images, n), size) for n in names])

    os.makedirs(args.out, exist_ok=True)
    ts_path, onnx_path = os.path.join(args.out, "model.ts"), os.path.join(args.out, "model.onnx")
    example = x[:2]
    with torch.no_grad():
        # TorchScript by tracing: the network has no branches that depend on the photo, so one example run
        # records the whole computation. check_trace re-runs it and compares.
        traced = torch.jit.trace(wrapped, example)
        traced.save(ts_path)
        torch.onnx.export(wrapped, (example,), onnx_path, input_names=["image"], output_names=["score"],
                          dynamic_axes={"image": {0: "batch"}, "score": {0: "batch"}}, opset_version=args.opset,
                          dynamo=False)

    # Check: the same photos through PyTorch, the saved TorchScript file and the saved ONNX file.
    import onnxruntime as ort
    loaded_ts = torch.jit.load(ts_path)
    sess = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
    ref, ts, ox = [], [], []
    timings = {"pytorch": 0.0, "torchscript": 0.0, "onnx": 0.0}
    with torch.no_grad():
        for i in range(0, len(x), args.batch):
            b = x[i:i + args.batch]
            t = time.perf_counter(); ref.append(wrapped(b)); timings["pytorch"] += time.perf_counter() - t
            t = time.perf_counter(); ts.append(loaded_ts(b)); timings["torchscript"] += time.perf_counter() - t
            t = time.perf_counter(); ox.append(torch.from_numpy(sess.run(["score"], {"image": b.numpy()})[0]))
            timings["onnx"] += time.perf_counter() - t
    ref, ts, ox = torch.cat(ref).numpy(), torch.cat(ts).numpy(), torch.cat(ox).numpy()

    # The same scores straight from the repo's own pipeline (eval_tf with Normalize, plain model), to show the
    # wrapper itself changes nothing (only for --views 1, the plain view).
    if args.views == 1:
        _, tf = make_transforms(size, ckpt["mean"], ckpt["std"])
        with torch.no_grad():
            direct = torch.cat([model(torch.stack([tf(Image.open(os.path.join(args.images, n)).convert("RGB"))
                                                   for n in names[i:i + args.batch]]))
                                for i in range(0, len(names), args.batch)]).numpy()
    else:
        direct = None

    thr = float(ckpt.get("threshold", float("nan")))
    diffs = {"torchscript": float(np.abs(ts - ref).max()), "onnx": float(np.abs(ox - ref).max())}
    if direct is not None:
        diffs["wrapper_vs_repo_pipeline"] = float(np.abs(ref - direct).max())
    same_answer = {k: int(((v >= thr) == (ref >= thr)).sum()) for k, v in (("torchscript", ts), ("onnx", ox))}
    pd.DataFrame({"image": names, "pytorch": ref, "torchscript": ts, "onnx": ox}).to_csv(
        os.path.join(args.out, "export_check.csv"), index=False)
    passed = all(v <= args.tol for v in diffs.values())
    info = {
        "checkpoint": os.path.abspath(args.checkpoint), "checkpoint_sha256": sha256(args.checkpoint),
        "files": {"torchscript": "model.ts", "onnx": "model.onnx"}, "onnx_opset": args.opset,
        "input": {"name": "image", "dtype": "float32", "shape": ["N", 3, size, size],
                  "meaning": "RGB 0..1 after preprocess.py --size %d --enhance --tight-mask (rig frames: rig/crop.py "
                             "crop first), resized to %d x %d; normalization is inside the file" % (size, size, size)},
        "output": {"name": "score", "dtype": "float32", "shape": ["N"], "meaning": "raw score, higher = more likely "
                   "referable DR (grade >= 2)"},
        "views": args.views, "size": size, "mean": list(map(float, ckpt["mean"])), "std": list(map(float, ckpt["std"])),
        "threshold": thr, "threshold_from": ckpt.get("threshold_from", "validation (train.py)"),
        "threshold_note": "the checkpoint's own plain-view cutoff; a new rig places its own cutoffs at set-up",
        "cutpoints": ckpt["loss"]["cutpoints"].tolist() if "cutpoints" in ckpt.get("loss", {}) else None,
        "arch": ckpt.get("arch"), "rig_finetune": ckpt.get("rig_finetune"),
        "check": {"photos": len(names), "images": os.path.abspath(args.images), "max_abs_diff": diffs,
                  "tolerance": args.tol, "same_refer_answer": same_answer, "passed": passed,
                  "score_sd": float(ref.std()),
                  "seconds_per_photo_cpu": {k: v / len(names) for k, v in timings.items()},
                  "torch": str(torch.__version__), "onnxruntime": ort.__version__},
    }
    with open(os.path.join(args.out, "export.json"), "w") as f:
        json.dump(info, f, indent=2)
    print(f"Exported {args.views}-view model at {size} px -> {ts_path}, {onnx_path}")
    print(f"Checked on {len(names)} photos (score sd {ref.std():.3f}): largest difference from PyTorch "
          + ", ".join(f"{k} {v:.2e}" for k, v in diffs.items())
          + f"; same refer/clear answer at the cutoff {thr:+.4f}: TorchScript {same_answer['torchscript']}/"
          f"{len(names)}, ONNX {same_answer['onnx']}/{len(names)}")
    print("CPU seconds per photo: " + ", ".join(f"{k} {v / len(names):.3f}" for k, v in timings.items()))
    if not passed:
        print(f"FAILED: a difference is above the tolerance {args.tol}.")
        sys.exit(1)
    return info


def checks():
    import tempfile
    from model import build_model
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"  [{'ok' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    torch.manual_seed(0)
    with tempfile.TemporaryDirectory() as tmp:
        net = build_model(18, "gem", 0.2)
        # Give BatchNorm non-trivial statistics and the head a real spread, as a trained network would have.
        net.train()
        with torch.no_grad():
            for _ in range(3):
                net(torch.rand(4, 3, 64, 64))
            for m in net.modules():
                if isinstance(m, nn.BatchNorm2d):
                    m.weight.uniform_(0.5, 1.5)
            net.head.weight.normal_(0, 1)
        ckpt = {"model": net.state_dict(), "arch": {"depth": 18, "pool": "gem", "dropout": 0.2}, "size": 64,
                "mean": [0.4, 0.3, 0.2], "std": [0.2, 0.2, 0.2], "threshold": 0.0,
                "loss": {"cutpoints": torch.tensor([-1.0, 0.0, 1.0, 2.0])}}
        ck_path = os.path.join(tmp, "best.pt")
        torch.save(ckpt, ck_path)
        img_dir = os.path.join(tmp, "photos")
        os.makedirs(img_dir)
        rng = np.random.default_rng(0)
        for i in range(6):
            Image.fromarray(rng.integers(0, 255, (80, 80, 3), dtype=np.uint8)).save(os.path.join(img_dir, f"p{i}.png"))
        for views in (1, 8):
            ns = argparse.Namespace(checkpoint=ck_path, images=img_dir, out=os.path.join(tmp, f"exp{views}"), size=None,
                                    views=views, n_check=6, batch=4, seed=0, tol=1e-3, opset=17)
            info = export(ns)
            d = info["check"]["max_abs_diff"]
            check(f"{views}-view: TorchScript and ONNX match PyTorch ({d['torchscript']:.1e}, {d['onnx']:.1e})",
                  info["check"]["passed"] and info["check"]["score_sd"] > 1e-3)
            if views == 1:
                check("the wrapper (normalization inside) = the repo's own eval pipeline",
                      d["wrapper_vs_repo_pipeline"] < 1e-4)
            # The ONNX file takes another batch size than the example it was exported with.
            import onnxruntime as ort
            sess = ort.InferenceSession(os.path.join(ns.out, "model.onnx"), providers=["CPUExecutionProvider"])
            out5 = sess.run(["score"], {"image": np.random.rand(5, 3, 64, 64).astype(np.float32)})[0]
            check(f"{views}-view: ONNX accepts a batch of 5", out5.shape == (5,))
        # The 8-view file = the mean of the plain file over the 8 symmetries (as tta.py).
        from tta import eight_views
        plain = torch.jit.load(os.path.join(tmp, "exp1", "model.ts"))
        eight = torch.jit.load(os.path.join(tmp, "exp8", "model.ts"))
        x = torch.rand(3, 3, 64, 64)
        with torch.no_grad():
            want = torch.stack([plain(v.contiguous()) for v in eight_views(x)]).mean(0)
            got = eight(x)
        check("8-view file = average of the 8 orientations (tta.py's eight_views)", torch.allclose(want, got, atol=1e-4))
        try:
            export(ns)
            check("refuses a folder that already holds an export", False)
        except SystemExit:
            check("refuses a folder that already holds an export", True)
    print("export_model checks:", "all passed" if ok else "SOME FAILED")
    return ok


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        sys.exit(0 if checks() else 1)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--checkpoint", required=True, help="best.pt of a run (or a site's model.pt from screen.py setup)")
    ap.add_argument("--images", required=True, help="preprocessed photos to check the export on")
    ap.add_argument("--out", required=True)
    ap.add_argument("--size", type=int, default=None, help="input size (default: the checkpoint's training size)")
    ap.add_argument("--views", type=int, choices=[1, 8], default=1, help="8 = average the 8 flips/turns inside")
    ap.add_argument("--n-check", type=int, default=64, help="photos to compare PyTorch / TorchScript / ONNX on")
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--tol", type=float, default=1e-3, help="largest allowed score difference (score units)")
    ap.add_argument("--opset", type=int, default=17)
    export(ap.parse_args())


if __name__ == "__main__":
    main()
