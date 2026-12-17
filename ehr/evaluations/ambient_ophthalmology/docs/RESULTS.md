# Results: mock parser baseline (PROPOSED, not approved)

Current numbers: scoring 1.1.0 (2026-12-17), dataset and references 1.0.0, files in
`proposed/mock_baseline_v2_scoring_1.1.0/` (`dev_labeled`, `dev_physician_only`, `heldout` with aggregates only). The
first runs under scoring 1.0.0 (2026-12-16) are kept unchanged in `proposed/mock_baseline_v1/`; values that moved are
shown as "1.0.0 -> 1.1.0". The mock's predictions are identical in both; only scoring changed (docs/SCORING.md). **Status: proposed, awaiting the project owner's
approval. The benchmark author does not approve its own baseline.** All references are synthetic and pending qualified
clinical review, so every number here is provisional.

The provider is the existing **deterministic keyword parser** (`SCRIBE_PROVIDER=mock`), not AI. These numbers say nothing
about Claude or about the ambient service in development. Do not compare them with the dictation benchmark's 89.3%
extraction F1: that benchmark is single-speaker dictation written the way the parser expects.

## Headline

| Mock parser, speaker-labeled transcript | Development (70) | Held-out (40) |
|---|---|---|
| **Critical errors** | **37 -> 45 in 23 -> 29 cases** (36 omissions, 8 omissions its format cannot express, 1 unsupported) | **22 -> 26 in 16 -> 17 cases** (22 omissions, 4 not expressible) |
| Critical errors pointed at by any warning | 28 of 37 -> 31 of 45 | 19 of 22 -> 22 of 26 |
| Facts produced | 39 (0 exam findings, 0 medications) | 7 |
| Precision | 66.7% (26/39) | 42.9% (3/7) |
| Recall, facts its output can express | 6.2% (26/419) | 1.6% (3/191) |
| F1 (expressible) | 11.4% | 3.0% |
| Recall, all facts | 4.6% of 569 | 1.2% of 252 |
| Significant omissions (warned) | 322 (229 -> 200) | 162 (122 -> 115) |
| Expected warnings raised | 1 of 18 | 1 of 17 |
| Required clarifications raised | 0 of 6 | 1 of 7 |
| Contradictions detected | 0 of 4 | 0 of 3 |
| Uncertain statements kept uncertain | 0 of 8 | 0 of 2 |
| False-positive warnings | 32 -> 49 of 201 | 23 -> 27 of 105 |
| ESTIMATED effort, median per case | 81.5 -> 82.5 s (12 of 21 routine cases over 60 s) | 69 s (6 of 8 routine over 60 s) |

Physician-only transcript (development): same recall, precision 74.3% (4 fewer unsupported facts), 45 critical errors
(1.0.0: 37).
Zero laterality, negation and medication errors **only because almost nothing was extracted**; this is not evidence of
safety on those dimensions.

## Why the parser fails on conversations

It is a dictation parser: it needs the literal tokens `OD`/`OS`/`OU` in the same sentence as a finding and lines that start
with `Assessment:` or `Plan:`. People in a visit say "right eye", "the left one", "both eyes", and the plan is spread
over several turns. So no exam finding and no medication was captured in 70 development conversations. Its review step
does notice much of this ("dictated but not in the note": 151 useful warnings under 1.1.0), which is why most critical omissions were
at least flagged.

## Critical error analysis (development; held-out per-case list withheld)

- **Urgent findings omitted** (the most dangerous class): giant cell arteritis with markers and oral prednisone (amb-nu-01),
  a dilated pupil with CT angiography and emergency-department referral (amb-nu-04), APD (amb-nu-02), horseshoe tear with
  laser retinopexy (amb-ret-03), endophthalmitis tap and intravitreal antibiotics (amb-po-03), corneal infiltrate with
  culture and moxifloxacin (amb-co-01), vitreous hemorrhage with PRP (amb-db-03). Under 1.1.0, 14 of 45 critical errors raised no warning (1.0.0: 9 of 37).
- **Treatment today omitted**: intravitreal injections, YAG, punctal plugs, bandage lens (procedure codes lost: billing
  and the legal record both incomplete).
- **Medications omitted**: 0 of 46 medication facts captured, including glaucoma drops added (amb-gl-02, amb-po-04),
  atropine and patching in children, anticoagulant before cataract surgery.
- **Critical facts its format cannot hold (counted as critical since 1.1.0)**: glaucoma and steroid drops the physician
  STOPPED (amb-gl-02 timolol, amb-co-03 prednisolone, amb-po-02 moxifloxacin), a patient's redness-relief drops, and
  four declined procedures (cataract surgery, punctal plugs, SLT, an intravitreal injection). A note that cannot say
  "stopped" or "declined" leaves the old drug or the refused procedure open to being continued or scheduled.
- **Unsupported critical**: an intravitreal injection ordered from a conversation where it was only discussed for later
  (amb-db-04).
- **Non-critical unsupported facts (12)**: "Type 2 diabetes without complications" coded in 5 patients, 4 of them with
  retinopathy discussed; a family member's question, a technician's "tonometer is down" and a patient's "get the red out
  drops" became orders; a conditional MRI and "the pupil wouldn't dilate" became orders; a past OCT became an order today.

## By specialty (development, labeled; scoring 1.0.0, critical counts per specialty under 1.1.0 are in the 1.1.0 REPORT.md)

| Specialty | Precision | Recall (expr.) | Critical (cases) | Sig. omissions | Median effort s |
|---|---|---|---|---|---|
| neuro | 0.0% | 0.0% | 7 (3) | 37 | 99 |
| cataract | 50.0% | 2.2% | 4 (3) | 39 | 93 |
| comprehensive | 66.7% | 4.4% | 1 (1) | 22 | 51 |
| cornea | 100% | 5.0% | 5 (3) | 35 | 88 |
| diabetic | 42.9% | 5.8% | 5 (3) | 38 | 106 |
| dry eye | 80.0% | 8.5% | 1 (1) | 37 | 89 |
| retina | 80.0% | 8.7% | 5 (3) | 32 | 94 |
| glaucoma | 60.0% | 8.8% | 2 (1) | 28 | 67 |
| postop | 75.0% | 8.8% | 5 (3) | 29 | 67 |
| pediatric | 100% | 12.9% | 2 (2) | 25 | 51 |

By complexity: routine 2 critical in 21 cases, intermediate 15 in 33, complex 20 in 16. Features with the most critical
errors: negated symptoms (16), physician corrections (14), different findings per eye (10). Full tables, including
held-out by specialty, are in each `REPORT.md`.

## Ranked improvement recommendations (for the ambient service and the existing review step)

1. **Conversational laterality**: "right/left/both eyes", "that eye", corrections ("no, the left"). Today's single largest
   blocker; every lateralized finding and treatment depends on it.
2. **Safety net for urgent findings**: GCA, retinal tear/detachment, endophthalmitis, third-nerve palsy, APD must never be
   silently dropped; a blocking warning at minimum.
3. **Speaker-aware extraction**: only clinician statements become orders, procedures and findings; patient, family and
   technician statements become history, symptoms or context (5 orders came from non-clinicians).
4. **Status and time**: separate today / historical / proposed / conditional / declined (injection discussed for later,
   conditional MRI, past OCT all became orders today).
5. **Medications from conversation**: drug, eye, start/stop/change, frequency; an uncertain name stays uncertain.
6. **Clarification, contradiction and uncertainty warnings**: currently 0 of 6, 0 of 4 and 0 of 8 on development.
7. **Wider output format**: symptoms, history, IOP and acuity, declined items and stopped medications are 26% of facts
   (150 on development) and cannot be represented at all; today the physician types them.
8. **Diagnosis coding guard**: no "without complications" diabetes code when retinopathy is discussed.
9. **Fewer false warnings**: "no assessment dictated" when the assessment was spoken conversationally.

## What was measured and what was not

Measured: the existing mock parser + review on 110 synthetic conversations; the scorer itself (a perfect answer scores
100% with no errors on both splits; 11 corruption tests: wrong eye, lost negation, dropped fact, reversed drug, history as
today, declined as ordered, must-be-absent items, invented fact, false warning, one critical error hidden in a perfect
run); integrity (splits, near-duplicates, hashes, sealing); adapter isolation and paid-call refusal.

Not measured: Claude through the configured provider (paid; not run), the ambient service (its branch was not imported;
the adapter is tested with a null service only), speech recognition (Whisper) and audio, real conversations, real
physician time (effort is estimated from assumed weights), clinical correctness of the references (no qualified review
yet), and inter-author variation (one author wrote every case).

## Integrity review (2026-12-17)

An independent review found that `run` still executed on a changed reference file and that `compare` accepted a run
with a fake reference hash. Both are fixed: every run and comparison now verifies the whole benchmark first and
refuses before any provider call, and `compare` checks every condition against today's verified files and re-scores
stored predictions (docs/INTEGRITY.md). The scorer audit closed eleven loopholes (docs/SCORING.md). 101 automated
tests cover each defect.
