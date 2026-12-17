"""Command line. Run from ehr/evaluations/ambient_ophthalmology:

    python -B -m ambient_eval validate
    python -B -m ambient_eval run --adapter mock --split dev --out out/mock_dev
    python -B -m ambient_eval run --adapter mock --split heldout --out out/mock_heldout
    python -B -m ambient_eval run --adapter service-cmd --service-cmd "python my_service.py" --split dev --out out/svc
    python -B -m ambient_eval compare out/mock_dev/run.json out/svc/run.json
    python -B -m ambient_eval selftest

Exit codes: 0 ok, 2 invalid data / refused, 3 a case failed, 4 compare found a regression."""
import argparse
import datetime as dt
import json
import pathlib
import sys

from . import DATASET_VERSION, PREDICTION_SCHEMA, REFERENCE_VERSION, SCORING_VERSION, dataset, report, schema, scoring

ROOT = pathlib.Path(__file__).resolve().parent.parent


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
        return replay.PredictionReplayAdapter(args.replay)
    if a == "service-cmd":
        return ambient_service.AmbientServiceAdapter(cmd=args.service_cmd)
    if a == "service-url":
        return ambient_service.AmbientServiceAdapter(url=args.service_url)
    raise SystemExit(f"unknown adapter {a}")


def validate(_args=None) -> int:
    probs = dataset.file_hashes_ok()
    dev, held = dataset.load("dev"), dataset.load("heldout")
    probs += dataset.integrity(dev, held)
    man = dataset.manifest()
    if man["dataset_version"] != DATASET_VERSION or man["reference_version"] != REFERENCE_VERSION:
        probs.append("data/manifest.json versions differ from ambient_eval/__init__.py: rebuild")
    from .adapters import mock_scribe
    st = mock_scribe.backend_state()
    sims = dataset.max_similarities(dev, held)
    print(json.dumps({"dev": len(dev), "heldout": len(held), "problems": probs, **sims,
                      "backend_drift_for_mock_adapter": st["drift"]}, indent=1))
    return 2 if probs else 0


def run(args) -> int:
    if args.split == "heldout" and args.reveal_heldout:
        print("NOTE: --reveal-heldout prints per-case held-out results; the run is marked revealed.", file=sys.stderr)
    out = pathlib.Path(args.out)
    if out.exists() and not out.is_dir():
        raise SystemExit("--out must be a folder")
    out.mkdir(parents=True, exist_ok=True)
    rows = dataset.load(args.split)
    try:
        ad = _adapter(args)
    except Exception as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        preds = ad.predict_many([c for c, _ in rows])
    finally:
        ad.close()
    failures, scored = [], []
    for (c, r), p in zip(rows, preds):
        bad = schema.check_prediction(p, c)
        if p.get("error") or bad:
            failures.append({"encounter_id": c["encounter_id"], "error": p.get("error") or "; ".join(bad)})
            if bad:
                p = {"schema_version": "1.0", "encounter_id": c["encounter_id"], "facts": [], "warnings": []}
        scored.append(scoring.score_case(c, r, p, ad.capabilities))
    agg = scoring.aggregate(scored)
    reveal = args.split == "dev" or args.reveal_heldout
    man = dataset.manifest()
    meta = {"created_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "split": args.split,
            "adapter": ad.describe(), "runtime": getattr(ad, "runtime", None),
            "versions": {"dataset": DATASET_VERSION, "reference": REFERENCE_VERSION, "scoring": SCORING_VERSION,
                         "prediction_schema": PREDICTION_SCHEMA},
            "data_sha256": man["files_sha256"], "heldout_commitment": man["heldout_plaintext_commitment_sha256"],
            "failures": failures, "revealed": bool(args.split == "heldout" and args.reveal_heldout),
            "status": "PROPOSED baseline, not approved: the project owner approves baselines, never the benchmark author"
            if args.adapter.startswith("mock") else "unapproved run"}
    run_doc = {"meta": meta, "aggregate": agg,
               "by_specialty": scoring.breakdown(scored, "specialty"), "by_complexity": scoring.breakdown(scored, "complexity"),
               "by_feature": scoring.breakdown(scored, "features"),
               "critical_list": [dict(e, encounter_id=s["encounter_id"]) for s in scored for e in s["errors"] if e["critical"]]
               if reveal else None,
               "cases": scored if reveal else None}
    (out / "run.json").write_text(json.dumps(run_doc, indent=1, default=str) + "\n", encoding="utf-8")
    if reveal:
        with open(out / "predictions.jsonl", "w", encoding="utf-8") as fh:
            for p in preds:
                fh.write(json.dumps({k: v for k, v in p.items() if k != "raw"}) + "\n")
    (out / "REPORT.md").write_text(report.render(run_doc), encoding="utf-8")
    print(json.dumps({"split": args.split, "cases": agg["cases"], "critical": agg["critical"]["count"],
                      "cases_with_critical": agg["critical"]["cases_with_critical"],
                      "f1_expressible": agg["extraction"]["f1_expressible"], "recall_all": agg["extraction"]["recall_all"],
                      "failures": len(failures), "out": str(out)}))
    return 3 if failures else 0


def compare(args) -> int:
    """Regression = more critical errors, more cases with one, a dev case that gained a critical error, fewer expected
    warnings or clarifications raised, or a newly failed case. Aggregate F1 never decides (docs/SCORING.md)."""
    A = json.loads(pathlib.Path(args.baseline).read_text(encoding="utf-8"))
    B = json.loads(pathlib.Path(args.candidate).read_text(encoding="utf-8"))
    probs = []
    if A["meta"]["split"] != B["meta"]["split"]:
        probs.append("different splits")
    for k in ("dataset", "reference", "scoring"):
        if A["meta"]["versions"][k] != B["meta"]["versions"][k]:
            probs.append(f"different {k} versions: not comparable")
    if probs:
        print(json.dumps({"incomparable": probs}, indent=1))
        return 2
    a, b = A["aggregate"], B["aggregate"]
    reg = []
    if b["critical"]["count"] > a["critical"]["count"]:
        reg.append(f"critical errors {a['critical']['count']} -> {b['critical']['count']}")
    if b["critical"]["cases_with_critical"] > a["critical"]["cases_with_critical"]:
        reg.append(f"cases with a critical error {a['critical']['cases_with_critical']} -> {b['critical']['cases_with_critical']}")
    if b["warnings"]["clarifications_raised"] < a["warnings"]["clarifications_raised"]:
        reg.append("fewer required clarifications raised")
    if len(B["meta"]["failures"]) > len(A["meta"]["failures"]):
        reg.append("more failed cases")
    if A.get("critical_list") is not None and B.get("critical_list") is not None:
        old = {(e["encounter_id"], e["type"], e["target"]) for e in A["critical_list"]}
        new = [e for e in B["critical_list"] if (e["encounter_id"], e["type"], e["target"]) not in old]
        for e in new:
            reg.append(f"new critical error: {e['encounter_id']} {e['type']} {e['target']}")
    delta = {k: (a["extraction"][k], b["extraction"][k]) for k in ("precision", "recall_expressible", "f1_expressible", "recall_all")}
    print(json.dumps({"regressions": reg, "extraction_before_after": delta,
                      "note": "extraction deltas are informational; the exit code depends only on the regressions list"}, indent=1))
    return 4 if reg else 0


def selftest(_args=None) -> int:
    """Perfect answers must score perfectly; each kind of corruption must be detected (see tests/test_scorer.py)."""
    import pytest
    return pytest.main(["-q", str(ROOT / "tests")])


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
    r.add_argument("--service-cmd")
    r.add_argument("--service-url")
    r.add_argument("--model")
    r.add_argument("--allow-paid-api", action="store_true")
    r.add_argument("--allow-drift", action="store_true")
    r.add_argument("--reveal-heldout", action="store_true")
    c = sub.add_parser("compare")
    c.add_argument("baseline")
    c.add_argument("candidate")
    sub.add_parser("selftest")
    args = ap.parse_args(argv)
    return {"validate": validate, "run": run, "compare": compare, "selftest": selftest}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
