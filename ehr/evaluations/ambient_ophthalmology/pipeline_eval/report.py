"""run.json files -> one Markdown report, with SIMULATED and REAL results in separate sections."""


def _r(x):
    if not x or x.get("n") in (None, 0):
        return "n/a (n=0)"
    ci = x.get("ci95") or [None, None]
    return f"{x['rate']:.0%} ({x['k']}/{x['n']}; 95% CI {ci[0]:.0%}-{ci[1]:.0%})"


def _asr(m):
    lines = [f"- engine `{m['engine']}`, cut `{m['cut']}`: {m['cases']} visits, {m['segments']} windows, {m['words']} words; "
             f"WER **{m['wer']:.1%}**" if m["wer"] is not None else "- WER n/a"]
    for k, v in m["critical"].items():
        rec = f"{v['recall']:.0%}" if v["recall"] is not None else "n/a"
        lines.append(f"  - {k}: recognized {rec} of {v['n']}, inserted (never said) {v['inserted']}")
    for g in ("by_noise", "by_accent", "by_overlap"):
        lines.append(f"  - {g.replace('by_', 'by ')}: " + "; ".join(
            f"{k} {v['wer']:.1%} ({v['words']} words)" for k, v in m[g].items() if v["wer"] is not None))
    rt = m.get("real_time_factor") or {}
    if rt.get("n"):
        lines.append(f"  - real-time factor p50 {rt['p50']}, p95 {rt['p95']}; latency per window p50 "
                     f"{m['latency_ms_per_window']['p50']} ms, p95 {m['latency_ms_per_window']['p95']} ms")
    lines.append(f"  - failures: {m['failures']}")
    return lines


def _extraction(e):
    a = e["aggregate_frozen_scorer"]
    x, c, w, b, rt = a["extraction"], e["categories"], e["warnings"], e["burden"], e["runtime"]
    out = [f"- precision {x['precision']}, recall {x['recall_all']}, F1 {x['f1_all']} "
           f"({x['predictions_scored']} predicted facts, {x['reference_facts_all']} reference facts); "
           f"critical errors {a['critical']['count']} in {a['critical']['cases_with_critical']}/{a['cases']} visits",
           "", "| Category | Errors | Critical | Warned | Error rate per at-risk fact |", "|---|---|---|---|---|"]
    for k, v in c.items():
        out.append(f"| {k} | {v['errors']} | {v['critical']} | {_r(v['warned'])} | {_r(v.get('error_rate_per_fact'))} |")
    out += ["", f"- speaker attribution accuracy: {_r(c.get('attribution', {}).get('speaker_accuracy'))}",
            f"- warnings raised {w['raised']}: on target {_r(w['on_target_share'])}; false positive {_r(w['false_positive_share'])}; "
            f"errors with a covering warning {_r(w['errors_with_covering_warning'])}; critical errors warned "
            f"{_r(w['critical_errors_with_covering_warning'])}; false positives per visit p50 {w['false_positives_per_case']['p50']}, "
            f"p95 {w['false_positives_per_case']['p95']}",
            f"- estimated physician seconds per visit p50 {b['estimated_seconds_per_visit']['p50']}, p95 "
            f"{b['estimated_seconds_per_visit']['p95']}; of which false-positive warnings p50 "
            f"{b['false_positive_warning_seconds_per_visit']['p50']} s ({b['false_positive_warning_seconds_per_visit']['share_of_total']} "
            f"of all estimated seconds); routine visits over 60 s {_r(b['routine_over_60s'])} (ESTIMATED)",
            f"- runtime: visit latency p50 {rt['latency_ms_per_visit']['p50']} ms, p95 {rt['latency_ms_per_visit']['p95']} ms; "
            f"provider calls {rt['provider_calls']} (p50 {rt['latency_ms_per_call']['p50']} ms, p95 {rt['latency_ms_per_call']['p95']} ms); "
            f"tokens {rt['tokens']}; cost ${rt['cost_usd']} (${rt['cost_usd_per_visit']}/visit); failures {_r(rt['case_failures'])}",
            f"- facts held by the service's grounding (quarantined) {e['quarantined_facts']}; mapping drops {e['mapping_drops']}"]
    return out


def _review(run):
    out = [f"- {run['what']}"]
    cl = run["clean"]
    x = cl["aggregate_frozen_scorer"]["extraction"]
    out.append(f"- CLEAN control (perfect facts in): recall after the service {x['recall_all']}, precision {x['precision']}; "
               f"warnings {cl['warnings']['raised']} ({_r(cl['warnings']['false_positive_share'])} false positive); "
               f"estimated seconds per visit p50 {cl['burden']['estimated_seconds_per_visit']['p50']}")
    out.append(f"- correct facts held back by grounding, by reason: {cl['quarantine_reasons_on_correct_facts']}")
    out += ["", "| Injected discrepancy | Measured | Caught and pointed at | Reached note unflagged | Misdirected | Outcomes |",
            "|---|---|---|---|---|---|"]
    for k, v in run["injection"].items():
        if k.startswith("_"):
            continue
        out.append(f"| {k} | {v['measured']} | {_r(v['caught_and_pointed'])} | {_r(v['reached_note_unflagged'])} | "
                   f"{_r(v['misdirected'])} | {v['outcomes']} |")
    o = run["injection"].get("_omission_detection", {})
    out += ["", f"- omission detection: important {_r(o.get('important'))}, minor {_r(o.get('minor'))}; important omissions "
            f"not pointed at, by category: {o.get('important_missed_by_category')}"]
    return out


def markdown(runs: list[dict]) -> str:
    sim = [r for r in runs if r.get("kind") in ("simulated", "oracle")]
    real = [r for r in runs if r.get("kind") == "real"]
    md = ["# Pipeline evaluation results (generated)", "",
          "Synthetic data only. Not clinical validation. Every rate has its sample count and a 95% Wilson interval.", ""]
    for title, group in (("Simulated results (no AI model ran)", sim), ("Real model results", real)):
        md += [f"## {title}", ""]
        if not group:
            md += ["None.", ""]
        for r in sorted(group, key=lambda r: (r["stage"], r["split"])):
            md += [f"### {r['stage']} / {r['split']}", "", f"`{r['command']}` ({r['created_utc']})", ""]
            if r.get("status") == "blocked":
                md += [f"**BLOCKED, not measured:** {r['blocked_reason']}", ""]
                continue
            if r["stage"] == "asr":
                md += _asr(r["metrics"])
            elif r["stage"] == "review":
                md += _review(r)
            else:
                if r["stage"] == "e2e":
                    md += [f"Parts: {r['parts']}", ""] + _asr(r["asr_metrics"]) + [""]
                md += _extraction(r["extraction"])
            if r.get("incomplete"):
                md.append("- **INCOMPLETE run** (a case failed)")
            md.append("")
    return "\n".join(md)
