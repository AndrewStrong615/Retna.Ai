"""
Heat maps: WHERE in the photo did the model look when it scored an eye?

This is Grad-CAM (Selvaraju et al., 2017), written from scratch. The idea:
  1. The last stage of the network produces 512 small "feature maps" (16x16 at 512 px, 12x12 at 384 px). Each one
     lights up where it found some pattern it has learned, for example "small dark red dot" or "bright yellow spot".
  2. We ask: if this feature map got a little stronger, how much would the eye's disease score go up? That is the
     gradient of the score with respect to the map.
  3. Maps that push the score up get a positive weight (the average of that gradient over the map). We add up all
     512 maps with those weights and keep only the positive part: the places whose evidence made the model think
     "more disease".
  4. We stretch the small grid to the photo's size and colour it (heat_overlay.py).

Two ways to get the gradient, same numbers:
  - GradCAM (below): PyTorch's backpropagation, the textbook way.
  - analytic_cam (below): after the last stage our network is only pooling + ONE linear output, so the gradient can
    be written down by hand (see the function). No backpropagation, so it also works inside an ONNX file on the
    Raspberry Pi, which has no PyTorch (rig/pi_bundle.py heatmap). `python heatmap.py check` proves both agree.

What to look for: on sick eyes, the hot spots should sit on lesions (red dots, blots, yellow exudates), not on the
black/grey border, the optic disc only, or the edge of the photo. Mistakes are the most interesting: what did it see
in a healthy eye it flagged, and what did it overlook in a sick eye it missed?

Two ways to colour (--scale):
  own    each map scaled to ITS OWN strongest spot (the old default): every picture shows some red, even a healthy
         eye with almost no evidence; the "peak" number says how strong that spot really was.
  fixed  one scale for all photos of this model, measured on its validation eyes (`--scale-photos`, default 400
         random ones): full heat = the 95th percentile of the per-photo peaks (SCALE_RULE). So a photo with little
         evidence stays nearly uncoloured, and two pictures can be compared by eye. But most referable eyes then
         show only faint colour (their peaks sit well below the top 5%).
  floor  (the device's choice) each map to its own peak, but never stretched further than a floor: the 75th
         percentile of the validation peaks (FLOOR_RULE). A referable eye shows clearly WHERE its evidence sits; a
         healthy eye (typical peak ~15x lower) stays nearly uncoloured instead of having noise blown up to red.
  Both are measured once per model; display only: they decide nothing.

Limits: one cell covers 32x32 pixels, so this shows regions, not single microaneurysms. A heat map shows what the
model USED, which is not proof that it is right, and it is not a lesion detector: in the paper it is a visual aid,
never a localisation claim.

Only VALIDATION eyes are used (the test set stays untouched, per the project rules). Usage:
  python heatmap.py --run runs\\exp15 --images %USERPROFILE%\\retina-data\\processed_512_enhanced_tight
  python heatmap.py --run runs\\exp15 --images ... --per-group 8 --views 8 --scale fixed
  python heatmap.py --run runs\\exp15 --images ... --image 12345_left 12345_right
  python heatmap.py --run runs\\exp15 --images ... --views 8 --scale fixed --figure --per-group 3
        (one paper figure: figure_gradcam.png, a column per group, photo above its heat map, + figure.json)
  python heatmap.py check      (CPU: hand-written gradient = PyTorch's, 8-view turning back, colours)
Pictures are written to <run>\\heatmaps\\ (or --out).
"""

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd
import torch
import torch.nn.functional as F
from PIL import Image, ImageDraw

import heat_overlay
from model import GeM, build_model

REFERABLE_FROM = 2
SCALE_RULE = "95th percentile of the per-photo Grad-CAM peaks on random validation eyes (plain view)"
SCALE_QUANTILE = 0.95
FLOOR_RULE = "75th percentile of the per-photo Grad-CAM peaks on random validation eyes (plain view)"
FLOOR_QUANTILE = 0.75


def colorize(heat):
    """
    The old colour map (blue -> green -> yellow -> red, like "jet"), kept for anyone comparing with old pictures.
    New pictures use heat_overlay.colours (dark purple -> red -> pale yellow).
    """
    h = np.clip(heat, 0, 1)
    r = np.clip(1.5 - np.abs(4 * h - 3), 0, 1)
    g = np.clip(1.5 - np.abs(4 * h - 2), 0, 1)
    b = np.clip(1.5 - np.abs(4 * h - 1), 0, 1)
    return (np.stack([r, g, b], axis=-1) * 255).astype(np.uint8)


class GradCAM:
    """
    Grad-CAM for our RetinaResNet with PyTorch's backpropagation. It watches the output of the LAST stage
    (model.stages[-1]), because that is the last place where the network still keeps a spatial map; after it,
    pooling throws "where" away.
    """

    def __init__(self, model):
        self.model = model
        self.activations = None
        self.gradients = None
        # A forward hook runs every time the stage produces its output. We keep
        # the output, and ask PyTorch to also hand us its gradient later.
        model.stages[-1].register_forward_hook(self._save)

    def _save(self, module, inputs, output):
        self.activations = output
        if output.requires_grad:                 # not when scoring under torch.no_grad (photo_cams)
            output.register_hook(self._save_grad)

    def _save_grad(self, grad):
        self.gradients = grad

    def raw(self, x):
        """x: one image tensor (1, 3, H, W) -> (raw map h x w before any scaling, score)."""
        self.model.zero_grad(set_to_none=True)
        with torch.enable_grad():
            score = self.model(x)[0]                 # the eye's disease score (one number)
            score.backward()                         # fills self.gradients
        acts = self.activations[0]               # (512, h, w): what each feature map found, where
        grads = self.gradients[0]                # (512, h, w): how much each spot pushes the score
        weights = grads.mean(dim=(1, 2))         # one weight per feature map
        cam = F.relu((weights[:, None, None] * acts).sum(dim=0))   # keep only evidence FOR disease
        return cam.detach().cpu().double().numpy(), score.item()

    def __call__(self, x):
        """x: one image tensor (1, 3, H, W). Returns (heat map HxW in 0..1, peak, score).
        The map is scaled so its strongest spot is 1, so EVERY image shows some red,
        even a healthy one with almost no evidence. `peak` is the strength before
        scaling: compare it between images to see how strong the evidence really is."""
        cam, score = self.raw(x)
        peak = float(cam.max())
        cam = torch.from_numpy(cam / (peak + 1e-8)).float()
        cam = F.interpolate(cam[None, None], size=x.shape[-2:], mode="bilinear", align_corners=False)[0, 0]
        return cam.numpy(), peak, score


def analytic_cam(model, acts):
    """
    Grad-CAM from the last stage's output WITHOUT backpropagation: acts (N, C, h, w) -> maps (N, h, w), >= 0.

    After the last stage the network is: pooling -> dropout (off when scoring) -> one linear output,
        score = sum_k w_k * pooled_k + b.
    So d score / d acts[k, i, j] = w_k * d pooled_k / d acts[k, i, j], and we can write it out:
      - average pooling: pooled_k = mean_ij a_kij              -> derivative 1 / (h w)
      - GeM (model.py):  pooled_k = (mean_ij c_kij ** p) ** (1/p),  c = a clamped at eps from below
                         -> derivative (1/(h w)) * pooled_k ** (1 - p) * c_kij ** (p - 1)   where a > eps, else 0
                            (the chain rule on the two powers; the clamp passes no gradient below eps, as in torch)
    Grad-CAM's weight for map k is that derivative averaged over the map; the heat map is ReLU(sum_k weight_k a_k).
    Every step is plain arithmetic, so it exports to ONNX and runs on the Pi; check() compares it with GradCAM.
    """
    a = acts.float()
    n, c, h, w = a.shape
    head = model.head.weight[0].float()                         # (C,): the one output's weights
    if isinstance(model.pool, GeM):
        p = model.pool.p.clamp(min=1.0)
        eps = model.pool.eps
        ac = a.clamp(min=eps)
        pooled = ac.pow(p).mean(dim=(2, 3), keepdim=True).pow(1.0 / p)          # = GeM's output
        d_pool = pooled.pow(1.0 - p) * ac.pow(p - 1.0) * (a >= eps).float() / (h * w)
        weights = head[None, :] * d_pool.mean(dim=(2, 3))                       # (N, C)
    else:                                                                      # average pooling
        weights = (head / (h * w))[None, :].expand(n, c)
    return F.relu((weights[:, :, None, None] * a).sum(dim=1))


def features_and_cam(model, x):
    """Normalized images (N, 3, S, S) -> (scores (N,), pooled features (N, C), Grad-CAM maps (N, h, w)) in ONE pass."""
    acts = model.stages(model.stem(x))
    pooled = model.pool(acts).flatten(1)
    score = model.head(model.dropout(pooled)).squeeze(1)
    return score, pooled, analytic_cam(model, acts)


def eight_views(x):
    """tta.py's 8 symmetries (copied here so this file does not need tta.py's imports)."""
    d = x.transpose(2, 3)
    return [x, x.flip(3), x.flip(2), x.flip(2, 3), d, d.flip(3), d.flip(2), d.flip(2, 3)]


@torch.no_grad()
def photo_cams(model, x, views=1):
    """
    Normalized images (N, 3, S, S) -> (score (N,) as the run scores them: plain view or the mean of 8 views,
    combined maps (N, h, w) in each photo's own orientation).
    """
    if views == 1:
        s, _, cam = features_and_cam(model, x)
        return s.double().numpy(), cam.double().numpy()
    scores, cams = [], []
    for v in eight_views(x):
        s, _, cam = features_and_cam(model, v.contiguous())
        scores.append(s.double().numpy())
        cams.append(cam.double().numpy())
    cams = np.stack(cams, axis=1)                                    # (N, 8, h, w)
    return np.mean(scores, axis=0), np.stack([heat_overlay.combine_views(c) for c in cams])


def choose_eyes(val, per_group, seed):
    """
    Pick validation eyes from four groups. For the two kinds of mistakes, take
    the most confident ones (they teach the most); for correct ones, a random
    sample. Returns a list of (group name, row).
    """
    sick = val["level"] >= REFERABLE_FROM
    groups = [
        ("missed", val[sick & ~val["referred"]].sort_values("score").head(per_group)),
        ("false_alarm", val[~sick & val["referred"]].sort_values("score", ascending=False).head(per_group)),
        ("caught", val[sick & val["referred"]]),
        ("cleared", val[~sick & ~val["referred"]]),
    ]
    chosen = []
    for name, part in groups:
        if name in ("caught", "cleared"):
            part = part.sample(min(per_group, len(part)), random_state=seed)
        chosen += [(name, row) for _, row in part.iterrows()]
    return chosen


def load_run(run, device):
    ckpt = torch.load(os.path.join(run, "best.pt"), map_location=device, weights_only=False)
    arch = ckpt.get("arch", {})                   # older runs: the default ResNet-18 with avg pooling
    model = build_model(depth=arch.get("depth", 18), pool=arch.get("pool", "avg"),
                        dropout=arch.get("dropout", 0.2)).to(device)
    model.load_state_dict(ckpt["model"])
    model.eval()                                  # dropout off, BatchNorm uses its saved statistics
    return ckpt, model


def photo_tensor(path, ckpt):
    """A preprocessed photo -> (PIL at the run's size, normalized tensor (1, 3, S, S)), as data.py's eval transform."""
    from data import make_transforms
    _, eval_tf = make_transforms(ckpt["size"], ckpt["mean"], ckpt["std"])
    img = Image.open(path).convert("RGB").resize((ckpt["size"], ckpt["size"]))
    return img, eval_tf(img).unsqueeze(0)


def measure_scale(model, ckpt, val, images, n, seed, batch=16):
    """The fixed colour scale: SCALE_RULE on n random validation eyes (plain view). Returns (scale, info)."""
    rows = val.sample(min(n, len(val)), random_state=seed)
    peaks = []
    names = rows["image"].astype(str).tolist()
    for i in range(0, len(names), batch):
        x = torch.cat([photo_tensor(os.path.join(images, f"{nm}.jpg"), ckpt)[1] for nm in names[i:i + batch]])
        _, cams = photo_cams(model, x, 1)
        peaks += cams.reshape(len(cams), -1).max(axis=1).tolist()
    peaks = np.array(peaks)
    sick = (rows["level"] >= REFERABLE_FROM).to_numpy()
    scale = float(np.quantile(peaks, SCALE_QUANTILE))
    info = {"scale": scale, "rule": SCALE_RULE, "floor": float(np.quantile(peaks, FLOOR_QUANTILE)),
            "floor_rule": FLOOR_RULE, "photos": int(len(peaks)), "seed": seed,
            "peak_median_referable": float(np.median(peaks[sick])) if sick.any() else None,
            "peak_median_not_referable": float(np.median(peaks[~sick])) if (~sick).any() else None,
            "peak_quantiles_all": {q: float(np.quantile(peaks, q)) for q in (0.5, 0.75, 0.9, 0.95, 0.99)}}
    return scale, info


def figure(cells, out_path, cell=360, title=None, scale_note=""):
    """
    One paper figure: a column per group (caught / missed / false alarm / cleared, as chosen), and for each eye the
    photo with its heat map BELOW it, captioned with grade and score. White background, a colour bar at the bottom.
    cells: list of (group, name, grade, score, photo PIL, overlay PIL).
    """
    groups = []
    for g, *_ in cells:
        if g not in groups:
            groups.append(g)
    per = max(sum(1 for c in cells if c[0] == g) for g in groups)
    pad, cap, head, foot = 12, 24, 38, 62
    W = len(groups) * (cell + pad) + pad
    H = head + per * (2 * cell + cap + 2 * pad) + foot
    fig = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(fig)
    try:                                                  # Pillow >= 10.1: a scalable built-in font
        from PIL import ImageFont
        big, small = ImageFont.load_default(17), ImageFont.load_default(13)
    except TypeError:
        big = small = None
    names = {"caught": "Referable, referred", "missed": "Referable, missed", "false_alarm": "Not referable, referred",
             "cleared": "Not referable, cleared", "chosen": "Chosen eyes"}
    for gi, g in enumerate(groups):
        x0 = pad + gi * (cell + pad)
        d.text((x0, 10), names.get(g, g), fill=(0, 0, 0), font=big)
        for k, c in enumerate([c for c in cells if c[0] == g]):
            _, name, grade, score, photo, over = c
            y0 = head + k * (2 * cell + cap + 2 * pad)
            fig.paste(photo.resize((cell, cell), Image.Resampling.LANCZOS), (x0, y0))
            fig.paste(over.resize((cell, cell), Image.Resampling.LANCZOS), (x0, y0 + cell + 2))
            d.text((x0, y0 + 2 * cell + 5), f"{name}   grade {grade}   score {score:+.2f}", fill=(60, 60, 60), font=small)
    bar_w = min(W - 2 * pad, 400)
    fig.paste(heat_overlay.legend(bar_w, 10), (pad, H - foot + 12))
    d.text((pad, H - foot + 26), "low evidence", fill=(60, 60, 60), font=small)
    d.text((pad + bar_w, H - foot + 26), "full heat", fill=(60, 60, 60), font=small, anchor="ra")
    d.text((pad + bar_w + 16, H - foot + 8), scale_note, fill=(60, 60, 60), font=small)
    if title:
        d.text((pad, H - 18), title, fill=(110, 110, 110), font=small)
    fig.save(out_path)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        sys.exit(0 if checks() else 1)
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", required=True, help="a finished run folder, e.g. runs/exp15")
    p.add_argument("--images", required=True, help="the preprocessed images that run trained on")
    p.add_argument("--per-group", type=int, default=4,
                   help="eyes per group (missed, false alarm, caught, cleared)")
    p.add_argument("--image", nargs="*", default=[], help="specific validation image names instead")
    p.add_argument("--views", type=int, choices=[1, 8], default=1,
                   help="8 = the 8 orientations of tta.py, maps turned back and averaged (as the 8-view score)")
    p.add_argument("--scale", default="own",
                   help="own (each map to its own peak, the old default), fixed (one scale for this model, measured "
                        "on validation eyes), floor (own peak, but at least the validation floor: the device's "
                        "choice), or a number")
    p.add_argument("--scale-photos", type=int, default=400, help="validation eyes used to measure --scale fixed")
    p.add_argument("--figure", action="store_true", help="also one paper figure: figure_gradcam.png + figure.json")
    p.add_argument("--out", default=None, help="default <run>/heatmaps")
    p.add_argument("--alpha", type=float, default=0.7, help="largest opacity of the colours (at full heat)")
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args()

    device = torch.device("cpu")                      # the analytic maps need no GPU (a few photos)
    ckpt, model = load_run(args.run, device)
    val = pd.read_csv(os.path.join(args.run, "val_predictions.csv"), converters={"score": float})
    if "referred" not in val:                     # older runs: recompute the decision
        val["referred"] = val["score"] >= ckpt["threshold"]
    test_names = set()
    test_split = os.path.join(args.run, "test_split.csv")
    if os.path.exists(test_split):
        test_names = set(pd.read_csv(test_split)["image"].astype(str))

    if args.image:
        bad = [n for n in args.image if n in test_names]
        if bad:
            raise SystemExit(f"{bad} are TEST images. The test set stays untouched: pick validation images.")
        chosen = [("chosen", row) for _, row in val[val["image"].isin(args.image)].iterrows()]
        missing = set(args.image) - set(val["image"])
        if missing:
            print(f"Not in this run's validation set, skipped: {sorted(missing)}")
    else:
        chosen = choose_eyes(val, args.per_group, args.seed)

    floor = None
    if args.scale == "own":
        scale, scale_info = None, {"rule": "each map scaled to its own peak"}
    elif args.scale in ("fixed", "floor"):
        scale, scale_info = measure_scale(model, ckpt, val, args.images, args.scale_photos, args.seed)
        if args.scale == "floor":
            scale, floor = None, scale_info["floor"]
            scale_info = dict(scale_info, used="floor: own peak, at least " + FLOOR_RULE)
    else:
        scale, scale_info = float(args.scale), {"rule": "given with --scale"}

    out_dir = args.out or os.path.join(args.run, "heatmaps")
    os.makedirs(out_dir, exist_ok=True)
    print(f"Model from epoch {ckpt.get('epoch')} (val AUC {ckpt.get('val_auc', float('nan')):.3f}); "
          f"{len(chosen)} validation eyes, {args.views} view(s) -> {out_dir}")
    if scale:
        print(f"Colour scale {scale:.4g} ({scale_info['rule']}).")
    if floor:
        print(f"Colour scale: each map's own peak, at least {floor:.4g} ({FLOOR_RULE}).")
    cells, records = [], []
    size = ckpt["size"]
    for group, row in chosen:
        name = str(row["image"])
        img, x = photo_tensor(os.path.join(args.images, f"{name}.jpg"), ckpt)
        score, cams = photo_cams(model, x, args.views)
        cam, score = cams[0], float(score[0])
        peak = float(cam.max())
        over = heat_overlay.overlay(img, cam, scale, max_alpha=args.alpha, floor=floor)
        side = Image.new("RGB", (2 * size, size + 24), (255, 255, 255))
        side.paste(img, (0, 24))
        side.paste(over, (size, 24))
        verdict = "REFERRED" if row["referred"] else "not referred"
        ImageDraw.Draw(side).text(
            (4, 5), f"{group}: {name} | grade {int(row['level'])} | score {score:+.2f} ({args.views} view"
                    f"{'s' if args.views > 1 else ''}) | {verdict} | peak {peak:.3g}", fill=(0, 0, 0))
        side.save(os.path.join(out_dir, f"{group}_{name}.png"))
        cells.append((group, name, int(row["level"]), score, img, over))
        records.append({"group": group, "image": name, "grade": int(row["level"]), "score": score,
                        "referred_by_run": bool(row["referred"]), "peak": peak})
        print(f"  {group:12s} {name:14s} grade {int(row['level'])}  score {score:+.2f}  "
              f"{verdict:12s}  peak evidence {peak:.3g}")
    if args.figure:
        note = (f"fixed scale {scale:.3g} ({SCALE_RULE})" if args.scale == "fixed" else
                f"each map's own peak, at least {floor:.3g} ({FLOOR_RULE})" if args.scale == "floor"
                else scale_info["rule"])
        figure(cells, os.path.join(out_dir, "figure_gradcam.png"),
               title=f"Grad-CAM, {os.path.basename(os.path.normpath(args.run))}, {args.views} view(s), EyePACS "
                     f"validation eyes. A visual aid, not a lesion map.", scale_note=note)
        with open(os.path.join(out_dir, "figure.json"), "w") as f:
            json.dump({"run": os.path.abspath(args.run), "views": args.views, "scale": scale, "floor": floor,
                       "scale_info": scale_info,
                       "eyes": records, "split": "validation"}, f, indent=2)
        print(f"Figure: {os.path.join(out_dir, 'figure_gradcam.png')}")


def checks():
    """CPU checks: the hand-written gradient equals PyTorch's, the 8 views line up, the colours behave."""
    ok = heat_overlay.checks()

    def check(name, cond):
        nonlocal ok
        print(f"  [{'ok' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    torch.manual_seed(0)
    for pool in ("gem", "avg"):
        net = build_model(18, pool, 0.2)
        net.train()
        with torch.no_grad():                      # non-trivial BatchNorm statistics and head, as a trained network
            for _ in range(3):
                net(torch.rand(4, 3, 96, 96))
            # Mixed-sign head weights, shifted positive on average, so the maps are not all zero (a vacuous test).
            net.head.weight.normal_(0.5, 1)
            if pool == "gem":
                net.pool.p.fill_(2.7)
        net.eval()
        gc = GradCAM(net)
        x = torch.rand(3, 3, 96, 96)
        worst, score_diff, lit = 0.0, 0.0, []
        with torch.no_grad():
            s_an, _, cam_an = features_and_cam(net, x)
        for i in range(len(x)):
            cam_bp, s_bp = gc.raw(x[i:i + 1])
            worst = max(worst, float(np.abs(cam_bp - cam_an[i].double().numpy()).max() / (cam_bp.max() + 1e-12)))
            score_diff = max(score_diff, abs(s_bp - float(s_an[i])))
            lit.append(float((cam_bp > 0).mean()))
        check(f"{pool}: hand-written Grad-CAM = PyTorch backpropagation (largest difference {worst:.1e} of the peak; "
              f"{min(lit):.0%}-{max(lit):.0%} of cells lit)", worst < 1e-4 and score_diff < 1e-5 and min(lit) > 0.05)
    # The 8-view map of a photo equals the plain map of the same photo, when the network sees all 8 alike.
    # A network that only sees a turned photo as a turned photo: use a symmetric input check on unview instead.
    net = build_model(18, "gem", 0.2).eval()
    x = torch.rand(1, 3, 64, 64)
    _, cams8 = photo_cams(net, x, 8)
    per_view = [features_and_cam(net, v.contiguous())[2][0].detach().double().numpy() for v in eight_views(x)]
    back = heat_overlay.unview(np.stack(per_view))
    check("8 views: each view's map is turned back before averaging", np.allclose(cams8[0], back.mean(0)))
    # A bright spot in one corner of the photo shows up in the SAME corner of every turned-back view map
    # (approximately: the network itself is not exactly symmetric, so compare quadrant sums of the input instead).
    spot = torch.zeros(1, 3, 64, 64)
    spot[..., 4:12, 50:58] = 1.0
    views = [v[0, 0].numpy() for v in eight_views(spot)]
    check("8 views of a photo turn back onto the photo exactly", all(np.array_equal(b, spot[0, 0].numpy())
                                                                     for b in heat_overlay.unview(np.stack(views))))
    return ok


if __name__ == "__main__":
    main()
