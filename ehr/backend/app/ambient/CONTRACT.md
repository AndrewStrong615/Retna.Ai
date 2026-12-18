# Ambient interface contract, version 1.2 (backward compatible with 1.0 and 1.1)

Machine-readable: `schema/input-1.2.json`, `schema/output-1.2.json` (generated from `contracts.py`; a test fails if
they drift). Unknown fields are refused (`extra = forbid`) so a client on another version fails loudly.

## What changed in 1.2 (2026-12-17, third review; all additive)

* Input: `schema_version` may be `"1.0"`, `"1.1"` or `"1.2"`; new speaker `nurse`.
* Output: `schema_version` is `"1.2"`; new source `nurse_reported`; new section `reported_for_confirmation`: clinical
  statements (exam findings, imaging results, assessments, orders, procedures, prescriptions, follow-up, instructions)
  made by anyone other than the physician. They are never in `examination`, `assessment`, `plan`, `proposed_orders`,
  `proposed_prescriptions`, `scribe_result` or billing; a nurse's get a non-blocking `attribution` issue ("not
  physician-confirmed"). The physician saying it themselves is what puts it in the note.
* Procedures: "completed" now means completed AT THIS ENCOUNTER, stated in the words (see "Procedure events").
  A procedure whose eye was corrected in speech ("the left eye, sorry, the right eye") is kept with the corrected eye,
  marked `uncertain` (blocking review item) and not billed.
* Session snapshots: `snapshot()` writes version `1.2` with the whole transcript store and a checksum; see
  "Snapshot / restore".

## Procedure events (1.2)

Every procedure mention is classified from its own clause (`safety.procedure_event`), in this order; the first that
applies wins. The same function is used by the rule extractor, by the check of provider (AI) facts (`grounding.py`)
and by the billing gate in `reconcile.py`, which re-reads the evidence words instead of trusting a label.

| Words in the clause | Result | Billed |
|---|---|---|
| not done, declined, deferred, canceled, held | `negated` | no |
| almost, nearly, about to, tried to, attempted, was going to, meant to, could/should have | `negated` (not realized) | no |
| if / unless / in case | `hypothetical` | no |
| may, might, consider(ed), discussed, option | `hypothetical` (considered) | no |
| another doctor, Dr X, at the hospital / another clinic, they injected | `historical` (other provider) | no |
| a past time (yesterday, last week, in 2022, in March, N ago, previously, already, history of, s/p) and no "today" | `historical` | no |
| scheduled / recommended / will / next week | `planned` | no |
| completed words + this visit ("today", "just now", "went well", "all done", "is in") | `completed` | yes, with an eye |
| completed words without any time | `completed`, note "completion stated without a time; not billed" | no |

"today" counts only for its own clause: in "I injected Eylea OD last week and today we are just checking the pressure"
the injection clause is historical. A clause without a time may borrow "today" only from another clause of the same
sentence that names a procedure, and only if that sentence has no past time or other provider.

## Billing eligibility policy (2026-12-18; no schema change)

One function (`reconcile._eligibility`) decides every code in `scribe_result.billing` (procedures, imaging, diagnoses).
A code is suggested only when ALL hold; otherwise the code is withheld, the fact stays in its history / review section, and
(unless a review item already explains it) a non-blocking `uncertain` issue "Not suggested for billing: ..." says why.

| # | Condition | Evidence required |
|---|---|---|
| 1 | It happened | physician statement, `asserted`; not negated, declined, canceled, almost, counterfactual ("I wish we had..."), conditional or discussed |
| 2 | This encounter | words in the clause place it at this visit ("today", "just now", "went well"); procedures need it. An imaging RESULT in the present tense is read now; a past-tense result with no date, a past time on the study ("from 2022", "last year") or "outside" study is an earlier result |
| 3 | The right provider | the physician's own statement; "by Dr. X", a named colleague or staff member, "another practice", "at the hospital" are kept for review, not billed (elsewhere/earlier -> history; named person today -> blocking "confirm who did it") |
| 4 | Not hearsay | "the patient thinks I injected", "you said", "according to", "was told she has" -> kept as `uncertain`, blocking review |
| 5 | Not reversed | a later "canceled / not done" of the same procedure (same eye, or no eye) supersedes it when a correction cue is spoken ("Wait, no, ..."), otherwise both stay and a blocking `contradiction` is raised; either way no code |
| 6 | Laterality | procedures need an eye (RT/LT/50); imaging and diagnoses carry no modifier here |
| 7 | No unresolved contradiction | a blocking issue attached to the fact withholds its code |

Imaging: a comparison with an older study ("less fluid than in 2022", "stable compared with last year") belongs to the old
study; it does NOT make today's result historical (`safety.imaging_event`). Time words that describe the study itself do.
Speaker is not performer: who SAYS something is not who DID it ("The patient thinks I injected" is the patient's belief,
repeated by the physician).

## Events, corrections and retractions (2026-12-18, fifth review; no schema change)

`events.py` runs inside `reconcile.build` for every extractor, so a fact from the rules and a fact from a provider are
reconciled the same way:
* **Corrections** ("Sorry, I meant the left eye", "the other eye", "that was canceled", "that was from last visit", "another doctor's
  report", "only a possibility", "ignore what I said earlier") are found in the utterance text, per sentence. The target is the latest
  physician statement before the correction (kind named by the correction narrows it). An eye change moves only that statement's
  eye-bound facts; an exam finding is never changed by a procedure correction. The old fact stays (superseded) and the new one keeps
  both quotations as evidence. A correction by a patient, nurse or other speaker is never applied: it raises a blocking conflict.
* **Held, not guessed**: no target, a target far back, a statement of several kinds, a run of statements that said the same eye, a
  "the other eye" with no eye named, an unclear scope. The affected facts get status contradicted, a blocking issue (laterality or
  uncertain) quotes the correction and the originals, and the billable events nearby are withheld from billing.
* **Withdrawals** of a named study or procedure ("we did not do an OCT today") end the earlier assertion of the same event: superseded
  with correcting words, otherwise a blocking contradiction. A denial of something never said changes nothing.
* **Repeats**: same kind, name, eye, time and certainty = one event (later mention kept as evidence, one billing line). "Another",
  "again", a different drug in the same eye, or both eyes after one eye: the later mention is held for a physician clarification.
  No code-only dedup: right and left, and different procedures, are kept.
* **Derived text**: plan / assessment / order titles use the physician's words only while they still describe the resolved fact,
  else a plain description from the resolved fields. Transcript segments in a revision conflict withhold billing for facts resting on them.
* **Round 6 additions**: a negated eye ("not the left eye") is never a target; it holds the event. "Wrong patient" holds every
  billable event and prescription of the visit (blocking, evidence kept, nothing moved to another chart). A correction that points
  back ("that injection was last week", "the right eye injection was last week") is resolved against the original event, and the
  extractor's own fact of that sentence is dropped. Imaging statements of one eye compare polarity and finding words (repeat /
  another finding / contradiction: both held). Prescriptions compare action, frequency, dose, duration (repeat / refinement /
  conflict: both held, no draft; a spoken correction replaces). A retraction covers only the eye it names; a denial that names no
  eye over two eyes is held.

## Identity registry and versions (2026-12-18, eleventh review; additive to 1.2)

Identity holds are stored by the session apart from the transcript. `identity.version` (int) rises with every physician decision and
every newly registered warning; an in-flight draft is regenerated, not returned, if it moved. `IdentityResolution.expected_version`
(optional) names the version the physician saw: an older one is refused (`conflict`, retryable). `IdentityHold.warning_in_transcript`
is false when the warning's words were revised or removed; the hold is kept and covers the whole visit. Hold ids are
`idh_` + sha256(encounter | segment id | normalized words). Snapshot adds `identity_holds`, `identity_version`.

## Patient identity holds and the resolution action (2026-12-18, tenth review; additive to 1.2)

A sentence that says or asks anything about who the patient is ("wrong patient", "is this the right patient?", "identity confirmed?",
"I can't verify...") opens a **hold** on the visit. Spoken words never release it, in any form and from any speaker: a later
plain "it is the right patient" is attached to the hold as `spoken_evidence` for the physician to see. The only release is an
explicit action, `AmbientSession.resolve_identity(IdentityResolution)`.

Input (`schema/identity-resolution-1.2.json`): `hold_id`, `action` (`confirm_right_patient` | `confirm_wrong_patient`),
`encounter_id`, `patient_id`, `resolved_by` (`Actor`: `user_id`, `role`, `auth_session_id`), `request_id` (idempotency key),
`attest: true`, optional `reason`. The service has no login and is not mounted: the future router MUST build `Actor` from a verified
authenticated session (never from a transcript) and take `patient_id` from the encounter record, not from the client.

The service refuses (`AmbientError`, the hold stays open) when: the role is not `physician` (`not_authorized`); `encounter_id` is not
the session's; the session was created without `EncounterContext.patient_id` (it cannot be resolved: fail closed) or the id differs;
the hold id is not in the current draft (ids are derived from the encounter, segment and exact words of the warning, so a revised
transcript yields a new open hold and an old resolution matches nothing); the session is discarded / withdrawn; or a hold confirmed
as the wrong patient is asked to be confirmed right (sticky). A replay with the same `request_id`, or resolving an already resolved
hold, changes nothing. Resolutions are stored in the session (`snapshot()["identity_resolutions"]`, covered by the checksum),
survive restore, and are logged by user id and hold id only (no transcript words).

Output (`AmbientDraft.identity`): `holds[]` (`id`, `status` open | resolved | wrong_patient_confirmed, `warning_quote`,
`spoken_evidence`, `fact_ids`, `required_action: "resolve_identity"`, `explanation`, `resolution`, `resolved_by`, `resolved_at`) and
`signing_blocked` (true while any hold is open or confirmed wrong). While a hold is open, every procedure, imaging result, order and
prescription of the visit said BEFORE or AFTER the warning is held (status `contradicted`): not in billing, orders, prescriptions or
the plan text, and a blocking uncertainty is raised. Exam findings still reach the draft. A frontend must not offer signing while
`identity.signing_blocked` is true. A new warning after a resolution is a new open hold.

## Snapshot / restore (1.2)

`snapshot()` = consent log, state, context, and the transcript store exactly (segments in arrival order, revision
history of earlier final texts, `corrects` links, ignored segments, revision conflicts and unversioned-replacement
notes, counters), plus a sha256 checksum of the canonical JSON. `restore()`:
* refuses a snapshot whose checksum does not match, that lacks the store, has no consent record, or is discarded /
  withdrawn;
* rebuilds the store as it was (segments are NOT re-judged), so a conflict's blocking issue, a correction and a later
  stale retry behave exactly as before (tested: every safety-relevant part of the draft is identical);
* accepts 1.0 / 1.1 snapshots, which never saved revision notes: their drafts get a BLOCKING `transcript_revision`
  issue ("restored from an older snapshot ... compare the transcript with the source before signing");
* always comes back paused (an explicit `resume()` is needed).
The checksum catches truncation and accidental edits; it is not a signature. Store snapshots encrypted.

## What changed in 1.1 (2026-12-17, all additive)

* Input: `schema_version` may be `"1.0"` or `"1.1"`; segments may carry `revision` (integer, per segment id). A 1.0
  input is processed exactly as before, except that a delayed retry of an older final text no longer overwrites a
  newer one (see "Revision ordering").
* Output: `schema_version` is `"1.1"`; new `quarantined_facts`; new issue kinds `unsupported_fact` and
  `transcript_revision`; new ignored reason `conflict`; new `processing` counters `facts_quarantined`,
  `eye_labels_removed`, `regenerations`. Every 1.0 field is unchanged.
* Session: `draft()` may raise `DraftInvalidated` (a `ConsentError`, HTTP 409) when the session is discarded or consent
  withdrawn while the draft is being made, and a retryable `AmbientError("transcript_changed")` if the transcript keeps
  changing during processing.

## Input (`TranscriptInput`)

```json
{"schema_version": "1.0", "encounter_id": "synthetic-001",
 "segments": [{"id": "s1", "speaker": "physician", "text": "Example statement",
               "start_ms": 0, "end_ms": 1800, "final": true}],
 "context": {}}
```

Segment fields:

| Field | Meaning |
|---|---|
| `id` | Stable id from the transcriber. The same id sent again = a retry (identical) or a revision (new text replaces old). |
| `speaker` | `physician`, `patient`, `technician`, `nurse` (1.2), `family`, `interpreter`, `other`, `unknown` (default). The service never guesses: `unknown`/`other` speech is extracted but kept out of the note, with an `attribution` issue. Nurse statements are kept as `nurse_reported`: never physician-confirmed exam findings, diagnoses, orders or completed procedures. |
| `text` | ≤ 5,000 chars. Never logged. |
| `start_ms`, `end_ms` | Position in the recording; ordering uses `start_ms`, then `seq`, then arrival. |
| `final` | `false` = provisional (live caption); ignored for the draft until a final version arrives. |
| `corrects` | Optional id of an earlier segment this one replaces (transcriber re-segmentation). Works even if it arrives before the target. |
| `confidence` | Optional 0–1 transcriber confidence; < 0.6 adds a `low_confidence` issue. |
| `seq` | Optional tie-breaker for equal `start_ms`. |
| `revision` | (1.1) Optional version of this segment's text, increasing with each re-recognition. |

`context` (all optional): `baseline` (technician values on file, e.g. `{"iop_od": 18}`, used for contradictions as in
`scribe.review`), `physician_entered` (fields the physician typed; **never overwritten**, a conflicting transcript value
becomes a `physician_entered_kept` issue), `date_of_service`, `deid` (`first_name`, `last_name`, `dob`, used to mask
the transcript before a provider call).

## Revision ordering (same segment id sent again)

| Held copy | New copy | Result |
|---|---|---|
| any | identical | `duplicate`, ignored |
| final | provisional | `stale`, ignored (a provisional text never replaces a final one) |
| revision r | revision < r | `stale`, ignored |
| revision r | revision r, different words | `conflict`: held copy kept, blocking `transcript_revision` issue |
| revision r | no revision, final | `conflict`: held (versioned) copy kept, blocking issue |
| no revision | no revision, final, words this id had BEFORE | `stale` (delayed retry of an older version) |
| no revision | no revision, final, new words | replaced by arrival order, non-blocking `transcript_revision` issue (never silent) |
| any | higher revision / provisional held | replaced |

A `corrects` segment hides its target only once the correction is final.

## Output (`AmbientDraft`)

| Field | Meaning |
|---|---|
| `draft_only` | Always `true`. |
| `scribe_result` | An `app.scribe.ScribeResult` (findings by eye, billing suggestion, evidence, review items, orders, medications, follow-up). Built only from **active, asserted, current physician statements**; history, plans, patient reports and hypotheticals stay in `facts`. |
| `facts[]` | Every extracted fact: `id`, `category`, `field`, `text`, `value`, `eye` (OD/OS/OU/null), `source` (physician_statement, patient_reported, technician_reported, nurse_reported, family_reported, interpreter_reported, other_reported, unattributed), `attribution_reliable`, `certainty` (asserted/negated/uncertain), `temporality` (current/historical/planned/hypothetical/completed), `status` (active/superseded/contradicted), `superseded_by`, `medication` details, `evidence[]` (segment id, quote, speaker, start/end ms). |
| `sections` | Fact ids per note section: chief_complaint, hpi, medical_history, ocular_history, family_history, symptoms_positive, symptoms_negative, medications, allergies, exam, measurements, imaging, assessment, plan, orders, follow_up, instructions, and (1.2) `reported_for_confirmation` (clinical statements by anyone other than the physician). |
| `uncertainties[]`, `contradictions[]`, `omissions[]`, `attribution[]`, `physician_entered_kept[]` | `Issue`s: `id`, `kind`, `message`, `fact_ids`, `field`, `blocking`. Blocking issues are also added to `scribe_result.review`. |
| `problems[]` | Messages from `scribe.check()` (laterality, NCCI, visit code). |
| `ignored_segments[]` | Segments not used, with the reason: duplicate, provisional, replaced, no_clinical_content, stale. |
| `quarantined_facts[]` | (1.1) Provider facts whose structured value the quoted words do not support (category, field, value, eye, reasons, evidence). Never in the draft; each has a blocking `unsupported_fact` issue. |
| `processing` | `provider`, `simulated`, `model`, `extractor_version`, `prompt_version`, `transcript_revision`, `transcript_digest`, counts, `cache_hits`, `provider_calls`, token counts, `unverified_facts_dropped`, `elapsed_ms`. |

## Streaming semantics

* `ingest()` may be called with any batch, in any order; the draft always reflects the store's current ordered view.
* Late corrections, retries, revisions and out-of-order arrivals are idempotent: the same set of final segments gives
  the same draft (`transcript_digest`) whatever the arrival order (tested).
* Concurrency: `draft()` takes an atomic snapshot (transcript revision, segments, context, cache generation) under a
  short lock, runs the extractor WITHOUT the lock, then re-checks under the lock. Discard/withdraw bump the generation
  and replace the cache: the extractor is told to stop before its next batch, a request already running has its result
  thrown away, and nothing is returned or cached. If the transcript changed meanwhile, the draft is rebuilt from a fresh
  snapshot (unchanged utterances come from the cache, up to 3 times). A returned draft always describes exactly the
  revision in `processing.transcript_revision`.
* Incremental: each utterance is extracted once (cache key = speaker + text + flags); only cross-utterance
  reconciliation reruns on each `draft()`.
* Corrections: an explicit `corrects` id, a revised segment, a spoken eye correction ("sorry, I meant the left"), an
  inline correction ("18, sorry, 21") and a later physician restatement all **supersede** the earlier fact (kept with
  `status = superseded`, never deleted). Two different values from the same source without a correction cue become a
  blocking `contradiction` and neither goes into `scribe_result`.

## Session / consent contract

States: `awaiting_consent → recording ⇄ paused → stopped`; `discard` and `withdraw_consent` are terminal and wipe
all transcript text and cached extractions.

| Action | Effect |
|---|---|
| `give_consent(given_by, method)` | patient / guardian / representative; verbal / written / electronic. Nothing is accepted before it. |
| `pause` / `resume` | While paused, new segment ids are refused; only revisions of already-received ids are accepted (the transcriber finishing words spoken before the pause). |
| `stop` | Recording ended; the draft remains available. |
| `discard` | Throw away the transcript and draft; the session stays as an empty, closed record. |
| `withdraw_consent` | Same wipe, recorded as a withdrawal; draft requests then fail. |
| `status()` | State, consent details, counts: what the UI shows as recording status. No transcript text. |

Raw audio is never received by this service (segments are text), and nothing is persisted: `snapshot()` returns
an in-memory dict for the caller to keep if (and only if) its own policy allows; `restore()` comes back **paused**
(see "Snapshot / restore").
