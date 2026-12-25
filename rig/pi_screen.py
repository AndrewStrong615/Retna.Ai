"""
On-device screening for the bench rig: the Raspberry Pi (v1: Pi 4 2GB) takes the photo, prepares it, runs the model
and gives one plain answer, with NO PyTorch: only numpy, Pillow and ONNX Runtime (pip install onnxruntime).

    camera frame (rig/capture.py: locked focus, exposure and white balance, white LED only for the shot)
      -> rig/crop.py's crop_circle      the calibrated aerial-image circle, black outside, turned 180 degrees
      -> preprocess.py's preprocess_image   512 px, --enhance, --tight-mask: the SAME code as the training photos,
                                        then the same JPEG step (quality 95) the training files went through
      -> model.onnx (rig/pi_bundle.py)  the raw score and the 512 pooled features, 1 or 8 views
                                        (with the bundle's optional heat-map file: model_cam.onnx, the same
                                        network with a third output, the Grad-CAM map: "where it looked")
      -> quality gate                   picture checks + learned quality score + "unfamiliar photo" (quality_check.py
                                        version 2), limits re-placed on this rig's set-up frames
      -> decision                       the conformal "three answers" with cutoffs from EyePACS validation (screening.py)

The four answers (bench demo on PRINTS in a model eye: not a diagnosis, never for a real person's eye):

    retake        the quality gate could not read the photo (glare, blur, crop off-centre, not a fundus picture):
                  photograph the print again. `reason` says which check.
    clear         only "no referable DR" is plausible for this score
    refer         only "referable DR" is plausible
    unsure_refer  both (or neither) are plausible, or the 8 views disagree: treat as refer

Commands (the same on the Pi and on the laptop; on the laptop `--fake <folder>` stands in for the camera):

  setup   once per rig build (camera, lens, LED, focus fixed): >= 200 frames of DISTINCT set-up prints (no grades;
          never the scored prints). Places the gate's quality-score and unfamiliar-photo limits on this rig's photos
          (screen.py --gate-limits site): the unfamiliar check flags the EyePACS share (1%), the learned quality
          score the worst `--quality-share` of the set-up frames (default 0.05, as the clinic gate's PREREG
          amendment 5; it was ~0.30 before 2026-12-06, so ~3 in 10 prints got "retake"). The model is NOT re-fitted
          (no AdaBN: rig1 learned the rig with its BatchNorm statistics frozen, CLAUDE.md "Rig arm").
      python rig/pi_screen.py setup --bundle bundles/rig1 --calib rig_calib.json --frames frames/setup --out sites/rig_site1
  screen  every frame in a folder (e.g. a session of scored prints) -> answers.csv
      python rig/pi_screen.py screen --site sites/rig_site1 --frames frames/session1 --out results/session1
  live    take a photo and answer at once, print after print (type a print id, Enter = shoot, empty line = stop)
      python rig/pi_screen.py live --site sites/rig_site1 --settings rig_settings.json --out results/live1
      python rig/pi_screen.py live ... --fake frames_saved         (laptop, no camera)
  bench   median seconds of each step of one photo on this computer (run it on the Pi); writes nothing
      python rig/pi_screen.py bench --site sites/rig_site1 --frames frames/setup
      python rig/pi_screen.py bench ... --also model_int8.onnx     (times another copy of the network too)
  check   CPU checks without PyTorch and without a model file (a pretend model; also run by selftest.py)

Both eyes (when the bundle has a `both_eyes` block, `rig/pi_bundle.py both-eyes`): a readable photo of each eye of
one person in a session (print ids 21_left / 21_right or P012-L / P012-R, or the eye picked on the results page)
also gets a PAIR answer from the blended score (60% own eye, 40% the other; +0.0155 AUC for rig1 on EyePACS
validation). The single-photo answer is unchanged; the pair answer fills the last columns of answers.csv.

Heat maps (optional; `rig/pi_bundle.py heatmap` adds model_cam.onnx + heatmap.json to a bundle): `screen
--heatmaps` writes <out>/heatmaps/<frame>.png, and rig/aetheris shows the map on the result screen. The heat-map
file is the SAME network as model.onnx plus one output, checked when it was made to give the same scores and
features, so the answers do not change; it costs no extra model run (the map is a by-product of the one pass).
A heat map is a visual aid (where the evidence the model used sits), not a lesion detector and not a diagnosis.

Lesion marks (optional; `rig/pi_bundle.py marks` adds model_marks.onnx + marks.json to a bundle): `screen --marks`
writes <out>/marks/<frame>.png, the processed photo with rings around what a small extra head (lesion_head.py)
takes for microaneurysms (cyan), haemorrhages (red), hard exudates (yellow) and soft exudates (pink), and prints
the kinds found per photo. Again the SAME network as model.onnx (checked when it was made), so no answer changes,
and the marks come out of the same pass. A visual aid on a bench demo: a photo without marks is NOT shown to be
healthy, and no answer depends on the marks. On the Aetheris screen: `rig/aetheris_ui.py run --marks`.

Frame names: <print>_<n>.png (e.g. S017_1.png); the print id is the part before the last "_<number>", so repeated
shots of one print are grouped (and `setup` counts distinct prints, not frames).

Every rule and limit here is a copy of the project's own (quality_check.py, screening.py, screen.py), written again
in numpy so the Pi needs no PyTorch; rig/pi_bundle.py check proves on real photos that both give the same numbers.
"""

import argparse
import csv
import datetime
import hashlib
import io
import json
import os
import sys
import time

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from crop import CALIB_VERSION, crop_circle, list_images  # noqa: E402  (numpy + Pillow only)
from preprocess import preprocess_image  # noqa: E402  (numpy + Pillow only)
import fast_retina  # noqa: E402  (Alejandro's C++ for the slow steps, numpy when not built)
import heat_overlay  # noqa: E402  (numpy + Pillow only)

BUNDLE_VERSION = 1
# Share of set-up frames the learned quality score may flag ("retake"): the worst 5%, the same rule as the clinic
# gate since PREREG amendment 5 (2026-12-06). Before that the rig inherited EyePACS's ~0.30.
RIG_QUALITY_SHARE = 0.05


def quality_share_arg(text):
    """--quality-share: a share between 0 and 1, or 'bundle' (None: keep the share stored in the bundle)."""
    if text == "bundle":
        return None
    v = float(text)
    if not 0 < v < 1:
        raise argparse.ArgumentTypeError("--quality-share must be between 0 and 1 (e.g. 0.05), or 'bundle'")
    return v

MESSAGES = {
    "retake": "Photo could not be read: photograph this print again",
    "clear": "No referable DR seen (bench demo on a print, not a diagnosis)",
    "refer": "Referable DR likely (bench demo on a print, not a diagnosis)",
    "unsure_refer": "Unsure: treat as refer (bench demo on a print, not a diagnosis)",
}
ANSWER_COLUMNS = ["frame", "print_id", "answer", "message", "reason", "score", "views_agree", "low_quality",
                  "unfamiliar", "unusual_eye_area", "low_detail", "quality_logit", "class_distance", "eye_area",
                  "detail", "seconds", "views_same_side", "eye"]
# Both-eyes columns (2026-12-22, at the END again; empty unless the bundle has a `both_eyes` block AND a readable
# photo of the person's other eye exists): see pair_up below.
PAIR_COLUMNS = ["person", "pair_with", "pair_score", "pair_answer", "pair_fellow_answer"]
ANSWER_COLUMNS += PAIR_COLUMNS
# views_same_side: how many of the views fall on the majority side of the 90%-sensitivity cutoff ("8/8" = all
# agree, "5/8" = they disagree, "1/1" with a 1-view bundle). eye: left / right when picked on the web results page
# (rig/results_web.py), else empty. Both added 2026-12-07 at the END, so older answers.csv readers are unaffected.


# ---------------------------------------------------------------------------------------------------------
# 1. Photo prep: frame -> the photo the model was trained on
# ---------------------------------------------------------------------------------------------------------

def prepare(frame, calib, prep, timing=None):
    """
    One raw rig frame (PIL) -> (the processed photo as the model reads it, its JPEG bytes).
    `timing`, if given, is a dict that receives the seconds of each step (crop, preprocess, jpeg): `bench`.

    Exactly the laptop chain `rig/crop.py crop` -> `preprocess.py` -> reading the .jpg back, in memory:
    crop.py saves its crop as PNG (lossless, so keeping it in memory changes nothing), preprocess.py saves a JPEG at
    quality 95 and the model then reads that JPEG. The JPEG step is kept on purpose: the training photos all went
    through it, so skipping it would give the model slightly different pixels from what it learned on.
    """
    if list(frame.size) != list(calib["frame_size"]):
        # Another frame size = another camera mode: the calibrated circle would be in the wrong place.
        raise ValueError(f"frame is {frame.size[0]}x{frame.size[1]}, the calibration was made on "
                         f"{calib['frame_size'][0]}x{calib['frame_size'][1]}")
    t0 = time.perf_counter()
    cropped = crop_circle(frame, calib["center"], calib["radius"], calib["margin"], calib["rotate180"])
    t1 = time.perf_counter()
    img = preprocess_image(cropped, prep["size"], prep["enhance"], prep["tight_mask"], prep["mask_margin"] or 0.02)
    t2 = time.perf_counter()
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)          # = preprocess.py's img.save(dst_path, quality=95)
    data = buf.getvalue()
    out = Image.open(io.BytesIO(data)).convert("RGB")
    if timing is not None:
        timing.update(crop=t1 - t0, preprocess=t2 - t1, jpeg=time.perf_counter() - t2)
    return out, data


def to_input(img, size):
    """The model's input for one photo: (3, S, S) float32 RGB in 0..1, as data.py's eval transform without Normalize
    (Resize is a no-op at the training size; the normalization by mean/std is inside model.onnx)."""
    if img.size != (size, size):
        img = img.resize((size, size), Image.Resampling.BILINEAR)
    return (np.asarray(img, dtype=np.float32) / np.float32(255.0)).transpose(2, 0, 1)


def eight_views(x):
    """tta.py's 8 symmetries of a square for a batch (N, 3, S, S), in the same order; the first is the photo."""
    d = x.transpose(0, 1, 3, 2)
    views = [x, x[..., ::-1], x[..., ::-1, :], x[..., ::-1, ::-1], d, d[..., ::-1], d[..., ::-1, :], d[..., ::-1, ::-1]]
    return [np.ascontiguousarray(v) for v in views]


def view_batch(x):
    """One photo (1, 3, S, S) -> its 8 views as one batch (8, 3, S, S); src/retinafast.cpp when it is built."""
    fast = fast_retina.eight_views(x[0])
    return fast if fast is not None else np.concatenate(eight_views(x))


# ---------------------------------------------------------------------------------------------------------
# 2. The model (ONNX Runtime) and the bundle it comes in
# ---------------------------------------------------------------------------------------------------------

class OnnxModel:
    """model.onnx from rig/pi_bundle.py: input `image` (N, 3, S, S) RGB 0..1 -> `score` (N,), `features` (N, 512).
    With cam=True (model_cam.onnx from `pi_bundle.py heatmap`), with_cam(x) also returns `cam` (N, h, w): the
    Grad-CAM map of each image, computed inside the same pass (heatmap.analytic_cam)."""

    def __init__(self, path, threads=None, cam=False, marks=False):
        import onnxruntime as ort
        so = ort.SessionOptions()
        if threads:
            so.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])
        self.cam = cam
        self.heat = None                        # heatmap.json's contents when cam=True (scale, grid, ...)
        self.marks = marks                      # model_marks.onnx: also the lesion head's maps (with_marks)
        self.marks_info = None                  # marks.json's contents (kinds, cutoffs, ...)

    def __call__(self, x):
        score, feats = self.sess.run(["score", "features"], {"image": np.ascontiguousarray(x, dtype=np.float32)})
        return score.astype(np.float64), feats.astype(np.float64)

    def with_cam(self, x):
        score, feats, cam = self.sess.run(["score", "features", "cam"],
                                          {"image": np.ascontiguousarray(x, dtype=np.float32)})
        return score.astype(np.float64), feats.astype(np.float64), cam.astype(np.float64)


    def with_marks(self, x):
        """model_marks.onnx: (score, features, Grad-CAM maps, lesion maps (1, kinds, S/4, S/4) of logits: those of
        the FIRST image of the batch, i.e. the plain view when the batch is one photo's 8 views)."""
        score, feats, cam, marks = self.sess.run(["score", "features", "cam", "marks"],
                                                 {"image": np.ascontiguousarray(x, dtype=np.float32)})
        return score.astype(np.float64), feats.astype(np.float64), cam.astype(np.float64), marks


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_bundle(folder):
    """bundle.json (sizes, scale, cutoffs, gate limits) + gate.npz (the gate's numbers), checked against model.onnx."""
    with open(os.path.join(folder, "bundle.json")) as f:
        b = json.load(f)
    if b.get("version") != BUNDLE_VERSION:
        raise SystemExit(f"{folder}: bundle version {b.get('version')}, this script reads {BUNDLE_VERSION}")
    g = np.load(os.path.join(folder, "gate.npz"))
    b["gate_ref"] = {k: g[k] for k in g.files}
    b["folder"] = os.path.abspath(folder)
    return b


def open_model(bundle, threads=None):
    """The bundle's model, after checking it is the file the bundle was made with."""
    path = os.path.join(bundle["folder"], bundle["model_file"])
    if sha256(path) != bundle["model_sha256"]:
        raise SystemExit(f"{path} is not the file this bundle was built with (sha256 differs).")
    return OnnxModel(path, threads)


def load_heatmap(bundle):
    """The bundle's heatmap.json (rig/pi_bundle.py heatmap), or None if the bundle has no heat-map file. Refuses a
    heat-map file made for another model.onnx (its scores could differ)."""
    path = os.path.join(bundle["folder"], "heatmap.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        hm = json.load(f)
    if hm.get("base_model_sha256") != bundle["model_sha256"]:
        raise SystemExit(f"{path} was made for another model.onnx than this bundle's; make it again "
                         f"(rig/pi_bundle.py heatmap) or delete heatmap.json.")
    return hm


def open_heat_model(bundle, threads=None):
    """
    The bundle's heat-map model (model_cam.onnx) instead of model.onnx, or None when the bundle has none.
    model_cam.onnx is model.onnx's network with one more output; pi_bundle.py heatmap checked on real photos that
    its scores and features equal model.onnx's, so answers do not change. model.onnx is still checked as usual (the
    rig's set-up belongs to it).
    """
    hm = load_heatmap(bundle)
    if hm is None:
        return None
    open_model(bundle, threads)                       # the usual check of model.onnx (raises if it changed)
    path = os.path.join(bundle["folder"], hm["model_file"])
    if not os.path.exists(path) or sha256(path) != hm["sha256"]:
        raise SystemExit(f"{path} is missing or not the file heatmap.json was made with (sha256 differs).")
    model = OnnxModel(path, threads, cam=True)
    model.heat = hm
    return model


def load_marks(bundle):
    """The bundle's marks.json (rig/pi_bundle.py marks), or None if the bundle has no lesion-marks file. Refuses a
    marks file made for another model.onnx."""
    path = os.path.join(bundle["folder"], "marks.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        info = json.load(f)
    if info.get("base_model_sha256") != bundle["model_sha256"]:
        raise SystemExit(f"{path} was made for another model.onnx than this bundle's; make it again "
                         f"(rig/pi_bundle.py marks) or delete marks.json.")
    return info


def open_marks_model(bundle, threads=None):
    """
    The bundle's lesion-marks model (model_marks.onnx) instead of model.onnx, or None when the bundle has none.
    It is model.onnx's network (not one weight changed: pi_bundle.py marks checked scores and features on real
    photos) with two more outputs: the Grad-CAM map and the lesion head's maps (lesion_head.py). So one pass gives
    the answer, the heat map (if the bundle also has heatmap.json, for its colour scale) and the marks.
    """
    info = load_marks(bundle)
    if info is None:
        return None
    open_model(bundle, threads)                       # the usual check of model.onnx (raises if it changed)
    path = os.path.join(bundle["folder"], info["model_file"])
    if not os.path.exists(path) or sha256(path) != info["sha256"]:
        raise SystemExit(f"{path} is missing or not the file marks.json was made with (sha256 differs).")
    model = OnnxModel(path, threads, marks=True)
    model.marks_info = info
    model.heat = load_heatmap(bundle)                 # the heat map's colour scale, when the bundle has one
    model.cam = model.heat is not None
    return model


def score_photo_marks(model, x, views):
    """As score_photo_cam, plus the lesion maps (kinds, S/4, S/4) of the PLAIN view (the view their cutoffs were
    chosen on; the other 7 views' maps are not used)."""
    x = x[None]
    if views == 1:
        s, f, cam, marks = model.with_marks(x)
        return s, f[0], cam[0], marks[0]
    s, f, cam, marks = model.with_marks(view_batch(x))
    return s, f[0], heat_overlay.combine_views(cam), marks[0]


def marked_cells(marks, info):
    """Lesion maps (kinds, G, G) of logits -> True where a kind is marked (cutoffs chosen on validation)."""
    return np.asarray(marks) >= np.asarray(info["cutoffs"], dtype=np.float64)[:, None, None]


def marks_picture(photo, marks, info):
    """The processed photo with each marked lesion ringed in its kind's colour (heat_overlay.mark_rings)."""
    return heat_overlay.mark_rings(photo, marked_cells(marks, info), info["kinds"])


def marks_words(marks, info):
    """'haemorrhages (12 cells), hard exudates (40)' or 'no marks': what the picture shows, in words."""
    n = marked_cells(marks, info).sum(axis=(1, 2))
    found = [f"{info['words'][k]} ({int(c)} cells)" for k, c in zip(info["kinds"], n) if c]
    return ", ".join(found) if found else "no marks"


def score_photo_cam(model, x, views):
    """As score_photo, plus the photo's heat map (h, w) in its own orientation (8 views: turned back, averaged)."""
    x = x[None]
    if views == 1:
        s, f, cam = model.with_cam(x)
        return s, f[0], cam[0]
    s, f, cam = model.with_cam(view_batch(x))
    return s, f[0], heat_overlay.combine_views(cam)


def heat_picture(photo, cam, model):
    """The processed photo with the heat map over it (PIL): each map to its own peak, but never stretched past the
    floor measured on EyePACS validation (heatmap.json), so a photo with little evidence stays nearly uncoloured."""
    hm = model.heat or {}
    floor = hm.get("floor") or (hm.get("scale_info") or {}).get("floor")
    return heat_overlay.overlay(photo, cam, None if floor else hm.get("scale"), floor=floor)


def score_photo(model, x, views):
    """
    One photo's input (3, S, S) -> (view scores (views,), features (512,) of the plain view).
    The 8 views go through the model as one batch of 8 (one call, ~8x the work of a plain view).
    """
    x = x[None]
    if views == 1:
        s, f = model(x)
        return s, f[0]
    batch = view_batch(x)
    s, f = model(batch)
    return s, f[0]


# ---------------------------------------------------------------------------------------------------------
# 3. The quality gate (quality_check.py version 2, in numpy)
# ---------------------------------------------------------------------------------------------------------

def picture_measures_array(a, tol=6):
    """quality_check.picture_measures_array: eye_area and detail of a processed photo (H, W, 3 float array)."""
    gray = np.median(np.stack([a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]]), axis=0)
    off_gray = np.abs(a - gray).max(axis=2)
    eye = off_gray > tol
    return float(eye.mean()), float(off_gray[eye].mean()) if eye.any() else 0.0


def mahalanobis(f, mean, precision):
    """quality_check.distance: sqrt((f - mean)^T precision (f - mean)), one number per row of f."""
    d = np.asarray(f, dtype=np.float64) - mean
    return np.sqrt(np.einsum("ij,jk,ik->i", d, precision, d).clip(min=0))


def class_distance(f, means, precision):
    """screening.class_distance: distance to the NEAREST class centre (not referable / referable)."""
    f = np.asarray(f, dtype=np.float64)
    d2 = np.stack([np.einsum("ij,jk,ik->i", f - m, precision, f - m) for m in np.asarray(means)], axis=1)
    return np.sqrt(d2.min(axis=1).clip(min=0))


def gate_measures(ref, feats, eye_area, detail):
    """quality_check.gate_measures for numpy arrays: every measure of the gate, one entry per photo."""
    feats = np.atleast_2d(np.asarray(feats, dtype=np.float64))
    eye_area, detail = np.atleast_1d(np.asarray(eye_area, float)), np.atleast_1d(np.asarray(detail, float))
    m = {"eye_area": eye_area, "detail": detail,
         "feature_distance": mahalanobis(feats, ref["mean"], ref["precision"]),
         "class_distance": class_distance(feats, ref["class_means"], ref["class_precision"])}
    if "probe_w" in ref:
        X = feats
        if bool(ref["probe_pictures"]):                     # probe_inputs(..., pictures=True): two more columns
            X = np.hstack([feats, eye_area[:, None], detail[:, None]])
        m["quality_logit"] = ((X - ref["probe_mu"]) / ref["probe_sd"]) @ ref["probe_w"] + float(ref["probe_b"])
    return m


def site_limits(setup, lim):
    """quality_check.site_limits: the quality-score and unfamiliar limits re-placed on this rig's set-up photos so
    each flags the same share as on EyePACS validation; picture checks keep their EyePACS limits."""
    out = dict(lim)
    if "quality_logit" in setup and "probe_flag_share" in lim:
        out["probe_max_eyepacs"] = lim["probe_max"]
        out["probe_max"] = float(np.quantile(setup["quality_logit"], 1 - lim["probe_flag_share"]))
    if "class_distance_flag_share" in lim:
        out["class_distance_max_eyepacs"] = lim["class_distance_max"]
        out["class_distance_max"] = float(np.quantile(setup["class_distance"], 1 - lim["class_distance_flag_share"]))
    return out


GATE_ORDER = ["unusual_eye_area", "low_detail", "low_quality", "unfamiliar"]


def gate_flags(m, lim):
    """quality_check.gate_flags: the yes/no checks, `ok` and the first `reason` (same order)."""
    n = len(m["eye_area"])
    fl = {"unusual_eye_area": (m["eye_area"] < lim["eye_area_min"]) | (m["eye_area"] > lim["eye_area_max"]),
          "low_detail": m["detail"] < lim["detail_min"],
          "low_quality": (m["quality_logit"] > lim["probe_max"]) if "probe_max" in lim else np.zeros(n, bool),
          "unfamiliar": (m["class_distance"] > lim["class_distance_max"]) if "class_distance_max" in lim
          else (m["feature_distance"] > lim["distance_max"])}
    fl["ok"] = ~np.any([fl[c] for c in GATE_ORDER], axis=0)
    reason = np.full(n, "", dtype=object)
    for c in reversed(GATE_ORDER):
        reason = np.where(fl[c], c, reason)
    fl["reason"] = reason
    return fl


# ---------------------------------------------------------------------------------------------------------
# 4. The decision (screening.tiers + screen.py's rule)
# ---------------------------------------------------------------------------------------------------------

def tiers(score, t_sick, t_healthy):
    """screening.tiers: clear (only healthy plausible) / refer (only sick plausible) / unsure (both or neither)."""
    s = np.asarray(score, dtype=np.float64)
    sick_ok, healthy_ok = s >= t_sick, s <= t_healthy
    return np.where(healthy_ok & ~sick_ok, "clear", np.where(sick_ok & ~healthy_ok, "refer", "unsure"))


def decide(view_std, readable, site):
    """
    screen.py's answer for photos whose view scores are already standardized (views, n): the gate first (retake),
    then the conformal tiers; 8 views disagreeing about the side of the 90%-sensitivity cutoff also make a photo
    unsure. Returns (answer, score, views_agree).
    """
    view_std = np.atleast_2d(view_std)
    score = view_std.mean(axis=0)
    sides = view_std >= site["cutoff"]
    agree = sides.all(axis=0) | ~sides.any(axis=0)
    tier = tiers(score, site["tiers"]["t_sick"], site["tiers"]["t_healthy"])
    tier = np.where(~agree & (tier != "unsure"), "unsure", tier)
    answer = np.where(~np.asarray(readable, bool), "retake", np.where(tier == "unsure", "unsure_refer", tier))
    return answer, score, agree


# ---------------------------------------------------------------------------------------------------------
# One frame, start to finish
# ---------------------------------------------------------------------------------------------------------

def print_id(frame):
    """S017_1 -> S017 (repeated shots); a name without '_<number>' is its own id (as rig/rig_screen.py)."""
    head, _, tail = frame.rpartition("_")
    return head if head and tail.isdigit() else frame


def measure_frame(path, model, bundle, calib, keep_dir=None, on_prepared=None, frame=None):
    """A frame file -> dict with the view scores (standardized), features and picture measures. Saves the
    processed JPEG into keep_dir (the same bytes the model read), so every answer can be looked at later.
    on_prepared(img), if given, is called with the processed photo before the model runs (the device screen
    shows it while the model works: rig/aetheris).
    frame: the picture saved at `path`, when the caller still has it (rig/aetheris, right after the shot): a
    full-size PNG takes longer to read back than to prepare."""
    t0 = time.perf_counter()
    timing = {}                                        # seconds per step, for `bench` (the answers do not use it)
    name = os.path.splitext(os.path.basename(path))[0]
    if frame is None:
        frame = Image.open(path)
    frame.load()                                       # read and decode the file now, so it is timed on its own
    timing["load"] = time.perf_counter() - t0
    img, jpeg = prepare(frame, calib, bundle["prep"], timing)
    if keep_dir:
        with open(os.path.join(keep_dir, name + ".jpg"), "wb") as f:
            f.write(jpeg)
    if on_prepared is not None:
        on_prepared(img)
    cam = marks = None
    t1 = time.perf_counter()
    if getattr(model, "marks", False):                 # lesion-marks model: heat map and marks from the same pass
        views, feats, cam, marks = score_photo_marks(model, to_input(img, bundle["size"]), bundle["views"])
        cam = cam if model.cam else None               # no heat-map file in the bundle: no colour scale, no map
    elif getattr(model, "cam", False):                 # heat-map model: the map comes out of the same pass
        views, feats, cam = score_photo_cam(model, to_input(img, bundle["size"]), bundle["views"])
    else:
        views, feats = score_photo(model, to_input(img, bundle["size"]), bundle["views"])
    t2 = time.perf_counter()
    mean, sd = bundle["scale"]
    area, detail = picture_measures_array(np.asarray(img, dtype=np.float32))
    timing.update(model=t2 - t1, picture_checks=time.perf_counter() - t2)
    out = {"frame": name, "views": (views - mean) / sd, "features": feats, "eye_area": area, "detail": detail,
           "seconds": time.perf_counter() - t0, "timing": timing}
    if cam is not None:
        out["cam"] = cam
    if marks is not None:
        out["marks"] = marks
    return out


def answer_rows(measured, bundle, site, eye=""):
    """Measured frames -> one answer row per frame (ANSWER_COLUMNS). `eye` (left / right / "") goes into every row."""
    if not measured:
        return []
    m = gate_measures(bundle["gate_ref"], np.stack([r["features"] for r in measured]),
                      [r["eye_area"] for r in measured], [r["detail"] for r in measured])
    fl = gate_flags(m, site["gate_limits"])
    answer, score, agree = decide(np.stack([r["views"] for r in measured], axis=1), fl["ok"], site)
    rows = []
    for i, r in enumerate(measured):
        a = str(answer[i])
        person, side = person_eye(print_id(r["frame"]), eye)
        rows.append({"frame": r["frame"], "print_id": print_id(r["frame"]), "answer": a, "message": MESSAGES[a],
                     "reason": "" if fl["ok"][i] else str(fl["reason"][i]), "score": round(float(score[i]), 5),
                     "views_agree": bool(agree[i]), "low_quality": bool(fl["low_quality"][i]),
                     "unfamiliar": bool(fl["unfamiliar"][i]), "unusual_eye_area": bool(fl["unusual_eye_area"][i]),
                     "low_detail": bool(fl["low_detail"][i]),
                     "quality_logit": round(float(m["quality_logit"][i]), 4) if "quality_logit" in m else "",
                     "class_distance": round(float(m["class_distance"][i]), 3),
                     "eye_area": round(r["eye_area"], 4), "detail": round(r["detail"], 3),
                     "seconds": round(r["seconds"], 2), "views_same_side": views_same_side(r["views"], site),
                     "eye": side, "person": person, "pair_with": "", "pair_score": "", "pair_answer": "",
                     "pair_fellow_answer": ""})
    return rows


# ---------------------------------------------------------------------------------------------------------
# Both eyes (analyze.py --both-eyes, on the device)
# ---------------------------------------------------------------------------------------------------------
# A person's two eyes usually have the same disease stage, so the other eye's score is evidence about this one.
# analyze.py --both-eyes blends them: score = (1 - w) * own + w * other eye, with w (0.40 on every model so far) and
# then a NEW cutoff and new tier cutoffs chosen on EyePACS validation for the blended score. On validation this
# is the largest gain of any trick in the project (+0.015 to +0.021 AUC; rig1: +0.0155 with 8 views).
# `rig/pi_bundle.py both-eyes` writes those numbers into bundle.json as `both_eyes`; nothing else in the bundle
# changes, so a rig that is already set up needs no new set-up. Without that block nothing here does anything.
#
# Which photos belong together: the same `person` and the eyes "left" and "right". The eye comes from the web
# results page's eye picker (live: shoot the same print id twice, once per eye), or from the print id's ending:
# 21_left / 21_right (EyePACS names) or P012-L / P012-R.

SIDE_ENDINGS = (("_left", "left"), ("_right", "right"), ("-l", "left"), ("-r", "right"))


def person_eye(pid, eye=""):
    """Print id (+ the eye picked on the page, if any) -> (person, eye). '21_left' -> ('21', 'left');
    'P012-R' -> ('P012', 'right'); 'S017' -> ('S017', '') or ('S017', 'left') with the page's pick."""
    low = pid.lower()
    for ending, side in SIDE_ENDINGS:
        if low.endswith(ending) and len(pid) > len(ending):
            return pid[:-len(ending)], eye or side
    return pid, eye or ""


def pair_up(rows, views, both):
    """
    Fill the both-eyes columns of answer rows, in place. `views`: frame -> its standardized view scores (the
    `views` of measure_frame); `both`: the bundle's `both_eyes` block (None = do nothing).

    For every person with a READABLE photo of each eye (the last readable shot per eye; a "retake" photo has no
    score worth blending), each eye's view scores are blended with the other eye's mean score and judged with the
    blended cutoffs by the same rule as a single photo (decide). Each of the two rows gets: pair_with (the other
    eye's frame), pair_score, pair_answer (this eye, using both) and pair_fellow_answer (the other eye, using
    both). The single-photo columns (answer, score, ...) are never changed. Returns [(person, left, right)].
    """
    if not both:
        return []
    last = {}
    for r in rows:
        if r.get("eye") in ("left", "right") and r["answer"] != "retake" and r["frame"] in views:
            last[(r["person"], r["eye"])] = r
    w, rule, pairs = float(both["w"]), {"cutoff": both["cutoff"], "tiers": both["tiers"]}, []
    for (person, side), left in last.items():
        right = last.get((person, "right"))
        if side != "left" or right is None:
            continue
        vl, vr = np.atleast_1d(views[left["frame"]]), np.atleast_1d(views[right["frame"]])
        blended = np.stack([(1 - w) * vl + w * vr.mean(), (1 - w) * vr + w * vl.mean()], axis=1)
        answer, score, _ = decide(blended, [True, True], rule)
        for i, (row, other) in enumerate(((left, right), (right, left))):
            row.update(pair_with=other["frame"], pair_score=round(float(score[i]), 5), pair_answer=str(answer[i]),
                       pair_fellow_answer=str(answer[1 - i]))
        pairs.append((person, left, right))
    return pairs


def pair_line(person, left, right):
    """One printed line for a person whose two eyes were read together."""
    return (f"  {person} BOTH EYES: left {left['pair_answer'].upper()} ({left['pair_score']:+.2f}), right "
            f"{right['pair_answer'].upper()} ({right['pair_score']:+.2f})  [alone: {left['answer']}, "
            f"{right['answer']}]")


def views_same_side(view_std, site):
    """'8/8' when every view is on the same side of the cutoff, '5/8' when 3 disagree (k = the larger group)."""
    sides = np.atleast_1d(view_std) >= site["cutoff"]
    return f"{max(int(sides.sum()), int((~sides).sum()))}/{sides.size}"


def write_rows(path, rows, extra=None):
    """Append rows to a CSV (header only for a new file). A file written before a column was added (e.g. an older
    rig_log.csv without `eye`) is rewritten once with the new columns at the end, the old rows left empty there."""
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    cols = list(extra or {}) + ANSWER_COLUMNS
    if not new:
        with open(path, newline="") as f:
            reader = csv.DictReader(f)
            header, old_rows = list(reader.fieldnames or []), list(reader)
        if header and header != cols:
            if not set(header) <= set(cols):                   # columns we do not know: keep them, add ours after
                cols = header + [c for c in cols if c not in header]
            with open(path, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols, restval="")
                w.writeheader()
                w.writerows(old_rows)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, restval="")
        if new:
            w.writeheader()
        for r in rows:
            w.writerow(dict(extra or {}, **r))


def load_calib(path):
    with open(path) as f:
        calib = json.load(f)
    if calib.get("version") != CALIB_VERSION:
        raise SystemExit(f"{path}: calibration version {calib.get('version')}, rig/crop.py reads {CALIB_VERSION}")
    return calib


def load_site(folder):
    with open(os.path.join(folder, "site.json")) as f:
        site = json.load(f)
    bundle = load_bundle(site["bundle"])
    if sha256(os.path.join(bundle["folder"], bundle["model_file"])) != site["model_sha256"]:
        raise SystemExit(f"The bundle's model.onnx changed since this rig was set up ({folder}); set it up again.")
    return site, bundle


# ---------------------------------------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------------------------------------

def cmd_setup(args):
    site_path = os.path.join(args.out, "site.json")
    if os.path.exists(site_path):
        raise SystemExit(f"{args.out} is already set up; use a new --out for a new rig build.")
    bundle, calib = load_bundle(args.bundle), load_calib(args.calib)
    frames = list_images(args.frames)
    prints = {print_id(os.path.splitext(f)[0]) for f in frames}
    if len(frames) < args.min_photos:
        raise SystemExit(f"Only {len(frames)} frames in {args.frames}; need at least {args.min_photos} (--min-photos).")
    if len(prints) < args.min_photos and not args.allow_repeats:
        raise SystemExit(f"{len(frames)} frames but only {len(prints)} DISTINCT prints; the limits need >= "
                         f"{args.min_photos} different prints (repeats of one print look alike). --allow-repeats to "
                         f"go on anyway.")
    model = open_model(bundle, args.threads)
    os.makedirs(args.out, exist_ok=True)
    keep = os.path.join(args.out, "setup_processed")
    os.makedirs(keep, exist_ok=True)
    measured, failed = [], []
    for k, f in enumerate(frames, 1):
        try:
            measured.append(measure_frame(os.path.join(args.frames, f), model, bundle, calib, keep))
        except Exception as e:                                 # one bad frame should not stop the set-up
            failed.append(f"{f}: {e}")
        if k % 25 == 0 or k == len(frames):
            print(f"  {k}/{len(frames)} frames", flush=True)
    if len(measured) < args.min_photos:
        raise SystemExit(f"Only {len(measured)} frames could be read ({len(failed)} failed, e.g. {failed[:2]}).")
    ref = bundle["gate_ref"]
    m = gate_measures(ref, np.stack([r["features"] for r in measured]), [r["eye_area"] for r in measured],
                      [r["detail"] for r in measured])
    eyepacs = dict(bundle["gate"]["limits"])
    if args.quality_share is not None:
        # How many set-up frames the learned quality score may flag, i.e. roughly how many prints get "retake".
        # Default 0.05 (RIG_QUALITY_SHARE): the worst 5%, as the clinic gate's limit since PREREG amendment 5.
        # Bundles built before that carry the old EyePACS share (~0.30: the limit sat at the 95th percentile of
        # EyeQ "Good" photos only, so ~30% of all EyePACS photos were beyond it); this default overrides it.
        # `--quality-share bundle` keeps whatever the bundle says. Recorded in site.json.
        eyepacs["probe_flag_share"] = float(args.quality_share)
    limits = site_limits(m, eyepacs) if args.gate_limits == "site" else dict(bundle["gate"]["limits"])
    fl_eyepacs, fl_site = gate_flags(m, bundle["gate"]["limits"]), gate_flags(m, limits)
    site = {k: bundle[k] for k in ("scale", "cutoff", "tiers", "views", "size", "prep")}
    site.update({"version": BUNDLE_VERSION, "bundle": bundle["folder"], "model_sha256": bundle["model_sha256"],
                 "calib": calib, "calib_file": os.path.abspath(args.calib), "setup_frames": os.path.abspath(args.frames),
                 "n_setup": len(measured), "n_prints": len({print_id(r["frame"]) for r in measured}),
                 "failed": failed, "gate_limits_from": args.gate_limits, "gate_limits": limits,
                 "quality_share": eyepacs.get("probe_flag_share"),
                 "setup_flagged": {"eyepacs_limits": float(1 - fl_eyepacs["ok"].mean()),
                                   "these_limits": float(1 - fl_site["ok"].mean()),
                                   "picture_checks": float((fl_site["unusual_eye_area"] | fl_site["low_detail"]).mean())},
                 "adabn": False, "made": datetime.datetime.now().isoformat(timespec="seconds")})
    with open(site_path, "w") as f:
        json.dump(site, f, indent=2)
    write_rows(os.path.join(args.out, "setup_answers.csv"), answer_rows(measured, bundle, site))
    secs = np.mean([r["seconds"] for r in measured])
    print(f"Rig set up on {len(measured)} frames of {site['n_prints']} prints ({len(failed)} unreadable files). "
          f"{secs:.2f} s per frame.")
    print(f"Gate on the set-up frames: EyePACS limits would flag {site['setup_flagged']['eyepacs_limits']:.0%}, "
          f"the limits now in use flag {site['setup_flagged']['these_limits']:.0%}; picture checks alone "
          f"{site['setup_flagged']['picture_checks']:.0%}.")
    if site["setup_flagged"]["picture_checks"] > 0.05:
        print("WARNING: the picture checks (eye area, detail) flag many set-up frames: look at "
              f"{keep} and the calibration preview; the circle may be wrong or the focus soft.")
    print(f"Next: python rig/pi_screen.py screen --site {args.out} --frames <session> --out <results folder>")


def finish(rows, out_dir, site_dir):
    """answers.csv in the session folder + the running rig_log.csv in the site folder, and a short summary."""
    write_rows(os.path.join(out_dir, "answers.csv"), rows)
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    write_rows(os.path.join(site_dir, "rig_log.csv"), rows,
               {"time": stamp, "session": os.path.basename(os.path.normpath(out_dir))})


def summary(rows):
    counts = {k: sum(r["answer"] == k for r in rows) for k in MESSAGES}
    return f"{len(rows)} photos: " + ", ".join(f"{k} {v}" for k, v in counts.items())


def cmd_screen(args):
    if os.path.exists(os.path.join(args.out, "answers.csv")):
        raise SystemExit(f"{args.out} already holds answers; use a new --out for each session.")
    site, bundle = load_site(args.site)
    calib = load_calib(args.calib) if args.calib else site["calib"]
    want_heat, want_marks = getattr(args, "heatmaps", False), getattr(args, "marks", False)
    model = None
    if want_marks:                                     # the marks model also carries the heat map
        model = open_marks_model(bundle, args.threads)
        if model is None:
            raise SystemExit(f"--marks: the bundle {bundle['folder']} has no lesion-marks file; add one with "
                             f"rig/pi_bundle.py marks (or leave out --marks).")
    elif want_heat:
        model = open_heat_model(bundle, args.threads)
    if want_heat and not getattr(model, "cam", False):
        raise SystemExit(f"--heatmaps: the bundle {bundle['folder']} has no heat-map file; add one with "
                         f"rig/pi_bundle.py heatmap (or leave out --heatmaps).")
    model = model or open_model(bundle, args.threads)
    keep = os.path.join(args.out, "processed")
    os.makedirs(keep, exist_ok=True)
    heat_dir, marks_dir = os.path.join(args.out, "heatmaps"), os.path.join(args.out, "marks")
    for wanted, folder in ((want_heat, heat_dir), (want_marks, marks_dir)):
        if wanted:
            os.makedirs(folder, exist_ok=True)
    measured, failed = [], []
    for f in list_images(args.frames):
        try:
            r = measure_frame(os.path.join(args.frames, f), model, bundle, calib, keep)
            measured.append(r)
            if want_heat or want_marks:                # the photo as the model read it, with its heat map / marks
                photo = Image.open(os.path.join(keep, r["frame"] + ".jpg")).convert("RGB")
                if want_heat:
                    heat_picture(photo, r["cam"], model).save(os.path.join(heat_dir, r["frame"] + ".png"))
                if want_marks:
                    marks_picture(photo, r["marks"], model.marks_info).save(os.path.join(marks_dir, r["frame"] + ".png"))
        except Exception as e:
            failed.append(f"{f}: {e}")
            print(f"  FAILED {f}: {e}")
    rows = answer_rows(measured, bundle, site)
    if want_marks:                                     # a visual aid: no answer depends on it
        print("Lesion marks (pictures in " + marks_dir + "; a bench demo's visual aid, not a finding):")
        for r, m in zip(rows, measured):
            if r["answer"] != "retake":
                print(f"  {r['frame']}: {marks_words(m['marks'], model.marks_info)}")
    pairs = pair_up(rows, {r["frame"]: r["views"] for r in measured}, bundle.get("both_eyes"))
    finish(rows, args.out, args.site)
    print(summary(rows) + (f"; {len(failed)} files could not be read" if failed else ""))
    for pair in pairs:
        print(pair_line(*pair))
    retake = [f"{r['frame']} ({r['reason']})" for r in rows if r["answer"] == "retake"]
    if retake:
        print("Photograph again: " + ", ".join(retake))
    print(f"Wrote {os.path.join(args.out, 'answers.csv')}.")


BENCH_STEPS = ["load", "crop", "preprocess", "jpeg", "model", "picture_checks", "gate_answer"]
BENCH_WORDS = {"load": "read + decode the frame file", "crop": "cut the calibrated circle (rig/crop.py)",
               "preprocess": "resize, enhance, tight mask (preprocess.py)", "jpeg": "JPEG quality 95 and back",
               "model": "the network (ONNX Runtime)", "picture_checks": "eye area + detail",
               "gate_answer": "quality gate + the answer"}


def cmd_bench(args):
    """
    Where the seconds of one photo go on THIS computer (run it on the Pi): the median time of each step over
    `--n` saved frames, after one warm-up frame (the first model run is slower). Writes nothing. The steps are
    measure_frame's own (the same code `screen` and `live` run), so the total is what a photo really costs,
    minus the camera's shot. Returns {step: median seconds}.
    """
    site, bundle = load_site(args.site)
    model = open_model(bundle, args.threads)
    files = list_images(args.frames)[:args.n + 1]
    if len(files) < 2:
        raise SystemExit(f"{args.frames}: bench needs at least 2 frames (the first is a warm-up).")
    times = {k: [] for k in BENCH_STEPS}
    for i, f in enumerate(files):
        m = measure_frame(os.path.join(args.frames, f), model, bundle, site["calib"])
        t0 = time.perf_counter()
        answer_rows([m], bundle, site)
        if i:                                              # frame 0 = warm-up
            for k in BENCH_STEPS[:-1]:
                times[k].append(m["timing"][k])
            times["gate_answer"].append(time.perf_counter() - t0)
    med = {k: float(np.median(v)) for k, v in times.items()}
    total = sum(med.values())
    w, h = Image.open(os.path.join(args.frames, files[0])).size
    print(f"{len(files) - 1} frames of {w}x{h}, {bundle['views']}-view model at {bundle['size']} px, median seconds "
          f"per photo:")
    for k in BENCH_STEPS:
        print(f"  {k:<15}{med[k]:7.3f} s  {med[k] / total:5.0%}  {BENCH_WORDS[k]}")
    print(f"  {'total':<15}{total:7.3f} s         (the camera's shot and the screen are not in this)")
    if getattr(args, "also", None):
        med["also"] = bench_other(args.also, model, files, args, site, bundle)
    return med


def bench_other(path, model, files, args, site, bundle):
    """
    `bench --also other.onnx`: another copy of the network (e.g. an 8-bit one) next to the bundle's, on the same
    prepared photos: median seconds of each, and how far its scores are from the bundle's (in the units the cutoff
    is in). Answers nothing and changes nothing: it only says whether the other file would be worth packing.
    """
    other = OnnxModel(path, args.threads)
    mean, sd = bundle["scale"]
    t_ours, t_other, diff, side = [], [], [], []
    for i, f in enumerate(files):
        frame = Image.open(os.path.join(args.frames, f))
        x = to_input(prepare(frame, site["calib"], bundle["prep"])[0], bundle["size"])
        t0 = time.perf_counter()
        a, _ = score_photo(model, x, bundle["views"])
        t1 = time.perf_counter()
        b, _ = score_photo(other, x, bundle["views"])
        t2 = time.perf_counter()
        if i:                                              # frame 0 = warm-up for both files
            a, b = (a.mean() - mean) / sd, (b.mean() - mean) / sd
            t_ours.append(t1 - t0)
            t_other.append(t2 - t1)
            diff.append(abs(a - b))
            side.append((a >= site["cutoff"]) == (b >= site["cutoff"]))
    out = {"model": float(np.median(t_ours)), "other": float(np.median(t_other)),
           "max_score_diff": float(np.max(diff)), "same_side": int(np.sum(side)), "n": len(side)}
    print(f"\n--also {os.path.basename(path)}: model step {out['other']:.3f} s against {out['model']:.3f} s "
          f"({out['model'] / max(out['other'], 1e-9):.2f}x); score differs by at most {out['max_score_diff']:.3f} "
          f"(cutoff units), same side of the cutoff on {out['same_side']}/{out['n']} photos")
    return out


def next_free(frames_dir, pid):
    """The next unused <print>_<n> name in frames_dir (capture.py never overwrites a photo)."""
    n = 1
    while os.path.exists(os.path.join(frames_dir, f"{pid}_{n}.png")):
        n += 1
    return f"{pid}_{n}"


def cmd_live(args):
    import capture
    site, bundle = load_site(args.site)
    model = open_model(bundle, args.threads)
    frames_dir, keep = os.path.join(args.out, "frames"), os.path.join(args.out, "processed")
    os.makedirs(keep, exist_ok=True)
    names = iter(args.names) if args.names else None
    web = None
    if getattr(args, "web", None) is not None:
        # The results page on the home network (rig/results_web.py): latest.json after every step, eye from the page.
        import results_web
        web = results_web.ResultsWeb(os.path.join(args.out, "web"), port=args.web,
                                     host=getattr(args, "web_host", "0.0.0.0")).start()
        web.idle()

    def ask():
        if names is not None:
            return next(names, "")
        try:
            return input("Print id (Enter = stop): ").strip()
        except EOFError:
            return ""

    def session(cam, lights):
        done, views = [], {}                                 # views: frame -> view scores, for the both-eyes blend
        while True:
            pid = ask()
            if not pid:
                break
            name = next_free(frames_dir, pid)
            eye = web.eye if web else ""                     # the eye picked on the page for this shot
            if web:
                web.scanning(pid)
            try:
                path, = capture.do_shoot(cam, lights, args.settings, frames_dir, name, subject=pid)
            except capture.LightRefused as e:                # this eye's light budget is used: no photo
                print(f"  {pid}: NO PHOTO, light safety: {e}", flush=True)
                if web:
                    web.result("retake", pid, name, reason=f"light limit: {e}")
                continue
            show = (lambda img: web.scanning(pid, img, name)) if web else None
            try:
                measured = measure_frame(path, model, bundle, site["calib"], keep, on_prepared=show)
                rows = answer_rows([measured], bundle, site, eye)
            except Exception as e:                           # e.g. a frame of another size: say so, keep going
                print(f"  could not read {name}: {e}")
                if web:
                    web.result("retake", pid, name, reason=f"could not read the frame: {e}")
                continue
            r = rows[0]
            views[name] = measured["views"]
            # The other eye of this person, if it was photographed earlier in this session: both read together.
            pairs = [p for p in pair_up(done + rows, views, bundle.get("both_eyes")) if r in p]
            if web:
                web.result_row(r, os.path.join(keep, name + ".jpg"))
            print(f"  {name}: {r['answer'].upper()}  {r['message']}" + (f" [{r['reason']}]" if r["reason"] else "")
                  + f"  (score {r['score']:+.2f}, {r['seconds']:.1f} s)", flush=True)
            for pair in pairs:
                print(pair_line(*pair), flush=True)
            finish(rows, args.out, args.site)
            done += rows
        print(summary(done))
        return done

    try:
        return capture.with_hardware(capture.FULL_SIZE, session, fake=args.fake, white_pin=args.white_pin,
                                     ir_pin=args.ir_pin, aim_pin=getattr(args, "aim_pin", None),
                                     light_log=os.path.join(args.out, "light_log.csv"))
    except capture.LightRefused as e:                        # e.g. the safety board's self-test has not passed
        sys.exit(f"LIGHT SAFETY: {e}")
    finally:
        if web:
            web.close()


# ---------------------------------------------------------------------------------------------------------
# Checks without PyTorch (the comparison with the PyTorch tools is rig/pi_bundle.py check)
# ---------------------------------------------------------------------------------------------------------

class PretendModel:
    """A stand-in for model.onnx: score = how much darker-than-average the centre is (a 'lesion' score), features
    = a fixed random projection of an 8x8 thumbnail. Same call signature as OnnxModel. cam=True: with_cam() also
    gives a pretend heat map, how dark each 1/8 x 1/8 patch is (8 x 8 grid)."""

    def __init__(self, dim=16, seed=0, cam=False, marks=False):
        self.proj = np.random.default_rng(seed).normal(0, 1, (3 * 8 * 8, dim))
        self.cam = cam
        self.heat = {"scale": 0.5, "floor": 0.3} if cam else None
        self.marks = marks                                  # pretend lesion maps: "dark cells" and "bright cells"
        self.marks_info = {"kinds": ["HE", "EX"], "cutoffs": [0.0, 0.0],
                           "words": heat_overlay.MARK_WORDS} if marks else None

    def with_marks(self, x):
        n, _, s, _ = x.shape
        score, feats, cam = self.with_cam(x)
        grey = x.mean(axis=1).reshape(n, s // 4, 4, s // 4, 4).mean(axis=(2, 4))
        return score, feats, cam, np.stack([20 * (0.35 - grey), 20 * (grey - 0.65)], axis=1).astype(np.float32)

    def with_cam(self, x):
        n, _, s, _ = x.shape
        score, feats = self(x)
        dark = 1 - x.mean(axis=1).reshape(n, 8, s // 8, 8, s // 8).mean(axis=(2, 4))
        return score, feats, dark.astype(np.float64)

    def __call__(self, x):
        n, _, s, _ = x.shape
        thumb = x.reshape(n, 3, 8, s // 8, 8, s // 8).mean(axis=(3, 5)).reshape(n, -1)
        c = x[:, :, s // 4: 3 * s // 4, s // 4: 3 * s // 4]
        score = 20 * (x.mean(axis=(1, 2, 3)) - c.mean(axis=(1, 2, 3))) + 0.1 * c[:, 0].std(axis=(1, 2))
        return score.astype(np.float64), (thumb @ self.proj).astype(np.float64)


def pretend_bundle(folder, views=8, size=128, seed=0):
    """A bundle for PretendModel: gate fitted on random features, cutoffs at round numbers."""
    rng = np.random.default_rng(seed)
    dim = 16
    os.makedirs(folder, exist_ok=True)
    f = rng.normal(0, 1, (300, dim))
    cov = np.cov(f.T) * 0.9 + 0.1 * np.eye(dim)
    np.savez(os.path.join(folder, "gate.npz"), mean=f.mean(0), precision=np.linalg.inv(cov),
             class_means=np.stack([f.mean(0), f.mean(0) + 0.5]), class_precision=np.linalg.inv(cov),
             probe_w=rng.normal(0, 0.3, dim), probe_b=np.float64(-2.0), probe_mu=np.zeros(dim), probe_sd=np.ones(dim),
             probe_pictures=np.bool_(False))
    with open(os.path.join(folder, "model.onnx"), "wb") as fh:
        fh.write(b"pretend")
    b = {"version": BUNDLE_VERSION, "model_file": "model.onnx", "model_sha256": sha256(os.path.join(folder, "model.onnx")),
         "size": size, "views": views, "prep": {"size": size, "enhance": True, "tight_mask": True, "mask_margin": 0.02},
         "scale": [0.0, 1.0], "cutoff": 0.0, "tiers": {"t_sick": -0.5, "t_healthy": 0.5},
         "gate": {"limits": {"eye_area_min": 0.05, "eye_area_max": 0.95, "detail_min": 1.0, "probe_max": 0.0,
                             "probe_flag_share": 0.3, "class_distance_max": 1e9, "class_distance_flag_share": 0.01,
                             "distance_max": 1e9}}}
    with open(os.path.join(folder, "bundle.json"), "w") as fh:
        json.dump(b, fh, indent=2)


def _checks():
    """Returns {check name: passed}. `python rig/pi_screen.py check`, also selftest.py. No PyTorch, no model file."""
    import tempfile
    from contextlib import redirect_stdout
    import crop as rig_crop
    import preprocess

    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        # (a) Photo prep in memory = the laptop chain (crop.py file -> preprocess.py file), to the byte.
        frame = rig_crop.synthetic_frame(seed=3)
        calib = {"version": CALIB_VERSION, "frame_size": list(frame.size), "center": [870.0, 430.0], "radius": 300.0,
                 "margin": 0.03, "rotate180": True}
        prep = {"size": 128, "enhance": True, "tight_mask": True, "mask_margin": 0.02}
        img, jpeg = prepare(frame, calib, prep)
        crop_file, proc_file = os.path.join(tmp, "c.png"), os.path.join(tmp, "c.jpg")
        crop_circle(frame, calib["center"], calib["radius"], calib["margin"], calib["rotate180"]).save(crop_file)
        preprocess.process_one((crop_file, proc_file, 128, True, True, 0.02))
        with open(proc_file, "rb") as f:
            same_bytes = f.read() == jpeg
        results["photo prep in memory = rig/crop.py + preprocess.py files, byte for byte"] = (
            same_bytes and np.array_equal(np.asarray(img), np.asarray(Image.open(proc_file).convert("RGB"))))
        x = to_input(img, 128)
        results["model input: (3, S, S) float32 in 0..1"] = x.shape == (3, 128, 128) and x.dtype == np.float32 \
            and 0 <= x.min() and x.max() <= 1
        try:
            prepare(frame.resize((800, 450)), calib, prep)
            results["refuses a frame of another size than the calibration"] = False
        except ValueError:
            results["refuses a frame of another size than the calibration"] = True

        # (b) The 8 views: all different, the first is the photo, a 90-degree turn is among them.
        v = eight_views(x[None])
        results["8 views: first = photo, 90-degree turn included, all 8 different"] = (
            np.array_equal(v[0][0], x) and any(np.array_equal(w[0], np.rot90(x, 1, axes=(1, 2))) for w in v)
            and len({w.tobytes() for w in v}) == 8)

        # (c) Gate rules on hand-made numbers.
        lim = {"eye_area_min": 0.2, "eye_area_max": 0.8, "detail_min": 10.0, "probe_max": 0.0, "probe_flag_share": 0.25,
               "class_distance_max": 5.0, "class_distance_flag_share": 0.25}
        m = {"eye_area": np.array([0.5, 0.1, 0.5, 0.5, 0.5]), "detail": np.array([20, 20, 5, 20, 20.0]),
             "quality_logit": np.array([-1, 1, 1, 1, -1.0]), "class_distance": np.array([1, 9, 1, 1, 9.0])}
        fl = gate_flags(m, lim)
        results["gate: reasons in quality_check.py's order (eye area, detail, quality, unfamiliar)"] = (
            list(fl["ok"]) == [True, False, False, False, False]
            and list(fl["reason"]) == ["", "unusual_eye_area", "low_detail", "low_quality", "unfamiliar"])
        setup = {"quality_logit": np.linspace(-3, 3, 101), "class_distance": np.linspace(0, 10, 101)}
        sl = site_limits(setup, lim)
        flagged = (setup["quality_logit"] > sl["probe_max"]).mean()
        results["site limits flag the EyePACS share of the set-up photos; picture limits kept"] = (
            abs(flagged - 0.25) < 0.02 and sl["eye_area_min"] == 0.2 and sl["probe_max_eyepacs"] == 0.0)
        f = np.random.default_rng(1).normal(0, 1, (4, 3))
        results["Mahalanobis with an identity precision = straight-line distance"] = np.allclose(
            mahalanobis(f, np.zeros(3), np.eye(3)), np.linalg.norm(f, axis=1))

        # (d) Decision: retake first, then tiers, views disagreeing -> unsure.
        site = {"cutoff": 0.0, "tiers": {"t_sick": -1.0, "t_healthy": 1.0}}
        views = np.array([[-2, 2, 0.5, 0.5, 2], [-2, 2, 0.5, -0.5, 2]])
        ans, score, agree = decide(views, np.array([True, True, True, True, False]), site)
        results["decision: clear / refer / unsure / views disagree -> unsure_refer / gate -> retake"] = (
            list(ans) == ["clear", "refer", "unsure_refer", "unsure_refer", "retake"] and list(agree)[3] is np.False_)

        # (d2) Both eyes on hand-made numbers: the blend, the last readable shot per eye, retakes left out.
        results["both eyes: person and eye from the print id (21_left, P012-R) or the page's pick"] = (
            person_eye("21_left") == ("21", "left") and person_eye("P012-R") == ("P012", "right")
            and person_eye("S017") == ("S017", "") and person_eye("S017", "right") == ("S017", "right")
            and person_eye("_left") == ("_left", ""))
        both = {"w": 0.4, "cutoff": 0.0, "tiers": {"t_sick": -1.0, "t_healthy": 1.0}}

        def row(frame, person, eye_, answer):
            return dict({c: "" for c in PAIR_COLUMNS}, frame=frame, person=person, eye=eye_, answer=answer)

        prs = [row("a_left_1", "a", "left", "refer"), row("a_left_2", "a", "left", "refer"),
               row("a_right_1", "a", "right", "clear"), row("b_left_1", "b", "left", "clear"),
               row("b_right_1", "b", "right", "retake"), row("c_1", "c", "", "clear")]
        pv = {"a_left_1": np.array([9.0, 9.0]), "a_left_2": np.array([4.0, 4.0]), "a_right_1": np.array([-2.0, -2.0]),
              "b_left_1": np.array([-2.0]), "b_right_1": np.array([5.0]), "c_1": np.array([-2.0])}
        found = pair_up(prs, pv, both)
        results["both eyes: score = 0.6 own + 0.4 other eye, last readable shot per eye, retake / lone eye left alone"] = (
            len(found) == 1 and found[0][0] == "a" and prs[1]["pair_with"] == "a_right_1"
            and np.isclose(prs[1]["pair_score"], 0.6 * 4 + 0.4 * -2) and prs[1]["pair_answer"] == "refer"
            and np.isclose(prs[2]["pair_score"], 0.6 * -2 + 0.4 * 4) and prs[2]["pair_answer"] == "unsure_refer"
            and prs[2]["pair_fellow_answer"] == "refer" and prs[0]["pair_with"] == ""
            and all(prs[i]["pair_with"] == "" for i in (3, 4, 5)) and pair_up(prs, pv, None) == [])

        # (e) End to end with a pretend model: setup, screen, live with the fake camera.
        import capture
        bdir, frames = os.path.join(tmp, "bundle"), os.path.join(tmp, "setup_frames")
        pretend_bundle(bdir)
        os.makedirs(frames)
        small = dict(w=640, h=360, center=(330, 170), radius=120)
        for k in range(12):
            rig_crop.synthetic_frame(seed=k, **small).save(os.path.join(frames, f"U{k:03d}_1.png"))
        rig_crop.synthetic_frame(seed=0, **small).save(os.path.join(frames, "U000_2.png"))   # a repeat
        calib_path = os.path.join(tmp, "calib.json")
        with open(calib_path, "w") as fh:
            json.dump(dict(calib, frame_size=[640, 360], center=[330.0, 170.0], radius=120.0), fh)
        global open_model
        real_open = open_model
        open_model = lambda bundle, threads=None: PretendModel()      # noqa: E731  (no ONNX file in this check)
        try:
            ns = argparse.Namespace(bundle=bdir, calib=calib_path, frames=frames, out=os.path.join(tmp, "site"),
                                    min_photos=13, allow_repeats=False, gate_limits="site", threads=None,
                                    quality_share=RIG_QUALITY_SHARE)
            try:
                with redirect_stdout(io.StringIO()):
                    cmd_setup(ns)
                results["setup refuses too few DISTINCT prints"] = False
            except SystemExit:
                results["setup refuses too few DISTINCT prints"] = True
            ns.min_photos = 12
            with redirect_stdout(io.StringIO()):
                cmd_setup(ns)
            with open(os.path.join(tmp, "site", "site.json")) as fh:
                s = json.load(fh)
            results["setup: site limits placed, setup flags written"] = (
                s["n_setup"] == 13 and s["n_prints"] == 12 and s["gate_limits"]["probe_max"] != 0.0
                and 0 < s["setup_flagged"]["these_limits"] < 1)
            out = os.path.join(tmp, "session")
            with redirect_stdout(io.StringIO()):
                cmd_screen(argparse.Namespace(site=ns.out, frames=frames, out=out, calib=None, threads=None))
            with open(os.path.join(out, "answers.csv")) as fh:
                rows = list(csv.DictReader(fh))
            with open(os.path.join(ns.out, "setup_answers.csv")) as fh:
                setup_rows = list(csv.DictReader(fh))
            q_setup = np.array([float(r["quality_logit"]) for r in setup_rows])
            results["setup: quality limit = worst 5% of the set-up frames by default (not the bundle's 0.30)"] = (
                s["quality_share"] == RIG_QUALITY_SHARE == 0.05
                and np.isclose(s["gate_limits"]["probe_max"], np.quantile(q_setup, 0.95), atol=1e-3)
                and quality_share_arg("bundle") is None and quality_share_arg("0.1") == 0.1)
            results["screen: one answer per frame, same numbers as at set-up, processed photos kept"] = (
                len(rows) == 13 and all(r["answer"] in MESSAGES for r in rows)
                and [r["score"] for r in rows] == [r["score"] for r in setup_rows]
                and len(os.listdir(os.path.join(out, "processed"))) == 13 and rows[0]["print_id"] == "U000")
            # heat maps: the same answers, plus one picture per frame (pretend heat-map model)
            global open_heat_model
            real_heat = open_heat_model
            open_heat_model = lambda bundle, threads=None: PretendModel(cam=True)       # noqa: E731
            try:
                out_h = os.path.join(tmp, "session_heat")
                with redirect_stdout(io.StringIO()):
                    cmd_screen(argparse.Namespace(site=ns.out, frames=frames, out=out_h, calib=None, threads=None,
                                                  heatmaps=True))
            finally:
                open_heat_model = real_heat
            with open(os.path.join(out_h, "answers.csv")) as fh:
                rows_h = list(csv.DictReader(fh))
            pics = sorted(os.listdir(os.path.join(out_h, "heatmaps")))
            results["screen --heatmaps: same answers and scores, one heat-map picture per frame"] = (
                [(r["answer"], r["score"]) for r in rows_h] == [(r["answer"], r["score"]) for r in rows]
                and len(pics) == 13 and Image.open(os.path.join(out_h, "heatmaps", pics[0])).size == (128, 128))
            # lesion marks: the same answers again, one marks picture per frame, the kinds named in words
            global open_marks_model
            real_marks = open_marks_model
            open_marks_model = lambda bundle, threads=None: PretendModel(cam=True, marks=True)      # noqa: E731
            try:
                out_m = os.path.join(tmp, "session_marks")
                with redirect_stdout(io.StringIO()) as said_m:
                    cmd_screen(argparse.Namespace(site=ns.out, frames=frames, out=out_m, calib=None, threads=None,
                                                  marks=True, heatmaps=True))
            finally:
                open_marks_model = real_marks
            with open(os.path.join(out_m, "answers.csv")) as fh:
                rows_m = list(csv.DictReader(fh))
            results["screen --marks: same answers and scores, one marks picture (and heat map) per frame"] = (
                [(r["answer"], r["score"]) for r in rows_m] == [(r["answer"], r["score"]) for r in rows]
                and len(os.listdir(os.path.join(out_m, "marks"))) == 13
                and len(os.listdir(os.path.join(out_m, "heatmaps"))) == 13 and "Lesion marks" in said_m.getvalue())
            lg = np.full((2, 4, 4), -1.0)
            lg[0, 1, 1:3] = 2.0
            info_m = {"kinds": ["HE", "EX"], "cutoffs": [0.0, 0.0], "words": heat_overlay.MARK_WORDS}
            results["marks: cells at the validation cutoffs, named in words"] = (
                marked_cells(lg, info_m).sum() == 2 and marks_words(lg, info_m) == "haemorrhages (2 cells)"
                and marks_words(-np.ones((2, 4, 4)), info_m) == "no marks")
            try:
                with redirect_stdout(io.StringIO()):
                    cmd_screen(argparse.Namespace(site=ns.out, frames=frames, out=os.path.join(tmp, "s_nomarks"),
                                                  calib=None, threads=None, marks=True))
                results["screen --marks refuses a bundle without a marks file"] = False
            except SystemExit:
                results["screen --marks refuses a bundle without a marks file"] = True
            try:
                with redirect_stdout(io.StringIO()):
                    cmd_screen(argparse.Namespace(site=ns.out, frames=frames, out=os.path.join(tmp, "s_noheat"),
                                                  calib=None, threads=None, heatmaps=True))
                results["screen --heatmaps refuses a bundle without a heat-map file"] = False
            except SystemExit:
                results["screen --heatmaps refuses a bundle without a heat-map file"] = True
            try:
                cmd_screen(argparse.Namespace(site=ns.out, frames=frames, out=out, calib=None, threads=None))
                results["screen refuses a session folder that already holds answers"] = False
            except SystemExit:
                results["screen refuses a session folder that already holds answers"] = True
            # live: the fake camera hands out the set-up frames; settings from capture.py's own fake chain.
            settings = os.path.join(tmp, "rig_settings.json")
            with redirect_stdout(io.StringIO()):
                fcam, fl_ = capture.FileCamera(frames), capture.PrintLights()
                capture.do_focus(fcam, fl_, "white", 4.0, 12.0, settings)
                capture.do_settings(fcam, fl_, settings, wait_s=0)
                live_out = os.path.join(tmp, "live")
                done = cmd_live(argparse.Namespace(site=ns.out, settings=settings, out=live_out, fake=frames,
                                                   names=["S001", "S001", "S002"], threads=None, white_pin=12,
                                                   ir_pin=None))
            results["live: shoot -> answer per print, repeats numbered S001_1, S001_2"] = (
                [r["frame"] for r in done] == ["S001_1", "S001_2", "S002_1"]
                and os.path.exists(os.path.join(live_out, "frames", "capture_log.csv"))
                and os.path.exists(os.path.join(ns.out, "rig_log.csv")))
            # live --web: the results page's latest.json follows each answer; the eye picked there is recorded.
            web_out = os.path.join(tmp, "live_web")
            os.makedirs(os.path.join(web_out, "web"))
            with open(os.path.join(web_out, "web", "eye.json"), "w") as fh:
                json.dump({"eye": "right"}, fh)                # as if picked on the page before the session
            with redirect_stdout(io.StringIO()):
                done = cmd_live(argparse.Namespace(site=ns.out, settings=settings, out=web_out, fake=frames,
                                                   names=["S003", "S004"], threads=None, white_pin=12, ir_pin=None,
                                                   web=0, web_host="127.0.0.1"))
            with open(os.path.join(web_out, "web", "latest.json")) as fh:
                latest = json.load(fh)
            with open(os.path.join(web_out, "answers.csv")) as fh:
                web_rows = list(csv.DictReader(fh))
            results["live --web: latest.json = the last answer (eye, views k/n, photo); eye in answers.csv"] = (
                latest["frame"] == "S004_1" and latest["answer"] == done[-1]["answer"] and latest["eye"] == "right"
                and os.path.exists(os.path.join(web_out, "web", latest["image"]))
                and [r["eye"] for r in web_rows] == ["right", "right"]
                and all(r["views_same_side"].endswith("/8") for r in web_rows))
            # An older log without the new columns: rewritten once with them, old rows kept.
            old_log = os.path.join(tmp, "old_log.csv")
            with open(old_log, "w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=["time"] + ANSWER_COLUMNS[:ANSWER_COLUMNS.index("views_same_side")])
                w.writeheader()
                w.writerow({"time": "old", "frame": "A_1", "answer": "clear"})
            write_rows(old_log, web_rows[:1], {"time": "new"})
            with open(old_log) as fh:
                merged = list(csv.DictReader(fh))
            results["an older rig_log.csv gets the new columns (eye) without losing rows"] = (
                [r["time"] for r in merged] == ["old", "new"] and merged[0]["eye"] == "" and merged[1]["eye"] == "right")

            # (f) Both eyes, end to end. The block goes into the bundle AFTER set-up (as rig/pi_bundle.py both-eyes
            # does): the rig needs no new set-up. Pretend cutoffs; w = 0.4.
            with open(os.path.join(bdir, "bundle.json")) as fh:
                bj = json.load(fh)
            bj["both_eyes"] = {"w": 0.4, "cutoff": 0.0, "tiers": {"t_sick": -0.5, "t_healthy": 0.5}}
            with open(os.path.join(bdir, "bundle.json"), "w") as fh:
                json.dump(bj, fh)
            pair_frames = os.path.join(tmp, "pair_frames")
            os.makedirs(pair_frames)
            for k, nm in enumerate(["P1_left_1", "P1_right_1", "P2-L_1", "S050_1"]):
                rig_crop.synthetic_frame(seed=20 + k, **small).save(os.path.join(pair_frames, nm + ".png"))
            pair_out = os.path.join(tmp, "pair_session")
            with redirect_stdout(io.StringIO()) as said:
                cmd_screen(argparse.Namespace(site=ns.out, frames=pair_frames, out=pair_out, calib=None, threads=None))
            with open(os.path.join(pair_out, "answers.csv")) as fh:
                pr = {r["frame"]: r for r in csv.DictReader(fh)}
            l_, r_ = pr["P1_left_1"], pr["P1_right_1"]
            both_read = l_["answer"] != "retake" and r_["answer"] != "retake"
            results["screen, both eyes: P1's two eyes are read together, a lone eye and a plain print are not"] = (
                both_read and l_["pair_with"] == "P1_right_1" and r_["pair_with"] == "P1_left_1"
                and np.isclose(float(l_["pair_score"]), 0.6 * float(l_["score"]) + 0.4 * float(r_["score"]), atol=1e-4)
                and l_["pair_answer"] == r_["pair_fellow_answer"] and "P1 BOTH EYES" in said.getvalue()
                and pr["P2-L_1"]["pair_with"] == "" and pr["P2-L_1"]["eye"] == "left" and pr["P2-L_1"]["person"] == "P2"
                and pr["S050_1"]["pair_with"] == "" and pr["S050_1"]["eye"] == "")
            with redirect_stdout(io.StringIO()):
                done = cmd_live(argparse.Namespace(site=ns.out, settings=settings, out=os.path.join(tmp, "live_pair"),
                                                   fake=frames, names=["P7_left", "P7_right"], threads=None,
                                                   white_pin=12, ir_pin=None))
            results["live, both eyes: the second eye's row names the first and carries both pair answers"] = (
                done[1]["pair_with"] == "P7_left_1" and done[1]["pair_answer"] in MESSAGES
                and done[1]["pair_fellow_answer"] in MESSAGES)
            # (g) bench: every step timed, nothing written.
            with redirect_stdout(io.StringIO()):
                tb = cmd_bench(argparse.Namespace(site=ns.out, frames=frames, n=3, threads=None))
            results["bench: seconds per step (load, crop, preprocess, jpeg, model, picture checks, gate + answer)"] = (
                list(tb) == BENCH_STEPS and all(v >= 0 for v in tb.values()) and tb["preprocess"] > 0)
            global OnnxModel
            real_onnx = OnnxModel
            OnnxModel = lambda path, threads=None: PretendModel()                       # noqa: E731
            try:
                with redirect_stdout(io.StringIO()):
                    tb2 = cmd_bench(argparse.Namespace(site=ns.out, frames=frames, n=3, threads=None, also="x.onnx"))
            finally:
                OnnxModel = real_onnx
            results["bench --also: a second copy of the network timed and compared on the same photos"] = (
                tb2["also"]["n"] == 3 and tb2["also"]["same_side"] == 3 and tb2["also"]["max_score_diff"] == 0)
        finally:
            open_model = real_open
    return results


def cmd_check(args):
    results = _checks()
    for name, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not all(results.values()):
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="once per rig build: >= 200 frames of distinct set-up prints (no grades)")
    s.add_argument("--bundle", required=True, help="folder made by rig/pi_bundle.py (model.onnx, bundle.json, gate.npz)")
    s.add_argument("--calib", required=True, help="rig_calib.json from rig/crop.py calibrate")
    s.add_argument("--frames", required=True, help="folder of set-up frames (capture.py PNGs)")
    s.add_argument("--out", required=True, help="new folder for this rig build (site.json)")
    s.add_argument("--min-photos", type=int, default=200)
    s.add_argument("--allow-repeats", action="store_true", help="accept fewer distinct prints than --min-photos")
    s.add_argument("--gate-limits", choices=["site", "eyepacs"], default="site",
                   help="site (default): quality and unfamiliar limits placed on these frames; eyepacs: kept fixed")
    s.add_argument("--quality-share", type=quality_share_arg, default=RIG_QUALITY_SHARE,
                   help=f"share of set-up frames the learned quality score may flag, i.e. about how many prints get "
                        f"'retake' (default {RIG_QUALITY_SHARE}); 'bundle' = the share stored in the bundle")
    c = sub.add_parser("screen", help="answer every frame in a folder")
    c.add_argument("--site", required=True)
    c.add_argument("--frames", required=True)
    c.add_argument("--out", required=True, help="new folder for this session (answers.csv, processed/)")
    c.add_argument("--calib", default=None, help="default: the calibration used at set-up")
    c.add_argument("--marks", action="store_true",
                   help="also <out>/marks/<frame>.png: lesions ringed by kind (needs the bundle's marks file, "
                        "rig/pi_bundle.py marks); the answers are unchanged")
    c.add_argument("--heatmaps", action="store_true",
                   help="also <out>/heatmaps/<frame>.png: where the model looked (needs the bundle's heat-map file, "
                        "rig/pi_bundle.py heatmap; same answers, no extra model run)")
    lv = sub.add_parser("live", help="shoot and answer, print after print")
    lv.add_argument("--site", required=True)
    lv.add_argument("--settings", required=True, help="rig_settings.json from capture.py focus + settings")
    lv.add_argument("--out", required=True, help="session folder (frames/, processed/, answers.csv)")
    lv.add_argument("--names", nargs="*", default=None, help="print ids to shoot in order (else asked one by one)")
    lv.add_argument("--fake", default=None, metavar="FOLDER", help="no camera: pretend camera from saved pictures")
    lv.add_argument("--white-pin", type=int, default=12, help="BCM pin of the white LED (capture.py's WHITE_PIN)")
    lv.add_argument("--ir-pin", type=int, default=None)
    lv.add_argument("--aim-pin", type=int, default=None,
                    help="the light-safety board's aiming pin (13; rig/PI_SETUP.md section 10)")
    lv.add_argument("--web", type=int, nargs="?", const=8080, default=None, metavar="PORT",
                    help="show each answer on the results page (src/screenings.html) at http://<Pi>:PORT/ "
                         "(default port 8080; rig/results_web.py)")
    bn = sub.add_parser("bench", help="seconds per step of one photo on this computer (run it on the Pi)")
    bn.add_argument("--site", required=True)
    bn.add_argument("--frames", required=True, help="saved frames, e.g. the set-up frames")
    bn.add_argument("--n", type=int, default=10, help="frames to time, after one warm-up frame")
    bn.add_argument("--also", default=None, help="another .onnx copy of the network (e.g. 8-bit) to time and "
                                                 "compare on the same photos")
    for p in (s, c, lv, bn):
        p.add_argument("--threads", type=int, default=None, help="ONNX Runtime threads (default: all cores)")
    sub.add_parser("check", help="CPU checks without PyTorch or a model file")
    args = ap.parse_args()
    {"setup": cmd_setup, "screen": cmd_screen, "live": cmd_live, "check": cmd_check,
     "bench": cmd_bench}[args.cmd](args)


if __name__ == "__main__":
    main()
