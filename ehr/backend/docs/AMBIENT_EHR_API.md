# Ambient encounter API (contract `ambient-ehr/1.0`)

Backend integration of the ambient engine (`app/ambient/`, PR 78) into the EHR encounter workflow. Code: `app/ambient_ehr.py`,
migration `016_ambient_sessions.sql`. Synthetic examples only. The machine-readable schema is the app's own OpenAPI
(`GET /openapi.json`); the draft object inside responses is the engine's `AmbientDraft` 1.2 (`app/ambient/schema/output-1.2.json`,
explained in `app/ambient/CONTRACT.md`).

**Status: disabled by default, never enabled in production.** `AMBIENT_ENABLED=1` turns the routes on (development, demo,
test). With the flag off every `/ambient/*` route answers a plain `404` (before authentication), nothing is written to the
ambient tables, and the classic encounter workflow (`/process`, physician-draft, `/sign`) behaves exactly as before.
`APP_MODE=production` refuses to start with `AMBIENT_ENABLED=1`.

## Versioning

* Every route is under `/ambient/v1`. Every JSON response has `"api_version": "1.0"`.
* Additive changes (new optional fields, new error codes) keep `1.x`; a breaking change gets `/ambient/v2`.
* Request bodies refuse unknown fields (`422`), so a client on another version fails loudly.
* Capability detection: `GET /ambient/v1/capabilities` -> `200` = on; `404` = off (use the classic flow).

## Who may call

Every route: a signed-in user with role `provider` (`403` otherwise), and only the encounter's own provider
(`403 not_encounter_provider`). Another clinic's encounter or session, or one that does not exist, is `404` (row-level
security: it is invisible, never "forbidden"). The patient is always the encounter's patient: no route accepts a patient id,
clinic id or user id from the client. Responses carry `Cache-Control: private, no-store`.

## Errors

`{"detail": {"code": "...", "message": "...", "retryable": false, ...}}`. Body-shape errors are FastAPI's usual `422` list.

| Status | `code` | Meaning / what the client does |
|---|---|---|
| 404 | (plain) | Feature off, or no such route. |
| 404 | `encounter_not_found` / `session_not_found` | Missing or not in your clinic. |
| 403 | `not_encounter_provider` | Not this visit's provider. |
| 409 | `encounter_signed` | The visit is signed (maybe in another window). Reload. |
| 409 | `active_session_exists` | A recording or paused session already exists for this visit: `session_id` names it. Resume it. |
| 409 | `request_id_reused` | That `request_id` was used for a different request. Use a new one. |
| 409 | `consent` | Not allowed in this state (e.g. segments while paused for a new id, draft after discard). `state` is given. |
| 410 | `session_expired` | Past the retention limit (`expires_at`); its transcript is gone. Start a new session. |
| 409 | `session_changed` (retryable) | The session changed while a draft was being made. Retry the same request (same `request_id`). |
| 409 | `draft_version_changed` | `expected_draft_version` is not the latest AI draft. Reload the visit; `latest_draft_version` given. |
| 409 | `working_draft_exists` | The physician has saved edits on the latest AI draft that the request did not name. `current_revision` given. |
| 409 | `identity_conflict` (retryable) | An identity decision was made since the draft you showed. Re-read the draft, ask again. |
| 422 | `identity_refused` | Unknown/stale hold id, reversing a confirmed wrong patient, closed session. |
| 422 | `nothing_to_finalize` | No final speech in the session. |
| 502/503 | `ambient_<kind>` | Engine failure (`retryable` says whether to retry). Nothing was stored. |

## Objects

### `Session`

```json
{"api_version": "1.0", "session_id": "0b6c...", "encounter_id": "5d0c...",
 "state": "recording", "recording": true, "consented": true,
 "consent": {"given_by": "patient", "method": "verbal", "recorded_by": "805b...", "recorded_at": "2026-12-20T15:02:11Z"},
 "segments": 14, "transcript_revision": 17, "rejected_segments": 0, "row_version": 9,
 "identity": {"version": 1, "signing_blocked": true, "holds": [{"hold_id": "idh_3f...", "status": "open"}]},
 "finalized": [{"draft_version": 2, "transcript_revision": 12, "identity_version": 0, "created_at": "..."}],
 "provider": "simulated", "simulated": true,
 "created_at": "...", "updated_at": "...", "expires_at": "2026-12-21T03:02:11Z", "end_reason": null}
```

`state`: `recording` | `paused` | `stopped` | `discarded` | `withdrawn` | `closed` (signed visit or retention reached).
`rejected_segments` is a number only in responses that loaded the session (segments, lifecycle actions, resolution,
finalize); elsewhere `null`. `expired: true` = past `expires_at` (its routes answer `410`). `identity.signing_blocked` is true
while a hold is not resolved and the session is live or has produced a draft.
No transcript words are ever in a `Session` (hold words are only in the draft). `simulated: true` means the keyword rule
extractor (not AI): the UI must label anything derived from it as simulated.

### Draft

`GET .../draft` and `finalize` return the engine's `AmbientDraft` 1.2 under `draft` (facts with evidence quotes and
source, sections, uncertainties / contradictions / omissions / attribution, `identity.holds`, `processing.simulated`).
`identity.signing_blocked: true` = do not offer Sign; show the hold with its `warning_quote` and `spoken_evidence`, and the
resolution action below.

## Routes

### `GET /ambient/v1/capabilities`

`{"api_version": "1.0", "enabled": true, "provider": "simulated", "simulated": true, "draft_schema": "1.2",
"segment_schema_versions": ["1.0", "1.1", "1.2"], "max_segments_per_request": 500, "retention_hours": 12}`

### `POST /ambient/v1/encounters/{encounter_id}/sessions` - consent + start

```json
{"request_id": "uuid", "consent": {"given_by": "patient", "method": "verbal"}}
```
`given_by`: `patient` | `guardian` | `representative`; `method`: `verbal` | `written` | `electronic`. The signed-in provider is
recorded as the person who took consent. `201` -> `Session` (`state: recording`). The same `request_id` again -> `200`, the same
session, `"replayed": true`. Open visit only (`409 encounter_signed`). One `recording`/`paused` session per visit
(`409 active_session_exists`).

### `GET /ambient/v1/encounters/{encounter_id}/sessions`

`{"api_version": "1.0", "sessions": [Session, ...]}`, newest first. Use it after a reload, reconnect or server restart to
find the session to resume. Everything needed to resume is on the server.

### `GET /ambient/v1/sessions/{session_id}` -> `Session`

Poll this (with `X-Aetheris-Background: 1`) to drive the recording indicator.

### `POST /ambient/v1/sessions/{session_id}/segments`

```json
{"schema_version": "1.2", "segments": [{"id": "w-0007", "speaker": "physician", "text": "...", "start_ms": 81200,
  "end_ms": 84050, "final": true, "revision": 2}]}
```
Segment fields as in `app/ambient/CONTRACT.md` (`id`, `speaker`, `text` <= 5,000 chars, `start_ms`, `end_ms`, `final`,
optional `revision`, `corrects`, `confidence`, `seq`). At most 500 per request. Retries are safe: the same id + same words is a
`duplicate`; an older revision is `stale`; a higher revision replaces. `200` ->
`{"api_version": "1.0", "counts": {"added", "replaced", "duplicate", "stale", "conflict", "rejected"}, "session": Session}`.
Only while `recording`; while `paused`/`stopped` only revisions of ids already received are accepted (others counted as
`rejected`, not stored).

### `POST /ambient/v1/sessions/{session_id}/pause` | `resume` | `stop` | `discard` | `withdraw-consent`

Body `{}` (optional). `200` -> `Session`. Repeating an action that already took effect is a no-op `200` (safe retry).
* `pause` / `resume`: recording <-> paused. `stop`: recording ended, draft still available.
* `discard`: the physician throws the ambient record away. `withdraw-consent`: the patient withdrew consent. Both are final:
  the stored transcript is erased at once, the session can no longer produce a draft, and if an AI draft was already made from
  it (finalize) and the visit is unsigned, that draft's dictation and content are erased too and it can never be signed (make
  a new draft by dictation or a new session). `withdraw-consent` is also accepted after `discard`. After signing, a
  withdrawal is recorded (`"note_changed": false` in the answer) but the signed note (a legal record) is not changed; amend it.

### `GET /ambient/v1/sessions/{session_id}/draft` - live preview

`{"api_version": "1.0", "session_id", "row_version", "stored": false, "draft": AmbientDraft}`. Nothing is stored; it cannot
be signed. Allowed while `recording`, `paused`, `stopped`.

### `POST /ambient/v1/sessions/{session_id}/identity-resolutions`

```json
{"request_id": "uuid", "hold_id": "idh_3f...", "action": "confirm_right_patient", "attest": true,
 "reason": "checked name and DOB with patient", "expected_identity_version": 1}
```
The ONLY way to release a wrong-patient hold (spoken words never do). The server builds the actor from the signed-in
provider and its session, and the patient from the encounter. `action`: `confirm_right_patient` | `confirm_wrong_patient`
(final: cannot be reversed). `expected_identity_version` = `draft.identity.version` the physician looked at.
`200` -> `{"api_version": "1.0", "result": "released" | "confirmed_wrong" | "already_resolved", "hold_id", "session": Session}`.
A replay of the same `request_id` changes nothing. A draft made before the decision must be finalized again before signing.

### `POST /ambient/v1/sessions/{session_id}/finalize` - into the AI draft pipeline

```json
{"request_id": "uuid", "expected_draft_version": 1, "expected_working_revision": 3}
```
* `expected_draft_version`: the latest AI draft version the screen knows (`0` = none yet).
* `expected_working_revision`: the physician's latest saved working revision on that AI draft (`null` if none). If one exists
  and is not named, `409 working_draft_exists`: the server never pushes the physician's edits aside silently.

Stores the session's draft as a new AI draft (`notes`, `kind = 'ai_draft'`, `draft_version` = next), exactly like `/process`:
same response shape (`findings`, `billing`, `evidence`, `review`, `orders`, `medications`, `follow_up`, `problems`, `alerts`,
`total_charges`, `model`, `simulated`, `prompt_version`, `draft_version`, `provisional: false`), plus
`"source": "ambient"`, `"replayed"`, `"session": Session`, `"finalized_at"` and `"ambient": {...}` (`session_id`, `transcript_revision`,
`transcript_digest`, `draft`: the AmbientDraft, `review_items`: the blocking ambient issues carried into review). The
dictation stored with the note is the speaker-labelled transcript. Values the physician typed in the working draft are passed
as `physician_entered` and are never overwritten. `201` on a new draft; `200` + `replayed: true` for the same `request_id`, or
when this exact transcript and identity state was already finalized and is still the latest AI draft (no duplicate drafts).

Nothing else happens: no finding, claim, prescription, order, task, recall or status change. Those are created only by
`/sign`, from what the physician submits.

## After finalize: edit, review, sign (unchanged routes)

`GET/PUT /encounters/{id}/physician-draft` and `POST /encounters/{id}/sign` work on an ambient AI draft exactly as on a
dictated one (`docs/PHYSICIAN_DRAFT_API.md`): working revisions, revision conflicts, value-bound
`acknowledgements: [{item_id, fingerprint}]`, `working_revision`, `422 review_required`.

Ambient additions inside those responses (additive):
* Review items with `category: "ambient"` and `item_id: "ambient:<issue id>"`: the engine's blocking issues
  (contradictions, unclear corrections, transcript revision conflicts, unsupported or unattributed facts). They are
  re-checked at `/sign` from the stored draft, so they cannot be skipped. `actions: ["confirm"]`, bound to the draft version.
* `item_id: "ambient:identity:<hold id>"` and issues about statements held by an identity hold have `actions: []`: no
  acknowledgement can clear them. Resolve the hold, then finalize again.

`/sign` additionally refuses (`409`, message names the reason; enforced by a database trigger, race-free) while:
* an ambient session of the visit is `recording` or `paused` (stop it first);
* the latest AI draft came from a session that was discarded or withdrawn;
* any identity hold of a live session, or of the session the latest AI draft came from, is open or confirmed wrong patient;
* the session the latest AI draft came from has changed since (more speech, a revision, an identity decision): finalize again.

Signing closes every stopped session of the visit and erases its stored transcript.

## Retention and privacy

* No audio is ever received. The session state (transcript, holds, consent log) is stored encrypted (pgcrypto, key
  `AMBIENT_SNAPSHOT_KEY`), erased on discard, withdrawal, signing, and `AMBIENT_RETENTION_HOURS` (default 12) after the start
  (the billing worker's hourly purge; requests after `expires_at` get `410` even before it runs).
* Audit: every session, hold and finalization row change is logged by trigger (ids only), plus named events
  (`AMBIENT` with `{"event": "consent_given" | "paused" | ... | "identity_resolved" | "finalized"}`), never words.
* The AI draft made by finalize keeps the transcript like any dictated draft (`notes.transcript`) until discard/withdrawal of
  its session (unsigned visit) erases it.

## Frontend checklist

1. `GET capabilities`; `404` -> classic flow.
2. Consent screen -> `POST .../sessions`. On reload: `GET .../encounters/{id}/sessions`, resume a `recording`/`paused` one.
3. Stream final (and provisional) segments; reuse segment ids for revisions; resend on network failure (idempotent).
4. Indicator from `Session.state`; Pause / Resume / Stop / Discard / "Patient withdrew consent" buttons.
5. Preview `GET .../draft` sparingly (it re-runs reconciliation); show `simulated` labels.
6. Identity hold: prominent; buttons call `identity-resolutions` with `attest: true` and `expected_identity_version`.
7. `finalize` with `expected_draft_version` + `expected_working_revision`, then the existing physician-draft + sign flow.
8. Map `409`s to the conflict screens; keep unsaved edits on screen; never auto-merge.
