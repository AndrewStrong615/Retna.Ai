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

## Round 2: the final submitted lists (medications, orders, procedures, follow-up)

**Defect found by the independent reviewer:** the transcript says right eye, the draft has OD, the physician edits the
medication to OS, `/sign` accepts it with no review. `signing.review_final` only looked at the findings.

### Callable interface (for the persistence/signing thread, PR 76)

Nothing existing changed signature: `signing.review_final(ai, final, masked, on_file, acknowledged) -> dict` keeps its keys
and behaviour. `scribe_review.check_medications / check_orders / check_billed_today / check_follow_up` keep their names and
return `[(kind, field, message)]`; only the `field` of list items is now per line (below).

    signing.review_submission(ai, final, masked, on_file, acknowledged, *,
                              medications, orders, billing, follow_up) -> dict
        ai            scribe.ScribeResult      the stored AI draft
        final         scribe.Exam              the physician's findings
        masked        str                      the original de-identified dictation
        on_file       dict                     technician values (as for review_final)
        acknowledged  list[str]                confirmed item ids
        medications   list[scribe.MedDraft]    FINAL lists as submitted
        orders        list[scribe.Order]
        billing       scribe.Billing           FINAL procedures / diagnostics
        follow_up     str | None
    returns review_final's keys (open, required, acknowledged, provenance, corrections, items) plus
        open_items    list[dict]   blocking items still unconfirmed (use this to refuse the signature)
        stale         list[str]    confirmations that name content no longer submitted
        items[]       every item: {id, kind, category, issue?, field, message, blocking, edited, bound?}

    scribe_final.review_lists(ai, *, medications, orders, billing, follow_up, transcript, on_file=None) -> list[dict]
    scribe_final.resolve(items, acknowledged) -> {"open": [...], "acknowledged": {id: message}, "stale": [id]}
    scribe_final.replaced_fields(ai, *, medications, orders, billing, follow_up) -> set[str]

Item identity: findings keep `kind:field`. List items are `kind:<list>[<key>]#<digest>`: the key is the line's first four words
plus its occurrence number (`medications[timolol#2]`, `orders[oct-macula#1]`, `procedures[67028-rt#1]`), so two identical
lines are two items and reordering a list renames nothing. The digest (10 hex of sha1) covers the issue code and the
submitted values (drug, eye, directions, order text, procedure code and modifiers, follow-up text), so a confirmation of
"timolol OS" does not cover "timolol OU", and confirming one drug never covers another. `category` is
`finding | medication | order | procedure | follow_up`; `blocking` is false only for `missing` (and the "removed" note).

Behaviour that matters for the signing transaction:
- A line identical to the AI draft is NOT re-reported by `review_lists` (the draft review already did); its draft item
  (`kind:field` without a digest, e.g. `laterality:medications[timolol#1]`) is still enforced and confirmable as before.
- A line the physician CHANGED or REMOVED: its draft item is dropped (`replaced_fields`, applied inside
  `review_submission`) and the submitted line is judged on its own. Fixing a discrepancy therefore resolves it; an
  unrelated correction resolves nothing else. `review_final` alone still returns the draft items of AI lines unchanged:
  PR 76 should call `review_submission` (or drop them with `replaced_fields`) when it has the final lists.
- A correct physician fix (an edit that agrees with the dictation) raises nothing. A deliberate override (a value the
  dictation does not support) is a blocking item that the physician confirms with its id: the override stays possible.
- Nothing is ever altered or recommended; the report only describes. Deterministic, no model call.

### What is checked on a submitted line

| List | Discrepancy codes (`issue`) |
|---|---|
| medication | `not_in_dictation`, `eye_mismatch` (OD/OS/OU against the sentence naming it), `eye_missing`, `eye_not_dictated`, `directions_mismatch` (frequency/duration words not dictated; directions copied from another drug), `directions_lost` (dictated schedule, length, taper or strength missing from the line, `directions.py`), `concentration_mismatch`, `route_mismatch` (drops/ointment/oral...), `stopped_in_dictation`, `instruction_reversed`, `reported_use` |
| exam finding | `exam_detail` (`app/exam_details.py`): the finding leaves out an abnormality its own quotes name, has another grade (1+ / 2+), a place that excludes the dictated one (superior / inferior, subretinal / intraretinal ...) or another cup to disc ratio. Judged again on the note as submitted | contradiction |
| order | `detail_swapped`, `detail_lost`, `interval`, `urgency_lost` (`app/order_details.py`; one joined item `order_detail` on the draft): another test, drug, specialist or time than dictated, or "urgently" in neither the order nor the plan. Judged again on every submitted list |
| billed code | `code_mismatch` (the code is for something that was not dictated, e.g. 67210 for an injection), `side_missing`, `eye_mismatch` (`app/order_details.py`, `CODES`) |
| order | `not_in_dictation`, `already_done` (history or done earlier today), `eye_mismatch` (also OU against one dictated eye) |
| procedure / test billed | `not_done_today` (history, plan, refused), `not_in_dictation`, `eye_mismatch` (RT/LT/50 against the dictated side); "mild/conjunctival injection" is redness, not 67028 |
| follow-up | interval not dictated, or corrected later in the dictation (only when the physician changed it) |

`scribe.ReviewItem` has a new optional `code` (comma-joined issue codes for list items; null otherwise), additive.

### Control alerts, one by one (reference-correct controls; 4 unexpected items before, 3 after)

| Case | What was dictated / filed | Why it fired | Verdict |
|---|---|---|---|
| cr11 | "Assessment: wet AMD right eye. Correction, wet AMD left eye." filed as "Correction, wet AMD left eye" | the leftover word "Correction" | Reviewer too eager (content is the standing statement). Fixed: a bare leading label over words that stand is no longer blocking; a marker in the middle of a value still is |
| cr07 | "Plan: start drops OS. Correction, drops OU." plan filed as "Plan: start drops OS" | the retracted wording is in the note | Reviewer right; the reference accepts the retracted text and forbids nothing (ambiguous reference). Kept |
| tm05 | dictation says fundus photos; the control fixture bills 92134 (OCT) for every diagnostic | 92134 not dictated | Reviewer right; fixture artifact (evaluation limitation). Kept |
| ms06 | dictation ends mid-word ("Anterior chamber OS deep and qui"); the control leaves it out | dictated but not in the note (informational) | Reasonable: a cut-off sentence is what a physician should see; non-blocking. Kept (the mock parser's OTHER ms06 output, which files the cut-off word as a value, is now flagged: see below) |

Two more reviewer defects found while checking the mock output: "mild injection" (conjunctival redness) was billed as an
intravitreal injection and the reviewer believed it (cases md05, rt05): fixed; an order filed without an eye said "filed as
NA" instead of saying it has no eye (tm04): wording fixed.

Round 3 (final validation) on the same four: no rule was loosened and no reference case was edited to improve a score. The three remaining
alerts stay because each one tells a physician something true (cr07 retracted wording left in the plan, tm05 an OCT code with no OCT
dictated, ms06 a sentence that stops). They are counted as unexpected items, not hidden.

**ms06, the truncated value.** The mock parser filed `anterior_chamber_os: "deep and qui"`, a cut-off word taken as the finding, and nothing
flagged it. New `scribe_review.check_truncated` (draft check, `uncertain`, so blocking): the evidence quote of a finding runs to the end of a
dictation that has no closing punctuation, and the last word (3+ letters) is a proper prefix of a typical finding word (`ENDINGS`) and not
a word itself. "the dictation stops in the middle of a word ("qui")". A dictation that simply lacks a final full stop is NOT flagged
(tests). Limit: only words from the finding word list are recognised; a cut-off drug name or number is not.

### Round 2 measurements (offline suite, mock parser, synthetic cases; none of this is real Claude or physician accuracy)

| | frozen base | round 1 | round 2 |
|---|---|---|---|
| 1 Extraction micro F1 (tp/fp/fn) | 89.3% (461/25/86) | same | same (the review layer never changes extracted values) |
| 2 Injected defects the app flags, frozen scorer 1.0.0 | 23/48 | 45/48 (round-1 counting) | 39/48: list lines cannot be credited in 1.0.0 (see 9) |
| 2b Same, scoring 1.1.0 (per-line credit) | n/a | n/a | 48/48 |
| 3 Evaluator detects injected defects | 48/48 | 48/48 | 48/48 |
| 4 Wrong-eye final edit, findings | 0/3 | 3/3 | 3/3 |
| 4b Wrong-eye edit of a medication (new, test_scribe_final_lists.py) | not flagged | not flagged | flagged and bound to the value |
| 5 Medication discrepancies (wrong eye / directions, mutants) | 0/6 | 0/6 | 6/6 under 1.1.0 (0/6 under 1.0.0, evaluator limit) |
| 6 Unexpected items on reference-correct controls | n/a | 4 | 3 (167 items) |
| 6b Scorer "false positives" on mock output | 3 | 18 labelled (list items) | 5 under 1.1.0 (all genuine mock-parser defects or ambiguous references) |
| 7 Errors still not flagged (non-omission, mock parser) | many | 5 | 1 (ms06 truncated value "deep and qui"); cr09 garbage follow-up, md05/rt05 red-eye "injection", tm04 now flagged and credited |
| 8 Behaviour changes | | | final lists reviewed; per-line list ids; `ReviewItem.code`; leading "Correction," label no longer blocking; red-eye injection not 67028 |
| 9 Scoring changes | | | 1.1.0 adds per-line correspondence; default stays 1.0.0 (docs in the eval folder) |
| 10 Review time p50 / p95 per note | 0.04 / 0.11 ms | 0.98 / 2.96 ms | 1.07 / 2.96 ms |

Round 3 differences (same suite, same references): ms06 truncated value now flagged (item 7: every one of the 51 non-omission mock errors is now alerted under 1.1.0; of 80 omitted facts 23
are alerted and 57 are not, because an omission has no text to check against); `backend-check` (frozen scoring): 0 regressions, **22** cases changed (ms06 added), 30+ errors newly alerted, 0 lost;
directions-mismatch messages now read "four times daily not dictated" instead of the internal "f4".
Round 2 backend `pytest`: 355 passed; the round 3 total is in the PR description.

## Remaining limits

* Regex and word-list based: English, plain phrasing. Unusual abbreviations, spoken fractions ("twenty forty"),
  non-English dictation, and paraphrase-heavy model summaries can be missed or (rarely) over-flagged.
* Medication checks use the dictated sentence containing the drug name; two drugs in one sentence share it.
* `review_final` still does not receive the physician's final **medication, order and code lists** (`main.py` owns that
  call), so a wrong-eye edit of a medication is not rechecked at signing. `scribe_review.check_medications` is ready to
  be called there.
* No check of drug-allergy, dosing safety or clinical appropriateness (deliberately out of scope).
* Truncated dictation is detected only when the last word is a cut-off finding word (`check_truncated`); a cut-off drug name, number or
  anything before the last word is not.
* Real Claude output is not available offline; thresholds like "3 plain words apart" are tuned on 136 authored cases.

## Frontend implications

None required. Items arrive in the existing `review` list with the same kinds. Messages are longer and quote the
conflicting words; the UI may want to wrap long messages. New `field` values on items: `medications`, `orders`,
`procedures`, `diagnostics`, `follow_up`, `chief_complaint`, `va_*` (acknowledgement ids are still `kind:field`).

## Independent verification

1. `cd ehr/backend && pip install -r requirements.txt && EHR_TEST_ADMIN_URL=postgresql://postgres:postgres@localhost/postgres pytest -q`
   (all pass, see the PR description for the count; `tests/test_scribe_review.py` and `tests/test_scribe_final_review.py` need no database).
2. In a scratch copy of PR 73's `ehr/evaluations/ophthalmology_scribe`, add `ehr/backend/app/scribe_review.py` to
   `imported` in `data/source_manifest.json` (the suite exports only listed files), then
   `python -B -m scribe_eval backend-status` and `backend-check --out out`. Behaviour is expected to be **different**
   from the frozen reference, so this is the `behavior_changing_rebaselined` path of `BACKEND_BASELINE.md`: review
   `out/backend_check.json`, and only then approve and `freeze --update-baseline` in a separate reviewed change.
   Without approval, run each command with `--allow-backend-drift` (`all` refuses drift; run `baseline`, `mutate`,
   `final-review`, `transcripts`, `report` separately) and compare with `baseline/`.
