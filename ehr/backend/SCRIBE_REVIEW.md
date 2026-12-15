# Scribe review: deterministic clinical cross-checks

Implementation notes for `app/scribe_review.py` (called by `scribe.review()` and, for the physician's own edits,
`signing.review_final()`). Synthetic checks only: nothing here is clinical validation, and nothing measures a real
Claude model or real speech recognition.

## Root causes found

The independent benchmark (PR 73) showed the review layer alerting on 23 of 48 injected defects. Reading the code
explains why:

1. `review()` verified that a quote *exists*, that its eye *matches the field's eye*, and that it holds a hedge word.
   It never asked whether the **value follows from the quote**. A changed number, a dropped "no", a severity changed
   from mild to severe all passed.
2. Quotes were never checked against the **structure** they support (a real quote about the cornea filed under the lens).
3. The IOP check read only the first number after "IOP/pressure ... OD", ignored decimals, spoken numbers, "in the right
   eye" phrasings and corrections, and raised a false alarm on a superseded or comparative number. There was no VA or
   chief-complaint check.
4. **Nothing at all** looked at medications, orders, procedures billed, follow-up, assessment/plan text, history versus
   today, or dictated facts missing from the note.
5. The hedge list lacked "likely", "I believe", "cannot exclude", "appears" and similar.
6. `signing.review_final()` re-reviewed only the AI draft; the physician's own edits were never examined, so a finding
   typed under the wrong eye raised nothing (0 of 3).

## Design

* One new module, `app/scribe_review.py`. Pure functions on text; no model call, no network, no database, no clinical
  thresholds. Typical review time is about 1 ms (p95 3 ms on the synthetic set), so it adds no visible delay.
* Same `ReviewItem` schema and kinds as before: `contradiction`, `laterality`, `unsupported` (high priority, blocking),
  `uncertain` (open ambiguity, blocking), `missing` (not blocking). API request/response schemas are unchanged.
* One item per (kind, field): messages about the same issue are joined, never repeated; items are ordered by urgency.
  Provider-reported items are kept first.
* A check fires only when the dictation gives clear evidence. Rewording and paraphrase stay silent.
* Technician values are never replaced: a dictated value that differs is a contradiction to acknowledge.

| Area | What is checked |
|---|---|
| Laterality | several eyes in one quote: the words supporting a value must belong to that eye; a correction aimed at one eye (`Vitreous OU clear. Actually OS ...`) does not undo the other; medication, order and procedure eye against the dictated eye |
| Negation and uncertainty | value negated differently from its quote (both directions); wider hedge list; a hedge aimed at the other eye is ignored; "no evidence of" is not a hedge; a hedged finding dictated but not filed is an open question |
| Numbers | every number in a value must be in its quote; a severity word the quote contradicts; a measurement in one of several quotes the value dropped; IOP (all mentions, decimals, spoken numbers, `OD 18 OS 17`, "in the right eye", last value after a correction wins, unsided pair compared as a set, comparisons and times ignored), VA by correction type, chief-complaint eye |
| Medications | name present; eye; frequency, duration, dose against the dictated sentence; stop/hold dictated but listed; reported use versus a new prescription; a later correction wins |
| Time | history clause filed as today's finding; an order that the dictation says is already done; a procedure or test billed only on history, plan or refusal; "conjunctiva injected" is not an injection |
| Evidence | quote about another structure; self-correction left inside a value; assessment/plan text that is words the physician took back, has a number nobody said, mostly new words, or holds an exam sentence; follow-up interval absent, wrong, or corrected later |
| Omissions | a structure dictated today for an eye that appears nowhere in the note (`missing`, or `uncertain` when hedged) |
| Final edit (`signing.py`) | physician-typed text naming the other eye; a finding moved to an eye the dictation never mentioned (superseded sentences give no support); a number changed to one in neither dictation nor chart; assessment and plan about different eyes when the edit created that |

New wording by the physician is never flagged. A flagged edit needs one acknowledgement and is then recorded as the
physician's, as before.

## Measurements (offline suite of PR 73, mock parser, synthetic cases)

Run on the PR 73 suite with the new files exported alongside the pinned ones. `baseline/` and the source manifest were
**not** edited; see "Independent verification". Numbers are the suite's own, baseline = base commit `e0328b8`.

| | Baseline | Candidate |
|---|---|---|
| Injected defects detected by evaluator | 48/48 | 48/48 |
| Injected defects the app alerts on | 23/48 | **45/48** |
| Wrong-side physician edit alerted | 0/3 | **3/3** |
| Other final-review scenarios | 12/12 | 12/12 |
| Technician IOP conflicts found / false alarms | 5 of 11 / 2 | **11 of 11 / 0** |
| Mock extraction micro F1 | 89.3% | 89.3% (unchanged: extraction was not touched) |
| Control cases still scoring zero errors | 136/136 | 136/136 |
| Review time p50 / p95 per note | 0.04 / 0.11 ms | 0.98 / 2.96 ms |

Injected defects the app alerts on, by class (3 each): bilateral expansion, dropped final plan, invented evidence,
omitted assessment, quote from other eye, side swap and unsupported normal were already caught. Newly caught (0 → 3):
critical finding omitted, follow-up interval changed, medication wrong eye, negation reversed, numeric change, quote from
another field, wrong time context; lost uncertainty 2 → 3.

**Still missed: medication directions (0/3).** The checks do fire (`contradiction:medications`, tested), but the suite's
`RELEVANT` map lists no review kind for the error class `medication_instruction_error`, so the suite can never count an
alert for it. That is a scoring-map gap in `ehr/evaluations`, which was not touched. The same empty mapping applies to
`unsupported_order/medication/procedure/diagnostic/follow_up/plan`.

### False positives

The control candidates (reference-correct output, 136 cases) now produce 168 review items. Four are not in the
reference's expected list, against 2 before (both of those old false alarms are fixed):

* `cr07`, `cr11`: the control's plan/assessment text is the self-corrected wording the reference accepts ("Plan: start
  drops OS" before a correction to OU; "Correction, wet AMD left eye"). Flagged because the text really contains the
  retracted or correction words.
* `tm05`: the suite's fixture bills code 92134 (OCT) for fundus photos; the dictation never mentions OCT. A fixture
  artifact: the reference asserts no billing code.
* `ms06`: a statement truncated mid-word ("deep and qui") is reported as dictated-but-not-filed (non-blocking `missing`).

On the mock parser's own output, further alerts appear on real parser defects the reference records (e.g. "injected"
conjunctiva billed as 67028, a history sentence billed as OCT, a non-interval stored as follow-up). The suite's report
labels these "false positive" only because its `RELEVANT` map has no kind for those error classes.
Blocking items shown to a physician across the 136 mock notes rose from 15 to 50; most sit on parser defects, so this
number is not what a note from a better provider would show. It must be measured again on real provider output.

## Remaining limits

* Regex and word-list based: English, plain phrasing. Unusual abbreviations, spoken fractions ("twenty forty"),
  non-English dictation, and paraphrase-heavy model summaries can be missed or (rarely) over-flagged.
* Medication checks use the dictated sentence containing the drug name; two drugs in one sentence share it.
* `review_final` still does not receive the physician's final **medication, order and code lists** (`main.py` owns that
  call), so a wrong-eye edit of a medication is not rechecked at signing. `scribe_review.check_medications` is ready to
  be called there.
* No check of drug-allergy, dosing safety or clinical appropriateness (deliberately out of scope).
* Truncated dictation is not detected in general.
* Real Claude output is not available offline; thresholds like "3 plain words apart" are tuned on 136 authored cases.

## Frontend implications

None required. Items arrive in the existing `review` list with the same kinds. Messages are longer and quote the
conflicting words; the UI may want to wrap long messages. New `field` values on items: `medications`, `orders`,
`procedures`, `diagnostics`, `follow_up`, `chief_complaint`, `va_*` (acknowledgement ids are still `kind:field`).

## Independent verification

1. `cd ehr/backend && pip install -r requirements.txt && EHR_TEST_ADMIN_URL=postgresql://postgres:postgres@localhost/postgres pytest -q`
   (all 318 pass; `tests/test_scribe_review.py` and `tests/test_scribe_final_review.py` need no database).
2. In a scratch copy of PR 73's `ehr/evaluations/ophthalmology_scribe`, add `ehr/backend/app/scribe_review.py` to
   `imported` in `data/source_manifest.json` (the suite exports only listed files), then
   `python -B -m scribe_eval backend-status` and `backend-check --out out`. Behaviour is expected to be **different**
   from the frozen reference, so this is the `behavior_changing_rebaselined` path of `BACKEND_BASELINE.md`: review
   `out/backend_check.json`, and only then approve and `freeze --update-baseline` in a separate reviewed change.
   Without approval, run each command with `--allow-backend-drift` (`all` refuses drift; run `baseline`, `mutate`,
   `final-review`, `transcripts`, `report` separately) and compare with `baseline/`.
