"""
Compare the rig's answers with the prints' known grades, AFTER photographing (bench test on prints only).

    python rig/compare_answers.py --answers results/session1/answers.csv --grades scored_grades.csv

--answers  answers.csv written by rig/pi_screen.py screen or live (column print_id, answer, seconds)
--grades   the prints' grades: rig/print_sheets.py's scored_grades.csv (print_id, level) or any CSV with the
           columns print_id and level (0-4). Referable = level >= 2, the definition the model was trained on.

Prints, per true class, how many prints got each answer, then three plain numbers:
  - referable prints sent on to a person (refer or unsure_refer) out of those the gate could read, and how many
    were told "clear" (the miss that matters most);
  - not-referable prints told "clear" out of those read (the work the screener saves);
  - "retake" by class (the gate should not send sick prints back more often than healthy ones);
plus the time per photo (the `seconds` column: load + crop + preprocess + model + gate).
If a print was photographed more than once, every photo counts.

Only Python's own csv module: runs on the Pi without pandas. `python rig/compare_answers.py check` = self-check.
"""

import argparse
import csv
import os
import statistics
import sys
import tempfile

ANSWERS = ("clear", "unsure_refer", "refer", "retake")


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def compare(answer_rows, grade_rows):
    """Returns (report text, numbers as a dict)."""
    level = {}
    for g in grade_rows:
        level[g["print_id"]] = int(float(g["level"]))
    unknown = sorted({a["print_id"] for a in answer_rows} - set(level))
    rows = [a for a in answer_rows if a["print_id"] in level]
    if not rows:
        raise SystemExit("No answer matches a print id in the grades file (check the names, e.g. S001).")
    lines = []
    head = f"{'':16s}" + "".join(f"{a:>14s}" for a in ANSWERS) + f"{'photos':>8s}"
    lines.append(head)
    groups = [("not referable", lambda lv: lv < 2), ("referable", lambda lv: lv >= 2)]
    counts = {}
    for label, test in groups:
        sub = [r["answer"] for r in rows if test(level[r["print_id"]])]
        counts[label] = {a: sub.count(a) for a in ANSWERS}
        lines.append(f"{label:16s}" + "".join(f"{counts[label][a]:14d}" for a in ANSWERS) + f"{len(sub):8d}")
    lines.append("")
    lines.append("By grade:")
    for lv in sorted(set(level[r["print_id"]] for r in rows)):
        sub = [r["answer"] for r in rows if level[r["print_id"]] == lv]
        lines.append(f"  grade {lv}: " + ", ".join(f"{a} {sub.count(a)}" for a in ANSWERS if sub.count(a)))
    lines.append("")

    sick, well = counts["referable"], counts["not referable"]
    sick_read = sick["clear"] + sick["unsure_refer"] + sick["refer"]
    well_read = well["clear"] + well["unsure_refer"] + well["refer"]
    sick_total, well_total = sick_read + sick["retake"], well_read + well["retake"]
    out = {"n": len(rows), "sick_read": sick_read, "sick_sent_on": sick["unsure_refer"] + sick["refer"],
           "sick_told_clear": sick["clear"], "well_read": well_read, "well_cleared": well["clear"],
           "retake_sick": sick["retake"], "retake_well": well["retake"]}

    def pct(a, b):
        return f"{100 * a / b:.0f}%" if b else "n/a"

    lines.append(f"Referable prints sent on to a person (refer or unsure): {out['sick_sent_on']} of {sick_read} read "
                 f"({pct(out['sick_sent_on'], sick_read)}); told CLEAR: {sick['clear']}")
    lines.append(f"Not-referable prints told clear: {well['clear']} of {well_read} read ({pct(well['clear'], well_read)}); "
                 f"the rest were sent on to a person")
    lines.append(f"Retake: referable {sick['retake']} of {sick_total} ({pct(sick['retake'], sick_total)}), "
                 f"not referable {well['retake']} of {well_total} ({pct(well['retake'], well_total)})")
    secs = [float(r["seconds"]) for r in rows if r.get("seconds") not in (None, "")]
    if secs:
        out["median_seconds"] = statistics.median(secs)
        lines.append(f"Seconds per photo (load, crop, preprocess, model, gate): median {statistics.median(secs):.2f}, "
                     f"fastest {min(secs):.2f}, slowest {max(secs):.2f}")
    if unknown:
        lines.append(f"({len(unknown)} answered prints have no grade and were left out, e.g. {unknown[:3]})")
    return "\n".join(lines), out


def checks():
    answers = [{"print_id": p, "answer": a, "seconds": "0.5"} for p, a in
               [("S001", "refer"), ("S002", "clear"), ("S003", "unsure_refer"), ("S004", "retake"), ("S005", "clear"),
                ("S006", "refer"), ("X9", "clear")]]
    grades = [{"print_id": p, "level": lv} for p, lv in
              [("S001", "3"), ("S002", "0"), ("S003", "2"), ("S004", "4"), ("S005", "2"), ("S006", "1")]]
    text, n = compare(answers, grades)
    ok = (n["sick_read"] == 3 and n["sick_sent_on"] == 2 and n["sick_told_clear"] == 1 and n["retake_sick"] == 1
          and n["well_read"] == 2 and n["well_cleared"] == 1 and n["n"] == 6 and "X9" in text)
    with tempfile.TemporaryDirectory() as tmp:                     # the CSV path, as on the Pi
        for name, rows in (("a.csv", answers), ("g.csv", grades)):
            with open(os.path.join(tmp, name), "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
        _, n2 = compare(read_csv(os.path.join(tmp, "a.csv")), read_csv(os.path.join(tmp, "g.csv")))
    ok &= n2 == n
    print("compare_answers checks:", "all passed" if ok else "FAILED")
    return ok


def main():
    if sys.argv[1:] == ["check"]:
        sys.exit(0 if checks() else 1)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--answers", required=True, help="answers.csv from rig/pi_screen.py")
    ap.add_argument("--grades", required=True, help="CSV with print_id and level (e.g. scored_grades.csv)")
    args = ap.parse_args()
    text, _ = compare(read_csv(args.answers), read_csv(args.grades))
    print(text)


if __name__ == "__main__":
    main()
