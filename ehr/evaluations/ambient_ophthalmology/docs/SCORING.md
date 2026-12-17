# Scoring rules (version 1.0.0)

The executable copy is `ambient_eval/scoring.py`. Any change to a rule bumps `SCORING_VERSION`, and runs with different
versions are refused by `compare`. Rules were fixed before any provider run on the held-out split.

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
critical error with its case and whether any warning pointed at it. **`compare` calls a run a regression if critical
errors, cases with a critical error, or newly failed cases go up, or required clarifications go down. Aggregate F1 never
decides.**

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

## Breakdowns

Every measure by specialty, by complexity and by conversation feature, so a good average cannot hide a weak area.
