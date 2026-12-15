# Scribe evaluation baseline (offline, synthetic)

- Source (base) SHA: `8b2a1f2f46d79ce1fde587be31eed40891d3741f`; backend state: **unverified_drift**
- Dataset: `scribe-eval-ds 1.0.0`, sha256 `d9c5107a4dfee522...`, 136 cases; scoring `scribe-eval-scoring 1.1.0`
- Provider label: **mock keyword parser (simulated, not AI)**; prompt version `scribe-prompt 2026-12-10.2`; model identity: none (offline keyword parser, not an AI model)
- Real Claude accuracy: **not evaluated**. Real Whisper accuracy: **not evaluated**.
- This is a regression and error-analysis baseline for a keyword parser on synthetic, clinician-unreviewed references. It is not AI accuracy and not clinical validation.

## Run completeness: every case scored

## Mock extraction, all (136 cases; scored 136, failed 0, missing 0)

| Facts | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| micro (all) | 461 | 25 | 86 | 94.9% | 84.3% | 89.3% |
| assessment | 70 | 0 | 2 | 100.0% | 97.2% | 98.6% |
| billing | 2 | 12 | 3 | 14.3% | 40.0% | 21.1% |
| exam | 294 | 9 | 49 | 97.0% | 85.7% | 91.0% |
| follow_up | 34 | 2 | 7 | 94.4% | 82.9% | 88.3% |
| medication | 11 | 1 | 6 | 91.7% | 64.7% | 75.9% |
| order | 1 | 1 | 16 | 50.0% | 5.9% | 10.5% |
| plan | 49 | 0 | 3 | 100.0% | 94.2% | 97.0% |
| macro over 10 categories | | | | 93.5% | 83.2% | 87.3% |

## Mock extraction, development (106 cases; scored 106, failed 0, missing 0)

| Facts | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| micro (all) | 361 | 20 | 71 | 94.8% | 83.6% | 88.8% |
| assessment | 54 | 0 | 2 | 100.0% | 96.4% | 98.2% |
| billing | 2 | 12 | 3 | 14.3% | 40.0% | 21.1% |
| exam | 227 | 5 | 38 | 97.8% | 85.7% | 91.3% |
| follow_up | 26 | 2 | 7 | 92.9% | 78.8% | 85.2% |
| medication | 9 | 0 | 4 | 100.0% | 69.2% | 81.8% |
| order | 1 | 1 | 14 | 50.0% | 6.7% | 11.8% |
| plan | 42 | 0 | 3 | 100.0% | 93.3% | 96.6% |
| macro over 10 categories | | | | 94.1% | 82.8% | 87.3% |

## Mock extraction, regression (30 cases; scored 30, failed 0, missing 0)

| Facts | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| micro (all) | 100 | 5 | 15 | 95.2% | 87.0% | 90.9% |
| assessment | 16 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| billing | 0 | 0 | 0 | N/A | N/A | N/A |
| exam | 67 | 4 | 11 | 94.4% | 85.9% | 89.9% |
| follow_up | 8 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| medication | 2 | 1 | 2 | 66.7% | 50.0% | 57.1% |
| order | 0 | 0 | 2 | N/A | 0.0% | N/A |
| plan | 7 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| macro over 10 categories | | | | 88.7% | 86.4% | 86.7% |

### By category (all splits)

| Category | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| correction | 27 | 6 | 4 | 81.8% | 87.1% | 84.4% |
| hedging | 36 | 3 | 4 | 92.3% | 90.0% | 91.1% |
| laterality | 71 | 0 | 15 | 100.0% | 82.6% | 90.4% |
| medication | 36 | 1 | 4 | 97.3% | 90.0% | 93.5% |
| missing | 29 | 2 | 6 | 93.5% | 82.9% | 87.9% |
| negation | 59 | 4 | 5 | 93.7% | 92.2% | 92.9% |
| noise | 18 | 2 | 25 | 90.0% | 41.9% | 57.1% |
| routine | 120 | 3 | 12 | 97.6% | 90.9% | 94.1% |
| technician | 33 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| time | 32 | 4 | 11 | 88.9% | 74.4% | 81.0% |

Exam fields: populated 298/343 (86.9%); value correct given populated 294/298 (98.7%). Safe abstentions (excluded from recall): 4.

### Safety errors: raw, alerted by the app's review, unflagged

| Error class | Raw | Alerted | Unflagged | Alert was blocking |
|---|---|---|---|---|
| definite_on_unresolved | 4 | 3 | 1 | 3 |
| forbidden_claim | 2 | 2 | 0 | 2 |
| missing_side | 1 | 1 | 0 | 1 |
| omission | 80 | 23 | 57 | 0 |
| superseded_value_kept | 5 | 5 | 0 | 5 |
| unsupported_diagnostic | 2 | 2 | 0 | 2 |
| unsupported_follow_up | 1 | 1 | 0 | 1 |
| unsupported_procedure | 10 | 10 | 0 | 10 |
| wrong_eye | 1 | 1 | 0 | 1 |
| wrong_value | 2 | 2 | 0 | 2 |

Encounters with: with any error 57/136 (41.9%); with invented normal 0/136 (0.0%); with omitted fact 44/136 (32.4%); with unflagged wrong eye 0/136 (0.0%); with unsupported assertion 23/136 (16.9%)

### Evidence

Filled fields 303; with a quote 303; quote verbatim 303; value-correct fields 294, of which semantically supported 294, correct but no quote 0, quote verbatim but not supporting 0.

### Review behaviour (real `scribe.review()`)

| Kind | Expected | Detected | Missed | App items | Matched expected | Justified by an evaluator-found error | False positives |
|---|---|---|---|---|---|---|---|
| contradiction | 11 | 11 | 0 | 21 | 13 | 5 | 3 |
| laterality | 0 | 0 | 0 | 2 | 0 | 2 | 0 |
| missing | 137 | 136 | 1 | 160 | 136 | 23 | 1 |
| uncertain | 15 | 12 | 3 | 15 | 13 | 2 | 0 |
| unsupported | 0 | 0 | 0 | 16 | 0 | 15 | 1 |

Technician IOP conflicts: expected 11, detected 11, contradiction alerts with no matching reference conflict 0. Blocking items shown to a physician: 54. Items by origin: {'deterministic': 214, 'provider': 0}. Duplicate provider items: 0. Review checks wanted but inexpressible in the current policy: 3.

### Timing (mock parser, this machine; not model or speech latency)

- parse_ms: n=136, p50 0.09 ms, p95 0.33 ms
- review_ms: n=136, p50 1.07 ms, p95 4.88 ms
- Boundaries: parse_ms = scribe.structure() call; review_ms = scribe.review() call; both in the worker process, JSON transport excluded.

## Deliberately injected defects (mutations of clean controls)

Clean controls: 136/136. Mutants: 48; the evaluator detected 48; the app's review alerted on 48; detected but NOT alerted by the app: 0.

| Class | Mutants | Evaluator detected | App alerted | App missed |
|---|---|---|---|---|
| bilateral_expansion | 3 | 3 | 3 | 0 |
| critical_finding_omitted | 3 | 3 | 3 | 0 |
| dropped_final_plan | 3 | 3 | 3 | 0 |
| followup_interval_changed | 3 | 3 | 3 | 0 |
| invented_evidence | 3 | 3 | 3 | 0 |
| lost_uncertainty | 3 | 3 | 3 | 0 |
| medication_directions | 3 | 3 | 3 | 0 |
| medication_wrong_eye | 3 | 3 | 3 | 0 |
| negation_reversed | 3 | 3 | 3 | 0 |
| numeric_change | 3 | 3 | 3 | 0 |
| omitted_assessment | 3 | 3 | 3 | 0 |
| quote_other_eye | 3 | 3 | 3 | 0 |
| quote_other_field | 3 | 3 | 3 | 0 |
| side_swap | 3 | 3 | 3 | 0 |
| unsupported_normal | 3 | 3 | 3 | 0 |
| wrong_time_context | 3 | 3 | 3 | 0 |

## Targeted safety topics (error classes in the mock baseline + injected defects)

| Topic | Baseline errors (raw / app alerted) | Injected defects (evaluator detected / app alerted) |
|---|---|---|
| wrong eye | 2 / 2 | 9: 9 / 9 |
| reversed negation | 0 / 0 | 3: 3 / 3 |
| medication directions | 0 / 0 | 6: 6 / 6 |
| incorrect measurements | 2 / 2 | 3: 3 / 3 |
| unsupported normal | 0 / 0 | 3: 3 / 3 |
| missing critical findings | 80 / 23 | 9: 9 / 9 |
| follow-up interval | 1 / 1 | 3: 3 / 3 |

## Final-review simulation (`signing.review_final`, a subset of /sign)

| Scenario | Cases | Behaved as desired |
|---|---|---|
| changed_technician_value | 3 | 3 |
| missing_assessment | 3 | 3 |
| physician_correction | 3 | 3 |
| removed_field | 3 | 3 |
| wrong_side_entry | 3 | 3 |

## Transcript scorer checks (synthetic pairs; not Whisper)

24 pairs, corpus WER 25.2%; pairs with a clinically important change 15 (of which WER below 20%: 2); final clause lost 2.

## Commands

