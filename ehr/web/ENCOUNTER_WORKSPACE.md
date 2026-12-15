# Physician encounter workspace (production integration, step 1)

The merged preview (`ehr/prototypes/physician-encounter/`, PR 74) brought into the real Next.js app, on real data, behind a flag.
The classic visit screen stays the default. Nothing here decides anything clinical: review items, laterality, coding, alerts and
signing are the server's (`/process`, `/sign`); the browser arranges them.

## Turn it on (and off)

| | |
|---|---|
| Enable | build with `NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1` (Next inlines it at build time; `next build` or `next dev`) |
| Default | unset = the classic screen, byte-for-byte the old page. `/visit?id=...&view=workspace` does NOT turn it on without the flag |
| Fall back | with the flag on, `/visit?id=...&view=classic` (and the "Classic view" link) opens the classic screen |
| Route | the same `/visit?id=<encounter>`; auth, roles, sessions and RLS are untouched (same `api()` client, no new endpoints) |

Files: `app/visit/page.tsx` (switch), `app/visit/legacy.tsx` (the old page, moved with `git mv`, unchanged),
`components/encounter/*` (UI + `encounter.css`, all scoped under `.ws`), `lib/encounter/*` (flag, types/helpers, adapter, `useEncounter`).

## Capability map

**A. Already supported by production APIs, used as is:** encounter + chart context (`GET /encounters/{id}`: findings, allergies, problems,
medications, previous visits, follow-ups, alerts, eligibility), technician intake values + `intake_done_at`, on-device dictation
(`useDictation`), `POST /encounters/{id}/process` (draft, review items, evidence, alerts), `POST .../check-meds`, `POST .../sign`
(`draft_version`, `acknowledged`, `fulfilled_recalls`, telemetry), `POST .../amend`, Imaging Center (`GET /patients/{id}/imaging`, signed image links,
read status, the full viewer at `/imaging?id=`).

**B. Needed frontend adaptation (done here):** identity/late-answer/duplicate-click guards (`useEncounter`), the draft's review items as "needs your review"
with the dictated words, source on demand per field (dictated quote or "Edited by you, the draft said ..."), changes since last visit from `context.previous`
(same eye, both values present, numbers only), imaging for the right patient with an explicit-eye, dated "compare with prior", responsive layout
(3 columns, 2 + panel on iPad landscape, 1 + panels on portrait/zoom), stale-draft handling ("Load latest draft"; your earlier corrections are listed, never merged).

**C. Waiting for backend:** (1) server-side physician draft: `GET/PUT /encounters/{id}/physician-draft` (owned by the persistence work; NOT called; `lib/encounter/adapter.ts`
`physicianDraftAvailable = false` is the one switch). Until then "Save & exit" is visibly disabled with its reason, an "unsaved" line says edits live on screen only, and
the browser warns before the page is left. (2) per-item review choices (confirm / correct / remove) as in the preview: today the server only takes an acknowledgement.
(3) per-value measurement source and technician name (only `intake_done_at` exists). (4) a pressure/VA series endpoint (the strip uses the last 3 signed visits).
(5) recent procedures/treatments in the context. (6) MRN (none stored: the header says "no MRN on file"). (7) "confirmed absent" vs "not on file" per chart section
(allergies show "none recorded", never "no known allergies"). (8) a read-latest-revision endpoint without side effects (a re-read of `GET /encounters/{id}` is used).

**D. Only in the synthetic prototype, deliberately NOT ported:** scripted dictation clock, fixtures and fake adapter, localStorage persistence and cross-tab compare-and-set
(no clinical data is stored in the browser), the simulated signature, the demo menu, the illustrative imaging pictures, the interaction counter UI.

**Not carried over from the classic screen (use `&view=classic`):** the provisional background draft while dictating, browser-speech demo mode, uploading/removing images
(the chart's Imaging panel and the viewer still do it), the Full chart link is kept.

## Safety rules enforced in the code

Late answers for another patient are dropped (instance per encounter id, response id must equal the requested id, image list must belong to the patient);
only the newest structuring request fills the draft; the draft is locked while structuring; one signature request at a time; "Signed" only after the server's 200
(then the record is re-read); a refused or failed sign shows the server's reason and stays unsigned; a stale draft blocks signing until loaded; signed visits render read-only
from the server; no `localStorage`/`sessionStorage`/console output of clinical content. A session that ended is sent to sign-in by the existing `api()` client (unsaved
edits are lost, as on the classic screen: the page asks before any normal navigation).

## Tests

`e2e/encounter_real.js` (real Next.js + FastAPI + PostgreSQL, synthetic patients, mock scribe, 55 checks): right patient, measurements/missing values, changes since last visit,
imaging list + compare, dictation states, processing failure + retry, review warning (editing does not clear it), stale draft, server refusal, double-click sign (one request,
one claim), signed read-only + reload, missing intake, late answer after switching patient, ended session, classic fallback, five layouts (1568, 1366, iPad both ways, 200% zoom).
Run: `NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=encounter_real.js bash e2e/real_stack.sh` (needs Postgres, as for the other real-stack scripts).
Flag off: build WITHOUT the flag and run `E2E_EXPECT=legacy E2E_SCRIPTS=encounter_real.js ...` (alongside the existing scripts, which all pass on that build).
Not testable here: real microphone/Whisper (model download blocked), so dictation text is typed; a real Anthropic scribe; physician-draft persistence (PR 76 unmerged).
Interaction counts (clicks/keys by the physician; dictation excluded; NOT time): routine, nothing flagged = 3 clicks, 0 keys; one flagged item + one typed correction = 5 clicks, 5 keys.

## Persistence (PR 76, not merged)

The planned `GET/PUT /encounters/{id}/physician-draft` contract (`expected_revision`, `source_draft_version`, per-edit `request_id`, review decisions `{item_id, decision, fingerprint}`,
`working_revision` at `/sign`; never auto-merge on 409) belongs behind `lib/encounter/adapter.ts`. It is not called today. Wiring it will also let "Save & exit" be enabled.
