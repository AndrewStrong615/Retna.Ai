# Results, cost method and known limitations (2026-12-16, updated 2026-12-17 after the second and third reviews)

All numbers come from the **simulated** (rule-based, not AI) extractor on **synthetic** conversations. They measure
the pipeline (contracts, streaming, reconciliation, safety rules), not clinical accuracy of an AI.

## Tests

`python -m pytest tests/ambient -q` → **303 passed** (~4 s, no database); whole backend with Postgres **707 passed**. 34 synthetic conversations (192 segments)
covering wet and dry AMD, injections planned vs done, NPDR/PDR, DME, POAG with adherence problems, SLT discussed vs
done, cataract evaluation, post-op day 1, corneal abrasion, keratoconus referral, dry eye, pediatric amblyopia and
conjunctivitis, uveitis, comprehensive exam, interpreter and family speakers, unknown speakers, small talk,
interruptions and fragments, hedged findings, history vs current, spoken eye corrections, inline value corrections,
patient self-corrections, streaming revisions, exam and cross-speaker contradictions, technician-vs-physician VA,
missing laterality, and physician-entered values kept. Each conversation has explicit expectations plus shared
safety invariants (nothing hypothetical/planned becomes completed billing, no patient/unknown speech in
`scribe_result`, every fact quotes its segment, draft_only, no fact without evidence, no normal finding invented).

Other suites: streaming (duplicates, retries, out-of-order = same digest, late `corrects`, provisional text,
incremental cache), consent state machine (refusals before consent, while paused, after stop; discard and withdrawal
wipe text), privacy (transcript text absent from logs, errors, `repr`, `status()`; de-id before the provider; production
refuses simulated), provider path (fake Anthropic client: request shape, quote verification drops invented facts,
error mapping without text, paid-call guard), interfaces (JSON schemas match code, the brief's example input, CLI,
router via FastAPI TestClient, bench/cost).

## Independent review of 7e08401 (2026-12-17): regressions

`tests/ambient/test_review_regressions.py` (75 tests) plus conversations 32-34 cover every reproduced defect. Run
against the old code (7e08401, with a test-only alias for the new `DraftInvalidated` name): **49 failed, 26 passed**.
Against the fixed code: **75 passed**. Some "before" failures are new interface (segment `revision`, `should_stop`)
rather than behaviour; the behavioural ones were reproduced directly too (the four billing statements produced
67028 LT, 67028 RT, 92134 and 92134; the drusen/normal provider fact filled `macula_os`; withdrawal during a two-batch
extraction sent the second request and returned a draft).

| Defect | Root cause | Fix |
|---|---|---|
| 1 Withdrawal during extraction | `draft()` checked consent once, then extracted and wrote to the cache with no way to notice a later withdrawal | generation token + atomic snapshot; lock never held during extraction; extractor asked to stop before each batch; results of a running call discarded; cache replaced (never repopulated) |
| 2 Revision during extraction / stale retries | `transcript_revision` and `received` were read AFTER extraction; same-id segments replaced by arrival order | revision captured in the snapshot, draft rebuilt when it moved; per-segment `revision` (1.1) ordering; unversioned retries of an older final text are stale; conflicts and unversioned replacements reported |
| 3 Negated / conditional procedures and imaging billed | completion was decided by a completion WORD ("performed", "injected") before any negation check; "today" overrode "if/may"; imaging accepted any result verb even in "if the OCT shows" | `safety.py`: per-clause status with negation/refusal/deferral and conditions checked first; billing re-checks the evidence words (`completion_supported`, `interpretation_supported`) and requires `asserted` |
| 4 Provider value not grounded | only the quote's existence was checked | `grounding.py` checks value words, numbers, eye, structure, negation, drug/sig/action, time and completion against the clause; failures quarantined with a blocking issue; invented eyes removed; invented focus/question/answer signals ignored |
| 5 Simulation outside production rule | `AmbientSession()` built a `RuleExtractor` itself; only `default_extractor()` checked the mode | `ensure_allowed()` in the session constructor (covers restore, `process()`, CLI, router) |
| 6 Natural phrasing missed | no rule for overall vision course; drusen without a structure word had no structure | patient "vision ... about the same/better/worse" -> HPI `vision status` fact; a short list of finding words that name their structure (drusen -> macula), noted on the fact; questions and teaching sentences still extract nothing |

## Processing time (simulated extractor, cloud container CPU, `python -m app.ambient bench --repeat 20`)

| Measure | p50 | p95 |
|---|---|---|
| Whole conversation, one shot | 2.6 ms | 5.4 ms (max 15.7) |
| Live: new draft after each segment, incremental | 1.2 ms | 3.3 ms |
| Live: same, reprocessing everything | 1.6 ms | 3.8 ms |

(2026-12-17, 34 conversations; was 2.0 / 3.6 ms on 31 before the review fixes: the extra clause checks cost ~0.5 ms.)

With the real provider the time is dominated by model latency (seconds per call), not by this code.

## Provider usage and cost: method and estimate (`python -m app.ambient cost`; **no call was made**)

Method: input tokens ≈ characters / 4 of the fixed system prompt + output JSON schema (1,289 tokens per call) plus the
rendered utterances (`u<n> [speaker]: text`) and `AMBIENT_CONTEXT` (4) earlier utterances of context per batch;
output tokens ≈ 40 per call + 60 per extracted fact (fact count from the simulated extractor). Prices (Anthropic list,
per million tokens in/out): Sonnet 5.5 $2/$10 (the configured default), Opus 5.5 $4/$20, Haiku 5.5 $0.10/$0.50. No prompt
caching assumed. For exact counts use the API's `count_tokens` on `claude.render()` output; real output tokens must be
measured.

Synthetic visits (5.5 utterances on average):

| Strategy | Input tok | Output tok | Sonnet 5.5 | Opus 5.5 | Haiku 5.5 |
|---|---|---|---|---|---|
| End of visit, one shot (batches of 10) | 1,423 | 385 | $0.0067 | $0.013 | $0.0003 |
| Live, one call per new utterance | 7,365 | 564 | $0.020 | $0.041 | $0.0010 |
| Live, whole transcript re-sent each time | 7,402 | 1,472 | $0.030 | $0.059 | $0.0015 |

Scaled by hand to a realistic 10-minute visit (~150 utterances, ~25 tokens each, ~60 facts) with Sonnet 5.5: one shot
≈ 15 calls ≈ 24k in + 4k out ≈ **$0.09 per visit**; live per-utterance ≈ 150 calls ≈ 210k in + 10k out ≈ **$0.52**;
full re-send grows with the square of the length (several dollars). Recommendation: live drafts every ~10 utterances
or ~30 s (cost close to one shot), plus a final pass at Stop; prompt caching of the fixed prompt would cut the
repeated 1,289 tokens per call further where the model's minimum cacheable length allows.

## Third review (2026-12-17): procedure temporality, restore safety, nurse speaker

`tests/ambient/test_review_round3.py` (49 tests: 30 temporal / procedure scenarios incl. 7 positive controls, 6
provider checks, 8 restore scenarios, 5 nurse scenarios). Against the previous head 9256569 (only the input version
string changed to 1.1 so the old code accepts the transcripts): **25 failed, 24 passed** (all positive controls passed
there too). Against the fixed code: **49 passed**. Every earlier test still passes unchanged except the two that pin the
schema version / file name (1.1 -> 1.2).

| Problem | Root cause | Fix |
|---|---|---|
| "We almost injected...", "injected ... in 2022", "injected ... last week and today we are just checking the pressure" billed as done | Completion = a completion verb plus "today" ANYWHERE in the sentence (or no time at all); there was no notion of a past time, another provider or an act that did not happen, and the sentence was not split where a second event begins ("and today we ...") | `safety.procedure_event`: one event per clause, with an ordered classification (not done, not realized, conditional, considered, other provider, past, scheduled, recommended, planned, completed this visit, completed without a time). Clauses split at "then" and at "and" + a new subject or time. Billing needs `completion_supported_at`: completed AND this visit stated in that clause (or borrowed from a sibling procedure clause of a sentence with no past time). The same functions check provider facts (`grounding.py`): a provider "completed" without that support is quarantined. |
| A second eye's date lost ("today and the left eye last month") | a clause without a procedure word was only linked to the procedure for refusals | such a clause with its own eye and a past time or other provider becomes the same procedure, historical, for that eye |
| A spoken eye correction dropped the procedure ("the left eye today, sorry, the right eye") | only the words after the correction marker were read, and they name no procedure | the procedure is read from the words before the marker, takes the corrected eye, the evidence keeps the whole sentence, and it is `uncertain` (blocking review, not billed) |
| Restore made an unsafe draft look safe (a revision conflict's blocking issue vanished) | the snapshot kept segments, `corrects` links and history but not the conflict notes, ignored segments or counters, and restore re-added segments through `add()` | snapshot 1.2 = the whole store + checksum; restore rebuilds it exactly; edited / truncated / consent-less snapshots refused; 1.0 / 1.1 snapshots restored with a blocking "restored from an older snapshot" issue |
| No nurse speaker | not in the contract | `nurse` speaker, `nurse_reported` source; nurse clinical statements are extracted but go to `sections.reported_for_confirmation` with an attribution issue, never into the exam, assessment, plan, orders or billing (IN_NOTE requires the physician's own words); measurements are kept as reported, like a technician's |

## Fourth review (2026-12-18): conservative billing eligibility

`tests/ambient/test_review_round4.py` (74 tests). Against the previous head 7679197: **40 failed, 34 passed** (the passes
are positive controls and cases that were already safe). Against the fixed code: **74 passed**; all 229 earlier ambient
tests unchanged and passing (303 total), whole backend 707 passed.

| Reported case | Root cause | Fix |
|---|---|---|
| OCT from 2022 / outside clinic billed 92134 | imaging used its own narrow "historical" regex and billing only asked "is a result stated" | `safety.imaging_event`: same past / elsewhere / hearsay / counterfactual cues as procedures; time words on the study (before the result verb) make it historical, a comparison tail does not |
| "I wish we had injected..." billed | no counterfactual class | `COUNTERFACTUAL` -> not done |
| "The patient thinks I injected..." billed | speaker (physician) was treated as the performer | `REPORTED` (belief / claim / "according to" / "was told") -> uncertain, blocking review, not billed |
| "...today by Dr. Smith at another practice" billed | the period of "Dr." ended the sentence, so "another practice" was a separate sentence | abbreviation-safe sentence ends (rules and safety share one regex); named performer / elsewhere classes |
| "Injected today. Wait, no, the injection was canceled." kept 67028 | each sentence was judged alone; nothing compared later statements with earlier completed ones | `reconcile._reversals`: a later negation of the same procedure supersedes (with a correction cue) or contradicts (without) |
| (same cause, found while testing) a diagnosis from hearsay / outside / counterfactual wording | billing for assessments had no wording check | the same `_eligibility` policy for procedures, imaging and diagnoses |

Also fixed on the way: "Eylea was injected OD today, patient reports no pain" lost the injection (the word "reports" sent the sentence
down the relay path, which skipped procedures); a provider fact marked negated for "canceled" was quarantined because only
"no/not" counted as negation.

## Fifth review (2026-12-18): events, corrections and retractions

Root causes (found on 1e65014): a spoken eye correction was a per-utterance signal that moved EVERY eye-bound fact of the
previous physician utterance (so an exam finding moved with the injection) and kept the old quotation as the plan text;
there was no event identity, so a repeated or paraphrased mention was a second billing line; retraction handled only
procedures (a denied study kept its code); plan / assessment / order text was the raw quotation of the fact, so it could
contradict the resolved fact; billing ignored transcript segments that were in dispute.

Change: one reconciliation layer, `events.py`, shared by the rule extractor and provider output (both end in
`reconcile.build`): corrections and withdrawals are found in the words, resolved to the clinical event they name (kind,
position, speaker), applied to the structured fact, and every written representation is derived from the resolved fact.
Anything that cannot be resolved is held (status contradicted) with a blocking clarification; nothing is guessed. See CONTRACT.md.

| Reproduction (physician) | Before (1e65014) | After |
|---|---|---|
| "Right macula has drusen." + "I injected Eylea OD today. Sorry, I meant the left eye." | macula moved to OS; injection stayed RT | macula stays OD; injection LT; plan_text says left eye |
| same, correction as its own segment | injection LT but billing withheld, plan_text still "OD" | LT billed, plan_text consistent |
| "We injected Eylea OD today." twice | 67028-RT twice, no warning | one 67028-RT, both mentions kept as evidence |
| + "I injected Eylea in the right eye today." | 67028-RT twice | one 67028-RT |
| "Today's OCT shows fluid OD." + "Wait, we did not do an OCT today." | 92134 kept | no code; finding superseded, retraction kept as evidence |

Tests: `test_review_round5.py` 50 tests (rules and fake provider); on 1e65014 41 fail / 9 pass, now 50 pass. Ambient 353, full backend
see the PR. Processing time (bench, same machine): one-shot p50 2.13 -> 2.25 ms, p95 4.32 -> 4.70; live incremental p50 0.97 -> 1.04
ms, p95 2.75 -> 2.89 (about +5 to +8%, the cost of one extra pass over each utterance's sentences and over the fact list).
Simulated results show the mechanics, NOT clinical accuracy. Limits: the correction/withdrawal/repeat wording lists (events.py) are
English and finite; the nearest-statement rule holds rather than guesses, so a real clinic will see more clarification
prompts than a perfect reader would; a real model's fact boundaries (what it calls one event) are unmeasured.

## Sixth review (2026-12-18): negated eyes, historical / wrong-patient corrections, contradictions, bilateral retractions

Root causes (3251bbf): `detect()` read "not the left eye" as the eye to use and `_previous_same` replaced a prescription or
procedure of the OTHER eye; a correction pointing back with a noun ("that injection was last week") was skipped because the
extractor had already made a fact of the sentence; "wrong patient" had no handler; `merge_repeats` keyed imaging and
prescriptions on name and eye only, so a contradicting or different-dose second statement was merged as a "repeat" and
silently dropped; a spoken-correction cue on a negated procedure superseded the latest same-family fact whatever its eye,
and the retraction then hit the wrong eye.

Change (events.py, reconcile.py, lexicon.split_eyes, rules.py focus guard): negated eyes are never targets (the event is held,
blocking); references with a noun and eye ("the right eye injection was last week") resolve against the original event and the
extractor's own fact of the correcting sentence is dropped; wrong patient holds every billable event and prescription of the
visit, keeps the evidence, moves nothing; imaging results compare polarity and finding words (repeat / another finding / contradiction);
prescriptions compare action, frequency, dose and duration in canonical tokens ("nightly" = "at bedtime"): repeat, refinement,
or conflict (both held, no draft) unless the second is a spoken correction; a retraction only covers the eye it names, and an
unspecific one over two eyes is held. The old per-drug check in `_contradictions` was removed (one mechanism).

| Reproduction | Before (3251bbf) | After |
|---|---|---|
| injection OD + "Sorry, not the left eye." | 67028-LT | held, blocking, nothing billed |
| ... "not the right eye." | 67028-RT, no warning | held, blocking |
| injection + "Actually, that injection was last week." | billable today | history, not billed |
| injection + "Sorry, wrong patient." | active, billed | held with the evidence, blocking, not billed |
| OCT fluid OD + OCT no fluid OD | merged, 92134 | both held, blocking contradiction, no code |
| latanoprost OD nightly + OD twice daily | second dropped silently | both held, blocking, no draft |
| OD + OS injection + "did not inject the right eye" | both removed | OS kept (67028-LT) |

Tests: `test_review_round6.py` 48 tests (rules + fake provider, paraphrases, same / separate segment, incremental, restore,
positive controls); on 3251bbf 35 fail / 13 pass, now all pass. Ambient 401, full backend 805. Bench (same machine): one-shot p50
2.13 (1e65014) -> 2.25 (3251bbf) -> 2.44 ms, p95 4.32 -> 4.70 -> 5.07; live incremental p50 0.97 -> 1.04 -> 1.12 ms.
Limits: a negated eye always holds (even when it is consistent with the stated eye: "sorry" + "not the left" is read as doubt);
wrong patient holds all procedures / studies / prescriptions of the visit because the scope is unknown; exam findings are not
held by it (the issue asks for a check of the whole note); the sig vocabulary and the finding-word comparison for imaging are
English and finite, and a real model's wording will need measuring; nothing here shows clinical accuracy.

## Seventh review (2026-12-18): persistent conflicts, whole-group comparison, wrong-patient precedence

Root causes (reproduced on f3fe38d, 8 of 8 cases):
1. `merge_repeats` compared a new statement with only the FIRST matching earlier one (`hit[0]`): "thinning" / "fluid" / "no fluid" about one OCT left all three active and billable.
2. Prescriptions were compared by a coarse signature that ignored strength, route, condition and eye coverage, and treated "no sig" or OD vs OU as a repeat: the second timolol strength and the OU latanoprost were silently dropped.
3. `detect()` skipped any sentence with numbers before looking for "wrong patient", so "that was room 2" stayed billable.
4. A conflict was a one-shot status flip. A later repeat of either side landed as a new active fact: repetition resolved it.

Architecture (one shared layer, `events.py`, used by the rules and the provider path):
* **Hold registry** (`Hold`: kind conflict | patient | eye | scope, the held facts, its blocking issue). A later statement about the same event joins an open hold instead of resolving it. Only an explicit act resolves one: a cued restatement ("actually / correction / sorry ...") for conflict, eye and scope holds, or "it is the right patient after all" for a patient hold. Statements are ordered by (utterance, sentence, extractor order), so repeats inside ONE segment are ordered too.
* **Whole-group comparison**: a statement is compared with every earlier statement of the same event, classified repeat / refine / conflict / distinct. Imaging: polarity plus finding words (disjoint findings are distinct, "fluid" vs "no fluid" conflict). Prescriptions: strength, dose, route, frequency, duration, condition, taper and eye coverage; more detail refines, a different value conflicts, a condition, taper or duration that exists on only one side conflicts. A conflict keeps both statements, withholds the prescription (and, for imaging, the study's code) and asks the physician.
* Wrong-patient and "patient is right" are detected before any numeric-content skip.
* A resolving fact keeps the evidence of every statement it replaces.

Before / after on the reported cases (f3fe38d -> now): 3-statement OCT: 3 active + 92134 -> held, no code; timolol 0.25% / 0.5%: second dropped -> both kept, prescription withheld, blocking issue; latanoprost OD / OU: eye coverage lost -> held; "wrong patient, room 2/3" -> quarantined, billing withheld; fluid / no fluid / fluid, latanoprost nightly / twice daily / nightly, injection / wrong patient / injection: billing and prescription returned -> stay held in all views (one segment, sentence segments, stream, restored stream).

Tests: `test_review_round7.py`, 94 tests (65 fail on f3fe38d, 29 pass as controls): permutations, gaps with unrelated statements, parametrized prescription differences, wrong-patient phrasings with numbers, different speakers, persistence, seeded random imaging / prescription / wrong-patient conversations, simulated provider output, positive controls. Ambient 495, full backend 899, all pass. Bench: one-shot p50 3.73 ms / p95 7.5 (round 6: 2.44 / 5.07 on a quieter run), incremental p50 1.62.

Remaining limits: simulated extraction only (keyword rules and a fake provider); it says nothing about real AI accuracy. Finding words and strengths are a small vocabulary; an unknown conflicting description of the same finding is held only if its polarity or words differ. Release phrases are a fixed list. Unverified: how physicians actually phrase corrections.

## Eighth review (2026-12-18): what may release a block, what may settle a dispute

Root causes (reproduced on bc22d64, 8 of 8 cases):
1. `PATIENT_OK` matched any sentence containing "the right patient": a question, a hedge, a negation or "right patient but wrong chart" all released the wrong-patient hold, and none of them was itself treated as a doubt.
2. The legacy "same speaker corrects the one before" shortcut in `reconcile.build` superseded the previous statement of billable events and prescriptions as soon as a sentence began with "actually", before the group logic ran. A bare "Actually, start latanoprost OD." therefore silently chose a side, and "Actually, ... thinning OD" retired the "no fluid" statement.
3. The numeric-content skip treated any digit as a measurement, so a room number, age, time or calendar date hid the correction ("not the right eye in room 3", "that injection was on December 3").
4. A correction made while the patient was in doubt found no target (held statements were not candidates), and releasing the patient doubt revived facts that another open question still held.

Changes (`events.py`, shared by rules and provider paths; one small edit in `reconcile.py`):
* `identity(text)` classifies a sentence as wrong / doubt / ok. Only a plain statement that it IS the right patient, said by the physician, releases; a question, hedge, negation or a sentence that also says "wrong" holds (and is itself a block). A release never revives a statement another open hold still holds.
* A spoken correction settles a prescription dispute only if it states every attribute the held statements disagree on (frequency, strength, route, eye coverage...); otherwise it joins the hold. A correction about a different finding of a study is an independent statement and never settles a disagreement about another finding. The legacy shortcut is now only for findings and symptoms.
* Room / bed / time / age / calendar-date numbers are stripped before the measurement test. A dated correction ("that injection was on December 3") holds the event: the visit date is not known here, so it cannot be told whether that is today.
* Corrections made during a patient hold apply to the held statements and take effect on release.

Before / after (bc22d64 -> now): the four patient-identity phrasings, the nightly / twice daily / "Actually, start latanoprost OD." case, fluid / no fluid / "Actually ... thinning" and both numeric corrections all kept an injection, prescription or study code active; now each stays held with a blocking issue in every view (one segment, sentence segments, stream, restored stream) and on the simulated provider path.

Tests: `test_review_round8.py`, 209 tests (171 fail on bc22d64, 38 controls): 20 identity phrasings in three roles, speakers, partial prescription corrections (drugs x cues), unrelated findings (findings x cues), contextual numbers and dates, seeded combinations, provider path, positive controls (plain affirmation, complete correction, same-finding correction). Ambient 704, full backend 1108, all pass. Bench: one-shot p50 3.6 ms / p95 7.3, incremental p50 1.8 (round 7: 3.7 / 7.5, 1.6).

Remaining limits: simulated extraction only (keyword rules and a fake provider), not AI accuracy. Identity detection is a phrase classifier; unusual wording of an identity question can be missed. Dates are recognised in common forms only, and the service has no visit date, so every dated correction asks. Unverified: real physician phrasing.

## Ninth review (2026-12-18): identity reconciliation fails closed

Root cause: round 8 still decided "is this a release?" by looking for doubt words, so every phrasing it did not list ("I can't verify this is the right patient", "please check if...", "if this is the right patient, we can proceed", "the nurse said...", "...but the chart is wrong", "don't assume...") fell through to release. And a hold only covered statements made BEFORE the warning, so procedures, studies, orders and prescriptions said after it stayed live.

Redesign (`events.py`, `reconcile.py`):
* **Whitelist release.** `AFFIRMATION` is the one pattern that can release a wrong-patient hold: a whole physician sentence that plainly says this IS the right patient (optionally led by yes / okay / no wait / actually / sorry). Any other sentence about identity (`identity()` topic test: "right/correct/wrong/same patient", identity, verify, which patient, whose chart, mixed up) is "wrong" or "doubt" and holds. The topic test only decides whether a sentence is about identity; it never decides that something is safe.
* **Fragments and clauses.** An affirmation that continues a same-speaker utterance that stopped without an ending, or that is followed by more in the same clause ("...; confirm with the nurse"), is not a release.
* **Coverage.** `events.gate(B)` holds every active physician procedure, study, order and prescription made after an open patient warning, until an explicit affirmation releases the hold (exam findings stay). Held statements stay out of billing, orders, prescriptions and the plan text.

Before / after (6754210 -> now): the reported sequence and the five other statements restored 67028 RT with no blocking issue; now billing stays empty with a blocking issue in all views. Statements after the warning (same / other-eye injection, OCT result, order, prescription): all were live; now held.

Tests: `test_review_round9.py`, 194 tests (94 fail on 6754210, 100 controls): 46 non-affirmations x views and after a valid release, later actionable statements x doubts, contradictory follow-ups, nurse / patient / unknown speakers, fragmented speech, provisional + final, restore at every point, a delayed segment, provider path, positive controls. Ambient 898, full backend 1302 (one unrelated imaging identity test is time/UID-dependent: failed once in the full run, passed alone three times). Bench: one-shot p50 3.9 ms / p95 7.9, incremental p50 1.2.

Remaining limits: simulated extraction only, not AI accuracy. The identity topic test is a vocabulary: an identity doubt that names neither the patient, chart nor identity ("I can't verify that") is not recognised as one; it just is not a release. Fail-closed means a real affirmation phrased unusually does not release and the physician must say it plainly.

## Tenth review (2026-12-18): spoken words never release a wrong-patient hold

Root cause: rounds 8 and 9 kept deciding by regex whether a spoken sentence was a safe "release" ("This is the right patient?", "Identity confirmed?" and "This is the right patient?!" got through). Any regex that authorises identity resolution can be fooled by speech, because speech is not authentication.

Architecture change:
* A **persistent hold** (stable id from encounter, segment, position and exact words) opens on any sentence about the patient's identity and stays open until an explicit action. Spoken statements, from any speaker, are kept as `spoken_evidence`; the regexes now only decide whether a sentence is about identity (opens a hold) and never authorise anything.
* **`AmbientSession.resolve_identity(IdentityResolution)`**: an attested physician action bound to the encounter, the patient (`EncounterContext.patient_id`; a session without one cannot be resolved) and the hold, idempotent by `request_id`, stored in the session and the snapshot, sticky for "wrong patient". Contract and refusals: CONTRACT.md "Patient identity holds"; schema `schema/identity-resolution-1.2.json`; `AmbientDraft.identity` (additive).
* While a hold is open nothing actionable (procedure, study, order, prescription) before or after the warning reaches billing, orders, prescriptions or the plan, and `identity.signing_blocked` is true. The service remains unmounted; authentication is the future router's job (documented).
* Obsolete expectations updated, not weakened: tests in rounds 7, 8, 9 that expected a spoken affirmation to release now assert the draft stays held and that the explicit action releases (helpers in `tests/ambient/identity_util.py`).

Before / after (00cdbde -> now): the three reported sequences billed 67028 RT with no blocking issue; now billing is empty, a blocking issue is open and `signing_blocked` is true in all views.

Tests: `test_review_round10.py` 57 tests (the whole module needs the new API, so every one fails on 00cdbde): 12 spoken statements x 4 views, every speaker, evidence, the action (views, restore, streaming, later statements), 6 refused roles, wrong encounter / patient / unbound session / unknown or stale hold / closed session, idempotency, forged snapshot, sticky wrong patient, fragments, a delayed segment, provider path, schema, not mounted. Ambient 955, full backend 1359, all pass. Bench: one-shot p50 3.1 ms / p95 6.3, incremental p50 1.5.

Remaining limits: simulated extraction only. Whether a sentence opens a hold still depends on vocabulary: an identity doubt that names no patient / chart / identity is not noticed (it is not a release either). Authentication, authorisation of the physician for THIS patient and the UI are the future router's and frontend's work (not built, not mounted). A resolution releases every held statement of that hold; there is no per-statement release.

## Known limitations

* The safety and grounding rules are wording rules. They err toward "not completed / not supported": legitimate work
  phrased unusually ("the shot's in", "OCT: dry") is not billed and paraphrased provider values ("RPE changes" for
  "pigment changes") are quarantined for the physician to confirm. Negations far from the procedure word, or sarcasm,
  are not understood.
* A procedure stated without an eye ("Injection went well") is kept but never billed; the eye is not inferred from an
  earlier sentence. A completion stated without any time ("Eylea was injected OD") is kept with a note and not billed:
  the physician confirms it.
* Procedure temporality is still a wording classifier (about 60 cue words and patterns), not language understanding.
  Untested phrasings can be misread: e.g. a past time far from the verb in a long sentence, "the patient got the shot
  on Monday" said on a Monday, or relative references ("same as last time"). The order of rules errs toward "not
  completed". A cross-utterance eye correction of a completed procedure moves the eye but the billing gate does not
  find the procedure words in the correcting utterance, so it is not billed (conservative, but it is silent: no extra
  issue says why).
* Nurse attribution relies on the speaker label from the transcriber. A nurse mislabelled as the physician is treated
  as the physician. Nurse statements extracted from history-like sentences can appear in ocular history as
  `nurse_reported` (as patient and technician reports do).
* **What needs a real language model.** The eligibility layer is a wording filter with one policy; it is deliberately
  conservative and not exhaustive. Not understood: who "they" or "we" is across sentences; whether "Dr. Smith" is the
  speaking physician's colleague or the speaker; sarcasm and rhetorical questions; counterfactuals without a cue word;
  corrections that change only a detail ("no, the OTHER shot"); a cancellation that refers to a different procedure of
  the same kind (it is flagged as a contradiction, never silently resolved); comparisons stated without a marker
  ("fluid is gone since 2022"); dates spoken as relative events ("after the surgery"). The right place for these is the
  real-model path (`claude.py`) with its grounding checks, scored on the evaluation harness; this layer is the safety
  net behind it: whatever the model claims, a code needs the policy's evidence in the words.
* An undated past-tense imaging result ("The OCT showed fluid") is treated as earlier and not billed; an undated
  present-tense result ("The OCT shows fluid") is billed (the physician reading a study in the visit). A physician who
  reads an old scan in the present tense without a date ("This OCT shows fluid", meaning last year's) would be billed.
* A procedure by a named colleague "today" ("Dr. Patel injected ... today") is held for confirmation, not billed, even
  when Dr. Patel is the speaking physician's partner in the same practice.
* The snapshot checksum is not a signature; anyone who can rewrite a snapshot can recompute it.
* Unversioned (1.0) senders that legitimately re-send an OLD text as the newest version will see it treated as stale;
  senders should use `revision`.
* Concurrency is per process (a thread lock). Sessions shared across worker processes need the persistence described
  in INTEGRATION.md, with the same generation check done in the database.

* **The default extractor is keyword rules.** It handles the phrasings in the test corpus and close variants; it will
  miss or mis-read many real conversations. Its passing tests are not evidence of AI understanding.
* **The Claude path has never run on a real model** (no paid calls were authorized). Its accuracy, latency, token use
  and failure modes are unmeasured. It should be scored with the evaluation harness owned by the AI-evaluation work
  (`ehr/evaluations/`), not by these tests.
* No diarization: speakers come from the caller. Wrong labels lead to wrong attribution; `unknown` is handled
  conservatively (kept out of the note, flagged).
* De-identification is the existing pattern-based `app.deid.mask`; names not given in `context.deid` and unusual
  identifiers can pass through.
* Router sessions live in process memory (lost on restart, not shared across workers); not mounted.
* Cross-utterance logic covers the patterns tested (eye corrections, restatements, "also", yes/no answers within the
  next utterance); longer-range references ("the same as last time") are not resolved and stay as text.
* Billing in `scribe_result.billing` is a suggestion re-checked by `scribe.check`; procedures are coded only when the
  conversation states they were done today.
* No audio handling; the service receives text segments only.

## Eleventh review (2026-12-18): identity safety state lives apart from the transcript, and identity decisions are versioned

Found by an independent run (955 old tests passed, new regression tests failed): (1) holds were rebuilt from transcript text on
every draft, so a higher-revision replacement of the warning segment erased even a physician-confirmed wrong-patient decision;
(2) a draft that was being made while a physician acted could be returned with the old identity state.
The reviewer's `test_identity_persistence.py` did not reach this thread, so it has NOT been run; `tests/ambient/test_review_round11.py`
(22 tests, written first, 16 failed on e3b64f5) covers the same description. Run the reviewer's file next to it when it arrives.

Root cause: the hold existed only as a by-product of the current transcript text; only the decision log was stored.
Fix: `AmbientSession.identity_holds` (id -> words) is a registry kept apart from the transcript. A warning is registered when its
final segment ARRIVES (`events.warnings`, same detector, masking and id as a draft) and again when a draft derives one (restored
older sessions). The id is now `encounter | segment id | normalized words` (no offsets). When a warning's words are no longer in the
transcript (revised, hidden by a correction, cache rebuilt) the hold stays as a carried-over hold (`events.carry_over`,
`warning_in_transcript: false`); its scope is unknown, so it covers the whole visit (`gate` joins every actionable fact). A confirmed
wrong patient therefore survives revisions, deletions, regeneration and restore; a resolved hold is not reopened by later edits; a
changed warning is a NEW open hold. Stale lower revisions and provisional text register nothing. Withdraw/discard wipe the registry.
Versioning: `session.identity_version` goes up with every decision and every newly registered warning; `IdentityState.version` carries it.
`draft()` records it with its snapshot and, before publishing, regenerates if it moved (counts toward MAX_REGENERATIONS), so an
in-flight draft never returns outdated identity state. `resolve_identity` retries until the draft it checked is current, then checks and
appends under one lock (simultaneous actions are serialized; wrong patient always wins; right-after-wrong is refused);
`IdentityResolution.expected_version` refuses an action made against an older read (`AmbientError` kind `conflict`, retryable).
Snapshots carry `identity_holds` and `identity_version` (schema stays 1.2; older ones restore with none; checksum covers them).
One older expectation changed: a decision on a hold whose words were since revised now applies to that (kept) hold only and the new
warning stays open (test_review_round10). Limit: two identical warning sentences in one segment are one hold; a warning split across
two dash-joined segments is registered by the draft, not at ingest. Counts: ambient 977, full backend 1381. Still disabled and unmounted.

## Twelfth review (2026-12-19): fragmented identity warnings, long visits, own audit

The reviewer's file (proposed implementation + 24 tests) did not reach this thread, so it was NOT read or run; `tests/ambient/test_review_round12.py`
(30 tests, written first, 16 failed on 027478c) is written from its description. Run the reviewer's tests next to it.

Defect: a warning spoken in pieces ("...might be the wrong—" / "—patient's chart.") was registered only when a DRAFT joined the pieces, so
revising or removing a piece before any draft lost it (round 11 registered per segment, where neither piece is a warning).
Fix: at ingest, the utterances the new segments belong to are re-joined with the same joiner, masking, detector and id as a draft
(`session._remember_warnings`); only a window around each new segment is read (`TranscriptStore.neighbours`: a bisect in a sorted index
that is kept up to date one segment at a time, +-120 s or +-8 segments; untimed streams use the 8). Restoring an older snapshot with no
registry scans the transcript once. Out-of-order pieces, an interrupting nurse, three-piece warnings, provisional or stale pieces, deid
extractors, restore at every step and racing threads are tested.
Performance (simulated extractor, one segment then one draft, 800-segment visit): ingest 0.1-0.2 ms and flat (was O(n log n) per
re-sort); draft after each segment 258 ms -> 199 ms from the detector memo; a draft with nothing new is served from the last one
(tests: >3x faster; cached copies are never shared). The rest of the cost is in `scribe_review.sentences()` (shared backend file, not
touched): `_sentence_at` re-splits the whole dictation for every item, ~60% of a draft at 800 segments. Measured, not committed: a memo on
that function alone gives 258 -> 107 ms. Recommended for the later shared-file PR (INTEGRATION.md).
Audit, found and fixed here: (1) a "right patient" action recorded for one patient no longer releases a hold if the session's chart
changes to another patient ("wrong patient" always counts); (2) a flood of distinct warnings is capped (500, then one catch-all hold
`idh_overflow`, never dropped); (3) untimed segments no longer read the whole transcript per ingest; (4) a junk `identity_version` in a
snapshot is refused with a proper error; (5) `detect` results are copies (the memo cannot be poisoned).
Limits: a warning spread over more than ~120 s (or 8 untimed segments) is registered by the draft that joins it, not at ingest;
two warnings with identical words in different segments are two holds; carried-over holds cover the whole visit (scope unknown); the
detector is a simulated rule set, so real-model accuracy is unmeasured. Counts: ambient 1007, full backend 1411 (with PostgreSQL).
