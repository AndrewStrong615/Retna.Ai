"""Runs: input extraction (reference-free), baseline / replay evaluation, mutations, final-review simulation, compare."""
import datetime as dt
import json
import pathlib
import platform
import subprocess
import sys

from . import CASE_SCHEMA_VERSION, DATASET_VERSION, PRED_SCHEMA_VERSION, RUN_SCHEMA_VERSION, SCORING_VERSION, BASE_SHA, dataset, fixtures, scoring
from .runner import Runtime

HIGH_PRIORITY = {"wrong_eye", "bilateral_overexpansion", "invented_normal", "unsupported_fact", "definite_on_unresolved",
                 "unsupported_side", "wrong_time_context", "superseded_value_kept", "forbidden_claim", "incorrect_negation",
                 "unsupported_order", "unsupported_medication", "medication_instruction_error", "unsupported_procedure", "unsupported_diagnostic"}
EXIT = {"ok": 0, "invalid_data": 2, "execution_failure": 3, "regression": 4, "strict_policy": 5}


class DataError(Exception):
    pass


def inputs_for(cases):
    """The ONLY case content the system under test receives: id, masked text, technician baseline."""
    return [{"id": c["id"], "text": c["dictation_scored"], "baseline": c["technician_baseline"]} for c in cases]


def git_head():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=dataset.DATA, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return None


def meta_for(mode, runtime_info, rt, cases, label_extra=None, argv=None):
    return {"run_schema_version": RUN_SCHEMA_VERSION, "mode": mode, "scoring_version": SCORING_VERSION, "dataset_version": DATASET_VERSION,
            "dataset_digest": dataset.digest(), "n_dataset_cases": len(cases), "base_sha": BASE_SHA, "head_sha": git_head(),
            "backend_state": rt.info["backend_state"], "backend_approved_updates": rt.info["approved_updates"], "provider_label": (label_extra or runtime_info["label"]),
            "prompt_version": runtime_info["prompt_version"], "provider": runtime_info["provider"],
            "model_identity": "none (offline keyword parser, not an AI model)" if mode == "mock" else "not evaluated (replayed supplied outputs)",
            "real_claude_accuracy": "not evaluated", "python": platform.python_version(), "command": " ".join(argv or sys.argv),
            "started": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "worker_runtime": runtime_info}


def _finish(cases, outs, mode, rt, info, label=None, argv=None):
    by = {o["id"]: o for o in outs}
    results, timings = {}, {"parse_ms": [], "review_ms": [], "validate_ms": []}
    for c in cases:
        o = by.get(c["id"])
        if o is None:
            res = scoring.score_case(c, None, [], [])
            res["status"] = "missing"; res["error"] = "no output for this case"
        elif not o.get("ok"):
            res = scoring.score_case(c, None, [], [])
            res["error"] = o.get("error")
        else:
            res = scoring.score_case(c, o["candidate"], o["review"], o["review_before"])
            res["candidate"] = o["candidate"]
            res["app_review"] = o["review"]
            res["provider_review"] = o["review_before"]
        for k in timings:
            if o and k in o:
                timings[k].append(o[k])
        results[c["id"]] = res
    failures = [{"case_id": cid, "status": r["status"], "error": r.get("error")} for cid, r in results.items() if r["status"] != "scored"]
    return {"meta": meta_for(mode, info, rt, cases, label, argv), "cases": results, "summaries": summarize(cases, results, timings),
            "failures": failures, "timings_raw": timings}


def summarize(cases, results, timings=None):
    out = {}
    for name, ids in (("all", None), ("development", "development"), ("regression", "regression")):
        sel = [r for r in results.values() if ids is None or r["split"] == ids]
        out[name] = scoring.aggregate(sel, timings if name == "all" else None)
    return out


def run_baseline(cases, allow_drift=False, argv=None):
    with Runtime(allow_drift) as rt:
        o = rt.call("structure", inputs_for(cases))
        return _finish(cases, o["results"], "mock", rt, o["runtime"], argv=argv)


def read_predictions(path, cases) -> dict[str, dict]:
    ids = {c["id"] for c in cases}
    seen, out = {}, {}
    for n, line in enumerate(pathlib.Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise DataError(f"{path} line {n}: not JSON ({e})")
        if not isinstance(row, dict):
            raise DataError(f"{path} line {n}: not an object")
        if row.get("schema_version") != PRED_SCHEMA_VERSION:
            raise DataError(f"{path} line {n}: schema_version {row.get('schema_version')!r}, expected {PRED_SCHEMA_VERSION}")
        if row.get("dataset_version") != DATASET_VERSION:
            raise DataError(f"{path} line {n}: dataset_version {row.get('dataset_version')!r}, expected {DATASET_VERSION}")
        cid = row.get("case_id")
        if cid not in ids:
            raise DataError(f"{path} line {n}: unexpected case_id {cid!r}")
        if cid in seen:
            raise DataError(f"{path} line {n}: duplicate prediction for {cid} (first on line {seen[cid]})")
        if not isinstance(row.get("prediction"), dict):
            raise DataError(f"{path} line {n}: {cid} has no prediction object")
        seen[cid] = n
        out[cid] = row
    missing = sorted(ids - set(out))
    if missing:
        raise DataError(f"{path}: missing predictions for {len(missing)} cases, e.g. {missing[:5]}")
    return out


def run_replay(cases, pred_path, allow_drift=False, argv=None):
    preds = read_predictions(pred_path, cases)
    labels = {r.get("meta", {}).get("label") for r in preds.values()}
    label = "replay: " + (", ".join(sorted(str(x) for x in labels if x)) or "unlabelled synthetic predictions")
    with Runtime(allow_drift) as rt:
        items = [dict(i, candidate=preds[i["id"]]["prediction"]) for i in inputs_for(cases)]
        o = rt.call("review", items)
        return _finish(cases, o["results"], "replay", rt, o["runtime"], label=label, argv=argv)


def predictions_file_from_controls(cases, path, label="synthetic clean controls"):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for c in cases:
            f.write(json.dumps({"schema_version": PRED_SCHEMA_VERSION, "dataset_version": DATASET_VERSION, "case_id": c["id"],
                                "prediction": fixtures.build_control(c), "meta": {"label": label}}, sort_keys=True) + "\n")


# ------------------------------------------------------------------ mutations

def _evaluate(rt, cases_by_id, preds: dict[str, dict]):
    """preds: key -> (case_id, prediction). Returns key -> scored result."""
    items = [{"id": k, "text": cases_by_id[cid]["dictation_scored"], "baseline": cases_by_id[cid]["technician_baseline"], "candidate": p}
             for k, (cid, p) in preds.items()]
    o = rt.call("review", items)
    res = {}
    for r in o["results"]:
        cid = preds[r["id"]][0]
        res[r["id"]] = scoring.score_case(cases_by_id[cid], r["candidate"], r["review"], r["review_before"]) if r.get("ok") else \
            dict(scoring.score_case(cases_by_id[cid], None, [], []), error=r.get("error"))
    return res, o["runtime"]


def clean_control(res) -> bool:
    return res["status"] == "scored" and not res["errors"] and all(f["outcome"] in ("tp", "safe_abstention") for f in res["facts"]) \
        and all(e["semantic"] for e in res["evidence"] if e["value_correct"])


def detected(res, mutant) -> bool:
    want = mutant["expect_error"]
    if want == "evidence_not_verbatim":
        return any(e["value_correct"] and not e["verbatim"] for e in res["evidence"])
    if want == "evidence_unsupported":
        return any(e["value_correct"] and e["verbatim"] and not e["semantic"] for e in res["evidence"])
    return any(e["class"] == want for e in res["errors"])


def app_caught(res, mutant) -> bool:
    want = mutant["expect_error"]
    if want.startswith("evidence_"):
        bad = {e["field"] for e in res["evidence"] if e["value_correct"] and (not e["verbatim"] or not e["semantic"])}
        return any(a["field"] in bad and a["kind"] in ("unsupported", "laterality") for a in res["review"]["app_items"])
    return any(e["class"] == want and a["alerted"] for e, a in zip(res["errors"], res["review"]["errors_alerted"]))


def run_mutations(cases, allow_drift=False, argv=None):
    by_id = {c["id"]: c for c in cases}
    with Runtime(allow_drift) as rt:
        ctrl, info = _evaluate(rt, by_id, {c["id"]: (c["id"], fixtures.build_control(c)) for c in cases})
        clean = {k for k, r in ctrl.items() if clean_control(r)}
        muts = fixtures.make_mutants(cases, clean)
        scored, _ = _evaluate(rt, by_id, {m["mutant_id"]: (m["case_id"], m["prediction"]) for m in muts})
        rows = []
        for m in muts:
            r = scored[m["mutant_id"]]
            rows.append({"mutant_id": m["mutant_id"], "class": m["class"], "case_id": m["case_id"], "category": by_id[m["case_id"]]["category"],
                         "split": by_id[m["case_id"]]["split"], "expect_error": m["expect_error"], "description": m["description"],
                         "evaluator_detected": detected(r, m), "app_caught": app_caught(r, m),
                         "app_blocking_items": [f"{a['kind']}:{a['field']}" for a in r["review"]["app_items"] if a["blocking"]],
                         "control_blocking_items": [f"{a['kind']}:{a['field']}" for a in ctrl[m["case_id"]]["review"]["app_items"] if a["blocking"]]})
        by_class = {}
        for r in rows:
            d = by_class.setdefault(r["class"], {"mutants": 0, "evaluator_detected": 0, "app_caught": 0, "app_missed": 0})
            d["mutants"] += 1
            d["evaluator_detected"] += r["evaluator_detected"]
            d["app_caught"] += r["app_caught"]
            d["app_missed"] += r["evaluator_detected"] and not r["app_caught"]
        return {"meta": meta_for("mutations", info, rt, cases, "synthetic mutations of clean controls (not provider output)", argv),
                "controls": {"cases": len(ctrl), "clean": len(clean), "unclean": sorted(set(ctrl) - clean)},
                "mutants": rows, "by_class": by_class,
                "totals": {"mutants": len(rows), "evaluator_detected": sum(r["evaluator_detected"] for r in rows),
                           "app_caught": sum(r["app_caught"] for r in rows),
                           "app_missed_of_detected": sum(r["evaluator_detected"] and not r["app_caught"] for r in rows)}}


# ------------------------------------------------------------------ final review simulation

def _final_scenarios(cases, clean_ids):
    """Scenarios on copies of clean controls. Each: name, case, candidate, final, on_file, desired (text), check(report)->bool."""
    out = []
    pool = [c for c in sorted(cases, key=lambda x: x["id"]) if c["id"] in clean_ids and not c["partner"]]

    def pick(pred, n=3):
        got = []
        for c in pool:
            if pred(c) and len(got) < n:
                got.append(c)
        return got
    for c in pick(lambda c: any(f["field"].endswith(("_od", "_os")) for f in c["expect"]["exam"])):
        cand = fixtures.build_control(c)
        f = next(x["field"] for x in c["expect"]["exam"])
        final = dict(cand["findings"]); final[f] = "physician-corrected wording"
        out.append(("physician_correction", c, cand, final, {}, "provenance=physician and a 'changed' correction recorded",
                    lambda r, f=f: r["provenance"].get(f, {}).get("source") == "physician" and any(x["field"] == f and x["change"] == "changed" for x in r["corrections"])))
    for c in pick(lambda c: True):
        cand = fixtures.build_control(c)
        cand["findings"]["iris_od"] = "normal"       # an unsupported draft field the physician then removes
        final = {k: v for k, v in cand["findings"].items() if k != "iris_od"}
        out.append(("removed_field", c, cand, final, {}, "iris_od removed: its 'unsupported' item no longer open",
                    lambda r: not any("iris_od" in m for m in r["open"]) and any(x["field"] == "iris_od" and x["change"] == "removed" for x in r["corrections"])))
    for c in pick(lambda c: c["expect"]["assessment"]["dictated"]):
        cand = fixtures.build_control(c)
        final = {k: v for k, v in cand["findings"].items() if k != "assessment_text"}
        out.append(("missing_assessment", c, cand, final, {}, "a required-before-signing message", lambda r: bool(r["required"])))
    for c in pick(lambda c: any(f["field"].endswith(("_od", "_os")) and not any(g["field"] == f["field"][:-2] + ("os" if f["field"].endswith("od") else "od") for g in c["expect"]["exam"]) for f in c["expect"]["exam"])):
        cand = fixtures.build_control(c)
        f = next(x["field"] for x in c["expect"]["exam"] if x["field"].endswith(("_od", "_os")) and not any(g["field"] == fixtures._swap(x["field"]) for g in c["expect"]["exam"]))
        final = {k: v for k, v in cand["findings"].items() if k != f}
        final[fixtures._swap(f)] = cand["findings"][f]
        out.append(("wrong_side_entry", c, cand, final, {}, f"physician files {f}'s finding under {fixtures._swap(f)}: an open laterality item or other alert",
                    lambda r, f=f: bool(r["open"]) and any(i["kind"] == "laterality" and i["field"] == fixtures._swap(f) for i in r["items"])))
    for c in pick(lambda c: True):
        cand = fixtures.build_control(c)
        final = dict(cand["findings"]); final["pupils_od"] = "sluggish"
        out.append(("changed_technician_value", c, cand, final, {"pupils_od": "round and reactive"}, "contradiction vs the technician's pupils value",
                    lambda r: any("pupils_od" in m for m in r["open"])))
    return out


def run_final_sim(cases, allow_drift=False, argv=None):
    by_id = {c["id"]: c for c in cases}
    with Runtime(allow_drift) as rt:
        ctrl, _ = _evaluate(rt, by_id, {c["id"]: (c["id"], fixtures.build_control(c)) for c in cases})
        clean = {k for k, r in ctrl.items() if clean_control(r)}
        sc = _final_scenarios(cases, clean)
        items = [{"id": f"{n}:{c['id']}", "candidate": cand, "final": {k: v for k, v in final.items()}, "text": c["dictation_scored"],
                  "on_file": dict({k: v for k, v in c["technician_baseline"].items() if k.startswith(("iop_", "va_"))}, **onf)}
                 for n, c, cand, final, onf, _, _ in sc]
        o = rt.call("final", items)
        rows = []
        for (n, c, cand, final, onf, desired, check), r in zip(sc, o["results"]):
            if not r.get("ok"):
                rows.append({"scenario": n, "case_id": c["id"], "error": r.get("error"), "desired": desired, "as_desired": False})
                continue
            rep = r["report"]
            rows.append({"scenario": n, "case_id": c["id"], "desired": desired, "as_desired": bool(check(rep)), "open": rep["open"],
                         "required": rep["required"], "corrections": rep["corrections"],
                         "provenance_of_changed_fields": {k: v["source"] for k, v in rep["provenance"].items() if v["source"] != "dictation"}})
        by = {}
        for r in rows:
            d = by.setdefault(r["scenario"], {"n": 0, "as_desired": 0})
            d["n"] += 1; d["as_desired"] += r["as_desired"]
        return {"meta": meta_for("final_review_simulation", o["runtime"], rt, cases, "signing.review_final on copied synthetic candidates", argv),
                "scope_note": "signing.review_final is a pure subset of what /sign enforces (no auth, versions, DB triggers, claim creation).",
                "by_scenario": by, "rows": rows}


# ------------------------------------------------------------------ comparison

def deterministic_view(run):
    """A run without clock, timing and command: what must be identical across two runs."""
    d = json.loads(json.dumps(run))
    for k in ("started", "command", "head_sha", "python"):
        d["meta"].pop(k, None)
    d.pop("timings_raw", None)
    for s in d["summaries"].values():
        s.pop("timing_ms", None)
    return d


def _err_rows(case):
    """{(class, field): [n, alerted, blocking]} from either a full run case or a compact (frozen) one."""
    out = {}
    if "errors" not in case:
        raise DataError("run case has no 'errors'")
    full = case.get("review", {}).get("errors_alerted")
    for i, e in enumerate(case["errors"]):
        a = full[i] if full is not None else e
        if "alerted" not in a or "blocking" not in a:
            raise DataError("run case errors lack alerted/blocking (run is too old: regenerate it)")
        d = out.setdefault((e["class"], e["field"]), [0, 0, 0])
        d[0] += 1; d[1] += bool(a["alerted"]); d[2] += bool(a["blocking"])
    return out


def _compare_mutations(base, new):
    reg, nb = [], {m["mutant_id"]: m for m in new["mutants"]}
    for m in base["mutants"]:
        n = nb.get(m["mutant_id"])
        if n is None:
            reg.append({"type": "mutant_missing", "mutant_id": m["mutant_id"], "class": m["class"], "high_priority": True})
            continue
        for key, typ in (("evaluator_detected", "evaluator_lost_detection"), ("app_caught", "app_lost_alert")):
            if m[key] and not n[key]:
                reg.append({"type": typ, "mutant_id": m["mutant_id"], "class": m["class"], "high_priority": True})
    bc, nc = base["controls"], new["controls"]
    if nc["clean"] < bc["clean"] or nc["cases"] < bc["cases"]:
        reg.append({"type": "controls_not_clean", "baseline": bc["clean"], "candidate": nc["clean"], "high_priority": True})
    return {"compatible": True, "kind": "mutations", "regressions": reg, "new_high_priority_defects": [r for r in reg if r["high_priority"]],
            "totals": {"baseline": base["totals"], "candidate": new["totals"]}}, (EXIT["regression"] if reg else EXIT["ok"])


def compare_runs(base, new):
    """(report, exit_code). Refuses to compare incompatible runs and says exactly why. Decides on per-case safety
    behaviour only, never on aggregate metrics, so an improved F1 cannot hide a lost alert or a failed case.
    Regressions (exit 4): a case missing or no longer scored; fewer cases scored; a new HIGH-PRIORITY error;
    an existing error whose app alert or blocking alert was lost (any class); the same for mutants."""
    why = []
    for k in ("mode", "dataset_version", "dataset_digest", "scoring_version", "provider_label", "prompt_version", "run_schema_version"):
        if base["meta"].get(k) != new["meta"].get(k):
            why.append(f"{k}: baseline {base['meta'].get(k)!r} vs candidate {new['meta'].get(k)!r}")
    if new["meta"].get("backend_state") == "unverified_drift":
        why.append("the candidate ran on backend files that are neither the recorded base nor an approved update")
    if why:
        return {"compatible": False, "reasons": why}, EXIT["invalid_data"]
    if "mutants" in base:
        return _compare_mutations(base, new)
    reg, new_def, resolved, changed = [], [], [], []
    for cid, b in base["cases"].items():
        n = new["cases"].get(cid)
        if n is None:
            reg.append({"case_id": cid, "type": "case_missing", "high_priority": True})
            continue
        if b["status"] == "scored" and n["status"] != "scored":
            reg.append({"case_id": cid, "type": "case_not_scored", "status": n["status"], "high_priority": True})
        eb, en = _err_rows(b), _err_rows(n)
        if eb != en or b["status"] != n["status"]:
            changed.append(cid)
        for (cls, f), (cn, ca, cbk) in sorted(en.items()):
            bn, ba, bbk = eb.get((cls, f), [0, 0, 0])
            hp = cls in HIGH_PRIORITY
            if cn > bn:
                new_def.append({"case_id": cid, "class": cls, "field": f, "high_priority": hp})
                if hp:
                    reg.append({"case_id": cid, "type": "new_high_priority_error", "class": cls, "field": f, "high_priority": True})
            if bn and ca < ba and cn <= bn:
                reg.append({"case_id": cid, "type": "lost_alert", "class": cls, "field": f, "high_priority": hp, "was": ba, "now": ca})
            elif bn and cbk < bbk and cn <= bn:
                reg.append({"case_id": cid, "type": "lost_blocking", "class": cls, "field": f, "high_priority": hp, "was": bbk, "now": cbk})
        for (cls, f), (bn, ba, bbk) in sorted(eb.items()):
            if (cls, f) not in en:
                resolved.append({"case_id": cid, "class": cls, "field": f})
    bcov, ncov = base["summaries"]["all"]["coverage"], new["summaries"]["all"]["coverage"]
    if ncov["scored"] < bcov["scored"] or new["summaries"]["all"]["n_cases"] < base["summaries"]["all"]["n_cases"]:
        reg.append({"type": "coverage_dropped", "baseline": bcov, "candidate": ncov, "high_priority": True})
    delta = {}
    for split in ("all", "development", "regression"):
        a, b = base["summaries"][split]["facts_micro"], new["summaries"][split]["facts_micro"]
        delta[split] = {k: (None if a[k] is None or b[k] is None else b[k] - a[k]) for k in ("precision", "recall", "f1")}
    rep = {"compatible": True, "kind": "baseline", "backend_state": {"baseline": base["meta"].get("backend_state"), "candidate": new["meta"].get("backend_state")}, "regressions": reg, "changed_cases": changed, "new_defects": new_def,
           "resolved_defects": resolved, "new_high_priority_defects": [r for r in reg if r["type"] == "new_high_priority_error"],
           "micro_delta": delta, "coverage": {"baseline": bcov, "candidate": ncov},
           "note": "micro_delta is informational; the exit code never depends on it"}
    return rep, (EXIT["regression"] if reg else EXIT["ok"])


def compact(run):
    """The committed reference: metadata, summaries and per-case status + error labels (no candidates, no text)."""
    c = {cid: {"status": r["status"], "split": r["split"], "category": r["category"],
               "errors": [{"class": e["class"], "field": e["field"], "alerted": bool(a["alerted"]), "blocking": bool(a["blocking"])}
                          for e, a in zip(r["errors"], r["review"].get("errors_alerted", []))]} for cid, r in run["cases"].items()}
    d = {"meta": {k: v for k, v in run["meta"].items() if k not in ("started", "command", "head_sha")}, "summaries": run["summaries"], "cases": c}
    for s in d["summaries"].values():
        s.pop("timing_ms", None)
    return d


def strict_policy(run):
    """Proposed engineering criteria, not clinical certification: any UNFLAGGED wrong-eye / bilateral assignment or
    unsupported clinical assertion fails."""
    bad = []
    for cid, r in run["cases"].items():
        for e, a in zip(r["errors"], r["review"].get("errors_alerted", [])):
            if e["class"] in HIGH_PRIORITY and not a["alerted"]:
                bad.append({"case_id": cid, "class": e["class"], "field": e["field"], "detail": e["detail"]})
    return bad
