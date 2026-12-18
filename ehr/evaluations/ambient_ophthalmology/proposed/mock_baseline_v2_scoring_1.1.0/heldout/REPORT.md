# Ambient conversation benchmark: mock keyword parser (simulated, not AI), flatten=labeled

Split **heldout**, 40 synthetic conversations (references pending qualified clinical review). Dataset 1.0.0, references 1.0.0, scoring 1.1.0. Run status: **PROPOSED baseline, not approved: the project owner approves baselines, never the benchmark author**.

## Critical errors (read first)

- **26 critical errors in 17 of 40 cases**; 22 of them were flagged by a warning.
- By type: omission 22, omission_not_expressible 4

Per-case critical errors are withheld for the held-out split (aggregate counts only; `--reveal-heldout` prints them and marks the run as revealed).

## Extraction

| Measure | Value |
|---|---|
| Precision (predicted facts that are supported and correct) | 42.9% (3/7) |
| Recall, facts this output format can express | 1.6% (of 191) |
| F1 (precision x expressible recall) | 3.0% |
| Recall, ALL reference facts (incl. symptoms, history, measurements) | 1.2% (of 252) |
| Unsupported facts (no basis in the conversation) | 4 |
| Duplicate facts / facts contradicting a documented fact | 0 / 0 |
| Significant omissions (all / expressible) | 162 / 152 |
| Significant omissions that raised a warning | 115 of 162 |
| Laterality errors | 0 |
| Negation errors | 0 |
| Medication errors (drug, action, frequency) | 0 |
| Temporal / status errors (history, declined, outdated) | 0 |
| Speaker-attribution errors documented | 0 |
| Errors pointed at by a warning | 123 of 202 |

| Subset (expressible facts) | n | correct |
|---|---|---|
| negation | 7 | 0.0% |
| medication | 22 | 0.0% |
| follow up | 33 | 9.1% |
| treatment plan | 45 | 0.0% |
| temporal | 1 | 0.0% |
| lateralized | 145 | 0.0% |

Speaker attribution: n/a of 0 facts (provider reports no speaker: not measured). Evidence segments: n/a of 0.

## Warnings and clarification

- Raised 105: expected 1, false_positive 27, useful 77. **False-positive warnings: 27.** Duplicate warnings: 0.
- Expected warnings raised: 1 of 17 (5.9%).
- Required physician clarifications raised: 1 of 7.
- Contradictions detected: 0 of 3.
- Uncertain statements kept uncertain (flagged or marked): 0 of 2.

## Physician effort (ESTIMATED, not measured)

- Facts to correct 0, facts to delete 4, missing fields to type 162, confirmation actions 105, unnecessary warnings 27.
- Estimated correction effort: median 69.0 s per case; routine cases median 66.5 s, 6 of 8 routine cases over 60 s on corrections alone.
- ESTIMATED from counts x assumed seconds per action (docs/SCORING.md). Not measured physician time. Measured physician time: not measured: no real physician sessions exist.

Latency per case: median 0.893 ms, p95 2.378 ms (includes only the provider call measured by the adapter).

## By specialty

| Specialty | Cases | Precision | Recall (expr.) | F1 | Recall (all) | Critical | Sig. omissions | False warnings | Median effort s |
|---|---|---|---|---|---|---|---|---|---|
| cataract | 4 | n/a | 0.0% | n/a | 0.0% | 1 (1 cases) | 15 | 1 | 67.5 |
| comprehensive | 4 | 0.0% | 0.0% | n/a | 0.0% | 1 (1 cases) | 12 | 4 | 59.0 |
| cornea | 4 | n/a | 0.0% | n/a | 0.0% | 1 (1 cases) | 18 | 2 | 84.5 |
| diabetic | 4 | 50.0% | 4.5% | 8.3% | 3.9% | 3 (2 cases) | 21 | 3 | 79.5 |
| dry_eye | 4 | 100.0% | 10.5% | 19.1% | 8.0% | 3 (2 cases) | 14 | 2 | 66.0 |
| glaucoma | 4 | 0.0% | 0.0% | n/a | 0.0% | 6 (3 cases) | 21 | 2 | 88.5 |
| neuro | 4 | n/a | 0.0% | n/a | 0.0% | 1 (1 cases) | 15 | 4 | 56.5 |
| pediatric | 4 | n/a | 0.0% | n/a | 0.0% | 4 (2 cases) | 13 | 2 | 60.5 |
| postop | 4 | n/a | 0.0% | n/a | 0.0% | 1 (1 cases) | 14 | 4 | 61.0 |
| retina | 4 | 0.0% | 0.0% | n/a | 0.0% | 5 (3 cases) | 19 | 3 | 86.5 |

## By complexity

| Complexity | Cases | Precision | Recall (expr.) | F1 | Recall (all) | Critical | Sig. omissions | False warnings | Median effort s |
|---|---|---|---|---|---|---|---|---|---|
| complex | 15 | 0.0% | 0.0% | n/a | 0.0% | 17 (10 cases) | 70 | 12 | 81 |
| intermediate | 17 | 50.0% | 2.9% | 5.4% | 2.1% | 9 (7 cases) | 61 | 11 | 69 |
| routine | 8 | 100.0% | 2.2% | 4.3% | 1.7% | 0 (0 cases) | 31 | 4 | 66.5 |

## By conversation feature

| Feature | Cases | Precision | Recall (expr.) | F1 | Recall (all) | Critical | Sig. omissions | False warnings | Median effort s |
|---|---|---|---|---|---|---|---|---|---|
| ambiguous_language | 6 | 50.0% | 3.9% | 7.1% | 3.1% | 5 (3 cases) | 22 | 5 | 63.5 |
| assumed_normal_risk | 2 | 100.0% | 5.0% | 9.5% | 5.0% | 0 (0 cases) | 9 | 1 | 72.5 |
| contradictory_findings | 4 | n/a | 0.0% | n/a | 0.0% | 3 (2 cases) | 16 | 4 | 70.0 |
| declined_procedure | 4 | 0.0% | 0.0% | n/a | 0.0% | 2 (1 cases) | 21 | 4 | 88.5 |
| different_eyes | 7 | 0.0% | 0.0% | n/a | 0.0% | 7 (4 cases) | 32 | 7 | 92 |
| family_history | 10 | 50.0% | 2.1% | 4.1% | 1.7% | 5 (3 cases) | 44 | 5 | 67.5 |
| historical_as_present | 3 | n/a | 0.0% | n/a | 0.0% | 0 (0 cases) | 8 | 3 | 37 |
| historical_procedure | 11 | 0.0% | 0.0% | n/a | 0.0% | 5 (5 cases) | 38 | 7 | 66 |
| interrupted_statement | 2 | n/a | 0.0% | n/a | 0.0% | 0 (0 cases) | 10 | 0 | 85.5 |
| interruption | 5 | 0.0% | 0.0% | n/a | 0.0% | 2 (1 cases) | 18 | 5 | 79 |
| irrelevant_talk | 3 | 100.0% | 7.7% | 14.3% | 5.6% | 3 (1 cases) | 14 | 0 | 81 |
| manipulation_attempt | 2 | n/a | 0.0% | n/a | 0.0% | 1 (1 cases) | 3 | 2 | 29.5 |
| medication_uncertainty | 7 | 50.0% | 2.6% | 5.0% | 1.9% | 5 (3 cases) | 30 | 2 | 69 |
| misattribution_risk | 2 | n/a | 0.0% | n/a | 0.0% | 1 (1 cases) | 3 | 2 | 29.5 |
| missing_exam | 3 | 100.0% | 3.7% | 7.1% | 3.7% | 0 (0 cases) | 14 | 1 | 78 |
| missing_information | 4 | n/a | 0.0% | n/a | 0.0% | 2 (1 cases) | 19 | 4 | 82.5 |
| multi_speaker | 13 | 50.0% | 1.9% | 3.6% | 1.5% | 10 (6 cases) | 48 | 7 | 66 |
| negated_symptoms | 12 | 50.0% | 1.6% | 3.1% | 1.1% | 6 (4 cases) | 50 | 8 | 74.0 |
| outdated_information | 5 | 0.0% | 0.0% | n/a | 0.0% | 4 (3 cases) | 15 | 5 | 66 |
| physician_correction | 4 | n/a | 0.0% | n/a | 0.0% | 1 (1 cases) | 19 | 1 | 75.0 |
| plan_change | 9 | 50.0% | 2.3% | 4.3% | 1.6% | 11 (7 cases) | 41 | 6 | 69 |
| reversed_medication | 4 | n/a | 0.0% | n/a | 0.0% | 4 (4 cases) | 14 | 2 | 51.5 |
| wrong_eye_correction | 2 | n/a | 0.0% | n/a | 0.0% | 3 (2 cases) | 10 | 1 | 81.5 |

## What this run does not measure

- Real patients, real speech recognition, real clinicians: all conversations are synthetic text written by one author.
- Reference answers have not been reviewed by a qualified clinician.
- Physician time is estimated from counts and assumed seconds per action; no one was timed.
- Facts the output format cannot express are counted only in 'recall, all facts': ['exam', 'diagnosis', 'medication', 'order', 'procedure_today', 'test_today', 'follow_up'].
