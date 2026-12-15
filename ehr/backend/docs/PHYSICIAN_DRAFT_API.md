# Physician working drafts: API and integration guide

Synthetic examples only. Migration `015_physician_drafts.sql`, code in `app/physician_drafts.py`.
The machine-readable schema is the app's own OpenAPI (`GET /openapi.json`, `/docs`): both routes are in it.

## Concepts

| Name | What it is | Where it lives |
|---|---|---|
| AI draft | What `/process` produced. Never changed. Has `draft_version` (1, 2, ...). | `notes` (`kind = 'ai_draft'`) |
| Working draft | The physician's edits to ONE AI draft. Append-only revisions 1, 2, ... | `physician_drafts` |
| `source_draft_version` | The AI draft a revision was made on. | each revision |
| `revision` | Counter of saves for the encounter. `expected_revision: 0` = no save yet. | each revision |
| Signed note | Created only by `/sign`. Records the working revision it used. | `notes` (`kind = 'signed'`) |

A working draft is NOT a note. Saving never signs and never creates a finding, claim, prescription, order, task, recall
change or status change. The technician's measurements stay in `clinical_findings` and are never copied into a draft,
so a missing measurement stays missing. Clinic, patient, provider and author are taken from the encounter and the token;
the client cannot send them (unknown fields are refused).

Both routes: role `provider`, and only the encounter's own provider (403 otherwise). Another clinic's encounter, or one that
does not exist, is 404. Responses carry `Cache-Control: private, no-store`.

## GET /encounters/{encounter_id}/physician-draft

Latest revision (or `working: null`) plus the server's own review of it.

```json
{
  "encounter_id": "5d0c...",
  "encounter_status": "in-progress",
  "latest_source_draft_version": 1,
  "stale_source": false,
  "working": {
    "revision": 2, "source_draft_version": 1,
    "content": { "findings": {"lens_os": "4+ NS", "...": null}, "billing": {"...": "..."},
                 "orders": [], "medications": [], "follow_up": "return 1 year", "fulfilled_recalls": [] },
    "review_decisions": [{"item_id": "uncertain:lens_os", "decision": "confirm", "fingerprint": "9f2c41aa07d1b3e5", "source_draft_version": 1}],
    "updated_at": "2026-12-15T17:45:27Z", "updated_by": "805b..."
  },
  "review": {
    "items": [{"kind": "uncertain", "field": "lens_os", "message": "...", "item_id": "uncertain:lens_os", "fingerprint": "9f2c41aa07d1b3e5"}],
    "decisions": [{"item_id": "uncertain:lens_os", "decision": "confirm", "fingerprint": "9f2c...", "status": "resolved"}],
    "open_items": [],
    "assessment_missing": false
  }
}
```

`working: null` and `review: null` mean nothing was saved yet. `stale_source: true` means a newer AI draft exists (see
Conflicts). For a signed visit `encounter_status` is `signed`; the signed note itself is read through the existing
`GET /encounters/{id}` workflow, never from here.

## PUT /encounters/{encounter_id}/physician-draft

```json
{
  "source_draft_version": 1,
  "expected_revision": 1,
  "request_id": "3b0d6b52-7e0c-4b8e-9d57-0c3b1f0a8c11",
  "content": { "findings": {"lens_os": "4+ NS"}, "billing": {"visit_code": {"code": "92012", "description": "", "modifiers": []},
               "procedures": [], "diagnostics": [], "icd10_codes": [], "ncci_flags": []},
               "orders": [], "medications": [], "follow_up": "return 1 year", "fulfilled_recalls": [] },
  "review_decisions": [{"item_id": "uncertain:lens_os", "decision": "confirm", "fingerprint": "9f2c41aa07d1b3e5"}]
}
```

`content` uses the same models as `/sign` (`findings`, `billing`, `orders`, `medications`, `follow_up`, `fulfilled_recalls`);
send the whole note each time (a revision is a full snapshot, nothing is merged). `request_id`: a new UUID per save
attempt, the same one when retrying that attempt. `expected_revision`: the revision you loaded (0 for the first save).

200: the same body as GET for the new revision, plus `"replayed": false`.

### Review decisions

`decision` is `confirm` (the value is right as dictated), `correct` (the physician changed it and stands by the new
value) or `remove` (the finding is deleted: its field must be empty in `content`). `item_id` is `kind:field` from
`review.items`; `fingerprint` is that item's `fingerprint`, copied from the response the physician was looking at.
The server recomputes the review itself (same rules as `/sign`, `signing.review_final`): a decision counts only while
the item exists and the field still has the value the fingerprint was taken from. Edit a confirmed field and the
decision becomes `status: "reopened"` and the item is open again; deciding again with the NEW fingerprint (read
from the response) resolves it. Nothing the client says about "everything resolved" is read. `/sign` still re-checks
everything and takes its own `acknowledged` list.

### Errors

All errors are `{"detail": {"code", "message", ...}}` (body shape errors from FastAPI are its usual 422 list).

| Status | `code` | Meaning and what to do |
|---|---|---|
| 409 | `revision_conflict` | Someone saved since you loaded. Nothing was stored. Body has `current_revision` and `working` (the latest). Show it; never auto-merge. |
| 409 | `source_draft_changed` | A newer AI draft exists. Body has `latest_source_draft_version`, `working`. Load the new draft; offer the old edits for the physician to re-apply by hand. |
| 409 | `already_signed` | The visit was signed (maybe in another window). Reload; nothing was stored. |
| 409 | `request_id_reused` | That `request_id` was used for different content. Use a new id. |
| 404 | `no_ai_draft` | No AI draft yet: call `/process` first. |
| 404 | `encounter_not_found` | Missing, or not in your clinic. |
| 403 | `not_encounter_provider` / role | Not this visit's provider. |
| 422 | `invalid_review_decisions` | `problems` lists each refused decision; nothing stored. |
| 422 | (FastAPI list) | Invalid content (unknown field, wrong type). Nothing stored. |

Retry rule: a save whose answer was lost is sent again with the same `request_id` and same `expected_revision`; the
server returns the revision it already stored (`replayed: true`) instead of 409, even if later saves exist. A new
attempt (a new edit) always gets a new `request_id`.

## Revision lifecycle and save/resume

1. `/process` creates AI draft N. `GET physician-draft` -> `working: null`.
2. First save: `expected_revision: 0` -> revision 1. Each later save needs the latest revision it was based on.
3. Leave. Return on any device: `GET` -> the latest revision, its review state and `stale_source`.
4. `/process` again (new dictation) creates AI draft N+1. Revisions made on draft N stay as history and are marked
   `stale_source`; saving to them is `source_draft_changed`. The first save on N+1 is `expected_revision: <latest>` (the
   counter continues, it does not restart), `source_draft_version: N+1`.
5. `POST /sign` with `working_revision: <latest revision>`.
6. After signing: GET still works (history, `encounter_status: signed`); PUT is `already_signed`, and the database refuses
   inserts too. Corrections are amendments, as before.

## Signing interaction (`POST /encounters/{id}/sign`)

New optional body field `working_revision`. If the visit has a working draft made on the CURRENT AI draft, `/sign` must
name its latest revision, otherwise it answers 409 `working_revision_stale` (`current_revision`, `your_revision`) and signs
nothing. This also stops legacy clients and old windows from signing over saved edits. No working draft, or only one
made on an older AI draft: signing is exactly as before. The signed note's content records `working_revision` and
`working_matches_signed` (whether the signed content equals the saved revision; the physician may still make last
edits in the sign request). Imaging checks, review checks and the one-claim rule are unchanged. A second concurrent sign
gets 409.

## Concurrency (server side)

`PUT`, `/sign` and `/process` lock the encounter row first (`FOR UPDATE`), then read notes and drafts. One lock order,
so they serialize and cannot deadlock with each other; imaging already takes the same row `FOR SHARE`. The table trigger
repeats the key rules inside the database (encounter not signed, patient/provider match the encounter, source is the
latest AI draft, revisions consecutive, rows never updated or deleted, even by the owner). Application memory, browser
locks and timestamps are never used.

## Frontend integration requirements

- Replace the browser store with these routes; keep no clinical text in `localStorage`.
- Keep `revision` and `source_draft_version` from the last response; send them back on every save; use a fresh
  `request_id` per edit and reuse it only when retrying.
- Show "saved" only after a 200. On 409 keep the physician's unsaved text visible, show the server's `working`, and make
  them choose; do not merge.
- Take `open_items`, `decisions[].status`, `assessment_missing` from the response; never compute review state locally.
- Send `working_revision` with `/sign`; map 409 `working_revision_stale` and `already_signed` to the conflict screens.
- Poll GET (with `X-Aetheris-Background: 1`) to warn an open window; the revision check remains the guard.

## Limitations

- No push notification of another window's save (polling only). No server-side merge, by design.
- A revision is a full snapshot; no per-field history diff API yet. Old revisions are only readable in the database/audit.
- Only the encounter's provider can read or write; no delegate/scribe role, no co-signature.
- No automatic cleanup of old revisions; no rate limit on saves beyond the global ones.
- Imaging-vs-sign races are covered by migration 014's existing triggers and tests, not re-tested per save.
