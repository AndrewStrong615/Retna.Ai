# Prioritized engineering report: production weaknesses for a future, separate PR

**Scope and honesty.** Everything below was measured on the offline mock keyword parser plus the real `review()` /
`review_final()` in the base backend (SHA 8b2a1f2), on 136 synthetic, clinician-unreviewed cases. Rows marked
**review layer** apply to ANY provider, because `review()` runs on real model output too. Rows marked **mock parser**
only matter if the mock is ever used for real work (production refuses it); they say nothing about Claude. Real Claude and
Whisper performance is **not evaluated**. The evaluation framework's own quality (scorer correctness, exit codes) is
tested separately in `tests/` and is not an app metric. No production code was changed to produce any number here.

Reproduce a case: `python -B -m scribe_eval baseline --out out`, then look the id up in `out/baseline_run.json`
(`cases[<id>].errors`, `.review.errors_alerted`); mutant ids (`class:case`) are in `out/mutation_run.json`.
Headline numbers (all frozen in `baseline/`): 136 cases (120 distinct), facts micro F1 89.3% (mock), 41.9% of encounters
with at least one error, 48 injected defects of which the evaluator detects 48 and the app alerts on 23
(the original 39-defect set: 39/39 and 23/39), final-review wrong-side physician entries caught 0/3.

## P0: the review layer lets safety-relevant errors through (applies to any provider)

| # | Weakness | Evidence (case / mutant ids) | Likely source | Proposed focused test |
|---|---|---|---|---|
| 1 | `review_final` reviews only the AI draft, so a physician's wrong-side entry is never checked | final-review `wrong_side_entry` 0/3 | `ehr/backend/app/signing.py` `review_final` | final note with OD finding filed under OS opens a laterality item |
| 2 | A quote can be verbatim and on the right side yet not support the value | `quote_other_field:cr10, hd04, lt02` (not alerted) | `scribe.review()` evidence checks | quote "no leak" with value "positive leak" raises `unsupported` |
| 3 | Negation reversed in the value is not noticed | `negation_reversed:cr01, hd01, lt01` | `scribe.review()` | value "no X" vs quote "X present" blocks |
| 4 | A changed number, medication direction or follow-up interval is not compared with its quote | `numeric_change:cr04, hd01, lt04`; `medication_directions:lt10, md01, rt04`; `followup_interval_changed:cr07, md01, ms03` | `scribe.review()` (no value-vs-quote check for numbers, sigs, intervals) | quote and value digits/units must agree |
| 5 | A medication on the wrong eye is not noticed | `medication_wrong_eye:lt10, md01, rt04` | `scribe.review()` (no medication laterality check) | medication eye vs the eye words in its quote |
| 6 | A positive finding silently missing is not noticed | `critical_finding_omitted:cr01, hd01, lt01` | `scribe.review()` (omission only for assessment/plan) | dictated structure with a finding but no field raises `missing` |
| 7 | Wrong time context (history presented as today) passes | `wrong_time_context:tm01, tm05, tm08` | `scribe.review()` | "OCT was done last visit" must not appear as done today |

## P1: technician vs physician conflict checks are incomplete (any provider)

| # | Weakness | Evidence | Likely source |
|---|---|---|---|
| 8 | IOP check reads the first number only: misses corrected values, decimals, "is N in the right eye", spoken numbers | `cr09`, `tc12` (corrected); `tc02` (16.5 vs 16.0); `tc03`; `tc04`; `tc07` ("116") | `scribe.review()` IOP regex (~line 183) |
| 9 | False contradiction alarms: superseded or comparative numbers | `cr01b` (superseded 18 vs tech 16), `tc11` ("0.5 higher than OD") | same regex |
| 10 | No visual-acuity or chief-complaint conflict check | `tc05`, `tc09`, `ns02` (expected, inexpressible today) | `scribe.review()` |
| 11 | "likely", "I believe" are not hedges, so hedged findings read as definite | `hd11`, `ns08`, `lost_uncertainty:ns08` | `scribe.HEDGE` |
Totals: technician IOP conflicts expected 11, detected 5, false alarms 2; uncertain items expected 15, detected 8.

## P2: mock parser extraction defects (only relevant if the mock is used for real; production refuses it)

Unsupported procedure billed from the word "injected" (10 errors: `rt05, rt07, rt07b, ng08, ng08b, cr06, tm07b, md05`);
a history OCT billed as 92134 (`tm01`, `tm09`); superseded values kept (`cr02, cr04, cr05, cr08, cr11`); later
sentences overwrite specific findings (`ns10`); spelled-out sides and run-on abbreviations missed (`lt02, lt10, lt13`,
`ns01, ns03, ns07, ns09`); orders in "Plan:" sentences not extracted (`rt06, rt14, hd05, hd11, tm01, tm06`); left-eye
order gets eye NA (`tm04`); medication eye wrong after a correction (`cr07`); exam sentence appended to plan_text
(`md07`). Recommendation: do not invest in the keyword parser; use these cases as the acceptance set for the real model.

## Priority order for the future PR

1. Make `review_final` re-run side checks on the physician's final note (item 1).
2. Add value-vs-quote consistency for numbers, sigs, intervals and negation (items 2-4); this one check targets the largest group:
   15 of the 25 injected defects the app currently misses (numeric, medication directions, negation, quote-vs-value, interval).
3. Medication laterality and critical-finding omission (items 5, 6).
4. IOP parsing and a VA check (items 8-10); extend HEDGE (item 11).
Each fix should land with `python -B -m scribe_eval compare baseline/reference_run.json out/baseline_run.json` showing
resolved defects and no new regressions, plus `freeze --update-baseline` in that PR so the baseline moves visibly.

## Not yet evaluated (do not infer from the above)

Real Claude extraction, real Whisper transcription, the full `/sign` path (auth, DB triggers, versions), clinician
agreement on the references, performance on real dictation style or accents.
