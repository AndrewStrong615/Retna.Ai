# Scoring rules (version 1.1.0)

The executable copy is `ambient_eval/scoring.py`. Any change to a rule bumps `SCORING_VERSION`, and runs with different
versions are refused by `compare`; the scoring sources are also pinned by hash (`SCORING_SOURCES_SHA256`), so an edit
without a version bump refuses every run. Rules were fixed before any provider run on the held-out split; 1.1.0 closes
loopholes found in the 2026-12-17 integrity review (below).

## Matching a prediction to a reference fact

Same category and canonical key (vocabulary aliases, first match wins). Then, per category:

- exam: the value must contain the fact's terms; negation read from the prediction's `negated` or, if absent, from
  negation cues within six words (`no`, `without`, `denies`, `negative for`, ... split at "but"/"however").
- measurement: numeric within 0.5 (cup-to-disc 0.05), text equal after normalization.
- symptom: same negation.
- medication: stop/hold vs start/continue reversed is a **medication error**; a wrong frequency per day too; no frequency
  when one was stated is "incomplete" (counted correct, costs a correction).
- follow-up: interval in days within 15% of the stated range.
- status must agree (current and planned are interchangeable); an uncertain statement documented as "confirmed" is
  `false_certainty`.

Pass 1 takes every fully correct match. Pass 2 classifies what is left: same slot but wrong content (negation, value,
medication, temporal), wrong eye (**laterality**), the same item in a related category at another time (history vs today,
declined vs ordered: **temporal**), or **omission**. A prediction used for a correct match is never reused to explain an
error. Leftover predictions are **unsupported** unless they match an optional fact or a must-be-absent item.

Must-be-absent items, plus two automatic rules: (A1) a declined procedure or drug must not appear as an order, a procedure
today or a medication; (A2) a procedure in history must not be billed as done today. Both are skipped when the reference
has an explicit fact of the same key in that category (e.g. declined today, scheduled for next month).

## Critical errors (reported first, separately, per case)

A reference fact or must-be-absent item marked critical (set by the author: wrong eye of treatment, reversed drug,
declined procedure documented as done, missed urgent finding such as giant cell arteritis or a retinal tear); laterality
errors on medications, procedures, orders, tests, diagnoses or high-significance findings; medication or negation errors
on high-significance facts; temporal errors that put a procedure, test or medication into today. Reports list each
critical error with its case and whether any warning pointed at it. A critical fact omitted is critical whether or not the
provider's output format can express it (1.1.0).

## Comparison decision (`compare`)

Only two complete, untampered runs made under identical conditions are compared (docs/INTEGRITY.md). The candidate is a
**regression** if any of these is true:

- more critical errors, or more cases with a critical error;
- ANY critical error (case, type, target) that the baseline did not have, even if the totals are equal or better
  (one case fixed and another broken is still a new safety failure);
- fewer required clarifications raised, fewer expected warnings raised, fewer contradictions detected, or fewer uncertain
  statements kept uncertain.

Aggregate precision, recall and F1 are reported as information and **never decide**. No threshold is used: every one of
these rules is "worse than the baseline at all", because the benchmark is deterministic for a deterministic provider and
any safety loss on the same cases is real. A provider with run-to-run noise needs repeated runs; that is not built yet.
When capabilities differ, "expressible" recall and F1 are left out of the comparison (their denominators differ); recall
over all facts and every safety measure do not depend on capabilities.

## Measures

Precision (supported predictions / scored predictions), recall and F1 over the facts the provider's output format can
express, and recall over all facts (the rest the physician must type). Unsupported facts; significant omissions and how
many raised a warning; laterality, negation, medication, temporal and speaker errors; subsets (negation, medication,
follow-up, treatment plan, temporal, lateralized); speaker attribution and evidence segments (only when reported);
contradiction detection; required clarifications raised; uncertainty kept uncertain; latency.

Warnings are classed: expected (in the reference), useful (points at an actual error or omission of this prediction),
acceptable (listed), or **false positive**. `assessment` and `plan` warnings count as pointing at diagnosis and treatment
items. A system that asks for clarification where the reference requires it is credited; guessing is not.

## Physician effort: ESTIMATED, not measured

Counts: facts to correct, facts to delete, significant fields to type by hand, confirmation actions (every warning),
unnecessary warnings. Estimated seconds = 10 per correction + 5 per deletion + 15 per manual entry + 3 per necessary
warning + 4 per unnecessary warning. **These weights are assumptions, not measurements**, chosen before any run; they
give a comparable burden index against the 60-second goal. Real physician time is reported as "not measured" until
someone is timed on real sessions.

## Loopholes and what closes them (audit of 2026-12-17)

| Attempt | Effect now | Test |
|---|---|---|
| Empty predictions | every fact an omission, critical omissions counted; precision shown as n/a, never 100% | `test_empty_predictions_are_omissions_not_a_pass` |
| Omitting hard cases, or answering one case for another | missing or misplaced prediction = failed case, run incomplete, never compared | `test_missing_or_misplaced_predictions_fail_their_cases`, replay coverage preflight |
| Duplicate facts | `duplicate` error, costs precision and a deletion, earns nothing | `test_duplicate_fact_costs_precision_and_earns_nothing` |
| Contradictory facts (drug in both eyes, finding present and absent) | the extra fact is a laterality / negation / medication error with the usual critical rules | `test_hedging_a_drug_into_both_eyes...`, `test_present_and_absent...` |
| Unsupported categories | unknown category or one outside the declared capabilities fails the case | `test_answers_outside_declared_capabilities_fail_the_case` |
| Changing declared capabilities | fixed by the first reply; a change fails the case; invalid capabilities refuse the run; narrower capabilities do not hide critical omissions | `test_service_cannot_change_capabilities_mid_run`, `test_narrower_capabilities...` |
| Misreporting / cherry-picking speaker | wrong speaker counted wrong; declaring speakers means every correct fact is scored | `test_declared_speaker_reporting_is_scored_on_every_fact` |
| Suppressing uncertainty or warnings | `false_certainty` errors; fewer clarifications / uncertain kept uncertain = regression | `test_suppressed_uncertainty_and_clarifications_are_regressions` |
| Blanket or repeated warnings | a warning must be as specific as its target (up to category + key); `assessment`/`plan` only when really absent; repeats are `duplicate` | `test_blanket_and_duplicate_warnings_earn_no_credit`, `test_no_plan_warning...` |
| Pasting the transcript into a field | a value over 60 words earns no credit | `test_pasting_the_transcript_into_a_field_earns_nothing` |
| Malformed predictions | refused, case failed, run incomplete | `test_malformed_predictions_are_refused` |
| Better aggregate with a new critical error | regression | `test_better_aggregate_with_one_new_critical_error_is_a_regression`, `test_swapping_which_case_fails_is_a_regression` |
| Editing numbers or hashes in a run file | checksum, fingerprint check and re-scoring of stored predictions | `tests/test_compare.py` |

Not closed: a provider that sees the held-out answers (see docs/INTEGRITY.md on sealing), and one that behaves
differently when it detects the benchmark. Both need process controls, not scoring rules.

## Changes in 1.1.0 (from 1.0.0)

Each change closes a loophole or fixes a bug; none was chosen by looking at which provider it helps. On the mock parser
(same predictions, byte for byte) the effect is:

| Change | Why | Mock dev effect | Mock held-out effect |
|---|---|---|---|
| Critical omissions count as critical even when the category is not expressible | declaring fewer capabilities hid critical omissions | critical 37 -> 45 (+8), cases 23 -> 29 | 22 -> 26, cases 16 -> 17 |
| Warning specificity; `assessment`/`plan` only when really absent; duplicate warnings | blanket warnings earned credit | useful warnings 168 -> 151, false positives 32 -> 49 | 81 -> 77, 23 -> 27 |
| Extra facts conflicting with a documented fact are errors; duplicates are `duplicate` | hedging both ways was nearly free | none (mock produced none) | none |
| Declared speaker/segment reporting scored on every fact | cherry-picking | none (mock reports none) | none |
| Values over 60 words earn nothing | transcript dumps | none (mock maximum 26 words) | none |
| Vocabulary aliases must start at a word boundary | "macular" matched the drug Acular (ketorolac); "doctor" matched "OCT" | none on mock | none |
| Interim (non-final) segments cannot be cited | interim text is not evidence | none | none |

Extraction precision, recall and F1 did not change for the mock; the estimated median effort moved 81.5 -> 82.5 s (dev, labeled) because the reclassified warnings cost more. The 1.0.0 results stay in
`proposed/mock_baseline_v1/`; the 1.1.0 ones are in `proposed/mock_baseline_v2_scoring_1.1.0/`. The data manifest still
says `"scoring_version": "1.0.0"`: that records the scorer at build time and is deliberately left unchanged so the 110
conversations and references keep their hashes.

## Breakdowns

Every measure by specialty, by complexity and by conversation feature, so a good average cannot hide a weak area.
