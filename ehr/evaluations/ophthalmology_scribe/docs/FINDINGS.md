# Findings from the mock baseline (base SHA 8b2a1f2)

Prioritised version for engineers: `ENGINEERING_REPORT.md`.

The scribe under test is the offline keyword parser plus the real `review()` / `review_final()`. Nothing here says how
real Claude performs. Labels: **D** confirmed app defect (reproduced on synthetic text), **R** reference ambiguity,
**S** scorer limitation. Source file is `ehr/backend/app/scribe.py` unless stated. No production code was changed.

## Review layer (the part that protects physicians; applies to any provider)

| # | Case ids | Expected | Observed | App flagged? | Label | Follow-up test |
|---|---|---|---|---|---|---|
| 1 | cr09, tc12 | tech IOP 16, dictated corrected value differs | IOP check reads the first number only | no | D | corrected IOP vs tech baseline raises contradiction |
| 2 | tc02 | 16.5 vs tech 16.0 | decimal ignored | no | D | decimal IOP mismatch |
| 3 | tc03, tc04, tc07 | "is N in the right eye", spoken number, "116" | not parsed / mis-parsed | no | D | IOP phrasing table |
| 4 | cr01b, tc11 | no conflict (superseded 18; "0.5 higher than OD") | false contradiction alarm | yes (false) | D | superseded and comparative numbers do not alarm |
| 5 | hd11, ns08 | "likely", "I believe" are hedges | HEDGE list lacks them | no | D | hedge lexicon tests |
| 6 | hd (7 uncertain missed of 15) | hedged finding the parser drops | no uncertain item | no | D | dropped hedged finding still flagged |
| 7 | tc05, tc09, ns02 | VA / chief-complaint conflicts | no such check in `review()` | n/a | D (gap) | add VA check |
| 8 | final-review wrong_side_entry (3/3) | physician types a finding under the wrong eye | `review_final` reviews only the AI draft | no | D | `signing.py` should re-run side checks on final note |

## Extraction (mock parser; these only matter if the fallback is used)

| # | Case ids | Observed | Flagged? | Label |
|---|---|---|---|---|
| 9 | rt05, rt07, rt07b, ng08, ng08b, cr06, tm07b, md05 (10 total) | "injected" in a conjunctiva sentence becomes billing 67028 | no | D |
| 10 | tm01, tm09 | "OCT was done last visit" billed as 92134 | no | D |
| 11 | cr02-cr05, cr08, cr11 | superseded value kept | no | D |
| 12 | ns10 | later "Discs ou sharp" overwrites specific optic nerve values | no | D |
| 13 | cr09, ms08 | follow-up filled with a non-interval | no | D |
| 14 | lt02, lt10, lt13; ns01, ns03, ns07, ns09 | spelled-out sides and run-on abbreviations missed (omission) | partly | D |
| 15 | rt06, rt14, hd05, hd11, tm01, tm06 | orders in "Plan:" sentences not extracted | no | D |
| 16 | tm04 | left-eye order gets eye NA | no | D |
| 17 | cr07 | medication eye OS where correction made it OU (the one unflagged wrong eye) | no | D |
| 18 | md07 | exam sentence appended to plan_text (caught only through a `forbid`) | no | D |
| 19 | rt15 | false "missing plan" alert because "Follow up annually" was missed | yes (false) | D |

## Mutations (injected defects in clean controls: 48, evaluator detects 48, app alerts 23; the first 39 classes: 39/39 and 23/39)

The app missed all 3 of (since the review round: also followup_interval_changed, medication_wrong_eye, critical_finding_omitted): medication_directions, negation_reversed, numeric_change, quote_other_field,
wrong_time_context, and 1 of 3 lost_uncertainty. It caught all bilateral_expansion, dropped_final_plan,
invented_evidence, omitted_assessment, quote_other_eye, side_swap, unsupported_normal. So the review layer verifies
that quotes exist and sit on the right side, not that the value follows from the quote. Follow-up test: a quote that
says "no leak" with value "positive leak" should block.

## Scorer limitations and reference ambiguity (honest caveats)

- **S** Accept lists are lenient containment phrases; a candidate with extra wording around the right phrase passes.
- **S** One order versus two (rt06, hd11) is scored by phrase, not count.
- **S** plan_text contamination is detected only through authored forbids, not generally.
- **S** Billing "done today" checks presence and eye only, never the code; code choice is not evaluated.
- **R** hd03/hd03b expect follow-up "recheck soon"; rt08 pupils are optional; tm01 order is "repeat next visit|oct".
  These were fixed once the baseline showed them as reference errors (not app tuning); all changes were before freezing.
- **R** All references are synthetic and not clinician-reviewed. 136 cases is small: category numbers have wide error.
- Transcript pairs are hand-made, not Whisper output; 2 of 15 pairs with a clinically important change have WER < 20%,
  so WER alone would not have caught them.
