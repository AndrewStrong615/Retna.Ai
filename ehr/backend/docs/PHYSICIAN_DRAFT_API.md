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

### Review decisions and fingerprints

`review.items` lists every current review item for the saved note, each:

```json
{"item_id": "uncertain:lens_os", "kind": "uncertain", "field": "lens_os", "message": "lens_os: dictation is hedged (...); confirm the finding",
 "blocking": true, "fingerprint": "9f2c41aa07d1b3e5", "source_draft_version": 1, "working_revision": 2,
 "category": "finding", "actions": ["confirm", "correct", "remove"]}
```

- `item_id`: `kind:field` for findings and alerts (`cds:allergy:<drug>`). For medication, order, procedure and follow-up
  lines the ids come from the scribe review (`signing.review_submission`, PR 75): `kind:medications[key]#digest`, one per
  line, the digest covering that line's values, so another eye, other directions or another drug is a different id.
  Same-named lines are numbered (`#1`, `#2`); reordering them renumbers them and asks again (safe, never migrates).
  `category` is `finding`, `medication`, `order`, `procedure`, `follow_up` or `alert`.
- `fingerprint`: computed by the SERVER from the encounter, the source AI draft version, the item id, the item's own
  clinical content, the technician value it is compared with, and the warning text. Never computed or trusted from the
  client. It changes when the confirmed value, eye, directions, technician measurement, dictation (new AI draft) or the
  warning changes, and not when something unrelated is edited.
- `actions`: what the physician may do. `confirm` = the value is right as it stands; `correct` = they changed it and
  stand by the new value; `remove` = they deleted the finding or entry. `[]` for non-blocking items. The assessment
  (`required:assessment_text`) can only be corrected, never confirmed.

A decision is `{item_id, decision, fingerprint}` with the fingerprint copied from the item as the physician saw it.
A confirm or correct counts only while the item exists AND the server's CURRENT fingerprint equals it; otherwise the
decision is stored as history with `status: "reopened"` and the item is open again. A `remove` is valid only when the
finding is empty / the entry is gone. The client's own view of "resolved" is never read.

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

## Adding words to a draft (`POST /encounters/{id}/add-words`)

Body `{transcript, draft_version, working_revision}`: the whole dictation (the one the draft was made from, then the new words) and the draft and saved revision on
screen. Only the new words are structured. They go into free places of a new AI draft (N+1, stored with the whole dictation) AND of a new working revision, so the
physician's corrections stay. What stands in the note already is never overwritten: a blocking item asks (code `added_words`), and `draft.added` holds
`{words, nothing, fields, lines, choices: [{item: [kind, field], message, field | list, old, new, was, say, plan, plan_new}], from}` for the screen (`was` / `say`: both values as
text; `plan`: the sentence of the plan that still says the old one; `plan_new`: that sentence with the new value, null when it says more than that; `nothing`: the note says it already). An earlier decision is carried over (with its new fingerprint)
only if the server, judging the new note, still accepts it. The answer is that of `GET physician-draft` plus `draft` (as from `/process`).

The same request sent again after a lost answer returns the stored result and adds nothing. Errors: 409 `source_draft_changed` / `revision_conflict` (as for PUT),
409 `from_recording` (a note made from a recorded conversation), 422 `too_long` (a sentence longer than its field), 422 `dictation_changed` (the earlier dictation itself was edited, or there are no new words),
502 / 503 `scribe_error` (nothing was stored).

## Signing interaction (`POST /encounters/{id}/sign`)

New optional fields:

- `working_revision`: if the visit has a working draft made on the CURRENT AI draft, the latest revision must be named,
  else 409 `working_revision_stale` (`current_revision`, `your_revision`) and nothing is signed.
- `acknowledgements`: `[{"item_id", "fingerprint"}]`, value-bound confirmations (same shape as a saved decision).
- `acknowledged` (old protocol, bare ids): **refused by default, with or without a working draft.** A bare id cannot say
  which value was confirmed (a confirmation of "2+ NS" also signed "4+ NS"). The id is ignored, the 422 `review_required`
  lists every open item with its current `fingerprint` and `actions`, and `review.legacy_acknowledged_ignored` is `true`.
  Nothing is created by the refusal. Fresh confirmations of the current values (`acknowledgements`) sign in one more call.
  Only a deliberate, temporary opt-in `EHR_LEGACY_UNBOUND_ACK=1` (default `0`) honors bare ids, and only for a visit with
  no working draft of the current AI draft; they are recorded as `binding: "legacy-unbound"`. Do not enable it in production.

**Classic frontend:** `ehr/web/app/visit/page.tsx` and `lib/demo.ts` still send bare `acknowledged` ids, so with the
default config a classic-page signature that needs a review item answers 422 `review_required`. The frontend owner must send
`acknowledgements: [{item_id, fingerprint}]` from `detail.review.items` (what the physician workspace, PR 77, already
does). Visits with nothing to review still sign unchanged.

The server reviews the EXACT submitted note (findings, medications, orders, billed lines, follow-up, alerts), inside the
signing transaction, with the encounter row locked. Confirmations that count = the body's `acknowledgements` plus the
saved decisions of the current working draft, each only where its fingerprint still equals the server's fingerprint
for the submitted content. Unrelated edits therefore keep their confirmations; a changed value needs a new one.

### Final edit semantics

- Sign an unchanged saved revision: send `working_revision`; saved confirmations count. 
- Sign after extra edits (unsaved): allowed; the submitted content is what is reviewed. Items whose value changed come
  back as a structured 422 (below); confirm them with the fingerprints in that response and sign again. The note records
  `working_matches_signed: false`. Chosen over "must save first" because it is one round trip, needs no second persisted
  revision, and is exactly as safe: the fingerprints bind each confirmation to the submitted value, atomically.
- Autosave outstanding: the save that has not reached the server loses (409 `already_signed`) or, if it lands first, makes
  the sign 409 `working_revision_stale`. The client reloads either way.
- Obsolete revision: 409 `working_revision_stale`. Newer AI draft: 409 for the old `draft_version`; old working drafts
  are history (`stale_source`), and confirmations made on the old source never apply (the source version is in the fingerprint).
- No working draft: as before.

### Structured rejection (422)

```json
{"detail": {"code": "review_required",
  "problems": ["resolve before signing: lens_os: changed from \"2+ NS\" to \"3+ NS\"; 3 is not in the dictation or the chart"],
  "review": {"source_draft_version": 1, "working_revision": 2, "legacy_acknowledged_ignored": false,
    "items": [{"item_id": "uncertain:lens_os", "kind": "uncertain", "field": "lens_os", "message": "...", "blocking": true,
               "fingerprint": "b3c1...", "source_draft_version": 1, "working_revision": 2, "category": "finding",
               "actions": ["confirm", "correct", "remove"]}],
    "rejected_acknowledgements": [{"item_id": "uncertain:lens_os", "reason": "stale_fingerprint"}]}}}
```

`items` = the blocking items still open for the submitted content. `problems` is the old human-readable list (kept for
compatibility). `rejected_acknowledgements[].reason`: `stale_fingerprint` (the value changed), `unknown_item` (no such
item now), `not_confirmable`. No clinical content is put in these reasons. Resubmit with `acknowledgements` built from `items`.
Other 422s (`{"problems": [...]}` without `code`: invalid codes etc.) are unchanged.

A separate non-signing "validate" endpoint is not needed: `PUT physician-draft` already returns the same items (and
saves a revision, which has no clinical side effects); `GET physician-draft` returns them for the saved revision.

## Concurrency (server side)

`PUT` and `/sign` lock the encounter row first (`FOR UPDATE`), then read notes and drafts. `/process` does NOT hold a lock
while the AI model works: it locks only for the short write at the end, re-checks the visit is not signed, and numbers
the new AI draft under the lock. One lock order, so they serialize and cannot deadlock with each other; imaging already takes the same row `FOR SHARE`. The table trigger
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
- Send `working_revision` and `acknowledgements` (from `review.items`, never bare ids) with `/sign`; map 409 `working_revision_stale` and `already_signed` to the conflict screens; on 422 `review_required` render `detail.review.items` (confirm / correct / remove) and resubmit.
- After ANY edit, re-read `review.items` from the save response before offering a confirmation: a fingerprint belongs to one value.
- Poll GET (with `X-Aetheris-Background: 1`) to warn an open window; the revision check remains the guard.

## Limitations

- No push notification of another window's save (polling only). No server-side merge, by design.
- A revision is a full snapshot; no per-field history diff API yet. Old revisions are only readable in the database/audit.
- Only the encounter's provider can read or write; no delegate/scribe role, no co-signature.
- No automatic cleanup of old revisions; no rate limit on saves beyond the global ones.
- Imaging-vs-sign races are covered by migration 014's existing triggers and tests, not re-tested per save.

## Safety-alert identity and binding (round 4)

Every blocking safety alert (`kind: "alert"`) has its own `item_id`, built by `cds.alerts` from stable facts only:

    cds:allergy:<drug name, lower, <=40 chars>#<n>:<allergy_id, first 12 hex>
    cds:disease:<drug name, lower, <=40 chars>#<n>:<problem_id, first 12 hex>

`#n` is the occurrence of that drug name among the visit's medication lines (two lines of one drug are two alerts; a
reorder renumbers and asks again, it never moves a confirmation). The record id is the chart row's primary key, so two
allergy records that hit one drug are two alerts even when their text is alike. No patient data is in an id.

The `fingerprint` of an alert covers the encounter, the source AI draft version, the id, the alert message and the whole
reviewed content: the full medication line (name, eye, directions, any other field), the allergy / problem record
(substance or code, description, reaction, severity, eye, status) and the rule version. Change the line's eye or
directions, the drug, or the chart record and the old confirmation is rejected as `stale_fingerprint`. An unrelated
edit leaves it valid. Fail-safe: if two blocking items ever share an id, the later ones get `~2`, `~3` ... (by order), so
a confirmation can never resolve two items. Clients must treat ids as opaque and always send the `{item_id, fingerprint}`
pairs from `review.items` (no contract change; only the id strings of alerts are longer, the `cds:allergy:` /
`cds:disease:` prefixes stay).
