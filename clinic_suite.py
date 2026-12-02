"""
One command for the clinic set-up study: every label-free set-up method, on every open clinic,
at realistic disease rates (5-20% referable), then one summary table.

What it does, in order:
  1. Finds the open clinics under --datasets: the preprocessed folders, or the project's tar
     files next to them (deepdrid_512_enhanced_tight.tar, paraguay_..., sustech_...), which it
     unpacks once. It NEVER unpacks a tar with "SEALED" in its name: DeepDRiD's sealed part is
     for the final screener run only.
  2. Checks that each clinic was preprocessed exactly like the run's training photos
     (preprocess.json; external_test.check_recipe).
  3. Runs site_study.py once per clinic (methods M1-M8 + the graded yardstick REF; see its
     docstring), into --out/<clinic>. The EyePACS validation photos are scored ONCE and shared
     between clinics (--val-scores-cache), so the self-check runs on this machine's own scores.
     Each clinic resumes where it stopped (draws.csv) and a finished clinic is skipped.
  4. Writes --out/summary.csv (one row per clinic x method x set-up size x disease rate) and
     --out/summary.md (readable tables, plus "across clinics": the worst clinic per method,
     because a real clinic gets one draw at one site and the bad cases matter most).

Clinics (open, never trained on, never scored by exp15 before this study):
  deepdrid  DeepDRiD train + eval parts (Shanghai; 1,600 photos, 400 patients, 2 photos per eye)
  sustech   SUSTech-SYSU (Shenzhen; 1,219 photos; each photo its own patient)
  paraguay  Paraguay (Zeiss Visucam; 757 photos, only 191 not referable: set-up batches of 50)
More with --add NAME LABELS IMAGES N (e.g. a used set such as APTOS, REPORT ONLY per PREREG.md;
IDRiD is not rescored). LABELS needs columns image,level (patient optional).

Usage on the laptop (Windows, Command Prompt; GPU found automatically):
    python clinic_suite.py --run runs\\exp15 ^
        --val-images %USERPROFILE%\\retina-data\\processed_512_enhanced_tight ^
        --datasets %USERPROFILE%\\retina-data\\clinics --out runs\\clinics_exp15
    python clinic_suite.py ... --quick        (3 minute dry run into runs\\clinics_exp15_quick)
    python clinic_suite.py --summarize-only --out <folder with clinic subfolders>
"""

import argparse
import json
import os
import subprocess
import sys
import tarfile
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))

# name: (tar file, labels CSV and photo folder inside the unpacked tar, set-up batch size N)
CLINICS = {
    "deepdrid": ("deepdrid_512_enhanced_tight.tar", "deepdrid/deepdrid_labels.csv",
                 "deepdrid/processed_512_enhanced_tight", 200),
    "sustech": ("sustech_512_enhanced_tight.tar", "sustech/sustech_labels.csv",
                "sustech/processed_512_enhanced_tight", 200),
    "paraguay": ("paraguay_512_enhanced_tight.tar", "paraguay/paraguay_labels.csv",
                 "paraguay/processed_512_enhanced_tight", 50),
}

METHOD_ORDER = ["M0", "M1", "M2", "M3", "M4+0.00", "M4-0.05", "M4+0.05", "M5", "M6", "M7", "M8", "REF"]
METHOD_NAMES = {
    "M0": "nothing (EyePACS model and cutoff as shipped)",
    "M1": "AdaBN",
    "M2": "blended AdaBN (layer by layer)",
    "M3": "score reset (mean and spread)",
    "M4+0.00": "cutoff from the clinic's stated rate (exact)",
    "M4-0.05": "cutoff from a stated rate 5 points too low",
    "M4+0.05": "cutoff from a stated rate 5 points too high",
    "M5": "AdaBN (+ disease-rate estimate, reported)",
    "M6": "TENT (BatchNorm scale/shift, entropy), then frozen",
    "M7": "cutoff from the ESTIMATED rate, network untouched",
    "M8": "AdaBN + cutoff from the estimated rate",
    "REF": "graded reset (yardstick, NOT label-free)",
}


def unpack(datasets, tar_name, labels, images):
    """The clinic's folder under `datasets`, unpacking its tar there first if needed."""
    lab, img = os.path.join(datasets, labels), os.path.join(datasets, images)
    if os.path.exists(lab) and os.path.isdir(img):
        return lab, img
    tar_path = os.path.join(datasets, tar_name)
    if not os.path.exists(tar_path):
        return None
    if "SEALED" in tar_name.upper():
        raise SystemExit(f"Refusing to unpack {tar_name}: sealed photos are for the final screener run only.")
    print(f"Unpacking {tar_path} ...", flush=True)
    with tarfile.open(tar_path) as t:
        t.extractall(datasets, filter="data")        # "data": no absolute paths, no links out of the folder
    return lab, img


def find_clinics(args):
    found = []
    if args.datasets:
        for name, (tar_name, labels, images, n) in CLINICS.items():
            if args.clinics and name not in args.clinics:
                continue
            paths = unpack(args.datasets, tar_name, labels, images)
            if paths is None:
                print(f"  {name}: not found under {args.datasets} (neither {labels} nor {tar_name}); skipped")
                continue
            found.append({"name": name, "labels": paths[0], "images": paths[1], "n_setup": n, "report_only": False})
    for name, labels, images, n in args.add or []:
        if name in {c["name"] for c in found}:
            raise SystemExit(f"Two clinics called {name}.")
        found.append({"name": name, "labels": labels, "images": images, "n_setup": int(n), "report_only": True})
    if not found:
        raise SystemExit("No clinic found: give --datasets (folder with the tars or unpacked folders) or --add.")
    return found


def run_clinic(args, clinic, out, val_cache):
    if os.path.exists(os.path.join(out, "results.json")):
        print(f"  {clinic['name']}: finished earlier, kept ({out})")
        return
    cmd = [sys.executable, os.path.join(HERE, "site_study.py"), "--run", args.run,
           "--clinic-labels", clinic["labels"], "--clinic-images", clinic["images"], "--out", out,
           "--rates", *map(str, args.rates), "--n-setup", str(clinic["n_setup"]), "--draws", str(args.draws),
           "--seed", str(args.seed), "--batch", str(args.batch), "--device", args.device,
           "--tent-epochs", str(args.tent_epochs), "--tent-lr", str(args.tent_lr),
           "--tent-batch", str(args.tent_batch)]
    if args.methods:
        cmd += ["--methods", *args.methods]
    if args.val_images:
        cmd += ["--val-images", args.val_images, "--val-scores-cache", val_cache]
    print(f"\n=== {clinic['name']}: N = {clinic['n_setup']}, rates {', '.join(f'{r:.0%}' for r in args.rates)}, "
          f"{args.draws} draws ===", flush=True)
    code = subprocess.call(cmd)
    if code != 0:
        raise SystemExit(f"site_study.py stopped on {clinic['name']} (exit {code}); fix it and rerun the same "
                         "command: finished draws are kept.")


# ---------------------------------------------------------------- summary

def clinic_rows(name, folder, report_only):
    """One row per method x N x rate from a finished site_study folder (M0 repeated per cell)."""
    with open(os.path.join(folder, "results.json")) as f:
        res = json.load(f)
    draws = pd.read_csv(os.path.join(folder, "draws.csv"))
    rows = []
    for (method, n, rate), g in draws.groupby(["method", "n_setup", "rate"]):
        at_rate = rate * g["sens"] + (1 - rate) * (1 - g["spec"])
        row = {"clinic": name, "report_only": report_only, "method": method, "n_setup": int(n), "rate": float(rate),
               "draws": len(g)}
        for k, v in (("sens", g["sens"]), ("spec", g["spec"]), ("auc", g["auc"]), ("referred_at_rate", at_rate)):
            row[k + "_median"] = float(v.median())
            row[k + "_p05"], row[k + "_p95"] = (float(x) for x in np.percentile(v, [5, 95]))
        row["safe_draw_rate"] = float((g["sens"] >= 0.90).mean())       # share of draws keeping >= 90% sensitivity
        row["share_draws_sens_ge_85"] = float((g["sens"] >= 0.85).mean())
        if "est_error" in g and g["est_error"].notna().any():
            row["est_error_median"] = float(g["est_error"].median())
        if "tier_missed" in g:                                           # conformal tiers (amendment 3)
            for k in ("tier_missed", "tier_cleared", "tier_unsure", "tier_healthy_referred"):
                row[k + "_median"] = float(g[k].median())
            alpha = res.get("reference", {}).get("tier_alpha_sick", 0.05)
            row["tier_safe_draw_rate"] = float((g["tier_missed"] <= alpha).mean())
        rows.append(row)
        if method == "M1":                                               # M0: one number, no draws
            m0 = res["m0"]
            rows.append({"clinic": name, "report_only": report_only, "method": "M0", "n_setup": int(n),
                         "rate": float(rate), "draws": 0, "sens_median": m0["sens"], "spec_median": m0["spec"],
                         "auc_median": m0["auc"],
                         "referred_at_rate_median": rate * m0["sens"] + (1 - rate) * (1 - m0["spec"]),
                         "safe_draw_rate": float(m0["sens"] >= 0.90),
                         **({"tier_missed_median": m0["tier_missed"], "tier_cleared_median": m0["tier_cleared"],
                             "tier_unsure_median": m0["tier_unsure"],
                             "tier_healthy_referred_median": m0["tier_healthy_referred"],
                             "tier_safe_draw_rate": float(m0["tier_missed"] <= res.get("reference", {}).get(
                                 "tier_alpha_sick", 0.05))} if "tier_missed" in m0 else {})})
    return rows


def pct(x):
    return "" if x is None or pd.isna(x) else f"{100 * x:.0f}"


def markdown(summary, settings):
    order = {m: i for i, m in enumerate(METHOD_ORDER)}
    lines = ["# Clinic set-up study: summary", "",
             f"Run: `{settings.get('run')}`. Each cell: median sensitivity / specificity (%) over the draws at the "
             "EyePACS cutoff (or the method's own cutoff), then [share of draws with sensitivity >= 90%]. "
             "Sensitivity and specificity do not depend on the scored half's own disease rate; "
             "'refers' = what a clinic at that rate would send on (rate x sens + (1 - rate) x (1 - spec)).", ""]
    rates = sorted(summary["rate"].unique())
    for clinic, g in summary.groupby("clinic", sort=False):
        tag = " (REPORT ONLY: a used set)" if g["report_only"].iloc[0] else ""
        lines += [f"## {clinic}{tag}, set-up batch N = {int(g['n_setup'].iloc[0])}", "",
                  "| Method | " + " | ".join(f"{r:.0%} sick: sens/spec [safe] refers" for r in rates) + " |",
                  "|---|" + "---|" * len(rates)]
        for method in sorted(g["method"].unique(), key=lambda m: order.get(m, 99)):
            cells = []
            for r in rates:
                c = g[(g["method"] == method) & (g["rate"] == r)]
                if not len(c):
                    cells.append("")
                    continue
                c = c.iloc[0]
                cells.append(f"{pct(c['sens_median'])}/{pct(c['spec_median'])} [{pct(c['safe_draw_rate'])}%] "
                             f"{pct(c['referred_at_rate_median'])}%")
            lines.append(f"| {method} {METHOD_NAMES.get(method, '')} | " + " | ".join(cells) + " |")
        lines.append("")
        if "tier_missed_median" in g and g["tier_missed_median"].notna().any():
            lines += ["Three answers (conformal tiers, amendment 3): sick photos told clear / all photos cleared / "
                      "all photos unsure (%), then [share of draws keeping 'sick told clear' <= alpha].", "",
                      "| Method | " + " | ".join(f"{r:.0%} sick: missed / cleared / unsure [kept]" for r in rates) + " |",
                      "|---|" + "---|" * len(rates)]
            for method in sorted(g["method"].unique(), key=lambda m: order.get(m, 99)):
                cells = []
                for r in rates:
                    c = g[(g["method"] == method) & (g["rate"] == r)]
                    if not len(c) or pd.isna(c.iloc[0].get("tier_missed_median")):
                        cells.append("")
                        continue
                    c = c.iloc[0]
                    cells.append(f"{pct(c['tier_missed_median'])} / {pct(c['tier_cleared_median'])} / "
                                 f"{pct(c['tier_unsure_median'])} [{pct(c['tier_safe_draw_rate'])}%]")
                lines.append(f"| {method} {METHOD_NAMES.get(method, '')} | " + " | ".join(cells) + " |")
            lines.append("")
    fresh = summary[~summary["report_only"]]
    n_fresh = fresh["clinic"].nunique()
    common = [r for r in rates if fresh[fresh["rate"] == r]["clinic"].nunique() == n_fresh]
    if n_fresh > 1 and common:
        rates = common                                       # only rates every open clinic was run at
        lines += [f"## Across the {n_fresh} open clinics (worst clinic per method)", "",
                  "Lowest median sensitivity, lowest share of safe draws, and the mean of the clinics' median "
                  "specificities.", "",
                  "| Method | " + " | ".join(f"{r:.0%}: worst sens / worst safe / mean spec" for r in rates) + " |",
                  "|---|" + "---|" * len(rates)]
        for method in sorted(fresh["method"].unique(), key=lambda m: order.get(m, 99)):
            cells = []
            for r in rates:
                c = fresh[(fresh["method"] == method) & (fresh["rate"] == r)]
                cells.append("" if not len(c) else f"{pct(c['sens_median'].min())} / {pct(c['safe_draw_rate'].min())}% "
                             f"/ {pct(c['spec_median'].mean())}")
            lines.append(f"| {method} {METHOD_NAMES.get(method, '')} | " + " | ".join(cells) + " |")
        lines.append("")
    est = summary.dropna(subset=["est_error_median"]) if "est_error_median" in summary else summary.iloc[:0]
    est = est[est["method"] == "M7"] if (est["method"] == "M7").any() else est
    if len(est):
        lines += ["Disease-rate estimate (EM from the unadapted scores), median error in points: "
                  + "; ".join(f"{c} at {r:.0%}: {100 * e:+.1f}" for c, r, e in
                              zip(est["clinic"], est["rate"], est["est_error_median"])), ""]
    return "\n".join(lines)


def summarize(out, clinics=None):
    if clinics is None:                                    # --summarize-only: every finished subfolder
        clinics = [{"name": d, "report_only": False} for d in sorted(os.listdir(out))
                   if os.path.exists(os.path.join(out, d, "results.json"))]
    rows, settings, old = [], {}, []
    for c in clinics:
        folder = os.path.join(out, c["name"])
        if not os.path.exists(os.path.join(folder, "results.json")):
            continue
        rows += clinic_rows(c["name"], folder, c["report_only"])
        with open(os.path.join(folder, "settings.json")) as f:
            settings = json.load(f)
        if "tent_epochs" not in settings:
            old.append(c["name"])
    if not rows:
        raise SystemExit(f"No finished clinic under {out}.")
    summary = pd.DataFrame(rows)
    summary.to_csv(os.path.join(out, "summary.csv"), index=False)
    text = markdown(summary, settings)
    if old:
        text += ("\n\nNOTE: " + ", ".join(old) + " ran with site_study.py from before 2026-12-01: its M2 blended "
                 "all layers at once and its M5 estimate used post-AdaBN scores (both fixed since, PREREG "
                 "amendment 2). Read those two rows as the old methods.")
    with open(os.path.join(out, "summary.md"), "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print("\n" + text)
    print(f"\nWrote {out}/summary.csv and summary.md")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--run", help="finished training run (best.pt + val_predictions.csv), e.g. runs\\exp15")
    p.add_argument("--val-images", help="the run's EyePACS photo folder (self-check on this machine's scores); "
                                        "without it the reference comes from val_predictions.csv")
    p.add_argument("--datasets", help="folder holding the clinic tars or their unpacked folders")
    p.add_argument("--clinics", nargs="+", choices=list(CLINICS), help="only these open clinics (default: all found)")
    p.add_argument("--add", nargs=4, action="append", metavar=("NAME", "LABELS", "IMAGES", "N"),
                   help="another clinic (report only), repeatable")
    p.add_argument("--out", required=True)
    p.add_argument("--rates", type=float, nargs="+", default=[0.05, 0.10, 0.20])
    p.add_argument("--draws", type=int, default=20)
    p.add_argument("--methods", nargs="+", help="default: all of site_study.py's methods")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--batch", type=int, default=32)
    p.add_argument("--tent-epochs", type=int, default=1)
    p.add_argument("--tent-lr", type=float, default=1e-3)
    p.add_argument("--tent-batch", type=int, default=16)
    p.add_argument("--device", default="auto")
    p.add_argument("--quick", action="store_true",
                   help="dry run: 2 draws at 5%% and 20%% into <out>_quick, to see it work before the real run")
    p.add_argument("--summarize-only", action="store_true", help="only rebuild summary.csv/.md from --out")
    args = p.parse_args()

    if args.summarize_only:
        summarize(args.out)
        return
    if not args.run:
        raise SystemExit("--run is required.")
    if args.quick:
        args.out = args.out.rstrip("/\\") + "_quick"
        args.draws, args.rates = 2, [0.05, 0.20]
    from external_test import check_recipe                 # imported here: --summarize-only needs no torch
    clinics = find_clinics(args)
    for c in clinics:
        check_recipe(args.run, c["images"])
    os.makedirs(args.out, exist_ok=True)
    print(f"Clinics: " + ", ".join(f"{c['name']} (N = {c['n_setup']}{', report only' if c['report_only'] else ''})"
                                   for c in clinics))
    val_cache = os.path.join(args.out, "val_plain_scores.csv")
    t0 = time.time()
    for c in clinics:
        run_clinic(args, c, os.path.join(args.out, c["name"]), val_cache)
    print(f"\nAll clinics done in {(time.time() - t0) / 60:.1f} min.")
    summarize(args.out, clinics)


if __name__ == "__main__":
    main()
