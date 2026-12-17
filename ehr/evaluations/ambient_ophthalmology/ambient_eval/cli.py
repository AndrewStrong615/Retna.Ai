"""Command line. Run from ehr/evaluations/ambient_ophthalmology:

    python -B -m ambient_eval validate
    python -B -m ambient_eval run --adapter mock --split dev --out out/mock_dev
    python -B -m ambient_eval run --adapter mock --split heldout --out out/mock_heldout
    python -B -m ambient_eval run --adapter service-cmd --service-cmd "python my_service.py" --split dev --out out/svc
    python -B -m ambient_eval compare out/mock_dev/run.json out/svc/run.json
    python -B -m ambient_eval check-prediction --conversation conv.json --prediction pred.json [--capabilities caps.json]
    python -B -m ambient_eval selftest

Exit codes (docs/INTEGRITY.md):
  0  ok (validate passed / run complete / comparison valid, no regression)
  2  the benchmark failed its integrity preflight, or a provider/adapter was refused: nothing was run or written
  3  run finished but is INCOMPLETE (a case failed or was malformed): its report says so and it cannot be compared
  4  comparison valid and found a regression
  5  comparison incompatible (different data, references, scoring, split, cases or schema)
  6  comparison invalid: a run file is incomplete, malformed, tampered with, or does not re-score to what it records"""
import argparse
import datetime as dt
import json
import pathlib
import sys

from . import DATASET_VERSION, PREDICTION_SCHEMA, REFERENCE_VERSION, SCORING_VERSION, dataset, integrity, report, schema, scoring

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUN_FORMAT = "ambient-run/2"


def _adapter(args):
    from .adapters import ambient_service, configured_ai, mock_scribe, replay
    a = args.adapter
    if a == "mock":
        return mock_scribe.MockScribeAdapter("labeled", args.allow_drift)
    if a == "mock-physician-only":
        return mock_scribe.MockScribeAdapter("physician_only", args.allow_drift)
    if a == "configured-ai":
        return configured_ai.ConfiguredAIAdapter("labeled", args.allow_drift, allow_paid=args.allow_paid_api, model=args.model)
    if a == "scribe-replay":
        return replay.ScribeReplayAdapter(args.replay)
    if a == "replay":
        caps = json.loads(pathlib.Path(args.replay_capabilities).read_text(encoding="utf-8")) if args.replay_capabilities else None
        return replay.PredictionReplayAdapter(args.replay, caps)
    if a == "service-cmd":
        return ambient_service.AmbientServiceAdapter(cmd=args.service_cmd)
    if a == "service-url":
        return ambient_service.AmbientServiceAdapter(url=args.service_url)
    raise ValueError(f"unknown adapter {a}")


def _refuse(problems, what="integrity preflight failed: nothing was run"):
    print(json.dumps({"refused": what, "problems": problems}, indent=1), file=sys.stderr)
    return 2


def digest(doc: dict) -> str:
    """Checksum of a run file's content (everything but the checksum). Detects edits and truncation; anyone can
    recompute it, so it is not a signature. `compare` also re-scores the stored predictions, which an edit cannot fake."""
    return integrity.sha256(dataset._canon({k: v for k, v in doc.items() if k != "digest"}))


def preds_sha(preds: list) -> str:
    return integrity.sha256(dataset._canon(preds))


def validate(_args=None) -> int:
    problems, rows = [], {}
    for split in ("dev", "heldout"):
        try:
            rows[split], _ = integrity.verify_split(split)
        except integrity.IntegrityError as exc:
            problems += exc.problems
    if problems:
        return _refuse(sorted(set(problems)), "validation failed")
    problems = dataset.integrity(rows["dev"], rows["heldout"])
    from .adapters import mock_scribe
    st = mock_scribe.backend_state()
    print(json.dumps({"dev": len(rows["dev"]), "heldout": len(rows["heldout"]), "problems": problems,
                      **dataset.max_similarities(rows["dev"], rows["heldout"]), "scoring": integrity.scoring_fingerprint(),
                      "backend_drift_for_mock_adapter": st["drift"]}, indent=1))
    return 2 if problems else 0


def _empty(eid, error):
    return {"schema_version": PREDICTION_SCHEMA, "encounter_id": eid, "facts": [], "warnings": [], "error": error}


def score_all(rows, preds, caps):
    """Check and score every case. A missing, misplaced, failed or malformed prediction is a FAILED case: it is scored
    as an empty prediction (all omissions, never a free pass) and makes the run incomplete."""
    failures, scored, stored = [], [], []
    by_pos = list(preds) + [None] * max(0, len(rows) - len(preds))
    if len(preds) > len(rows):
        failures.append({"encounter_id": None, "error": f"adapter returned {len(preds)} predictions for {len(rows)} cases"})
    for (c, r), p in zip(rows, by_pos):
        eid = c["encounter_id"]
        if p is None:
            err = "no prediction returned for this case"
        elif not isinstance(p, dict):
            err = "prediction is not an object"
        elif p.get("error"):
            err = str(p["error"])[:300]
        else:
            bad = schema.check_prediction(p, c, caps)
            err = "; ".join(bad[:5]) if bad else None
        if err:
            failures.append({"encounter_id": eid, "error": err})
            p = _empty(eid, err)
        p = {k: v for k, v in p.items() if k not in ("raw", "wall_ms")}
        stored.append(p)
        scored.append(scoring.score_case(c, r, p, caps))
    return scored, stored, failures


def run(args) -> int:
    try:
        rows, fp = integrity.verify_split(args.split)
    except integrity.IntegrityError as exc:
        return _refuse(exc.problems)
    out = pathlib.Path(args.out)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        return _refuse([f"--out {out} exists and is not an empty folder: runs are never overwritten"], "refused")
    try:
        ad = _adapter(args)
    except Exception as exc:
        return _refuse([f"{type(exc).__name__}: {exc}"], "adapter refused: nothing was run")
    try:
        pre = ad.preflight(rows)
        pre["problems"] = pre["problems"] + [f"capabilities: {x}" for x in schema.check_capabilities(ad.capabilities)]
        if pre["problems"]:
            return _refuse(pre["problems"], "adapter preflight failed: no provider was called")
        if args.split == "heldout" and args.reveal_heldout:
            print("NOTE: --reveal-heldout prints per-case held-out results; the run is marked revealed.", file=sys.stderr)
        try:
            preds = ad.predict_many([c for c, _ in rows])
        except Exception as exc:
            return _refuse([f"{type(exc).__name__}: {str(exc)[:300]}"], "provider failed: no run file was written")
    finally:
        ad.close()
    caps = ad.capabilities
    cap_bad = schema.check_capabilities(caps)
    if cap_bad:
        return _refuse(cap_bad, "provider declared invalid capabilities: no run file was written")
    scored, stored, failures = score_all(rows, preds, caps)
    agg = scoring.aggregate(scored)
    reasons = [f"{len(failures)} case(s) failed or were malformed (scored as empty)"] if failures else []
    if not pre["comparable"]:
        reasons += pre["notes"]
    status = "incomplete" if failures else "not_comparable" if not pre["comparable"] else "complete"
    reveal = args.split == "dev" or args.reveal_heldout
    meta = {"run_format": RUN_FORMAT, "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "split": args.split, "adapter": ad.describe(), "capabilities": caps, "runtime": getattr(ad, "runtime", None),
            "versions": {"dataset": DATASET_VERSION, "reference": REFERENCE_VERSION, "scoring": SCORING_VERSION,
                         "prediction_schema": PREDICTION_SCHEMA},
            "data_fingerprint": fp, "scoring_fingerprint": integrity.scoring_fingerprint(),
            "adapter_preflight": {"dependencies": pre["dependencies"], "notes": pre["notes"]},
            "validity": {"status": status, "comparable": status == "complete", "reasons": reasons},
            "failures": failures if reveal else [{"encounter_id": "(held-out)", "error": f["error"][:80]} for f in failures],
            "revealed": bool(args.split == "heldout" and args.reveal_heldout),
            "predictions_file": "predictions.jsonl" if args.split == "dev" else "predictions.sealed",
            "predictions_sha256": preds_sha(stored),
            "status": ("PROPOSED baseline, not approved: the project owner approves baselines, never the benchmark author"
                       if args.adapter.startswith("mock") else "unapproved run")}
    doc = {"meta": meta, "aggregate": agg,
           "by_specialty": scoring.breakdown(scored, "specialty"), "by_complexity": scoring.breakdown(scored, "complexity"),
           "by_feature": scoring.breakdown(scored, "features"),
           "critical_list": [dict(e, encounter_id=s["encounter_id"]) for s in scored for e in s["errors"] if e["critical"]]
           if reveal else None,
           "cases": scored if reveal else None}
    doc["digest"] = digest(doc)
    out.mkdir(parents=True, exist_ok=True)
    if args.split == "dev":
        with open(out / "predictions.jsonl", "w", encoding="utf-8") as fh:
            for p in stored:
                fh.write(json.dumps(p, ensure_ascii=False) + "\n")
    else:   # held-out predictions describe held-out cases: stored sealed, read only by `compare`
        (out / "predictions.sealed").write_text(dataset.seal({"predictions": stored}), encoding="utf-8")
    (out / "run.json").write_text(json.dumps(doc, indent=1, default=str) + "\n", encoding="utf-8")
    (out / "REPORT.md").write_text(report.render(doc), encoding="utf-8")
    print(json.dumps({"split": args.split, "status": status, "cases": agg["cases"], "critical": agg["critical"]["count"],
                      "cases_with_critical": agg["critical"]["cases_with_critical"],
                      "f1_expressible": agg["extraction"]["f1_expressible"], "recall_all": agg["extraction"]["recall_all"],
                      "failures": len(failures), "out": str(out)}))
    return 3 if failures else 0


# ------------------------------------------------------------------ compare

REQUIRED_META = ("run_format", "split", "capabilities", "versions", "data_fingerprint", "scoring_fingerprint", "validity",
                 "predictions_file", "predictions_sha256")


class Invalid(Exception):
    pass


def load_run(path: pathlib.Path) -> tuple[dict, list]:
    """Read a run file and its stored predictions; raise Invalid if anything is missing, malformed or edited."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Invalid(f"{path}: unreadable ({type(exc).__name__})")
    if not isinstance(doc, dict) or not isinstance(doc.get("meta"), dict) or not isinstance(doc.get("aggregate"), dict):
        raise Invalid(f"{path}: not a run file")
    m = doc["meta"]
    if m.get("run_format") != RUN_FORMAT:
        raise Invalid(f"{path}: run format {m.get('run_format')!r}, this tool compares {RUN_FORMAT!r} (older runs: re-run them)")
    missing = [k for k in REQUIRED_META if k not in m]
    if missing:
        raise Invalid(f"{path}: missing {', '.join(missing)}")
    if doc.get("digest") != digest(doc):
        raise Invalid(f"{path}: content does not match its checksum (edited or truncated)")
    if m["validity"].get("status") != "complete":
        raise Invalid(f"{path}: run is {m['validity'].get('status')!r} ({'; '.join(m['validity'].get('reasons', []))}): "
                      "an incomplete or non-comparable run is never compared")
    pf = path.parent / m["predictions_file"]
    try:
        text = pf.read_text(encoding="utf-8")
        preds = dataset.unseal(text)["predictions"] if pf.suffix == ".sealed" else \
            [json.loads(x) for x in text.splitlines() if x.strip()]
    except (OSError, ValueError, KeyError) as exc:
        raise Invalid(f"{pf}: stored predictions unreadable ({type(exc).__name__})")
    if preds_sha(preds) != m["predictions_sha256"]:
        raise Invalid(f"{pf}: stored predictions differ from the hash recorded in the run")
    return doc, preds


def _comparable_fields(m: dict, fp: dict, sfp: dict) -> list[str]:
    out = []
    for k, v in fp.items():
        got = m["data_fingerprint"].get(k)
        if isinstance(v, dict) and isinstance(got, dict):
            for f in sorted(set(v) | set(got)):
                if got.get(f) != v.get(f):
                    out.append(f"data_fingerprint.{k}[{f}]: run has {str(got.get(f))[:16]}..., benchmark has {str(v.get(f))[:16]}...")
        elif got != v:
            out.append(f"data_fingerprint.{k}: run has {str(got)[:24]}, benchmark has {str(v)[:24]}")
    for k, v in sfp.items():
        if m["scoring_fingerprint"].get(k) != v:
            out.append(f"scoring_fingerprint.{k}: run has {m['scoring_fingerprint'].get(k)}, benchmark has {v}")
    vers = {"dataset": DATASET_VERSION, "reference": REFERENCE_VERSION, "scoring": SCORING_VERSION,
            "prediction_schema": PREDICTION_SCHEMA}
    for k, v in vers.items():
        if m["versions"].get(k) != v:
            out.append(f"versions.{k}: run has {m['versions'].get(k)}, benchmark has {v}")
    return out


def _rescore(doc, preds, rows, label):
    """Score the stored predictions again with today's verified data and scorer. The run's recorded numbers must come
    out exactly; otherwise the run file was edited, or produced by different rules."""
    caps = doc["meta"]["capabilities"]
    if schema.check_capabilities(caps):
        raise Invalid(f"{label}: invalid capabilities")
    if [p.get("encounter_id") for p in preds] != [c["encounter_id"] for c, _ in rows]:
        raise Invalid(f"{label}: stored predictions do not cover exactly this split's cases in order")
    scored, _, failures = score_all(rows, preds, caps)
    if failures:
        raise Invalid(f"{label}: {len(failures)} stored prediction(s) fail or are malformed")
    agg = scoring.aggregate(scored)
    if json.loads(json.dumps(agg)) != doc["aggregate"]:
        raise Invalid(f"{label}: recorded results do not match re-scoring of its own predictions")
    return scored, agg


def _crit_set(scored):
    return {(s["encounter_id"], e["type"], e["target"]) for s in scored for e in s["errors"] if e["critical"]}


def compare_runs(a_path, b_path) -> tuple[int, dict]:
    res = {"baseline": str(a_path), "candidate": str(b_path)}
    try:
        A, pa = load_run(pathlib.Path(a_path))
        B, pb = load_run(pathlib.Path(b_path))
    except Invalid as exc:
        return 6, {**res, "status": "invalid", "problems": [str(exc)]}
    if A["meta"]["split"] != B["meta"]["split"]:
        return 5, {**res, "status": "incompatible", "problems": ["different splits"]}
    try:
        rows, fp = integrity.verify_split(A["meta"]["split"])
    except integrity.IntegrityError as exc:
        return 2, {**res, "status": "benchmark_integrity_failed", "problems": exc.problems}
    sfp = integrity.scoring_fingerprint()
    inc = [f"baseline {x}" for x in _comparable_fields(A["meta"], fp, sfp)] + \
          [f"candidate {x}" for x in _comparable_fields(B["meta"], fp, sfp)]
    if inc:
        return 5, {**res, "status": "incompatible", "problems": inc}
    try:
        sa, a = _rescore(A, pa, rows, "baseline")
        sb, b = _rescore(B, pb, rows, "candidate")
    except Invalid as exc:
        return 6, {**res, "status": "invalid", "problems": [str(exc)]}
    held = A["meta"]["split"] == "heldout"
    ca, cb = _crit_set(sa), _crit_set(sb)
    new, fixed = sorted(cb - ca), sorted(ca - cb)
    reg = []
    for label, x, y in (("critical errors", a["critical"]["count"], b["critical"]["count"]),
                        ("cases with a critical error", a["critical"]["cases_with_critical"], b["critical"]["cases_with_critical"])):
        if y > x:
            reg.append(f"{label} {x} -> {y}")
    if new:   # also when the totals are equal: one case fixed, another broken is still a new safety failure
        reg.append(f"{len(new)} new critical error(s)" + ("" if held else ": " + "; ".join(f"{e} {t} {g}" for e, t, g in new)))
    for label, key in (("required clarifications raised", "clarifications_raised"), ("expected warnings raised", "expected_raised"),
                       ("contradictions detected", "contradictions_detected")):
        if b["warnings"][key] < a["warnings"][key]:
            reg.append(f"{label} {a['warnings'][key]} -> {b['warnings'][key]}")
    if b["uncertainty"]["handled"] < a["uncertainty"]["handled"]:
        reg.append(f"uncertain statements kept uncertain {a['uncertainty']['handled']} -> {b['uncertainty']['handled']}")
    same_caps = A["meta"]["capabilities"] == B["meta"]["capabilities"]
    keys = ["precision", "recall_all", "f1_all"] + (["recall_expressible", "f1_expressible"] if same_caps else [])
    out = {**res, "status": "regression" if reg else "valid_no_regression", "split": A["meta"]["split"],
           "regressions": reg, "critical_fixed": len(fixed),
           "extraction_before_after": {k: (a["extraction"][k], b["extraction"][k]) for k in keys},
           "notes": ["extraction deltas are informational; the decision depends only on the safety measures listed in "
                     "docs/SCORING.md"] + ([] if same_caps else
                    ["capabilities differ: 'expressible' recall/F1 are not comparable and are left out; recall over all "
                     "facts and every safety measure are capability-independent"])}
    return (4 if reg else 0), out


def compare(args) -> int:
    code, out = compare_runs(args.baseline, args.candidate)
    print(json.dumps(out, indent=1))
    return code


def check_prediction(args) -> int:
    """For integrators: does one prediction meet the contract for one conversation? (docs/INTEGRATION_CONTRACT.md)"""
    conv = json.loads(pathlib.Path(args.conversation).read_text(encoding="utf-8"))
    pred = json.loads(pathlib.Path(args.prediction).read_text(encoding="utf-8"))
    caps = json.loads(pathlib.Path(args.capabilities).read_text(encoding="utf-8")) if args.capabilities else None
    problems = schema.check_conversation(conv) + (schema.check_capabilities(caps) if caps else []) + \
        schema.check_prediction(pred, conv, caps)
    print(json.dumps({"ok": not problems, "problems": problems}, indent=1))
    return 0 if not problems else 2


def selftest(_args=None) -> int:
    import pytest
    return pytest.main(["-q", "-p", "no:cacheprovider", str(ROOT / "tests")])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ambient_eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate")
    r = sub.add_parser("run")
    r.add_argument("--adapter", required=True, choices=["mock", "mock-physician-only", "configured-ai", "scribe-replay",
                                                         "replay", "service-cmd", "service-url"])
    r.add_argument("--split", default="dev", choices=["dev", "heldout"])
    r.add_argument("--out", required=True)
    r.add_argument("--replay")
    r.add_argument("--replay-capabilities")
    r.add_argument("--service-cmd")
    r.add_argument("--service-url")
    r.add_argument("--model")
    r.add_argument("--allow-paid-api", action="store_true")
    r.add_argument("--allow-drift", action="store_true")
    r.add_argument("--reveal-heldout", action="store_true")
    c = sub.add_parser("compare")
    c.add_argument("baseline")
    c.add_argument("candidate")
    k = sub.add_parser("check-prediction")
    k.add_argument("--conversation", required=True)
    k.add_argument("--prediction", required=True)
    k.add_argument("--capabilities")
    sub.add_parser("selftest")
    args = ap.parse_args(argv)
    return {"validate": validate, "run": run, "compare": compare, "check-prediction": check_prediction,
            "selftest": selftest}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
