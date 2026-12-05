"""
Bench rig, end to end on the laptop: raw rig frames in, one plain answer per photo out.

    frames (capture.py PNGs)
      -> rig/crop.py crop        cut the calibrated aerial-image circle, black outside, turned upright
      -> preprocess.py           512 px, --enhance --tight-mask, exactly like the training photos
      -> screen.py               quality gate, the model in 8 orientations, cutoffs from EyePACS validation
      -> answers.csv + rig_log.csv

Each step is the project's own tool, run as a separate command (printed before it runs), so what happens here is
exactly what happens when you type those commands yourself. This script only chains them, names the answers for
the rig, and keeps a log.

The four answers (bench demo on PRINTS in a model eye: not a diagnosis, never for a real person's eye):

    retake        the quality gate could not read the photo (glare, blur, crop off-centre, not a fundus picture):
                  photograph the print again. `reason` says which check.
    clear         only "no referable DR" is plausible for this score
    refer         only "referable DR" is plausible
    unsure_refer  both (or neither) are plausible, or the 8 views disagree: treat as refer

Two commands:

  setup   once per rig build (camera, lens, LED, focus fixed): >= 200 frames of DISTINCT set-up prints (no grades
          needed, never the scored prints). Default --adabn off, because rig1 learned the rig with its BatchNorm
          statistics frozen and re-measuring them cost AUC on simulated rig photos (CLAUDE.md, "Rig arm"). The
          set-up photos then still place the quality gate's limits for this rig (screen.py --gate-limits site).
      python rig/rig_screen.py setup --calib rig_calib.json --frames frames\\setup --tta-run runs\\rig1_tta --out runs\\rig_site1

  screen  any session of frames, e.g. the scored prints:
      python rig/rig_screen.py screen --site runs\\rig_site1 --frames frames\\session1 --out rig_results\\session1

  Frame names: capture.py names shots <print>_<n>.png (e.g. S017_1.png); the print id is the part before the
  last "_" and goes into its own column, so repeated shots of one print can be grouped later.

Before the first setup (laptop): rig1 needs its EyePACS validation cutoff and TTA folder:
      python rig_finetune.py validate --run runs\\rig1 --labels runs\\exp15\\val_predictions.csv --images <processed>
      python tta.py --run runs\\rig1 --images <processed>          (validation only; writes runs\\rig1_tta)
  Optional, for the learned quality score: python quality_check.py fit --run runs\\rig1 ... (as for exp15).
"""

import argparse
import datetime
import json
import os
import subprocess
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

MESSAGES = {
    "retake": "Photo could not be read: photograph this print again",
    "clear": "No referable DR seen (bench demo on a print, not a diagnosis)",
    "refer": "Referable DR likely (bench demo on a print, not a diagnosis)",
    "unsure_refer": "Unsure: treat as refer (bench demo on a print, not a diagnosis)",
}


def run(cmd):
    """Run one project tool as its own command, show it, stop on failure."""
    print("\n>", " ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
    code = subprocess.call(cmd, cwd=ROOT)
    if code != 0:
        raise SystemExit(f"Step failed (exit code {code}): {' '.join(cmd)}")


def crop_and_preprocess(calib, frames, work):
    """frames -> work/cropped (rig/crop.py) -> work/processed (preprocess.py, the training recipe)."""
    cropped, processed = os.path.join(work, "cropped"), os.path.join(work, "processed")
    run([sys.executable, os.path.join(HERE, "crop.py"), "crop", "--calib", calib, "--src", frames, "--dst", cropped])
    run([sys.executable, os.path.join(ROOT, "preprocess.py"), "--src", cropped, "--dst", processed,
         "--size", "512", "--enhance", "--tight-mask"])
    return processed


def print_id(frame):
    """S017_1 -> S017 (capture.py adds _<n> for repeated shots); a name without '_<number>' is its own id."""
    head, _, tail = frame.rpartition("_")
    return head if head and tail.isdigit() else frame


def cmd_setup(args):
    if os.path.exists(os.path.join(args.out, "site.json")):
        raise SystemExit(f"{args.out} is already set up; use a new --out for a new rig build.")
    # The quality gate: without a version-2 quality_ref.pt in the run, screen.py falls back to the OLD gate (one
    # feature cloud re-measured on the set-up photos). In the cloud dev test on simulated rig frames that old gate
    # sent 20 of 88 SICK prints and 0 of 56 healthy ones to "retake" (the 2026-11-26 pilot problem again), so the
    # rig refuses it unless asked. Fit the version-2 gate once on the laptop: quality_check.py fit --run runs\rig1 ...
    sys.path.insert(0, ROOT)
    import torch
    from external_test import source_run
    ref = os.path.join(source_run(args.tta_run), "quality_ref.pt")
    version = torch.load(ref, map_location="cpu").get("version", 1) if os.path.exists(ref) else 0
    if version < 2 and not args.allow_old_gate:
        raise SystemExit(f"No version-2 quality gate in {os.path.dirname(ref)} (quality_ref.pt "
                         f"{'missing' if version == 0 else 'is version 1'}). Fit it first (CLAUDE.md, quality gate: "
                         f"python quality_check.py fit --run <run> ...), or pass --allow-old-gate for a quick test.")
    os.makedirs(args.out, exist_ok=True)
    work = os.path.join(args.out, "setup_frames")
    processed = crop_and_preprocess(args.calib, args.frames, work)
    run([sys.executable, os.path.join(ROOT, "screen.py"), "setup", "--tta-run", args.tta_run, "--images", processed,
         "--out", args.out, "--adabn", args.adabn, "--min-photos", str(args.min_photos), "--workers", str(args.workers)])
    with open(os.path.join(args.out, "rig.json"), "w") as f:
        json.dump({"calib": os.path.abspath(args.calib), "setup_frames": os.path.abspath(args.frames),
                   "tta_run": os.path.abspath(args.tta_run), "adabn": args.adabn, "gate_version": version or 1,
                   "made": datetime.datetime.now().isoformat(timespec="seconds")}, f, indent=2)
    print(f"\nRig set up in {args.out}. Next: python rig/rig_screen.py screen --site {args.out} --frames <session> "
          f"--out <results folder>")


def cmd_screen(args):
    if os.path.exists(os.path.join(args.out, "answers.csv")):
        raise SystemExit(f"{args.out} already holds answers; use a new --out for each session.")
    with open(os.path.join(args.site, "rig.json")) as f:
        rig = json.load(f)
    calib = args.calib or rig["calib"]
    os.makedirs(args.out, exist_ok=True)
    processed = crop_and_preprocess(calib, args.frames, args.out)
    raw = os.path.join(args.out, "answers_screen.csv")
    run([sys.executable, os.path.join(ROOT, "screen.py"), "screen", "--site", args.site, "--images", processed,
         "--out", raw, "--workers", str(args.workers)])
    df = pd.read_csv(raw, dtype={"image": str})
    df = df.rename(columns={"image": "frame"})
    df["answer"] = df["answer"].replace({"cannot_read": "retake"})
    df.insert(1, "print_id", df["frame"].map(print_id))
    df.insert(3, "message", df["answer"].map(MESSAGES))
    df.to_csv(os.path.join(args.out, "answers.csv"), index=False)

    # One line per photo in a running log next to the site, so every session stays on record.
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    log = df[["frame", "print_id", "answer", "reason", "score", "views_agree"]].copy()
    log.insert(0, "session", os.path.basename(os.path.normpath(args.out)))
    log.insert(0, "time", stamp)
    log["site"] = os.path.abspath(args.site)
    log_path = args.log or os.path.join(args.site, "rig_log.csv")
    log.to_csv(log_path, mode="a", index=False, header=not os.path.exists(log_path))

    counts = df["answer"].value_counts().reindex(list(MESSAGES), fill_value=0)
    print(f"\n{len(df)} photos: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    retake = df.loc[df["answer"] == "retake", ["frame", "reason"]]
    if len(retake):
        print("Photograph again: " + ", ".join(f"{r.frame} ({r.reason})" for r in retake.itertuples()))
    print(f"Wrote {args.out}/answers.csv and added {len(df)} lines to {log_path}.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="once per rig build: >= 200 frames of set-up prints (no grades)")
    s.add_argument("--calib", required=True, help="rig_calib.json from rig/crop.py calibrate")
    s.add_argument("--frames", required=True, help="folder of set-up frames (capture.py PNGs)")
    s.add_argument("--tta-run", required=True, help="the model's <run>_tta folder, e.g. runs\\rig1_tta")
    s.add_argument("--out", required=True)
    s.add_argument("--adabn", choices=["on", "off"], default="off",
                   help="off (default) for rig1; on for a model that was not rig-trained (e.g. exp15)")
    s.add_argument("--min-photos", type=int, default=200)
    s.add_argument("--allow-old-gate", action="store_true",
                   help="set up without a version-2 quality_ref.pt (old gate: sent sick prints to retake in tests)")
    c = sub.add_parser("screen", help="answer every frame of a session")
    c.add_argument("--site", required=True, help="folder made by setup")
    c.add_argument("--frames", required=True)
    c.add_argument("--out", required=True, help="new folder for this session's results")
    c.add_argument("--calib", default=None, help="default: the calibration used at setup")
    c.add_argument("--log", default=None, help="running log CSV (default <site>/rig_log.csv)")
    for p in (s, c):
        p.add_argument("--workers", type=int, default=0)
    args = ap.parse_args()
    # The steps run with the repository as their working folder (so they find each other), so every path the
    # user typed is made absolute first: `--frames frames\\setup` must mean the folder where the user is.
    for key in ("calib", "frames", "tta_run", "out", "site", "log"):
        if getattr(args, key, None):
            setattr(args, key, os.path.abspath(getattr(args, key)))
    {"setup": cmd_setup, "screen": cmd_screen}[args.cmd](args)


if __name__ == "__main__":
    main()
