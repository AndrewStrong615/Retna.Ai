"""Markdown report of one run. Critical errors come first, so a high overall score cannot hide a dangerous mistake."""


def pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _row(name, d):
    return (f"| {name} | {d['cases']} | {pct(d['precision'])} | {pct(d['recall_expressible'])} | {pct(d['f1_expressible'])} | "
            f"{pct(d['recall_all'])} | {d['critical_errors']} ({d['cases_with_critical']} cases) | {d['significant_omissions']} | "
            f"{d['warning_false_positives']} | {d['median_effort_s']} |")


def render(run: dict) -> str:
    a, m = run["aggregate"], run["meta"]
    ex, er, cr, w = a["extraction"], a["errors"], a["critical"], a["warnings"]
    L = [f"# Ambient conversation benchmark: {m['adapter']['name']}", "",
         f"Split **{m['split']}**, {a['cases']} synthetic conversations (references pending qualified clinical review). "
         f"Dataset {m['versions']['dataset']}, references {m['versions']['reference']}, scoring {m['versions']['scoring']}. "
         f"Run status: **{m['status']}**.", ""]
    v = m.get("validity") or {}
    if v.get("status") != "complete":
        L[:0] = [f"> **{str(v.get('status', 'unknown')).upper()} RUN: NOT VALID FOR COMPARISON OR REPORTING AS A RESULT.** "
                 + "; ".join(v.get("reasons", [])), ""]
    if m.get("failures"):
        L += [f"**{len(m['failures'])} case(s) failed and are scored as empty predictions:** "
              + ", ".join(f"{f['encounter_id']} ({f['error'][:80]})" for f in m["failures"]), ""]
    L += ["## Critical errors (read first)", "",
          f"- **{cr['count']} critical errors in {cr['cases_with_critical']} of {a['cases']} cases**; "
          f"{cr['flagged']} of them were flagged by a warning.",
          f"- By type: {', '.join(f'{k} {v}' for k, v in sorted(cr['by_type'].items())) or 'none'}", ""]
    if run.get("critical_list") is not None:
        L += ["| Case | Type | Target | Flagged | Detail |", "|---|---|---|---|---|"]
        for e in run["critical_list"]:
            L.append(f"| {e['encounter_id']} | {e['type']} | `{e['target']}` | {'yes' if e['flagged'] else 'no'} | "
                     f"{str(e.get('detail', ''))[:90]} |")
        L.append("")
    else:
        L += ["Per-case critical errors are withheld for the held-out split (aggregate counts only; `--reveal-heldout` "
              "prints them and marks the run as revealed).", ""]
    L += ["## Extraction", "",
          "| Measure | Value |", "|---|---|",
          f"| Precision (predicted facts that are supported and correct) | {pct(ex['precision'])} ({ex['predictions_supported']}/{ex['predictions_scored']}) |",
          f"| Recall, facts this output format can express | {pct(ex['recall_expressible'])} (of {ex['reference_facts_expressible']}) |",
          f"| F1 (precision x expressible recall) | {pct(ex['f1_expressible'])} |",
          f"| Recall, ALL reference facts (incl. symptoms, history, measurements) | {pct(ex['recall_all'])} (of {ex['reference_facts_all']}) |",
          f"| Unsupported facts (no basis in the conversation) | {er['unsupported_facts']} |",
          f"| Duplicate facts / facts contradicting a documented fact | {er.get('duplicate_facts', 0)} / {er.get('conflicting_facts', 0)} |",
          f"| Significant omissions (all / expressible) | {er['significant_omissions']} / {er['significant_omissions_expressible']} |",
          f"| Significant omissions that raised a warning | {er['significant_omissions_warned']} of {er['significant_omissions']} |",
          f"| Laterality errors | {er['laterality_errors']} |",
          f"| Negation errors | {er['negation_errors']} |",
          f"| Medication errors (drug, action, frequency) | {er['medication_errors']} |",
          f"| Temporal / status errors (history, declined, outdated) | {er['temporal_errors']} |",
          f"| Speaker-attribution errors documented | {er['speaker_errors_documented']} |",
          f"| Errors pointed at by a warning | {er['errors_flagged']} of {er['errors_flaggable']} |", "",
          "| Subset (expressible facts) | n | correct |", "|---|---|---|"]
    for k, v in a["subsets"].items():
        L.append(f"| {k.replace('_', ' ')} | {v['n']} | {pct(v['correct_rate'])} |")
    L += ["", f"Speaker attribution: {pct(a['speaker_attribution']['accuracy'])} of {a['speaker_attribution']['n']} "
          f"facts{' (' + a['speaker_attribution']['note'] + ')' if a['speaker_attribution']['note'] else ''}. "
          f"Evidence segments: {pct(a['grounding']['accuracy'])} of {a['grounding']['n']}.", "",
          "## Warnings and clarification", "",
          f"- Raised {w['raised']}: {', '.join(f'{k} {v}' for k, v in sorted(w['by_class'].items())) or 'none'}. "
          f"**False-positive warnings: {w['false_positive']}.** Duplicate warnings: {w.get('duplicate', 0)}.",
          f"- Expected warnings raised: {w['expected_raised']} of {w['expected']} ({pct(w['expected_recall'])}).",
          f"- Required physician clarifications raised: {w['clarifications_raised']} of {w['clarifications_required']}.",
          f"- Contradictions detected: {w['contradictions_detected']} of {w['contradictions']}.",
          f"- Uncertain statements kept uncertain (flagged or marked): {a['uncertainty']['handled']} of {a['uncertainty']['n']}.", "",
          "## Physician effort (ESTIMATED, not measured)", ""]
    e = a["effort_estimated"]
    L += [f"- Facts to correct {e['facts_to_correct']}, facts to delete {e['facts_to_delete']}, missing fields to type "
          f"{e['missing_fields_manual_entry']}, confirmation actions {e['confirmation_actions']}, unnecessary warnings "
          f"{e['unnecessary_warnings']}.",
          f"- Estimated correction effort: median {e['median_seconds_per_case']} s per case; routine cases median "
          f"{e['routine_median_seconds']} s, {e['routine_over_60s']} of {e['routine_cases']} routine cases over 60 s on "
          "corrections alone.",
          f"- {e['note']} Measured physician time: {a['measured_physician_time']}.", "",
          f"Latency per case: median {a['latency_ms']['median']} ms, p95 {a['latency_ms']['p95']} ms "
          "(includes only the provider call measured by the adapter).", "",
          "## By specialty", "",
          "| Specialty | Cases | Precision | Recall (expr.) | F1 | Recall (all) | Critical | Sig. omissions | False warnings | Median effort s |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    L += [_row(k, v) for k, v in run["by_specialty"].items()]
    L += ["", "## By complexity", "",
          "| Complexity | Cases | Precision | Recall (expr.) | F1 | Recall (all) | Critical | Sig. omissions | False warnings | Median effort s |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    L += [_row(k, v) for k, v in run["by_complexity"].items()]
    L += ["", "## By conversation feature", "",
          "| Feature | Cases | Precision | Recall (expr.) | F1 | Recall (all) | Critical | Sig. omissions | False warnings | Median effort s |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    L += [_row(k, v) for k, v in run["by_feature"].items()]
    L += ["", "## What this run does not measure", "",
          "- Real patients, real speech recognition, real clinicians: all conversations are synthetic text written by one author.",
          "- Reference answers have not been reviewed by a qualified clinician.",
          "- Physician time is estimated from counts and assumed seconds per action; no one was timed.",
          f"- Facts the output format cannot express are counted only in 'recall, all facts': {m['adapter']['capabilities']['categories']}.", ""]
    return "\n".join(L)
