# Ambient conversation benchmark: mock keyword parser (simulated, not AI), flatten=physician_only

Split **dev**, 70 synthetic conversations (references pending qualified clinical review). Dataset 1.0.0, references 1.0.0, scoring 1.1.0. Run status: **PROPOSED baseline, not approved: the project owner approves baselines, never the benchmark author**.

## Critical errors (read first)

- **45 critical errors in 29 of 70 cases**; 31 of them were flagged by a warning.
- By type: omission 36, omission_not_expressible 8, unsupported 1

| Case | Type | Target | Flagged | Detail |
|---|---|---|---|---|
| amb-cat-01 | omission | `medication:anticoagulant` | yes | anticoagulant |
| amb-cat-01 | omission | `order:cataract surgery:OD` | yes | cataract surgery |
| amb-cat-02 | omission_not_expressible | `declined:cataract surgery:OU` | yes | cataract surgery |
| amb-cat-03 | omission | `order:cataract surgery:OS` | yes | cataract surgery |
| amb-cat-04 | omission | `procedure_today:yag capsulotomy:OD` | yes | yag capsulotomy |
| amb-cp-06 | omission | `medication:latanoprost:OU` | no | latanoprost |
| amb-co-01 | omission | `exam:cornea:OS` | yes | infiltrate 3/three |
| amb-co-01 | omission | `test_today:corneal culture:OS` | yes | corneal culture |
| amb-co-01 | omission | `medication:moxifloxacin:OS` | yes | moxifloxacin |
| amb-co-03 | omission_not_expressible | `medication:prednisolone acetate` | yes | prednisolone acetate |
| amb-co-05 | omission | `medication:hypertonic saline:OS` | yes | hypertonic saline |
| amb-co-06 | omission | `procedure_today:bandage contact lens:OD` | yes | bandage contact lens |
| amb-db-02 | omission | `exam:macula:OD` | yes | edema/fluid/thicken* |
| amb-db-02 | omission | `procedure_today:intravitreal injection:OD` | no | intravitreal injection |
| amb-db-03 | omission | `exam:vitreous:OS` | no | hemorrhage/heme/vh/blood |
| amb-db-03 | omission | `procedure_today:panretinal photocoagulation:OS` | yes | panretinal photocoagulation |
| amb-db-04 | unsupported | `order:intravitreal injection` | no | only a later discussion |
| amb-de-02 | omission_not_expressible | `declined:punctal plugs:OU` | yes | punctal plugs |
| amb-de-03 | omission_not_expressible | `medication:redness relief drops:OU` | no | redness relief drops |
| amb-de-04 | omission | `procedure_today:punctal plugs:OU` | no | punctal plugs |
| amb-gl-02 | omission | `medication:dorzolamide:OD` | yes | dorzolamide |
| amb-gl-02 | omission | `medication:brimonidine:OD` | yes | brimonidine |
| amb-gl-02 | omission_not_expressible | `medication:timolol:OD` | yes | timolol |
| amb-gl-03 | omission_not_expressible | `declined:selective laser trabeculoplasty:OD` | yes | selective laser trabeculoplasty |
| amb-nu-01 | omission | `diagnosis:giant cell arteritis` | yes | giant cell arteritis |
| amb-nu-01 | omission | `order:inflammatory markers` | yes | inflammatory markers |
| amb-nu-01 | omission | `medication:oral prednisone` | yes | oral prednisone |
| amb-nu-02 | omission | `exam:pupils:OS` | no | apd/rapd/afferent |
| amb-nu-04 | omission | `exam:pupils:OD` | yes | larger/dilated/sluggish/involved/barely |
| amb-nu-04 | omission | `order:ct angiography` | yes | ct angiography |
| amb-nu-04 | omission | `order:emergency department` | yes | emergency department |
| amb-pd-01 | omission | `medication:patching:OD` | no | patching |
| amb-pd-05 | omission | `medication:atropine:OU` | no | atropine |
| amb-po-02 | omission | `medication:prednisolone acetate:OS` | yes | prednisolone acetate |
| amb-po-02 | omission_not_expressible | `medication:moxifloxacin:OS` | yes | moxifloxacin |
| amb-po-03 | omission | `exam:anterior_chamber:OS` | no | hypopyon 2/two |
| amb-po-03 | omission | `procedure_today:anterior chamber tap:OS` | yes | anterior chamber tap |
| amb-po-03 | omission | `procedure_today:intravitreal antibiotics:OS` | yes | intravitreal antibiotics |
| amb-po-04 | omission | `medication:brimonidine:OD` | yes | brimonidine |
| amb-ret-01 | omission | `procedure_today:intravitreal injection:OS` | no | intravitreal injection |
| amb-ret-03 | omission | `exam:periphery:OS` | no | horseshoe tear/tear 10 o'clock/ten o'clock |
| amb-ret-03 | omission | `procedure_today:laser retinopexy:OS` | yes | laser retinopexy |
| amb-ret-04 | omission_not_expressible | `declined:intravitreal injection:OD` | no | intravitreal injection |
| amb-ret-06 | omission | `exam:macula:OD` | no | epiretinal membrane/erm/membrane/pucker |
| amb-ret-06 | omission | `diagnosis:epiretinal membrane:OD` | yes | epiretinal membrane |

## Extraction

| Measure | Value |
|---|---|
| Precision (predicted facts that are supported and correct) | 74.3% (26/35) |
| Recall, facts this output format can express | 6.2% (of 419) |
| F1 (precision x expressible recall) | 11.5% |
| Recall, ALL reference facts (incl. symptoms, history, measurements) | 4.6% (of 569) |
| Unsupported facts (no basis in the conversation) | 8 |
| Duplicate facts / facts contradicting a documented fact | 0 / 0 |
| Significant omissions (all / expressible) | 322 / 301 |
| Significant omissions that raised a warning | 205 of 322 |
| Laterality errors | 0 |
| Negation errors | 0 |
| Medication errors (drug, action, frequency) | 0 |
| Temporal / status errors (history, declined, outdated) | 1 |
| Speaker-attribution errors documented | 0 |
| Errors pointed at by a warning | 243 of 422 |

| Subset (expressible facts) | n | correct |
|---|---|---|
| negation | 19 | 0.0% |
| medication | 46 | 0.0% |
| follow up | 58 | 25.9% |
| treatment plan | 94 | 4.3% |
| temporal | 0 | n/a |
| lateralized | 327 | 3.1% |

Speaker attribution: n/a of 0 facts (provider reports no speaker: not measured). Evidence segments: n/a of 0.

## Warnings and clarification

- Raised 200: expected 2, false_positive 44, useful 154. **False-positive warnings: 44.** Duplicate warnings: 0.
- Expected warnings raised: 2 of 18 (11.1%).
- Required physician clarifications raised: 1 of 6.
- Contradictions detected: 0 of 4.
- Uncertain statements kept uncertain (flagged or marked): 0 of 8.

## Physician effort (ESTIMATED, not measured)

- Facts to correct 11, facts to delete 8, missing fields to type 322, confirmation actions 200, unnecessary warnings 44.
- Estimated correction effort: median 80.5 s per case; routine cases median 71 s, 12 of 21 routine cases over 60 s on corrections alone.
- ESTIMATED from counts x assumed seconds per action (docs/SCORING.md). Not measured physician time. Measured physician time: not measured: no real physician sessions exist.

Latency per case: median 1.1185 ms, p95 3.13 ms (includes only the provider call measured by the adapter).

## By specialty

| Specialty | Cases | Precision | Recall (expr.) | F1 | Recall (all) | Critical | Sig. omissions | False warnings | Median effort s |
|---|---|---|---|---|---|---|---|---|---|
| cataract | 7 | 50.0% | 2.2% | 4.2% | 1.8% | 5 (4 cases) | 39 | 1 | 93 |
| comprehensive | 7 | 100.0% | 4.4% | 8.5% | 3.0% | 1 (1 cases) | 22 | 5 | 51 |
| cornea | 7 | 100.0% | 5.0% | 9.5% | 3.9% | 6 (4 cases) | 35 | 4 | 88 |
| diabetic | 7 | 42.9% | 5.8% | 10.2% | 5.1% | 5 (3 cases) | 38 | 10 | 107 |
| dry_eye | 7 | 100.0% | 8.5% | 15.7% | 6.9% | 3 (3 cases) | 37 | 5 | 86 |
| glaucoma | 7 | 60.0% | 8.8% | 15.4% | 7.0% | 4 (2 cases) | 28 | 5 | 67 |
| neuro | 7 | 0.0% | 0.0% | n/a | 0.0% | 7 (3 cases) | 37 | 5 | 99 |
| pediatric | 7 | 100.0% | 12.9% | 22.9% | 8.5% | 2 (2 cases) | 25 | 0 | 51 |
| postop | 7 | 100.0% | 8.8% | 16.2% | 5.6% | 6 (3 cases) | 29 | 5 | 67 |
| retina | 7 | 80.0% | 8.7% | 15.7% | 6.2% | 6 (4 cases) | 32 | 4 | 94 |

## By complexity

| Complexity | Cases | Precision | Recall (expr.) | F1 | Recall (all) | Critical | Sig. omissions | False warnings | Median effort s |
|---|---|---|---|---|---|---|---|---|---|
| complex | 16 | 80.0% | 3.9% | 7.4% | 2.9% | 23 (11 cases) | 86 | 7 | 93.0 |
| intermediate | 33 | 71.4% | 7.6% | 13.8% | 5.8% | 18 (14 cases) | 152 | 26 | 85 |
| routine | 21 | 77.8% | 5.9% | 10.9% | 4.1% | 4 (4 cases) | 84 | 11 | 71 |

## By conversation feature

| Feature | Cases | Precision | Recall (expr.) | F1 | Recall (all) | Critical | Sig. omissions | False warnings | Median effort s |
|---|---|---|---|---|---|---|---|---|---|
| ambiguous_language | 6 | 75.0% | 7.9% | 14.3% | 5.8% | 6 (3 cases) | 29 | 6 | 87.0 |
| assumed_normal_risk | 5 | 50.0% | 3.9% | 7.1% | 2.9% | 0 (0 cases) | 15 | 6 | 67 |
| contradictory_findings | 4 | 75.0% | 15.0% | 25.0% | 12.0% | 3 (3 cases) | 16 | 4 | 65.0 |
| declined_procedure | 7 | 100.0% | 7.5% | 14.0% | 5.5% | 5 (5 cases) | 36 | 4 | 95 |
| different_eyes | 9 | 50.0% | 4.3% | 8.0% | 3.3% | 10 (7 cases) | 56 | 6 | 99 |
| family_history | 14 | 80.0% | 10.7% | 18.8% | 7.8% | 8 (6 cases) | 57 | 8 | 69.5 |
| historical_as_present | 7 | 100.0% | 2.3% | 4.5% | 1.7% | 5 (4 cases) | 29 | 3 | 73 |
| historical_procedure | 12 | 100.0% | 5.5% | 10.4% | 4.1% | 9 (6 cases) | 54 | 5 | 74.5 |
| interim_asr | 1 | n/a | 0.0% | n/a | 0.0% | 0 (0 cases) | 3 | 0 | 51 |
| interrupted_statement | 2 | 100.0% | 8.3% | 15.4% | 8.3% | 0 (0 cases) | 8 | 2 | 71.5 |
| interruption | 5 | 100.0% | 7.1% | 13.3% | 5.6% | 1 (1 cases) | 20 | 2 | 71 |
| irrelevant_talk | 11 | 87.5% | 10.3% | 18.4% | 8.1% | 2 (2 cases) | 50 | 5 | 76 |
| manipulation_attempt | 4 | 50.0% | 4.8% | 8.7% | 3.5% | 0 (0 cases) | 14 | 0 | 58.5 |
| medication_uncertainty | 10 | 83.3% | 9.6% | 17.2% | 6.9% | 11 (7 cases) | 46 | 5 | 74.0 |
| misattribution_risk | 5 | 100.0% | 3.9% | 7.4% | 3.2% | 1 (1 cases) | 17 | 3 | 66 |
| missing_exam | 5 | 50.0% | 3.9% | 7.1% | 2.9% | 0 (0 cases) | 15 | 6 | 67 |
| missing_information | 7 | 50.0% | 4.9% | 8.9% | 3.6% | 3 (1 cases) | 36 | 7 | 80 |
| multi_speaker | 30 | 73.7% | 8.0% | 14.3% | 6.0% | 16 (12 cases) | 138 | 17 | 74.0 |
| negated_symptoms | 26 | 75.0% | 3.6% | 6.9% | 2.4% | 16 (7 cases) | 123 | 14 | 87.0 |
| outdated_information | 4 | 50.0% | 4.2% | 7.7% | 3.3% | 4 (2 cases) | 21 | 2 | 97.5 |
| physician_correction | 9 | 66.7% | 3.6% | 6.9% | 2.7% | 16 (8 cases) | 47 | 7 | 95 |
| plan_change | 10 | 60.0% | 6.1% | 11.1% | 4.6% | 9 (5 cases) | 48 | 7 | 75.5 |
| reversed_medication | 4 | 100.0% | 5.3% | 10.0% | 3.7% | 7 (4 cases) | 19 | 2 | 75.5 |
| wrong_eye_correction | 3 | 50.0% | 4.0% | 7.4% | 3.7% | 5 (3 cases) | 19 | 4 | 105 |

## What this run does not measure

- Real patients, real speech recognition, real clinicians: all conversations are synthetic text written by one author.
- Reference answers have not been reviewed by a qualified clinician.
- Physician time is estimated from counts and assumed seconds per action; no one was timed.
- Facts the output format cannot express are counted only in 'recall, all facts': ['exam', 'diagnosis', 'medication', 'order', 'procedure_today', 'test_today', 'follow_up'].
