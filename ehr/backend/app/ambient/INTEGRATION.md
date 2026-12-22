# Integration instructions

**Done (2026-12-20, migration 016):** the EHR integration lives in `app/ambient_ehr.py` (routes `/ambient/v1/*`, contract
`docs/AMBIENT_EHR_API.md`), behind `AMBIENT_ENABLED` (off by default, refused in production). It covers sections 1-4 below:
provider + encounter ownership + RLS, encrypted session snapshots in Postgres, identity holds mirrored in
`ambient_identity_holds`, finalize into the AI draft pipeline with ambient blocking issues carried into the value-bound
review (`review_protocol.carried`), a signing guard trigger, retention purge. `router.py` below stays the unauthenticated,
in-memory harness for local experiments and is NOT mounted. Section 2c (memoizing `scribe_review.sentences`) and section 5
(frontend) are still open. The notes below are the original plan, kept for history.

(Original text, PR 78:)

This PR only adds `app/ambient/` and `tests/ambient/`. The changes below touch shared files owned by other work and
are left for a reviewed integration PR.

## 1. Backend: mount the router (`ehr/backend/app/main.py`)

```python
from app.ambient.router import make_router
from app.ambient.extractors import default_extractor
app.include_router(make_router(auth.require_role("provider"), default_extractor), prefix="/ambient")
```

Before production use, the router's in-memory `sessions` dict must be replaced (see 3), and each session must be bound
to the encounter's clinic and provider: reuse `main._own_open_encounter` (the check `/process` uses: "only the
encounter's provider can process or sign it") in `start()`, and store `user["sub"]` + clinic with the session.

Extractor interface: `extract_many(todo, all_utterances, usage, should_stop=None)`; an extractor must call
`should_stop()` before each provider request and raise `extractors.Cancelled` when it returns true. Every session
passes through `extractors.ensure_allowed()`, so production refuses simulation at construction, restore, `process()`,
the CLI and the router alike (the router answers 502 `not_authorized`).

## 2. Getting the draft into the existing review/sign path

`AmbientDraft.scribe_result` is a `scribe.ScribeResult`, already run through `scribe.review()`. Two options:

* **Minimal:** a new endpoint `POST /encounters/{id}/ambient-draft` (provider only) that loads the encounter like
  `/process`, takes the session's draft, and returns it in the same shape `/process` returns (the visit screen already
  renders `ScribeResult` + review items). The physician then edits and signs through the unchanged `/sign` and PR 76
  physician-draft APIs. The `dictation` stored with the note should be the rendered transcript (speaker-labelled).
* **Fuller:** store `facts`/`sections` too. `scribe.Exam` has no chief complaint / HPI / history fields, so those need a
  place: either a JSON column on `notes` (migration) or rendering sections into the note text.

`signing.py` re-reviews the final note on the server: keep that. Do **not** let ambient blocking issues be acknowledged
by anything but the physician's existing value-bound acknowledgement (PR 76 fingerprints).

## 2b. Identity resolution (wrong-patient holds)

The router needs one more route for the resolution action: authenticate the caller, require the physician role, set
`Actor` from the verified session, take `patient_id` from the encounter record (never from the request body), then call
`AmbientSession.resolve_identity`. The frontend shows `draft.identity.holds` (warning words, spoken evidence, held statements) and
must not offer signing while `draft.identity.signing_blocked` is true. See CONTRACT.md "Patient identity holds".

## 2c. Performance recommendation for a shared file (not made here)
`app/scribe_review.py::sentences()` is called once per item by `_sentence_at()` / `hedged()` with the whole dictation, so a draft costs
roughly O(items x text). In a measured 800-segment simulated visit it is ~60% of every draft; memoizing it (e.g. `functools.lru_cache`
on the text) cut a draft from 258 ms to 107 ms with identical results. Change it in the shared-file PR, with its own tests.

## 3. Persistence and privacy

* Do not store audio. If transcripts must survive a server restart, store the session `snapshot()` encrypted, with a
  retention limit, and delete it on discard / withdrawal / sign (a migration + a worker purge job, like `session_purge`).
* Add an audit row (no text) for consent given / paused / resumed / stopped / discarded / withdrawn.
* Keep `privacy.log()` as the only logging used by this package; the global exception handler must not echo request
  bodies for `/ambient/*` routes.

## 4. Configuration (`ehr/backend/app/config.py`, `problems()`)

Add: production refuses `AMBIENT_PROVIDER=simulated` (the extractor already refuses it, this makes it a startup
error), and requires `ANTHROPIC_API_KEY` when `AMBIENT_PROVIDER=anthropic`. Env vars used here:
`AMBIENT_PROVIDER` (simulated | anthropic), `AMBIENT_MODEL` (default = `SCRIBE_MODEL`), `AMBIENT_ALLOW_PAID_CALLS=1`
(explicit permission to spend), `AMBIENT_BATCH` (utterances per call, 10), `AMBIENT_TIMEOUT_S` (60).

## 5. Frontend (`ehr/web`, owned by the physician frontend work)

* Consent step before the microphone opens (who consented, how); a always-visible recording indicator with Pause,
  Resume, Stop, Discard and "Patient withdrew consent" buttons, driven by `GET /ambient/sessions/{sid}`.
* `lib/useDictation.ts` / `whisper.worker.ts`: emit segments (`id`, `text`, `start_ms`, `end_ms`, `final`) instead of
  one text blob; send provisional captions with `final: false` and the finished chunk with the same id and
  `final: true`. Speaker: `unknown` unless the UI knows (e.g. a "patient speaking" toggle); diarization is not done.
* Show `facts` with their evidence quotes and source on hover; show `uncertainties` / `contradictions` /
  `omissions` as the existing review items.

## 6. CI

`tests/ambient` needs no database; it already runs under the existing `python -m pytest` in the backend job.
