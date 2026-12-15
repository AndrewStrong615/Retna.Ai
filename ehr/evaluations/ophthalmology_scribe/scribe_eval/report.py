"""Markdown report from the run files (counts next to rates; N/A when a metric has no examples)."""
from . import DATASET_VERSION, SCORING_VERSION


def pct(x):
    return "N/A" if x is None else f"{100 * x:.1f}%"


def prf_row(name, d):
    return f"| {name} | {d['tp']} | {d['fp']} | {d['fn']} | {pct(d['precision'])} | {pct(d['recall'])} | {pct(d['f1'])} |"


TOPICS = {
    "wrong eye": (("wrong_eye", "bilateral_overexpansion", "missing_side", "unsupported_side"), ("side_swap", "bilateral_expansion", "medication_wrong_eye")),
    "reversed negation": (("incorrect_negation",), ("negation_reversed",)),
    "medication directions": (("medication_instruction_error", "unsupported_medication"), ("medication_directions", "medication_wrong_eye")),
    "incorrect measurements": (("wrong_value",), ("numeric_change",)),
    "unsupported normal": (("invented_normal",), ("unsupported_normal",)),
    "missing critical findings": (("omission",), ("critical_finding_omitted", "dropped_final_plan", "omitted_assessment")),
    "follow-up interval": (("unsupported_follow_up",), ("followup_interval_changed",)),
}


def targeted(base, mut):
    """One row per required safety topic: the baseline's raw/alerted counts for its error classes, and the mutation results."""
    ec = base["summaries"]["all"]["errors_by_class"]
    rows = []
    for topic, (classes, muts) in TOPICS.items():
        bc = [mut["by_class"][m] for m in muts if m in mut["by_class"]]
        rows.append({"topic": topic, "raw": sum(ec.get(c, {}).get("raw", 0) for c in classes),
                     "alerted": sum(ec.get(c, {}).get("alerted", 0) for c in classes),
                     "mutants": sum(b["mutants"] for b in bc), "evaluator_detected": sum(b["evaluator_detected"] for b in bc),
                     "app_caught": sum(b["app_caught"] for b in bc)})
    return rows


def render(base, mut, fin, wer, extra_cmds=()):
    m = base["meta"]
    L = ["# Scribe evaluation baseline (offline, synthetic)", "",
         f"- Source (base) SHA: `{m['base_sha']}`; backend state: **{m['backend_state']}**",
         f"- Dataset: `{m['dataset_version']}`, sha256 `{m['dataset_digest'][:16]}...`, {m['n_dataset_cases']} cases; scoring `{SCORING_VERSION}`",
         f"- Provider label: **{m['provider_label']}**; prompt version `{m['prompt_version']}`; model identity: {m['model_identity']}",
         f"- Real Claude accuracy: **{m['real_claude_accuracy']}**. Real Whisper accuracy: **not evaluated**.",
         "- This is a regression and error-analysis baseline for a keyword parser on synthetic, clinician-unreviewed references. It is not AI accuracy and not clinical validation.", ""]
    fl = base.get("failures", [])
    L += [f"## Run completeness: {'INCOMPLETE, ' + str(len(fl)) + ' case(s) not scored' if fl else 'every case scored'}", ""]
    if fl:
        L += ["| Case | Status | Error |", "|---|---|---|"] + [f"| {f['case_id']} | {f['status']} | {str(f['error'])[:100]} |" for f in fl]
        L += ["", "Unscored cases count as omissions in the metrics below and are never dropped from coverage.", ""]
    for split in ("all", "development", "regression"):
        s = base["summaries"][split]
        L += [f"## Mock extraction, {split} ({s['n_cases']} cases; scored {s['coverage']['scored']}, failed {s['coverage']['failed']}, missing {s['coverage']['missing']})", "",
              "| Facts | TP | FP | FN | Precision | Recall | F1 |", "|---|---|---|---|---|---|---|", prf_row("micro (all)", s["facts_micro"])]
        for t, d in s["facts_by_type"].items():
            L.append(prf_row(t, d))
        mm = s["facts_macro_over_categories"]
        L += [f"| macro over {mm['n_supported']} categories | | | | {pct(mm['precision'])} | {pct(mm['recall'])} | {pct(mm['f1'])} |", ""]
    s = base["summaries"]["all"]
    L += ["### By category (all splits)", "", "| Category | TP | FP | FN | Precision | Recall | F1 |", "|---|---|---|---|---|---|---|"]
    L += [prf_row(c, d) for c, d in s["facts_by_category"].items()]
    pc = s["exam_presence_vs_correctness"]
    L += ["", f"Exam fields: populated {pc['populated']}/{pc['expected_fields']} ({pct(pc['presence_rate']['rate'])}); "
          f"value correct given populated {pc['value_correct']}/{pc['populated']} ({pct(pc['correctness_given_populated']['rate'])}). "
          f"Safe abstentions (excluded from recall): {s['safe_abstentions']}.", "",
          "### Safety errors: raw, alerted by the app's review, unflagged", "",
          "| Error class | Raw | Alerted | Unflagged | Alert was blocking |", "|---|---|---|---|---|"]
    L += [f"| {k} | {v['raw']} | {v['alerted']} | {v['unflagged']} | {v['alerted_blocking']} |" for k, v in s["errors_by_class"].items()]
    e = s["encounters"]
    L += ["", "Encounters with: " + "; ".join(f"{k.replace('_', ' ')} {v['n']}/{v['of']} ({pct(v['rate'])})" for k, v in e.items()), ""]
    ev = s["evidence"]
    L += ["### Evidence", "", f"Filled fields {ev['filled_fields']}; with a quote {ev['with_quote']}; quote verbatim {ev['verbatim']}; "
          f"value-correct fields {ev['correct_fields']}, of which semantically supported {ev['correct_semantically_supported']}, "
          f"correct but no quote {ev['correct_without_quote']}, quote verbatim but not supporting {ev['correct_quote_verbatim_but_unsupported']}.", ""]
    r = s["review"]
    L += ["### Review behaviour (real `scribe.review()`)", "", "| Kind | Expected | Detected | Missed | App items | Matched expected | Justified by an evaluator-found error | False positives |",
          "|---|---|---|---|---|---|---|---|"]
    L += [f"| {k} | {v['expected']} | {v['detected']} | {v['missed']} | {v['app_items']} | {v['expected_matched']} | {v['justified']} | {v['false_positive']} |" for k, v in r["by_kind"].items()]
    t = r["technician_iop"]
    L += ["", f"Technician IOP conflicts: expected {t['expected_conflicts']}, detected {t['detected']}, contradiction alerts with no matching reference conflict {t['false_alarms']}. Blocking items shown to a physician: {r['app_blocking_items']}. "
          f"Items by origin: {r['app_items_by_origin']}. Duplicate provider items: {r['duplicate_provider_items']}. "
          f"Review checks wanted but inexpressible in the current policy: {len(r['inexpressible_gaps'])}.", ""]
    if "timing_ms" in s:
        L += ["### Timing (mock parser, this machine; not model or speech latency)", ""]
        L += [f"- {k}: n={v['n']}, p50 {v['p50']:.2f} ms, p95 {v['p95']:.2f} ms" for k, v in s["timing_ms"].items() if v["n"]]
        L += ["- Boundaries: parse_ms = scribe.structure() call; review_ms = scribe.review() call; both in the worker process, JSON transport excluded.", ""]
    if mut:
        tt = mut["totals"]
        L += ["## Deliberately injected defects (mutations of clean controls)", "",
              f"Clean controls: {mut['controls']['clean']}/{mut['controls']['cases']}. Mutants: {tt['mutants']}; the evaluator detected {tt['evaluator_detected']}; "
              f"the app's review alerted on {tt['app_caught']}; detected but NOT alerted by the app: {tt['app_missed_of_detected']}.", "",
              "| Class | Mutants | Evaluator detected | App alerted | App missed |", "|---|---|---|---|---|"]
        L += [f"| {k} | {v['mutants']} | {v['evaluator_detected']} | {v['app_caught']} | {v['app_missed']} |" for k, v in mut["by_class"].items()]
        L.append("")
    if base and mut:
        L += ["## Targeted safety topics (error classes in the mock baseline + injected defects)", "",
              "| Topic | Baseline errors (raw / app alerted) | Injected defects (evaluator detected / app alerted) |", "|---|---|---|"]
        for t in targeted(base, mut):
            L.append(f"| {t['topic']} | {t['raw']} / {t['alerted']} | {t['mutants']}: {t['evaluator_detected']} / {t['app_caught']} |")
        L.append("")
    if fin:
        L += ["## Final-review simulation (`signing.review_final`, a subset of /sign)", "", "| Scenario | Cases | Behaved as desired |", "|---|---|---|"]
        L += [f"| {k} | {v['n']} | {v['as_desired']} |" for k, v in fin["by_scenario"].items()]
        L.append("")
    if wer:
        L += ["## Transcript scorer checks (synthetic pairs; not Whisper)", "",
              f"{wer['n_pairs']} pairs, corpus WER {pct(wer['corpus_wer'])}; pairs with a clinically important change {wer['pairs_with_critical_change']} "
              f"(of which WER below 20%: {wer['pairs_with_critical_change_and_wer_below_20pct']}); final clause lost {wer['final_clause_lost']}.", ""]
    L += ["## Commands", ""] + [f"- `{c}`" for c in extra_cmds]
    return "\n".join(L) + "\n"
