# Integration map (proposal only; nothing here changes the live app)

Principle: the UI stays a view over server decisions. A future PR swaps `src/adapter.ts` for the real API and must not
re-implement clinical rules (review items, NCCI, laterality, assessment-required, locked visits) in the browser.

| Preview concept | Existing workflow (read-only inspection) | Support needed |
|---|---|---|
| `Measurements` strip, source/time | encounter `findings` (vitals by technician), `intake_done_at` | tech name + time per value; per-value source for "show source" |
| `generateDraft` | `POST /encounters/{id}/process` (scribe.py, deid.py) | none for draft; needs per-field `evidence` quotes (exists as `evidence[]` in the note) |
| `Draft.fields[*].source` (dictation / assistant / previous / physician) | note `findings` + `evidence`; physician edits are client-side today | server-side provenance per field (signing.py stores provenance + corrections; expose it on read) |
| `ReviewItem` + `Resolution` (confirm / correct / remove) | `review[]` items (uncertain, contradiction, unsupported, laterality) and `acknowledged` list at `/sign` | choices per item (today only acknowledge); server re-derives items and decides which still block |
| Required assessment | `/sign` refuses an empty assessment | none |
| `Draft.revision`, stale banner | `draft_version` required at `/sign`; `notes` versions | endpoint to read the latest revision without signing, for "Refresh revision" |
| Save & exit / resume | today the draft is stored by `/process`; edits are not | autosave endpoint for physician edits (provisional drafts are never stored today) |
| `sign` + simulated rejection | `POST /encounters/{id}/sign` (409 stale, 4xx review) | map error codes to `SignResult` kinds |
| Transcript edit invalidates draft | not modelled | regenerate with edited transcript through `/process`; keep physician edits server-side or re-apply client-side |
| Chart drawer, last visit, problems, meds | `context()`: chart lists, previous visits, tasks, eligibility, alerts | "confirmed absent" vs "not on file" flags per section |
| Pressure trend | previous visits' IOP | series endpoint (visit date, OD, OS) |
| Imaging card / compare | PR #72 imaging (not assumed on this base) | study list with eye, date, label, prior link; undated studies flagged; real image viewer replaces `Illustration` |
| Interaction counter | telemetry sent with `/sign` (active, dictation, review seconds) | counts of clicks/keystrokes would be new telemetry |
| Dictation controls | `useDictation` (Whisper worker) | none; replace the scripted clock with real partial/final segments, keep the "finalize waits for all segments, once" rule |

Porting notes: components use relative imports and plain React, so they can move into `ehr/web/components` under the
existing Next.js app. Styles are namespaced under `.enc-root` and use CSS variables (`src/tokens.css`).


## Concurrency, signing and conflicts: what production must enforce

The browser protections in this prototype (Web Lock + compare-and-set on localStorage, signed-is-terminal, reset
identity) only keep several windows of ONE browser profile honest. They are NOT sufficient for production: they do not
cover other devices, other users, other browsers, a cleared profile, or a hostile client. The authoritative server must:

1. Own the encounter: a server `encounter_id` and a monotonically increasing `version` (row version / ETag). Every
   save and every sign request carries the `version` the client based itself on; the server applies it only if it is
   still current (`UPDATE ... WHERE id = ? AND version = ?`, or `If-Match`), else answers 409 with the latest version.
2. Make signing atomic and terminal: one transaction checks the version and the state, writes the signed note, the
   audit trail and the claim/outbox rows, and flips `status = signed`. Concurrent sign requests: exactly one wins, the
   others get 409 "already signed". A signed encounter is immutable by database constraint or trigger (amendments are
   new linked records, never edits), not just by API checks.
3. Reject stale writers with a typed conflict (`signed`, `updated`, `reset`/`deleted`) that the client maps to the
   messages in `src/App.tsx`. Never auto-merge clinical content; return the latest version so the client can show it.
4. Make requests idempotent (a client-generated request id) so a retried sign after a lost response returns the same
   result instead of failing or signing twice; the screen may say "signed" only after the server confirmed AND the
   response was received.
5. Keep reset/delete as privileged, audited actions that create a new encounter identity; old identities stay
   rejectable. Do not ship the demo reset.
6. Treat the browser draft cache as a convenience: server state wins on reload, unsaved local text is offered back,
   never silently applied. Use server push (or polling) to warn open windows; the version check remains the guard.
7. Keep a server-side audit of who saved or signed which version, and test the races with real database
   transactions (parallel sign, save-after-sign, save-after-reset), not only with browser tests.
