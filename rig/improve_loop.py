"""
The retrain loop's bookkeeping and gates (device arm, plan phase 3; SEPARATE from the DR paper and PREREG.md).
MODEL EYE ONLY: prints on the bench rig. Nothing here trains a model or changes the device.

"Self-improving" means a champion and a challenger. The device runs a frozen CHAMPION bundle. New and corrected
photos train a CHALLENGER offline (rig_finetune.py, later the teacher-student run). The challenger replaces the
champion only if it passes gates that were fixed before it was trained, and a person signs. This file is the part
that keeps that honest:

  1. intake    Every new person (on the bench: every print) gets ONE split, for good, the first time one of their
               photos is seen: train 70%, gate 15%, sealed 15%, from a hash of the id (not from anything about the
               photo, and not changeable later). So a photo that was used to judge a model can never slip into
               training afterwards. A whole batch can be assigned instead (`--assign gate --reason ...`): the first
               print sheets are EyePACS VALIDATION eyes, which must never train a model.
  2. correct   The true grade (0-4) of a print, who entered it and when. Append-only: a changed grade is a new row,
               the old one stays.
  3. pick      Which prints to grade next. Train split: the ones the champion found hard (unsure, the 8 views
               disagree, an unfamiliar photo, nearest the cutoff) PLUS a random share picked by hash, so that there
               is always an unbiased sample. Gate and sealed splits: all of them, never picked by difficulty (their
               job is an honest accuracy number). The list for the grader (to_label.csv) does not show the model's
               answer.
  4. export    The graded TRAIN-split prints as a labels file for a fine-tune. Gate and sealed prints never leave
               through this door.
  5. challenge Champion and challenger answered the same frames (rig/pi_screen.py screen, each with its own site).
               Only GATE-split prints with a grade count. Seven gates, all must pass:
                 clean      not worse on normal photos: paired AUC difference on EyePACS validation, 95% range
                            above -0.007 (the project's noise floor)
                 gain       better where it was meant to be: paired AUC difference on the gate prints, 95% range
                            above 0 (resampling people, not photos)
                 safety     referable prints told "clear": at most 5%
                 fair gate  "retake" must not fall on referable prints more than with the champion
                 pi path    the challenger bundle's own check passed (Pi path = PyTorch tools)
                 speed      at most 2 s per photo on the Pi (the number comes from a bench run ON the Pi)
                 code       selftest.py passed
               A gate that was not checked is not passed. The verdict is written once; the same challenger is never
               judged twice on the same gate set (no second tries until it passes).
  6. promote   Records a person's sign-off for a challenger whose verdict was "eligible". It copies nothing: the
               device never changes itself. Copy the bundle to the Pi by hand and keep the old one for rollback.
  7. sealed    The sealed prints are scored ONCE per promoted champion, as a report. They never decide anything.

Files, all in the ledger's folder: ledger.csv, corrections.csv, challenges.csv, promotions.csv, sealed_reports.csv.

    python rig/improve_loop.py intake --ledger loop/ledger.csv --answers results/session1/answers.csv
    python rig/improve_loop.py correct --ledger loop/ledger.csv --grades prints/batch1/scored_grades.csv --by andrew
    python rig/improve_loop.py pick --ledger loop/ledger.csv --answers sites/rig_site1/rig_log.csv --out loop/pick1
    python rig/improve_loop.py export --ledger loop/ledger.csv --out loop/train_labels.csv
    python rig/improve_loop.py challenge --ledger loop/ledger.csv --champion results/champ/answers.csv
        --challenger results/chall/answers.csv --champion-bundle bundles/rig1 --challenger-bundle bundles/rig2
        --clean-champion runs/rig1 --clean-challenger runs/rig2 --pi-seconds 1.8 --selftest-log selftest.log
        --out loop/challenge_rig2
    python rig/improve_loop.py promote --ledger loop/ledger.csv --challenge loop/challenge_rig2 --signed-by andrew
    python rig/improve_loop.py sealed --ledger loop/ledger.csv --answers results/sealed/answers.csv
        --bundle bundles/rig2 --out loop/sealed_rig2
    python rig/improve_loop.py check        (CPU checks on made-up answers; also run by selftest.py)

intake, correct, pick, export and promote need only Python's own modules (they run on the Pi). challenge, sealed
and check use analyze.py's AUC and patient bootstrap (pandas, scikit-learn: laptop or cloud).
"""
import argparse
import csv
import datetime
import hashlib
import json
import os
import sys

SPLITS = (("train", 0.70), ("gate", 0.15), ("sealed", 0.15))
SALT = "aetheris-ledger-1"            # never change: it decides every print's split
RANDOM_SALT = "aetheris-random-pick-1"
REFERABLE_FROM = 2                    # grade >= 2 = referable, as everywhere in the project
NOISE_FLOOR = 0.007                   # the "clean" gate: the paired AUC range must stay above -NOISE_FLOOR
MAX_SICK_CLEAR = 0.05                 # the "safety" gate
MAX_PI_SECONDS = 2.0                  # the "speed" gate
LEDGER_COLS = ["person", "split", "how", "reason", "first_seen_in", "added"]
CORRECTION_COLS = ["print_id", "person", "level", "by", "when", "note"]
GATES = ["clean", "gain", "safety", "fair_gate", "pi_path", "speed", "code"]


def unit_hash(salt, text):
    """A number in [0, 1) that depends only on the text: the same print always gets the same number."""
    return int(hashlib.sha256(f"{salt}:{text}".encode()).hexdigest()[:12], 16) / 16 ** 12


def split_of(person):
    u, edge = unit_hash(SALT, person), 0.0
    for name, share in SPLITS:
        edge += share
        if u < edge:
            return name
    return SPLITS[-1][0]


def person_of(row):
    """The person a row of answers.csv / rig_log.csv belongs to: its `person` column (both eyes of one person
    share it), else the print id."""
    return row.get("person") or row.get("print_id") or row["frame"]


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, cols, rows):
    """Write to a new file, then swap it in: an interrupted write cannot leave half a ledger."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".part", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(path + ".part", path)


def beside(ledger, name):
    return os.path.join(os.path.dirname(os.path.abspath(ledger)), name)


def read_ledger(path):
    return {r["person"]: r for r in read_csv(path)}


def latest_grades(ledger):
    """print id -> its newest grade (corrections.csv is append-only; the last row of a print is the one in force)."""
    grades = {}
    for r in read_csv(beside(ledger, "corrections.csv")):
        grades[r["print_id"]] = int(r["level"])
    return grades


def read_answers(paths):
    rows = []
    for p in paths:
        if not os.path.exists(p):
            raise SystemExit(f"{p} not found.")
        rows += read_csv(p)
    return rows


# ---------------------------------------------------------------- intake, correct, pick, export

def intake(ledger_path, answer_paths, assign=None, reason="", log=print):
    if assign and not reason:
        raise SystemExit("--assign needs --reason (why this batch may not be split by the hash).")
    ledger = read_ledger(ledger_path)
    people = {}
    for p in answer_paths:
        for r in read_answers([p]):
            people.setdefault(person_of(r), p)
    moved = sorted(p for p in people if p in ledger and assign and ledger[p]["split"] != assign)
    if moved:
        raise SystemExit(f"{len(moved)} people already have another split (first: {moved[0]} is "
                         f"{ledger[moved[0]]['split']}). A split is for good; nothing was changed.")
    new = [p for p in sorted(people) if p not in ledger]
    for p in new:
        ledger[p] = {"person": p, "split": assign or split_of(p), "how": "assigned" if assign else "hash",
                     "reason": reason, "first_seen_in": people[p], "added": now()}
    write_csv(ledger_path, LEDGER_COLS, ledger.values())
    counts = {s: sum(r["split"] == s for r in ledger.values()) for s, _ in SPLITS}
    log(f"{len(new)} new people ({len(people) - len(new)} already known). Ledger: "
        + ", ".join(f"{s} {n}" for s, n in counts.items()) + f"  ({ledger_path})")
    return new


def correct(ledger_path, entries, by, note="", log=print):
    """entries: [(print id, level)]. Appends to corrections.csv; refuses a print nobody took in, and a bad grade."""
    if not by:
        raise SystemExit("--by is needed: who entered these grades.")
    ledger = read_ledger(ledger_path)
    path = beside(ledger_path, "corrections.csv")
    rows, bad = read_csv(path), []
    add = []
    for pid, level in entries:
        person = person_from_print(pid)
        try:
            level = int(level)
        except (TypeError, ValueError):
            level = -1
        if person not in ledger or not 0 <= level <= 4:
            bad.append(f"{pid} ({'not in the ledger: intake first' if person not in ledger else 'grade must be 0-4'})")
            continue
        add.append({"print_id": pid, "person": person, "level": level, "by": by, "when": now(), "note": note})
    if bad:
        raise SystemExit(f"{len(bad)} entries refused, nothing written: " + "; ".join(bad[:5]))
    write_csv(path, CORRECTION_COLS, rows + add)
    log(f"{len(add)} grades recorded by {by} ({path}).")


def person_from_print(pid):
    """'21_left' and '21_right' are one person ('21'); 'S017' is its own person. Same rule as pi_screen.person_eye,
    written here again so that this file runs without numpy on any computer."""
    low = pid.lower()
    for ending in ("_left", "_right", "-l", "-r"):
        if low.endswith(ending) and len(pid) > len(ending):
            return pid[:-len(ending)]
    return pid


def hard_reason(row):
    """Why the champion found this photo hard, or ''. In the order they are picked."""
    if row.get("answer") == "unsure_refer":
        return "unsure"
    same = row.get("views_same_side", "")
    if "/" in same and same.split("/")[0] != same.split("/")[1]:
        return "views disagree"
    if row.get("answer") == "retake" and row.get("unfamiliar") == "True":
        return "unfamiliar photo"
    return ""


def pick(ledger_path, answer_paths, out_dir, random_share=0.10, near=0, cutoff=None, log=print):
    """Writes <out>/to_label.csv (print ids only: the grader does not see the model's answer) and
    <out>/to_label_why.csv (split and reason). Returns the why-rows."""
    ledger, graded = read_ledger(ledger_path), latest_grades(ledger_path)
    last = {}
    for r in read_answers(answer_paths):                       # the newest row of each print
        last[r["print_id"]] = r
    why, rest = [], []
    for pid, r in sorted(last.items()):
        person = person_of(r)
        if pid in graded:
            continue
        if person not in ledger:
            raise SystemExit(f"{pid} is not in the ledger: run intake on its session first.")
        split = ledger[person]["split"]
        if split != "train":
            reason = f"{split} set: all are graded"
        elif hard_reason(r):
            reason = hard_reason(r)
        elif unit_hash(RANDOM_SALT, person) < random_share:
            reason = "random sample"
        else:
            rest.append(r)
            continue
        why.append({"print_id": pid, "person": person, "split": split, "reason": reason})
    if near and cutoff is not None:                            # fill up with the prints nearest the cutoff
        rest.sort(key=lambda r: abs(float(r["score"]) - cutoff))
        why += [{"print_id": r["print_id"], "person": person_of(r), "split": "train", "reason": "near the cutoff"}
                for r in rest[:near]]
    os.makedirs(out_dir, exist_ok=True)
    write_csv(os.path.join(out_dir, "to_label.csv"), ["print_id"], sorted(why, key=lambda w: w["print_id"]))
    write_csv(os.path.join(out_dir, "to_label_why.csv"), ["print_id", "person", "split", "reason"], why)
    by_reason = {}
    for w in why:
        by_reason[w["reason"]] = by_reason.get(w["reason"], 0) + 1
    log(f"{len(why)} of {len(last) - sum(p in graded for p in last)} ungraded prints to grade: "
        + ", ".join(f"{k} {v}" for k, v in sorted(by_reason.items())) + f"  ({out_dir}/to_label.csv)")
    return why


def export(ledger_path, out_path, log=print):
    ledger, rows = read_ledger(ledger_path), []
    for pid, level in sorted(latest_grades(ledger_path).items()):
        person = person_from_print(pid)
        if ledger[person]["split"] == "train":
            rows.append({"image": pid, "person": person, "level": level})
    write_csv(out_path, ["image", "person", "level"], rows)
    log(f"{len(rows)} graded TRAIN-split prints written to {out_path} (gate and sealed prints are never exported).")
    return rows


# ---------------------------------------------------------------- the gates

def bundle_info(folder):
    """What identifies a bundle: the network file AND the choices that turn its score into an answer (views, score
    scale, cutoff, tiers). Two bundles of the same network with 1 and 8 views are two different systems."""
    with open(os.path.join(folder, "bundle.json")) as f:
        b = json.load(f)
    what = {k: b.get(k) for k in ("model_sha256", "views", "scale", "cutoff", "tiers")}
    return {"folder": os.path.abspath(folder), "model_sha256": b["model_sha256"], "views": b.get("views"),
            "id": hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()[:16],
            "check_passed": bool(b.get("check", {}).get("passed", False))}


def graded_rows(ledger_path, answers, split):
    """Rows of an answers file whose person is in `split` and whose print has a grade; plus what was left out."""
    ledger, grades = read_ledger(ledger_path), latest_grades(ledger_path)
    keep, left = [], {"other split": 0, "no grade": 0, "not in the ledger": 0}
    for r in answers:
        person = person_of(r)
        if person not in ledger:
            left["not in the ledger"] += 1
        elif ledger[person]["split"] != split:
            left["other split"] += 1
        elif r["print_id"] not in grades:
            left["no grade"] += 1
        else:
            keep.append({**r, "person": person, "level": grades[r["print_id"]],
                         "sick": grades[r["print_id"]] >= REFERABLE_FROM})
    return keep, left


def rates(rows):
    """Share of referable prints told clear, and the retake rates of referable and not-referable prints."""
    sick = [r for r in rows if r["sick"]]
    well = [r for r in rows if not r["sick"]]
    share = lambda part, answer: sum(r["answer"] == answer for r in part) / max(len(part), 1)      # noqa: E731
    return {"n_sick": len(sick), "n_not": len(well), "sick_told_clear": share(sick, "clear"),
            "retake_sick": share(sick, "retake"), "retake_not": share(well, "retake"),
            "not_cleared": share(well, "clear")}


def paired_auc(sick, a, b, people, n_boot, seed):
    """AUC of a and b on the same photos and the difference b - a with its 95% range (people resampled)."""
    import numpy as np

    from analyze import auc, bootstrap_weights
    sick, a, b = np.asarray(sick, dtype=bool), np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    diffs = []
    for w in bootstrap_weights(np.asarray(people), n_boot, seed):
        if (w * sick).sum() == 0 or (w * ~sick).sum() == 0:          # a resample with one class only: no AUC
            continue
        diffs.append(auc(sick, b, w) - auc(sick, a, w))
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return {"auc_a": auc(sick, a), "auc_b": auc(sick, b), "diff": auc(sick, b) - auc(sick, a),
            "low": float(lo), "high": float(hi)}


def clean_gate(run_a, run_b, n_boot, seed):
    """EyePACS validation, champion's run vs challenger's run (their val_predictions.csv): paired AUC difference."""
    from analyze import load_aligned
    t = load_aligned([run_a, run_b], "val")
    return {**paired_auc(t["sick"], t["score_0"], t["score_1"], t["patient"], n_boot, seed), "eyes": len(t)}


def challenge(args, log=print):
    if os.path.exists(os.path.join(args.out, "challenge.json")):
        raise SystemExit(f"{args.out} already holds a verdict; a challenger is judged once.")
    champ, chall = bundle_info(args.champion_bundle), bundle_info(args.challenger_bundle)
    history_path = beside(args.ledger, "challenges.csv")
    history = read_csv(history_path)
    if any(h["challenger"] == chall["id"] for h in history):
        raise SystemExit("This challenger was already judged on this ledger's gate prints (challenges.csv). "
                         "A failed challenger is dropped, not tried again.")
    a_rows, left = graded_rows(args.ledger, read_answers([args.champion]), "gate")
    b_rows, _ = graded_rows(args.ledger, read_answers([args.challenger]), "gate")
    a_by, b_by = {r["frame"]: r for r in a_rows}, {r["frame"]: r for r in b_rows}
    if set(a_by) != set(b_by):
        raise SystemExit(f"Champion and challenger did not answer the same gate frames ({len(a_by)} vs {len(b_by)}, "
                         f"{len(set(a_by) & set(b_by))} shared): screen the same session folder with both.")
    frames = sorted(a_by)
    if not frames:
        raise SystemExit("No graded gate-split print in these answers: intake and correct first.")
    gates, ra, rb = {}, rates(a_rows), rates(b_rows)

    def gate(name, status, text):
        gates[name] = {"status": status, "text": text}

    # clean: not worse on normal photos
    if args.clean_champion and args.clean_challenger:
        c = clean_gate(args.clean_champion, args.clean_challenger, args.n_boot, args.seed)
        gate("clean", "pass" if c["low"] > -NOISE_FLOOR else "fail",
             f"EyePACS validation ({c['eyes']:,} eyes): AUC {c['auc_a']:.4f} -> {c['auc_b']:.4f}, difference "
             f"{c['diff']:+.4f} [{c['low']:+.4f}, {c['high']:+.4f}]; needs the range above {-NOISE_FLOOR}")
    else:
        c = None
        gate("clean", "not checked", "no --clean-champion / --clean-challenger runs given")
    # gain: better on the gate prints both could read
    both = [f for f in frames if a_by[f]["answer"] != "retake" and b_by[f]["answer"] != "retake"]
    sick = [a_by[f]["sick"] for f in both]
    if len(set(sick)) == 2:
        g = paired_auc(sick, [float(a_by[f]["score"]) for f in both], [float(b_by[f]["score"]) for f in both],
                       [a_by[f]["person"] for f in both], args.n_boot, args.seed)
        gate("gain", "pass" if g["low"] > 0 else "fail",
             f"gate prints both could read ({len(both)} photos, {sum(sick)} referable): AUC {g['auc_a']:.4f} -> "
             f"{g['auc_b']:.4f}, difference {g['diff']:+.4f} [{g['low']:+.4f}, {g['high']:+.4f}]; needs the range "
             f"above 0")
    else:
        g = None
        gate("gain", "fail", f"the {len(both)} gate photos both could read hold only one class: no AUC")
    gate("safety", "pass" if rb["sick_told_clear"] <= MAX_SICK_CLEAR else "fail",
         f"referable gate prints told clear: {rb['sick_told_clear']:.1%} of {rb['n_sick']} "
         f"(champion {ra['sick_told_clear']:.1%}); at most {MAX_SICK_CLEAR:.0%}")
    gap_a, gap_b = ra["retake_sick"] - ra["retake_not"], rb["retake_sick"] - rb["retake_not"]
    gate("fair_gate", "pass" if gap_b <= max(gap_a, 0.0) + 1e-9 else "fail",
         f"retake, referable minus not referable: {gap_b:+.1%} (champion {gap_a:+.1%}); must not be wider than the "
         f"champion's")
    gate("pi_path", "pass" if chall["check_passed"] else "fail",
         "the challenger bundle's own check (Pi path = PyTorch tools) "
         + ("passed" if chall["check_passed"] else "is missing or failed"))
    if args.pi_seconds is None:
        gate("speed", "not checked", "no --pi-seconds (median seconds per photo from a bench run ON the Pi)")
    else:
        gate("speed", "pass" if args.pi_seconds <= MAX_PI_SECONDS else "fail",
             f"{args.pi_seconds:.2f} s per photo on the Pi; at most {MAX_PI_SECONDS:.0f} s")
    if args.selftest_log and os.path.exists(args.selftest_log):
        with open(args.selftest_log) as f:
            ok = "All checks passed." in f.read()
        gate("code", "pass" if ok else "fail", f"selftest log {'says' if ok else 'does not say'} 'All checks passed.'")
    else:
        gate("code", "not checked", "no --selftest-log")
    failed = [n for n in GATES if gates[n]["status"] != "pass"]
    verdict = "eligible" if not failed else "not promoted"
    result = {"verdict": verdict, "not_passed": failed, "gates": gates, "champion": champ, "challenger": chall,
              "gate_photos": len(frames), "gate_people": len({a_by[f]["person"] for f in frames}),
              "left_out": left, "champion_rates": ra, "challenger_rates": rb, "clean": c, "gain": g,
              "challengers_judged_before": len(history), "when": now(),
              "note": "bench rig, prints in a model eye; a verdict about a bundle, never about a person's eye"}
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "challenge.json"), "w") as f:
        json.dump(result, f, indent=2)
    lines = [f"# Challenge: {os.path.basename(chall['folder'])} against {os.path.basename(champ['folder'])}", "",
             f"Verdict: **{verdict.upper()}**" + (f" (not passed: {', '.join(failed)})" if failed else ""), "",
             f"{len(frames)} graded gate photos of {result['gate_people']} people; this gate set has judged "
             f"{len(history)} challenger(s) before.", "", "| Gate | Result | What was measured |", "|---|---|---|"]
    lines += [f"| {n} | {gates[n]['status']} | {gates[n]['text']} |" for n in GATES]
    with open(os.path.join(args.out, "challenge.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    write_csv(history_path, ["when", "champion", "challenger", "verdict", "not_passed", "gate_photos", "report"],
              history + [{"when": result["when"], "champion": champ["id"], "challenger": chall["id"],
                          "verdict": verdict,
                          "not_passed": " ".join(failed), "gate_photos": len(frames),
                          "report": os.path.abspath(args.out)}])
    log("\n".join(lines[2:]))
    return result


def promote(ledger_path, challenge_dir, signed_by, log=print):
    if not signed_by:
        raise SystemExit("--signed-by is needed: a person approves a promotion, never the tool.")
    with open(os.path.join(challenge_dir, "challenge.json")) as f:
        c = json.load(f)
    if c["verdict"] != "eligible":
        raise SystemExit(f"This challenger was not eligible (not passed: {', '.join(c['not_passed'])}).")
    path = beside(ledger_path, "promotions.csv")
    rows = read_csv(path)
    if any(r["bundle_id"] == c["challenger"]["id"] for r in rows):
        raise SystemExit("This bundle is already recorded as promoted.")
    write_csv(path, ["when", "bundle_id", "bundle", "replaces", "signed_by", "challenge"],
              rows + [{"when": now(), "bundle_id": c["challenger"]["id"],
                       "bundle": c["challenger"]["folder"], "replaces": c["champion"]["id"],
                       "signed_by": signed_by, "challenge": os.path.abspath(challenge_dir)}])
    log(f"Recorded: {c['challenger']['folder']} is the champion, signed by {signed_by}. Nothing was copied: put "
        f"the bundle on the Pi yourself, run pi_screen.py setup for it, and keep the old bundle for rollback.")


def sealed(args, log=print):
    """The sealed prints, once per bundle, as a report. Decides nothing."""
    info = bundle_info(args.bundle)
    path = beside(args.ledger, "sealed_reports.csv")
    done = read_csv(path)
    if any(r["bundle_id"] == info["id"] for r in done):
        raise SystemExit("This bundle's sealed report exists already: the sealed prints are scored once per bundle.")
    rows, left = graded_rows(args.ledger, read_answers([args.answers]), "sealed")
    if not rows:
        raise SystemExit("No graded sealed-split print in these answers.")
    r = rates(rows)
    out = {"bundle": info, "photos": len(rows), "people": len({x["person"] for x in rows}), "left_out": left,
           "rates": r, "when": now()}
    read = [x for x in rows if x["answer"] != "retake"]
    if len({x["sick"] for x in read}) == 2:
        from analyze import auc
        out["auc"] = auc([x["sick"] for x in read], [float(x["score"]) for x in read])
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "sealed_report.json"), "w") as f:
        json.dump(out, f, indent=2)
    write_csv(path, ["when", "bundle_id", "photos", "report"],
              done + [{"when": out["when"], "bundle_id": info["id"], "photos": len(rows),
                       "report": os.path.abspath(args.out)}])
    log(f"Sealed report ({len(rows)} photos, {r['n_sick']} referable): "
        + (f"AUC {out['auc']:.3f}, " if "auc" in out else "")
        + f"referable told clear {r['sick_told_clear']:.1%}, not referable cleared {r['not_cleared']:.1%}, retake "
          f"{r['retake_sick']:.1%} / {r['retake_not']:.1%} (referable / not). Report only: it decides nothing.")
    return out


# ---------------------------------------------------------------- CPU checks

def checks():
    """Made-up answers of a champion and three challengers. Returns [(name, ok)]."""
    import contextlib
    import io
    import random
    import tempfile
    out = []

    def check(name, ok):
        out.append((name, bool(ok)))

    def refused(fn):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                fn()
        except SystemExit:
            return True
        return False

    quiet = lambda *a, **k: None                                # noqa: E731
    rng = random.Random(0)
    with tempfile.TemporaryDirectory() as tmp:
        ledger = os.path.join(tmp, "loop", "ledger.csv")
        cols = ["frame", "print_id", "answer", "score", "unfamiliar", "views_same_side", "person"]

        def answers(name, ids, skill, clear_sick=0.0, seed=0):
            """A pretend session: `skill` = how far apart referable and other prints score."""
            r = random.Random(seed)
            rows = []
            for i, level in ids:
                score = (skill if level >= 2 else -skill) + r.gauss(0, 1)
                answer = "refer" if score > 0.5 else "clear" if score < -0.5 else "unsure_refer"
                if level >= 2 and r.random() < clear_sick:
                    answer = "clear"
                rows.append({"frame": f"{i}_1", "print_id": i, "answer": answer, "score": f"{score:.4f}",
                             "unfamiliar": "False", "views_same_side": "8/8", "person": person_from_print(i)})
            path = os.path.join(tmp, name + ".csv")
            write_csv(path, cols, rows)
            return path

        def bundle(name, passed=True):
            os.makedirs(os.path.join(tmp, name))
            with open(os.path.join(tmp, name, "bundle.json"), "w") as f:
                json.dump({"model_sha256": hashlib.sha256(name.encode()).hexdigest(), "check": {"passed": passed}}, f)
            return os.path.join(tmp, name)

        # 1. splits: fixed by the hash, about 70 / 15 / 15, both eyes of a person together
        people = [f"P{i:04d}" for i in range(2000)]
        shares = [sum(split_of(p) == s for p in people) / len(people) for s, _ in SPLITS]
        check("a split depends only on the id: the same every time, about 70 / 15 / 15",
              split_of("P0001") == split_of("P0001") and all(abs(a - b) < 0.03 for a, (_, b) in zip(shares, SPLITS)))
        ids = [(f"{p}_{side}", rng.choice([0, 0, 0, 1, 2, 3])) for p in people[:300] for side in ("left", "right")]
        first = answers("session1", ids, 1.0)
        new = intake(ledger, [first], log=quiet)
        led = read_ledger(ledger)
        check("intake: both eyes of a person are one ledger row; a second intake adds nobody and moves nobody",
              len(new) == 300 and len(led) == 300 and intake(ledger, [first], log=quiet) == []
              and read_ledger(ledger) == led)
        # 2. an assigned batch, and no way back
        gate_ids = [(f"V{i:03d}", 2 if i % 3 == 0 else 0) for i in range(240)]
        champ = answers("champion", gate_ids, 1.0, seed=1)
        intake(ledger, [champ], assign="gate", reason="EyePACS validation eyes", log=quiet)
        check("intake --assign puts a whole batch in the gate set; moving people later is refused",
              all(read_ledger(ledger)[f"V{i:03d}"]["split"] == "gate" for i in range(240))
              and refused(lambda: intake(ledger, [first], assign="gate", reason="x"))
              and refused(lambda: intake(ledger, [champ], assign="train")))
        # 3. corrections
        correct(ledger, gate_ids + ids[:400], by="tester", log=quiet)
        correct(ledger, [("V000", 0)], by="tester", note="second look", log=quiet)
        check("corrections are append-only and the newest grade counts; unknown prints and bad grades are refused",
              latest_grades(ledger)["V000"] == 0 and len(read_csv(beside(ledger, "corrections.csv"))) == 641
              and refused(lambda: correct(ledger, [("nobody", 2)], by="t"))
              and refused(lambda: correct(ledger, [("V001", 7)], by="t")))
        correct(ledger, [("V000", 2)], by="tester", log=quiet)                # back to its true grade
        # 4. pick: hard and random in the train split, everything in gate / sealed, the grader's list is blind
        why = pick(ledger, [first], os.path.join(tmp, "pick"), near=5, cutoff=0.0, log=quiet)
        by_print = {r["print_id"]: r for r in read_csv(first)}
        train_why = [w for w in why if w["split"] == "train"]
        n_rest = {s: sum(led[person_from_print(i)]["split"] == s for i, _ in ids[400:]) for s, _ in SPLITS}
        with open(os.path.join(tmp, "pick", "to_label.csv")) as f:
            blind = f.readline().strip() == "print_id"
        check("pick: every ungraded gate and sealed print, hard and random ones of the train split, a blind list",
              sum(w["split"] == "gate" for w in why) == n_rest["gate"]
              and sum(w["split"] == "sealed" for w in why) == n_rest["sealed"]
              and all(by_print[w["print_id"]]["answer"] == "unsure_refer" for w in train_why if w["reason"] == "unsure")
              and {"unsure", "random sample", "near the cutoff"} <= {w["reason"] for w in train_why}
              and 0 < len(train_why) < n_rest["train"] and blind
              and not any(w["print_id"] in dict(ids[:400]) for w in why))
        # 5. export: train only
        rows = export(ledger, os.path.join(tmp, "train_labels.csv"), log=quiet)
        check("export: graded train-split prints only",
              rows and all(read_ledger(ledger)[r["person"]]["split"] == "train" for r in rows)
              and not any(r["image"].startswith("V") for r in rows))
        # 6. challenge: a better challenger passes, a careless one and an unchecked one do not
        selftest_log = os.path.join(tmp, "selftest.log")
        with open(selftest_log, "w") as f:
            f.write("PASS  x\n\nAll checks passed.\n")

        def ns(name, chall_answers, chall_bundle, **kw):
            base = dict(ledger=ledger, champion=champ, challenger=chall_answers, champion_bundle=b_champ,
                        challenger_bundle=chall_bundle, clean_champion=None, clean_challenger=None, pi_seconds=1.8,
                        selftest_log=selftest_log, out=os.path.join(tmp, name), n_boot=300, seed=0)
            return argparse.Namespace(**{**base, **kw})

        b_champ = bundle("b_champ")
        real_clean = globals()["clean_gate"]
        globals()["clean_gate"] = lambda a, b, n, s: {"auc_a": 0.9, "auc_b": 0.9, "diff": float(b), "low": float(b) - 0.004,
                                                      "high": float(b) + 0.004, "eyes": 5268}
        try:
            good = challenge(ns("c_good", answers("good", gate_ids, 2.5, seed=2), bundle("b_good"),
                                clean_champion="0", clean_challenger="0.001"), log=quiet)
            worse_clean = challenge(ns("c_clean", answers("clean", gate_ids, 2.5, seed=3), bundle("b_clean"),
                                       clean_champion="0", clean_challenger="-0.010"), log=quiet)
        finally:
            globals()["clean_gate"] = real_clean
        careless = challenge(ns("c_careless", answers("careless", gate_ids, 2.5, clear_sick=0.3, seed=4),
                                bundle("b_careless", passed=False), pi_seconds=2.6), log=quiet)
        same = challenge(ns("c_same", answers("same", gate_ids, 1.0, seed=5), bundle("b_same"), pi_seconds=None,
                            selftest_log=None), log=quiet)
        check("challenge: a clearly better challenger that passes every gate is eligible",
              good["verdict"] == "eligible" and good["gain"]["low"] > 0 and good["gate_photos"] == 240)
        check("challenge: worse on clean photos, careless with sick prints, a failed bundle check or too slow: not promoted",
              worse_clean["not_passed"] == ["clean"]
              and {"safety", "pi_path", "speed", "clean"} <= set(careless["not_passed"]))
        check("challenge: no gain shown and gates that were not checked do not pass",
              same["verdict"] == "not promoted" and {"gain", "clean", "speed", "code"} <= set(same["not_passed"])
              and same["gates"]["speed"]["status"] == "not checked")
        mixed = challenge(ns("c_mixed", first, bundle("b_mixed"), champion=first), log=quiet)   # a session of all splits
        n_gate = sum(led[person_from_print(i)]["split"] == "gate" for i, _ in ids[:400])
        check("challenge: only graded gate-split prints count; one verdict per folder and per challenger",
              mixed["gate_photos"] == n_gate
              and mixed["left_out"]["other split"] == sum(led[person_from_print(i)]["split"] != "gate" for i, _ in ids)
              and "gain" in mixed["not_passed"]
              and refused(lambda: challenge(ns("c_good", champ, bundle("b_x1"))))
              and refused(lambda: challenge(ns("c_again", champ, os.path.join(tmp, "b_good"))))
              and refused(lambda: challenge(ns("c_fewer", answers("fewer", gate_ids[:100], 1.0), bundle("b_x3"))))
              and len(read_csv(beside(ledger, "challenges.csv"))) == 5)
        # 7. promote and the sealed report
        check("promote: needs an eligible verdict and a person's name; recorded once",
              refused(lambda: promote(ledger, os.path.join(tmp, "c_same"), "tester"))
              and refused(lambda: promote(ledger, os.path.join(tmp, "c_good"), ""))
              and promote(ledger, os.path.join(tmp, "c_good"), "tester", log=quiet) is None
              and refused(lambda: promote(ledger, os.path.join(tmp, "c_good"), "tester"))
              and len(read_csv(beside(ledger, "promotions.csv"))) == 1)
        sns = argparse.Namespace(ledger=ledger, answers=first, bundle=os.path.join(tmp, "b_good"),
                                 out=os.path.join(tmp, "sealed1"))
        rep = sealed(sns, log=quiet)
        n_sealed = sum(led[person_from_print(i)]["split"] == "sealed" for i, _ in ids[:400])
        check("sealed: graded sealed-split prints only, once per bundle",
              rep["photos"] == n_sealed and 0.5 < rep.get("auc", 0) <= 1 and refused(lambda: sealed(sns)))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("intake", help="give every new person (print) a split, for good")
    p.add_argument("--ledger", required=True)
    p.add_argument("--answers", nargs="+", required=True, help="answers.csv / rig_log.csv files from pi_screen.py")
    p.add_argument("--assign", choices=[s for s, _ in SPLITS], help="put this whole batch in one split")
    p.add_argument("--reason", default="", help="why (needed with --assign)")
    p = sub.add_parser("correct", help="record true grades (append-only)")
    p.add_argument("--ledger", required=True)
    p.add_argument("--grades", help="CSV with columns print_id (or image) and level")
    p.add_argument("--print-id")
    p.add_argument("--level")
    p.add_argument("--by", required=True, help="who entered the grades")
    p.add_argument("--note", default="")
    p = sub.add_parser("pick", help="which prints to grade next")
    p.add_argument("--ledger", required=True)
    p.add_argument("--answers", nargs="+", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--random-share", type=float, default=0.10)
    p.add_argument("--near", type=int, default=0, help="also this many train prints nearest the cutoff")
    p.add_argument("--site", help="the champion's site folder (its site.json holds the cutoff, for --near)")
    p = sub.add_parser("export", help="graded train-split prints as a labels file")
    p.add_argument("--ledger", required=True)
    p.add_argument("--out", required=True)
    p = sub.add_parser("challenge", help="judge a challenger against the champion on the gate prints")
    p.add_argument("--ledger", required=True)
    p.add_argument("--champion", required=True, help="the champion's answers.csv on the session")
    p.add_argument("--challenger", required=True, help="the challenger's answers.csv on the SAME session")
    p.add_argument("--champion-bundle", required=True)
    p.add_argument("--challenger-bundle", required=True)
    p.add_argument("--clean-champion", help="the champion's run folder (val_predictions.csv, EyePACS validation)")
    p.add_argument("--clean-challenger", help="the challenger's run folder")
    p.add_argument("--pi-seconds", type=float, help="median seconds per photo of the challenger, measured ON the Pi")
    p.add_argument("--selftest-log", help="output of `python selftest.py` on the code the challenger needs")
    p.add_argument("--out", required=True)
    p.add_argument("--n-boot", type=int, default=2000)
    p.add_argument("--seed", type=int, default=0)
    p = sub.add_parser("promote", help="record a person's sign-off for an eligible challenger")
    p.add_argument("--ledger", required=True)
    p.add_argument("--challenge", required=True, help="the folder `challenge` wrote")
    p.add_argument("--signed-by", required=True)
    p = sub.add_parser("sealed", help="the sealed prints, once per promoted bundle, as a report")
    p.add_argument("--ledger", required=True)
    p.add_argument("--answers", required=True)
    p.add_argument("--bundle", required=True)
    p.add_argument("--out", required=True)
    sub.add_parser("check", help="CPU checks on made-up answers")
    args = ap.parse_args()
    if args.cmd == "check":
        results = checks()
        for name, ok in results:
            print(f"  {'ok  ' if ok else 'FAIL'} {name}")
        print("improve_loop checks: " + ("all passed" if all(ok for _, ok in results) else "FAILED"))
        sys.exit(0 if all(ok for _, ok in results) else 1)
    if args.cmd == "intake":
        intake(args.ledger, args.answers, args.assign, args.reason)
    elif args.cmd == "correct":
        if args.grades:
            entries = [(r.get("print_id") or r["image"], r["level"]) for r in read_csv(args.grades)]
        elif args.print_id and args.level is not None:
            entries = [(args.print_id, args.level)]
        else:
            raise SystemExit("Give --grades FILE, or --print-id and --level.")
        correct(args.ledger, entries, args.by, args.note)
    elif args.cmd == "pick":
        cutoff = None
        if args.site:
            with open(os.path.join(args.site, "site.json")) as f:
                cutoff = json.load(f)["cutoff"]
        pick(args.ledger, args.answers, args.out, args.random_share, args.near, cutoff)
    elif args.cmd == "export":
        export(args.ledger, args.out)
    elif args.cmd == "challenge":
        challenge(args)
    elif args.cmd == "promote":
        promote(args.ledger, args.challenge, args.signed_by)
    elif args.cmd == "sealed":
        sealed(args)


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    main()
