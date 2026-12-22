"""Pipeline evaluation command line. Run from ehr/evaluations/ambient_ophthalmology (docs/PIPELINE.md):

    python -B -m pipeline_eval validate
    python -B -m pipeline_eval audio --split dev
    python -B -m pipeline_eval asr --split dev --engine simulated|whisper [--cut segments|chunked] --out out/asr_dev
    python -B -m pipeline_eval review --split dev --out out/review_dev
    python -B -m pipeline_eval extraction --split dev --mode simulated --out out/extract_dev
    python -B -m pipeline_eval extraction --split dev --mode anthropic --allow-paid-api --max-cost-usd 2 --out out/claude_dev
    python -B -m pipeline_eval e2e --split dev --asr whisper --mode simulated --out out/e2e_dev
    python -B -m pipeline_eval report out/* --md docs/PIPELINE_RESULTS_GENERATED.md

Stages are measured separately: asr (speech -> words), extraction (perfect words -> clinical facts, via the production
ambient service), review (perfect facts with one injected discrepancy -> does the review point at it), e2e (audio ->
words -> facts). Every run records whether its numbers are SIMULATED (no AI model) or REAL (a real model ran).

Real model calls are opt-in: --allow-paid-api, an explicit --max-cost-usd (<= the hard ceiling), and
ANTHROPIC_API_KEY in the shell. Otherwise the run is refused before any call and a "blocked" record is written.
The held-out split reports aggregates only (no per-case text) and must never be used to change production logic.

Exit codes: 0 ok; 2 refused (integrity preflight failed, or paid run blocked); 3 run finished incomplete."""
import argparse
import datetime as dt
import hashlib
import json
import pathlib
import sys

from ambient_eval import scoring
from ambient_eval.adapters.base import Adapter

from . import (HARD_COST_CEILING_USD, PIPELINE_DATASET_VERSION, PIPELINE_METRICS_VERSION, RUN_FORMAT, asr, asr_metrics,
               audio, dataset, extract, inject, metrics)

ROOT = pathlib.Path(__file__).resolve().parent.parent
CAPS = Adapter.capabilities
HELDOUT_NOTE = "held-out split: aggregates only; never used to change production logic"


def _rows(split):
    return dataset.load(split)


def _header(args, stage, kind, extra=None) -> dict:
    man = (ROOT / "pipeline_data" / "manifest.json").read_bytes()
    h = {"format": RUN_FORMAT, "stage": stage, "split": args.split, "kind": kind,
         "created_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
         "dataset_version": PIPELINE_DATASET_VERSION, "metrics_version": PIPELINE_METRICS_VERSION,
         "dataset_manifest_sha256": hashlib.sha256(man).hexdigest(), "scoring_version": scoring_version(),
         "command": "python -B -m pipeline_eval " + " ".join(sys.argv[1:]),
         "synthetic_only": True, "note": metrics.METRICS_NOTE}
    if args.split == "heldout":
        h["heldout_rule"] = HELDOUT_NOTE
    h.update(extra or {})
    return h


def scoring_version():
    from ambient_eval import SCORING_VERSION
    return SCORING_VERSION


def _write(out: str, run: dict) -> int:
    d = pathlib.Path(out)
    d.mkdir(parents=True, exist_ok=True)
    (d / "run.json").write_text(json.dumps(run, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {d / 'run.json'}")
    return 3 if run.get("incomplete") else 0


def _score(rows, preds, caps=CAPS):
    refs = {c["encounter_id"]: r for c, r, _ in rows}
    scored = []
    for (conv, ref, _), p in zip(rows, preds):
        scored.append(scoring.score_case(conv, ref, p, caps))
    return scored, refs


def _extraction_block(rows, ext, caps=CAPS, dev=True) -> dict:
    preds = [r["prediction"] for r in ext["results"]]
    scored, refs = _score(rows, preds, caps)
    agg = scoring.aggregate(scored)
    blk = {"aggregate_frozen_scorer": agg, "categories": metrics.categories(scored, refs),
           "warnings": metrics.warnings_quality(scored), "burden": metrics.burden(scored),
           "runtime": metrics.runtime(ext["results"]), "by_complexity": scoring.breakdown(scored, "complexity"),
           "by_feature": scoring.breakdown(scored, "features"), "backend": ext["backend"],
           "mapping_version": ext["mapping_version"], "worker": ext["summary"],
           "mapping_drops": sum(len(r.get("mapping_notes") or []) for r in ext["results"]),
           "quarantined_facts": sum(len((r.get("native_processing") or {}).get("quarantined") or []) for r in ext["results"])}
    if dev:   # failure examples: development split only
        ex = []
        for s, (conv, ref, _) in zip(scored, rows):
            for e in s["errors"]:
                if e.get("critical") or e["type"] in ("laterality", "medication", "unsupported", "negation"):
                    ex.append({"encounter_id": s["encounter_id"], "type": e["type"], "target": e["target"],
                               "critical": e.get("critical"), "warned": e.get("flagged"), "detail": str(e.get("detail"))[:160]})
        blk["failure_examples"] = ex[:25]
        blk["per_case"] = [{"encounter_id": s["encounter_id"], "errors": len(s["errors"]),
                            "critical": sum(1 for e in s["errors"] if e.get("critical")),
                            "false_positive_warnings": s["effort"]["unnecessary_warnings"],
                            "estimated_seconds": s["effort"]["estimated_seconds"]} for s in scored]
    return blk


def _paid_or_blocked(args, stage):
    """None when the run may proceed; else writes a blocked record and returns exit code 2."""
    if args.mode != "anthropic":
        return None
    try:
        args.cap = extract.check_paid(args.allow_paid_api, args.max_cost_usd, args.model)
        return None
    except extract.PaidCallsRefused as exc:
        print(f"REFUSED before any model call: {exc}", file=sys.stderr)
        run = _header(args, stage, "real", {"status": "blocked", "blocked_reason": str(exc), "model": args.model,
                                            "max_cost_usd": args.max_cost_usd, "hard_ceiling_usd": HARD_COST_CEILING_USD})
        _write(args.out, run)
        return 2


def cmd_validate(args):
    errs = dataset.verify()
    for e in errs:
        print("FAIL", e)
    if not errs:
        dev, held = _rows("dev"), _rows("heldout")
        print(f"ok: {len(dev)} dev + {len(held)} held-out conversations; similarity {dataset.similarity_summary(dev, held)}")
    return 2 if errs else 0


def cmd_audio(args):
    man = audio.build(_rows(args.split), args.split, force=args.force)
    print(json.dumps({"files": len(man["files"]), "seconds": round(sum(f["duration_s"] for f in man["files"].values()), 1),
                      "espeak": man["espeak"]}))
    return 0


def cmd_asr(args):
    rows = _rows(args.split)
    try:
        out = asr.transcribe(rows, args.split, args.engine, args.cut, args.whisper_model_dir)
    except asr.WhisperUnavailable as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        _write(args.out, _header(args, "asr", "real", {"status": "blocked", "blocked_reason": str(exc), "engine": args.engine}))
        return 2
    kind = {"oracle": "oracle", "simulated": "simulated"}.get(args.engine, "real")
    run = _header(args, "asr", kind, {"engine": args.engine, "cut": args.cut, "audio_manifest": _audio_manifest(args.split),
                                      "metrics": asr_metrics.summarize(out)})
    if args.split == "dev":
        run["examples"] = asr_metrics.examples(out)
    if args.save_transcripts:
        run["transcripts"] = out["cases"] if args.split == "dev" else "withheld (held-out)"
    return _write(args.out, run)


def _audio_manifest(split):
    p = audio.CACHE / split / "manifest.json"
    if not p.exists():
        return None
    m = json.loads(p.read_text())
    return {"audio_version": m["audio_version"], "espeak": m["espeak"],
            "files_sha256": hashlib.sha256(json.dumps(m["files"], sort_keys=True).encode()).hexdigest()}


def cmd_review(args):
    rows = _rows(args.split)
    cases, meta = [], []
    for conv, ref, _ in rows:
        clean, vs = inject.variants(conv, ref, seed=args.seed)
        cases.append({"conv": conv, "planned": clean})
        meta.append((conv, ref, None))
        for plan, rec in vs:
            cases.append({"conv": conv, "planned": plan})
            meta.append((conv, ref, rec))
    ext = extract.run(cases, "inject")
    clean_scored, held, results, clean_rows = {}, {}, [], []
    for (conv, ref, rec), r in zip(meta, ext["results"]):
        s = scoring.score_case(conv, ref, r["prediction"], CAPS)
        q = (r.get("native_processing") or {}).get("quarantined") or []
        if rec is None:
            clean_scored[ref["encounter_id"]], held[ref["encounter_id"]] = s, q
            clean_rows.append((s, r))
        elif not r.get("ok"):
            results.append(dict(rec, outcome="failed", encounter_id=ref["encounter_id"]))
        else:
            x = inject.classify(rec, clean_scored[ref["encounter_id"]], s, held[ref["encounter_id"]], q)
            results.append(dict(x, encounter_id=ref["encounter_id"]))
    cs = [s for s, _ in clean_rows]
    refs = {c["encounter_id"]: r for c, r, _ in rows}
    reasons = {}
    for _, r in clean_rows:
        for q in (r.get("native_processing") or {}).get("quarantined") or []:
            for why in q.get("reasons") or []:
                k = why.split(":")[0].split(" (")[0]
                reasons[k] = reasons.get(k, 0) + 1
    run = _header(args, "review", "simulated", {
        "what": "real service code path (ClaudeExtractor -> grounding -> reconcile -> review) with a FAKE client that "
                "returns reference facts (+ one injected discrepancy); no model ran",
        "inject_version": inject.INJECT_VERSION, "seed": args.seed, "backend": ext["backend"],
        "clean": {"aggregate_frozen_scorer": scoring.aggregate(cs), "categories": metrics.categories(cs, refs),
                  "warnings": metrics.warnings_quality(cs), "burden": metrics.burden(cs),
                  "quarantine_reasons_on_correct_facts": dict(sorted(reasons.items(), key=lambda x: -x[1]))},
        "injection": metrics.injection_summary(results),
        "incomplete": any(r["outcome"] == "failed" for r in results) or not ext["summary"].get("ok")})
    if args.split == "dev":
        run["injection_rows"] = results
    return _write(args.out, run)


def cmd_extraction(args):
    blocked = _paid_or_blocked(args, "extraction")
    if blocked is not None:
        return blocked
    rows = _rows(args.split)
    cases = [{"conv": conv} for conv, _, _ in rows]
    ext = extract.run(cases, args.mode, model=args.model if args.mode == "anthropic" else None, cap_usd=getattr(args, "cap", 0.0))
    kind = "real" if args.mode == "anthropic" else "simulated"
    run = _header(args, "extraction", kind, {"mode": args.mode, "model": args.model if kind == "real" else
                                             "none (keyword rules, labelled simulated)", "transcript": "oracle (the written conversation)",
                                             "max_cost_usd": getattr(args, "cap", None)})
    run["extraction"] = _extraction_block(rows, ext, dev=args.split == "dev")
    run["incomplete"] = run["extraction"]["runtime"]["case_failures"]["k"] > 0 or not ext["summary"].get("ok")
    return _write(args.out, run)


def cmd_e2e(args):
    blocked = _paid_or_blocked(args, "e2e")
    if blocked is not None:
        return blocked
    rows = _rows(args.split)
    try:
        tr = asr.transcribe(rows, args.split, args.asr, args.cut, args.whisper_model_dir)
    except asr.WhisperUnavailable as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        _write(args.out, _header(args, "e2e", "real", {"status": "blocked", "blocked_reason": str(exc), "asr": args.asr}))
        return 2
    cases = [{"conv": asr.as_conversation(conv["encounter_id"], tr["cases"][conv["encounter_id"]]["segments"])}
             for conv, _, _ in rows]
    ext = extract.run(cases, args.mode, model=args.model if args.mode == "anthropic" else None, cap_usd=getattr(args, "cap", 0.0))
    caps = dict(CAPS, reports=dict(CAPS["reports"], segments=args.cut == "segments"))
    kind = "real" if (args.mode == "anthropic" or args.asr == "whisper") else "simulated"
    run = _header(args, "e2e", kind, {"asr": args.asr, "cut": args.cut, "mode": args.mode,
                                      "parts": {"asr": "real" if args.asr == "whisper" else args.asr,
                                                "extraction": "real" if args.mode == "anthropic" else "simulated"},
                                      "asr_metrics": asr_metrics.summarize(tr), "audio_manifest": _audio_manifest(args.split)})
    run["extraction"] = _extraction_block(rows, ext, caps, dev=args.split == "dev")
    run["incomplete"] = run["extraction"]["runtime"]["case_failures"]["k"] > 0 or not ext["summary"].get("ok")
    return _write(args.out, run)


def cmd_report(args):
    from . import report
    runs = []
    for p in args.runs:
        f = pathlib.Path(p) / "run.json" if pathlib.Path(p).is_dir() else pathlib.Path(p)
        if f.exists() and f.suffix == ".json":
            runs.append(json.loads(f.read_text(encoding="utf-8")))
    md = report.markdown(runs)
    if args.md:
        pathlib.Path(args.md).write_text(md, encoding="utf-8")
        print(f"wrote {args.md}")
    else:
        print(md)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pipeline_eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate")
    a = sub.add_parser("audio")
    a.add_argument("--split", choices=["dev", "heldout"], required=True)
    a.add_argument("--force", action="store_true")
    for name in ("asr", "review", "extraction", "e2e"):
        p = sub.add_parser(name)
        p.add_argument("--split", choices=["dev", "heldout"], required=True)
        p.add_argument("--out", required=True)
        if name in ("asr", "e2e"):
            p.add_argument("--cut", choices=["segments", "chunked"], default="segments")
            p.add_argument("--whisper-model-dir", default=None, help="local copy of onnx-community/whisper-base.en")
        if name == "asr":
            p.add_argument("--engine", choices=["oracle", "simulated", "whisper"], required=True)
            p.add_argument("--save-transcripts", action="store_true")
        if name == "e2e":
            p.add_argument("--asr", choices=["oracle", "simulated", "whisper"], required=True)
        if name == "review":
            p.add_argument("--seed", type=int, default=0)
        if name in ("extraction", "e2e"):
            p.add_argument("--mode", choices=["simulated", "anthropic"], default="simulated")
            p.add_argument("--model", default=extract.DEFAULT_MODEL)
            p.add_argument("--allow-paid-api", action="store_true")
            p.add_argument("--max-cost-usd", type=float, default=None)
    r = sub.add_parser("report")
    r.add_argument("runs", nargs="+")
    r.add_argument("--md")
    args = ap.parse_args(argv)
    if args.cmd not in ("validate", "report"):
        errs = dataset.verify()
        if errs:
            print("integrity preflight failed: " + "; ".join(errs[:5]), file=sys.stderr)
            return 2
    return globals()["cmd_" + args.cmd](args)
