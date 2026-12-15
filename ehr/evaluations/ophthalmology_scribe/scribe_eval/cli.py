"""python -m scribe_eval <command>. Exit codes: 0 ok, 2 invalid data / incompatible, 3 execution failure,
4 new high-priority regression (compare), 5 strict policy failure (--strict)."""
import argparse
import copy
import difflib
import hashlib
import json
import subprocess
import pathlib
import sys

from . import backend, dataset, report, runs, wer
from .runs import EXIT, DataError

PKG = pathlib.Path(__file__).resolve().parent.parent
BASELINE_DIR = PKG / "baseline"


def _dump(path, obj):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8", newline="\n")


def _out(args, name):
    out = pathlib.Path(args.out).resolve()
    if out.exists() and not out.is_dir():
        raise DataError(f"--out {out} is a file, not a folder (an older version wrote the compare report there: delete it)")
    if out == BASELINE_DIR.resolve() and not args.update_baseline:
        raise DataError("--out is the reference baseline folder; pass --update-baseline to overwrite it on purpose")
    return out / name


def _cases(args):
    rows = dataset.load_cases()
    errs = dataset.validate(rows)
    if errs:
        raise DataError("dataset invalid:\n  " + "\n  ".join(errs[:20]))
    if args.split != "all":
        rows = [r for r in rows if r["split"] == args.split]
    return rows


def cmd_validate(args):
    rows = dataset.load_cases()
    errs = dataset.validate(rows)
    man = json.loads((dataset.DATA / "manifest.json").read_text())
    if man["content_sha256"] != dataset.digest():
        errs.append("manifest digest does not match cases.jsonl (re-run authoring/build_dataset.py)")
    from . import backend
    drift = backend.verify()
    if drift:
        errs.append("backend differs from the recorded base and has no approved update (see `backend-status`): " + "; ".join(drift))
    ref = BASELINE_DIR / "reference_run.json"
    errs += backend.check_approvals(hashlib.sha256(ref.read_bytes()).hexdigest() if ref.is_file() else "")
    for e in errs:
        print("ERROR", e)
    print(f"{len(rows)} cases, {sum(r['counts_toward_minimum'] for r in rows)} distinct, {len(errs)} problems")
    return EXIT["invalid_data"] if errs else 0


def _base_text(blob):
    try:
        return subprocess.check_output(["git", "cat-file", "blob", blob], cwd=backend.repo_root(), text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return None


def cmd_backend_status(args):
    """Per imported backend file: base, approved update, or unverified drift (with a diff against the base blob)."""
    rows = backend.classify()
    for r in rows:
        print(f"{r['state']:17} {r['path']}")
        if r["state"] in ("approved_update", "unverified_drift"):
            old = _base_text(r["base"]) if r["base"] else ""
            new = (backend.repo_root() / r["path"]).read_text(encoding="utf-8")
            if r["base"] is None:
                print(f"   (new file, absent at the base: {len(new.splitlines())} lines)")
            elif old is None:
                print("   (base blob not available locally: fetch the base SHA to see the diff)")
            else:
                print("".join("   " + ln for ln in difflib.unified_diff(old.splitlines(True), new.splitlines(True), "base", "working", n=1)))
        if r.get("approval"):
            print("   approved by", r["approval"]["approved_by"], "from", r["approval"]["source"], "scope", r["approval"]["scope"])
    bad = backend.verify()
    print("unverified drift:", len(bad), "| next step: `backend-check`, then a reviewed commit that edits data/source_manifest.json" if bad else "| backend is the base or approved updates only")
    return EXIT["invalid_data"] if bad else 0


def cmd_backend_check(args):
    """Runs the baseline on the CURRENT backend files and compares it with the frozen reference. Prints the approval
    records a human may commit; never edits the manifest and never accepts a hash by itself."""
    rows = [r for r in backend.classify() if r["state"] not in ("base", "absent_at_base")]
    if not rows:
        print("backend is exactly the recorded base: nothing to approve")
        return 0
    ref = json.loads((BASELINE_DIR / "reference_run.json").read_text())
    run = runs.run_baseline(_cases_all(args), True, sys.argv)
    cand = copy.deepcopy(run)
    cand["meta"]["backend_state"] = ref["meta"].get("backend_state")      # the state itself is what we are deciding
    rep, code = runs.compare_runs(ref, cand)
    same = rep.get("compatible") and ref["cases"] == runs.compact(cand)["cases"] and not rep["regressions"]
    _dump(_out(args, "backend_check.json"), {"identical_to_reference": same, "compare": rep})
    sha = hashlib.sha256((BASELINE_DIR / "reference_run.json").read_bytes()).hexdigest()
    scope = "behavior_neutral_verified" if same else "behavior_changing_rebaselined"
    print(f"behaviour identical to the frozen reference on every case: {same}")
    if not same:
        print(f"{len(rep.get('regressions', []))} regressions, {len(rep.get('changed_cases', []))} changed cases (see backend_check.json). "
              "A behaviour-changing backend needs `freeze --update-baseline` in the same reviewed change.")
    for r in rows:
        print(json.dumps({r["path"]: {"blob": r["blob"], "source": "<PR or commit>", "approved_by": "<reviewer>", "approved_on": "<date>",
                                       "scope": scope, "reason": "<why this change is expected>", "reference_run_sha256": sha}}))
    return 0 if same else (code or EXIT["regression"])


def cmd_baseline(args):
    run = runs.run_baseline(_cases_all(args), args.allow_backend_drift, sys.argv)
    _dump(_out(args, "baseline_run.json"), run)
    return _after(args, run)


def _cases_all(args):   # always run the whole set; split reporting is inside the run
    a = argparse.Namespace(split="all")
    return _cases(a)


def _after(args, run):
    s = run["summaries"]["all"]
    print(f"cases {s['n_cases']} scored {s['coverage']['scored']} failed {s['coverage']['failed']} missing {s['coverage']['missing']}; facts micro F1 {report.pct(s['facts_micro']['f1'])}")
    fails = run.get("failures", [])
    if fails or s["coverage"]["scored"] != len(dataset.load_cases()):   # a run that did not score every case is never a success
        for f in fails[:15]:
            print("FAILED", f["case_id"], f["status"], str(f["error"])[:120], file=sys.stderr)
        print(f"{len(fails)} case(s) not scored: see 'failures' in the run file", file=sys.stderr)
        return EXIT["execution_failure"]
    if args.strict:
        bad = runs.strict_policy(run)
        for b in bad[:15]:
            print("STRICT", b["case_id"], b["class"], b["field"], b["detail"][:90])
        print(f"strict policy: {len(bad)} unflagged high-priority errors")
        if bad:
            return EXIT["strict_policy"]
    return 0


def cmd_replay(args):
    run = runs.run_replay(_cases_all(args), args.predictions, args.allow_backend_drift, sys.argv)
    _dump(_out(args, "replay_run.json"), run)
    return _after(args, run)


def cmd_mutate(args):
    mut = runs.run_mutations(_cases_all(args), args.allow_backend_drift, sys.argv)
    _dump(_out(args, "mutation_run.json"), mut)
    t = mut["totals"]
    print(f"controls clean {mut['controls']['clean']}/{mut['controls']['cases']}; mutants {t['mutants']}; evaluator detected {t['evaluator_detected']}; app alerted {t['app_caught']}")
    ok = t["evaluator_detected"] == t["mutants"] and not mut["controls"]["unclean"]
    return 0 if ok else EXIT["execution_failure"]


def cmd_final(args):
    fin = runs.run_final_sim(_cases_all(args), args.allow_backend_drift, sys.argv)
    _dump(_out(args, "final_review_run.json"), fin)
    for k, v in fin["by_scenario"].items():
        print(f"{k}: {v['as_desired']}/{v['n']} as desired")
    errs = [r for r in fin["rows"] if r.get("error")]
    for r in errs:
        print("FAILED", r["scenario"], r["case_id"], str(r["error"])[:120], file=sys.stderr)
    return EXIT["execution_failure"] if errs else 0


def cmd_transcripts(args):
    res = wer.score_pairs(wer.load_pairs(getattr(args, "pairs", None) or dataset.DATA / "transcript_pairs.jsonl"))
    _dump(_out(args, "transcripts.json"), res)
    print(f"{res['n_pairs']} pairs corpus WER {report.pct(res['corpus_wer'])}")
    return 0


def cmd_compare(args):
    def load(path, who):
        try:
            return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise DataError(f"{who} run file {path} cannot be read as JSON: {e}")
    a, b = load(args.baseline, "baseline"), load(args.candidate, "candidate")
    try:
        rep, code = runs.compare_runs(a, b)
    except (KeyError, TypeError, AttributeError, IndexError) as e:     # a malformed run must never look like a pass
        rep, code = {"compatible": False, "semantics": runs.COMPARE_SEMANTICS, "reasons": [f"malformed run data ({type(e).__name__}: {e})"]}, EXIT["invalid_data"]
    print(json.dumps(rep, indent=1)[:4000])
    if not rep.get("compatible", True):
        print("INVALID COMPARISON:", "; ".join(rep["reasons"]), file=sys.stderr)
    _dump(_out(args, "compare_report.json"), rep)
    return code


def cmd_report(args):
    d = _out(args, "REPORT.md").parent
    load = lambda n: json.loads((d / n).read_text()) if (d / n).exists() else None
    md = report.render(load("baseline_run.json"), load("mutation_run.json"), load("final_review_run.json"), load("transcripts.json"), args.commands or [])
    (d / "REPORT.md").write_text(md, encoding="utf-8", newline="\n")
    print("wrote", d / "REPORT.md")
    return 0


def cmd_freeze(args):
    """Copy a finished `all` run's compact results into baseline/ (only with --update-baseline)."""
    if not args.update_baseline:
        raise DataError("freeze rewrites the reference baseline: pass --update-baseline")
    d = pathlib.Path(args.out)
    if not d.is_dir():
        raise DataError(f"{d} is not a folder: run `all` first")
    run = json.loads((d / "baseline_run.json").read_text())
    _dump(BASELINE_DIR / "reference_run.json", runs.compact(run))
    for n, dst in (("mutation_run.json", "mutation_summary.json"), ("final_review_run.json", "final_review_summary.json"), ("transcripts.json", "transcripts_summary.json")):
        obj = json.loads((d / n).read_text())
        if n == "transcripts.json":
            obj["rows"] = [{k: r[k] for k in ("id", "wer", "substitutions", "deletions", "insertions", "n_critical")} for r in obj["rows"]]
        if n == "final_review_run.json":
            obj["rows"] = [{k: r.get(k) for k in ("scenario", "case_id", "as_desired")} for r in obj["rows"]]
        for k in ("started", "command", "head_sha"):
            obj.get("meta", {}).pop(k, None)
        _dump(BASELINE_DIR / dst, obj)
    (BASELINE_DIR / "REPORT.md").write_text((d / "REPORT.md").read_text(), encoding="utf-8", newline="\n")
    print("froze baseline into", BASELINE_DIR)
    return 0


def cmd_all(args):
    for fn in (cmd_validate, cmd_baseline, cmd_mutate, cmd_final, cmd_transcripts):
        code = fn(args)
        if code:
            return code
    args.commands = ["python -m scribe_eval all --out <dir>"]
    return cmd_report(args)


def main(argv=None):
    p = argparse.ArgumentParser(prog="scribe_eval", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    def add(name, fn, **kw):
        s = sub.add_parser(name)
        s.add_argument("--out", default=str(PKG / "out"), help="output folder (default ./out, git-ignored)")
        s.add_argument("--split", default="all", choices=["all", "development", "regression"])
        s.add_argument("--strict", action="store_true", help="fail on any unflagged high-priority error")
        s.add_argument("--allow-backend-drift", action="store_true")
        s.add_argument("--update-baseline", action="store_true")
        s.set_defaults(fn=fn)
        return s
    add("validate", cmd_validate); add("baseline", cmd_baseline); add("mutate", cmd_mutate); add("final-review", cmd_final)
    t = add("transcripts", cmd_transcripts); t.add_argument("--pairs")
    r = add("replay", cmd_replay); r.add_argument("--predictions", required=True)
    c = add("compare", cmd_compare); c.add_argument("--baseline", required=True); c.add_argument("--candidate", required=True)
    rp = add("report", cmd_report); rp.add_argument("--commands", nargs="*")
    add("all", cmd_all); add("freeze", cmd_freeze)
    add("backend-status", cmd_backend_status); add("backend-check", cmd_backend_check)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except DataError as e:
        print("INVALID DATA:", e, file=sys.stderr)
        return EXIT["invalid_data"]
    except Exception as e:   # a broken adapter must not look like a pass
        print(f"EXECUTION FAILURE: {type(e).__name__}: {e}", file=sys.stderr)
        return EXIT["execution_failure"]


if __name__ == "__main__":
    sys.exit(main())
