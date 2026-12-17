# Ambient interface contract, version 1.1 (backward compatible with 1.0)

Machine-readable: `schema/input-1.1.json`, `schema/output-1.1.json` (generated from `contracts.py`; a test fails if
they drift). Unknown fields are refused (`extra = forbid`) so a client on another version fails loudly.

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
| `speaker` | `physician`, `patient`, `technician`, `family`, `interpreter`, `other`, `unknown` (default). The service never guesses: `unknown`/`other` speech is extracted but kept out of the note, with an `attribution` issue. |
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
| `facts[]` | Every extracted fact: `id`, `category`, `field`, `text`, `value`, `eye` (OD/OS/OU/null), `source` (physician_statement, patient_reported, technician_reported, family_reported, interpreter_reported, other_reported, unattributed), `attribution_reliable`, `certainty` (asserted/negated/uncertain), `temporality` (current/historical/planned/hypothetical/completed), `status` (active/superseded/contradicted), `superseded_by`, `medication` details, `evidence[]` (segment id, quote, speaker, start/end ms). |
| `sections` | Fact ids per note section: chief_complaint, hpi, medical_history, ocular_history, family_history, symptoms_positive, symptoms_negative, medications, allergies, exam, measurements, imaging, assessment, plan, orders, follow_up, instructions. |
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
an in-memory dict for the caller to keep if (and only if) its own policy allows; `restore()` comes back **paused**.
