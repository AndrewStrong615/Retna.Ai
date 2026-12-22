"""Per-category metrics for the pipeline suite, on top of the frozen scorer (ambient_eval.scoring, unchanged).

Every rate comes with its sample count and a 95% Wilson interval, because the synthetic sets are small: 20 dev and 12
held-out conversations give intervals tens of points wide. Nothing here is clinical validation."""
import math
from collections import Counter, defaultdict

from ambient_eval import scoring

METRICS_NOTE = ("Synthetic conversations written by the evaluation author, pending clinical review; small samples. "
                "Estimated physician seconds use the frozen scorer's ASSUMED weights (docs/SCORING.md), not measured time.")
PROC_CATS = ("procedure_today", "order", "declined")


def wilson(k: int, n: int, z: float = 1.96):
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


def rate(k, n):
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None, "ci95": wilson(k, n)}


def pct(xs, q):
    xs = sorted(x for x in xs if isinstance(x, (int, float)))
    return None if not xs else round(xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))], 3)


def categories(scored: list[dict], refs: dict) -> dict:
    """The error categories named in the brief, counted per case and per fact, with how often a warning covered them."""
    facts = {(r["encounter_id"], f["id"]): f for r in refs.values() for f in r["facts"]}
    bins = defaultdict(list)
    for s in scored:
        eid = s["encounter_id"]
        for e in s["errors"]:
            t, cat = e["type"], e["target"].split(":")[0]
            f = facts.get((eid, e.get("fact")))
            if t in ("omission", "omission_not_expressible"):
                cls = (f or {}).get("omission_class", {}).get("class", "minor")
                bins[f"omitted_{cls}"].append(e)
            elif t in ("unsupported", "manipulation", "assumed_normal", "contradiction", "interrupted"):
                bins["unsupported"].append(e)
            elif t == "laterality":
                bins["wrong_eye"].append(e)
            elif t == "medication" or (cat == "medication" and t in ("value", "negation", "temporal", "outdated")):
                bins["medication_instruction"].append(e)
            elif cat in PROC_CATS and t not in ("duplicate",):
                bins["procedure"].append(e)
            elif t in ("temporal", "declined", "outdated"):
                bins["temporal"].append(e)
            elif t == "speaker":
                bins["attribution"].append(e)
            elif t == "negation":
                bins["negation"].append(e)
            else:
                bins["other_" + t].append(e)
    n_cases = len(scored)
    fact_n = Counter()
    for r in refs.values():
        if r["encounter_id"] not in {s["encounter_id"] for s in scored}:
            continue
        for f in r["facts"]:
            if f.get("optional"):
                continue
            fact_n["omitted_" + f.get("omission_class", {}).get("class", "minor")] += 1
            if f["eye"] in ("OD", "OS", "OU"):
                fact_n["wrong_eye"] += 1
            if f["category"] == "medication":
                fact_n["medication_instruction"] += 1
            if f["category"] in PROC_CATS:
                fact_n["procedure"] += 1
            if f["status"] in ("historical", "proposed", "declined", "discontinued"):
                fact_n["temporal"] += 1
            if f.get("negated"):
                fact_n["negation"] += 1
    out = {}
    names = ["unsupported", "omitted_important", "omitted_minor", "wrong_eye", "medication_instruction", "procedure",
             "temporal", "attribution", "negation"]
    for k in names + sorted(x for x in bins if x not in names):
        es = bins.get(k, [])
        out[k] = {"errors": len(es), "critical": sum(1 for e in es if e.get("critical")),
                  "warned": rate(sum(1 for e in es if e.get("flagged")), len(es)),
                  "at_risk_facts": fact_n.get(k), "per_case": round(len(es) / n_cases, 3) if n_cases else None}
        if fact_n.get(k):
            out[k]["error_rate_per_fact"] = rate(len(es), fact_n[k])
    # attribution: share of correct facts whose speaker matches (when the pipeline reports speakers)
    spk_n = sum(s["speaker"]["n"] for s in scored)
    out["attribution"]["speaker_accuracy"] = rate(sum(s["speaker"]["correct"] for s in scored), spk_n)
    return out


def warnings_quality(scored: list[dict]) -> dict:
    """Do warnings point at the real discrepancy? useful/expected = covers a real error or an expected review item;
    acceptable = a reasonable place to look; false_positive = nothing wrong there; duplicate = said twice."""
    cls = Counter(w["class"] for s in scored for w in s["warnings"])
    raised = sum(cls.values())
    on_target = cls["useful"] + cls["expected"]
    errs = [e for s in scored for e in s["errors"] if e["type"] != "omission_not_expressible"]
    crit = [e for e in errs if e.get("critical")]
    fp_per_case = [sum(1 for w in s["warnings"] if w["class"] in ("false_positive", "duplicate")) for s in scored]
    return {
        "raised": raised, "by_class": dict(cls),
        "on_target_share": rate(on_target, raised),
        "false_positive_share": rate(cls["false_positive"] + cls["duplicate"], raised),
        "errors_with_covering_warning": rate(sum(1 for e in errs if e.get("flagged")), len(errs)),
        "critical_errors_with_covering_warning": rate(sum(1 for e in crit if e.get("flagged")), len(crit)),
        "false_positives_per_case": {"p50": pct(fp_per_case, 0.5), "p95": pct(fp_per_case, 0.95),
                                     "mean": round(sum(fp_per_case) / len(fp_per_case), 2) if fp_per_case else None},
    }


def burden(scored: list[dict]) -> dict:
    """Estimated physician administrative seconds per visit (frozen scorer weights), and the share caused by
    warnings that point at nothing."""
    eff = [s["effort"] for s in scored]
    fp_s = [scoring.EFFORT_S["unnecessary_warning"] * e["unnecessary_warnings"] for e in eff]
    tot = [e["estimated_seconds"] for e in eff]
    routine = [s["effort"]["estimated_seconds"] for s in scored if s["complexity"] == "routine"]
    return {"estimated_seconds_per_visit": {"p50": pct(tot, 0.5), "p95": pct(tot, 0.95)},
            "false_positive_warning_seconds_per_visit": {"p50": pct(fp_s, 0.5), "p95": pct(fp_s, 0.95),
                                                         "share_of_total": round(sum(fp_s) / sum(tot), 4) if sum(tot) else None},
            "routine_visits": len(routine), "routine_over_60s": rate(sum(1 for x in routine if x > 60), len(routine)),
            "weights_s": scoring.EFFORT_S, "note": "ESTIMATED, not measured physician time"}


def runtime(results: list[dict]) -> dict:
    """Latency, tokens, cost and failures from extract.run results (one row per case)."""
    calls = [c for r in results for c in r.get("calls") or []]
    ok_calls = [c for c in calls if c.get("ok")]
    lat_case = [r.get("latency_ms") for r in results if r.get("ok")]
    lat_call = [c.get("latency_ms") for c in ok_calls]
    tok = {k: sum(int(c.get(k) or 0) for c in ok_calls) for k in
           ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}
    cost = round(sum(float(c.get("cost_usd") or 0) for c in calls), 6)
    n = len(results)
    fails = [r for r in results if not r.get("ok")]
    stops = Counter(c.get("stop_reason") for c in ok_calls)
    return {
        "cases": n, "case_failures": rate(len(fails), n),
        "failure_reasons": dict(Counter((r.get("error") or "").split(":")[0] for r in fails)),
        "skipped_after_cost_cap": sum(1 for r in results if r.get("skipped")),
        "provider_calls": len(calls), "call_failures": rate(len(calls) - len(ok_calls), len(calls)),
        "stop_reasons": dict(stops), "models": dict(Counter(c.get("model") for c in ok_calls)),
        "latency_ms_per_visit": {"n": len(lat_case), "p50": pct(lat_case, 0.5), "p95": pct(lat_case, 0.95)},
        "latency_ms_per_call": {"n": len(lat_call), "p50": pct(lat_call, 0.5), "p95": pct(lat_call, 0.95)},
        "tokens": tok, "tokens_per_visit": {k: round(v / n, 1) for k, v in tok.items()} if n else {},
        "cost_usd": cost, "cost_usd_per_visit": round(cost / n, 6) if n else None,
    }


def injection_summary(rows: list[dict]) -> dict:
    """Review-stage outcomes per discrepancy type (pipeline_eval/inject.classify)."""
    by = defaultdict(Counter)
    for r in rows:
        by[r["type"]][r["outcome"]] += 1
    out = {}
    for t, c in sorted(by.items()):
        measured = sum(v for k, v in c.items() if k != "already_lost")
        caught = c["held"] + c["targeted"]
        out[t] = {"variants": sum(c.values()), "measured": measured, "outcomes": dict(c),
                  "caught_and_pointed": rate(caught, measured),
                  "reached_note_unflagged": rate(c["silent"] + c["misdirected"], measured),
                  "misdirected": rate(c["misdirected"], measured)}
    imp = [r for r in rows if r["type"] == "omission_important" and r["outcome"] != "already_lost"]
    mnr = [r for r in rows if r["type"] == "omission_minor" and r["outcome"] != "already_lost"]
    out["_omission_detection"] = {
        "important": rate(sum(1 for r in imp if r["outcome"] == "targeted"), len(imp)),
        "minor": rate(sum(1 for r in mnr if r["outcome"] == "targeted"), len(mnr)),
        "important_missed_by_category": dict(Counter(r["target"].split(":")[0] for r in imp if r["outcome"] != "targeted")),
        "note": "important = critical or high-significance reference fact (omission_class); minor = the rest"}
    return out
