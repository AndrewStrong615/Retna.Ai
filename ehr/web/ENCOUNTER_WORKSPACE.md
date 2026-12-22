# Physician encounter workspace (production integration, step 1)

The merged preview (`ehr/prototypes/physician-encounter/`, PR 74) brought into the real Next.js app, on real data, behind a flag.
The classic visit screen is still the default (see "The switch"). Nothing here decides anything clinical: review items, laterality, coding, alerts and
signing are the server's (`/process`, `/sign`); the browser arranges them.

## Turn it on (and off)

| | |
|---|---|
| Choose | build with `NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1` (this workspace) or `=0` (the classic screen; so is any value but `1`); Next inlines it at build time (`next build` or `next dev`) |
| Default | unset = `DEFAULT` in `lib/encounter/flag.ts`, today `"0"`. `/visit?id=...&view=workspace` does NOT turn it on in a classic build |
| Fall back | with the workspace on, "Use the old visit screen" at the foot of a visit (`&view=classic`) opens the classic screen, and "Use the new visit screen" at its top leads back |
| Route | the same `/visit?id=<encounter>`; auth, roles, sessions and RLS are untouched (same `api()` client, no new endpoints) |

Files: `app/visit/page.tsx` (switch), `app/visit/legacy.tsx` (the old page, moved with `git mv`, unchanged),
`components/encounter/*` (UI + `encounter.css`, all scoped under `.ws`), `lib/encounter/*` (flag, types/helpers, adapter, `useEncounter`).

## The switch (prepared 2026-12-22; made only with andrew's yes)

1. `lib/encounter/flag.ts`: `DEFAULT` `"0"` -> `"1"`. Nothing else in the app changes. To go back: `"0"` again, or build with `NEXT_PUBLIC_ENCOUNTER_WORKSPACE=0`.
2. Say so in the table above, in `CLAUDE.md` and in the comment of `.github/workflows/pages.yml`. No test or workflow changes: every CI build names its screen, and both screens are tested.
3. The classic screen stays one press away for one cycle. Then remove `app/visit/legacy.tsx`, the flag, the CI group "old visit screen" and the classic branches of the scripts that use `e2e/visit.js`.

What the classic screen does that the new one does differently:

| Classic | New |
|---|---|
| Add images on the visit | "Add scans" beside the scans opens the technician's page for this visit in its own tab, at the images. One upload form instead of two; the visit shows the scan when the physician comes back to it |
| Remove or withdraw an image on the visit | on the chart ("Open full chart"); each scan's viewer stays one press away |
| A study whose pictures were all removed | left out, except when its read went out of date: then it is shown with what to do, because the visit cannot be signed before it is closed |
| Preview of the draft while dictating; browser speech in the demo | not carried over |
| Insurance plan and the day it was checked | said only when the last check was not active; "never checked" is not said (the biller holds such a claim) |
| Compare any two images | the same kind of scan and the same eye, from two days |
| Codes, orders and prescriptions always open | in one section that is closed until asked for; the signing window lists every code, order and prescription |
| Code of a problem, source of a medication, the day each was recorded, patient ID, open billing tasks | on the chart (the first two also when the mouse rests on the line) |
| A late image on a signed visit | from the chart |

The same on both: words dictated after the note was made ("Not in this note yet") hold the signature until the note is made again or they are left out, and
leaving the page asks first (`lib/encounter/model.ts` `saidSince`, `e2e/visit_words_real.js`). On the new screen "Add to the note" puts only those words in
(`POST /encounters/{id}/add-words`, `backend/app/additions.py`; `useEncounter.addWords`): corrections and answers stay, what came in is marked "new", and where the words meet something else in the
note both values stand in one question ("Use the new one" / "Keep"). It is offered while dictating too, so a forgotten sentence is two presses: speak, add. Not on the old screen, not in the public
demo and not for a note made from a recorded conversation (`e2e/add_words_real.js`). The new screen says the visit's day when it is not today's.
Leaving asks once, the same question by every way out (`lib/keys.ts`: links, J / K, search, signing out, closing the tab; on an iPad, where Safari never asks by itself, only
for links and shortcuts). A session that ended covers the chart without a question, and the sign-in page says that unsaved words are gone. `useDictation().pending` = words may still
arrive (microphone on, model loading, last words being written down): it holds the signature and "make the note" waits for it; an engine silent for 90 s is given up, and said so.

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

**C. Server working drafts (PR 76, `GET/PUT /encounters/{id}/physician-draft`, `lib/encounter/drafts.ts`):** detected, not assumed. A server without the routes answers a
plain 404; the workspace then runs as before ("Save & exit" disabled with its reason, an "unsaved" line, the browser asks before leaving, confirmations bound to the value on
screen and sent as bare ids). With the routes: the AI draft is saved at once so the server can review it; every edit is autosaved (debounced, one request in flight, a new
`request_id` per edit, the same one only for retrying an attempt whose outcome is unknown); the screen says Saved (with the time) only after a 200 for the newest edit; the
server's own review of the saved note (items with fingerprints and allowed actions, resolved/reopened, open items) is what the review card and the Sign button follow; while the
latest edit is not yet saved and re-reviewed the count says "checking" and signing waits. Review actions come from the server item: confirm as dictated / confirm my correction /
edit / restore the draft value / remove a finding / inspect evidence. A confirmation is `{item_id, fingerprint}` as the server reported it; changing the value reopens the item.
Sign sends `working_revision` and `acknowledgements` (never bare ids); 409 `working_revision_stale`, `revision_conflict`, `source_draft_changed`, `already_signed` and
`request_id_reused`, and 422 `invalid_review_decisions` / `review_required` are handled by code, never by message text. Conflicts never merge: the banner shows both versions of
the differing fields and the physician chooses "Load the saved version" or "Keep mine and save it as the new version". Still waiting for backend: per-value measurement source
and technician name, a pressure/VA series endpoint, recent procedures in the context, MRN, "confirmed absent" vs "not on file" per chart section,.

**D. Only in the synthetic prototype, deliberately NOT ported:** scripted dictation clock, fixtures and fake adapter, localStorage persistence and cross-tab compare-and-set
(no clinical data is stored in the browser), the simulated signature, the demo menu, the illustrative imaging pictures, the interaction counter UI.

**Not carried over from the classic screen (use `&view=classic`):** the provisional background draft while dictating, browser-speech demo mode, the upload form and removing images
on the visit itself (see the table under "The switch"); the Full chart link is kept.

## Safety rules enforced in the code

Late answers for another patient are dropped (instance per encounter id, response id must equal the requested id, image list must belong to the patient);
only the newest structuring request fills the draft; the draft is locked while structuring; one signature request at a time; "Signed" only after the server's 200
(then the record is re-read); a refused or failed sign shows the server's reason and stays unsigned; a stale draft blocks signing until loaded; signed visits render read-only
from the server; no `localStorage`/`sessionStorage`/console output of clinical content. A session that ended is sent to sign-in by the existing `api()` client (unsaved
edits are lost, as on the classic screen: the page asks before any normal navigation).

## Layout (round 2)

Wider centre column (about 52%), larger clinical text, side panels collapsible ("Hide patient context", "Hide dictation & imaging"), "Imaging first" swaps the right column.
Imaging shows thumbnails of the two newest studies by default, each labelled eye, date, study type, This visit / Previous, read status, and says when images are pending or unavailable;
"Compare with prior" opens both images side by side with no automated reading.

## Classic screen and the stricter server (round 3)

`app/visit/legacy.tsx` no longer sends bare ids when the server has the physician-draft routes. Each tick remembers the VALUE it was made about (findings text, medications, orders,
billing, follow-up); a tick whose value changed counts as unticked at once (Review & Sign disables, the physician ticks again). At sign time it saves the working draft (PUT physician-draft, no
decisions) to obtain the server's item ids + fingerprints, sends `working_revision` + `acknowledgements [{item_id, fingerprint}]` for the ticked items only. A `review_required` 422 keeps the
edits, drops the rejected ticks, adds any blocking item the screen did not show (with its own tick box) and says what is still open; revision/stale errors keep the edits too.
**Revision rule (round 4):** the screen keeps the working-draft revision it LOADED (0 when no draft existed) and saves against exactly that; it never fetches "the newest" revision at sign time.
If a colleague's window (or another source) saved meanwhile, or a newer AI draft exists, the server answers `revision_conflict` / `source_draft_changed`: nothing is signed, a panel lists each differing field
(this screen vs saved), and the physician chooses "Load the saved version" (own differing entries are listed, never merged; confirmations survive only where their value is unchanged) or "Keep this screen and replace
the saved version" (a separate click, then a separate sign click). If the first look at the draft failed, a saved version found at sign time is shown as a conflict, not adopted. Server item ids are used as opaque
strings (extra server items carry their own id and category), so two alerts about one medication stay two items. Known limit: a classic save sends no review decisions, so decisions a workspace window saved are not carried over.
Without the routes (404) it falls back to the old bare ids, so it still works against a backend without PR 76. Nothing is ticked or re-signed automatically.

## Round 5: confirmations and revisions on the classic screen

**Confirmation = the server's fingerprint.** With the physician-draft routes the classic screen autosaves its content (debounced, serialized, same request id when an outcome is unknown) and shows the SERVER's review items
(opaque ids, fingerprints, blocking flag). A tick is stored as that fingerprint plus the on-screen value of the item's subject, and counts only while the server still reports the same fingerprint for that id.
Ticking is possible only when the server has reviewed exactly what is on screen ("synced"); until then the boxes are disabled and Review & Sign says it is checking. At sign time the note is saved once more and the server's
CURRENT review is compared with what was confirmed: a changed fingerprint (for example a technician value edited after the confirmation) cancels that confirmation, the item is shown open with its current text, nothing is sent.
A fresh fingerprint is never attached to an old confirmation. The workspace already did this (decisions carry the fingerprint the physician confirmed; the server's resolved/reopened status decides).

**Revisions are never adopted unseen.** After note generation nothing is fetched: the new draft is saved by the normal autosave against the revision this screen already knows; if another window saved meanwhile the server answers a
conflict, the screen keeps its own note, shows the field-by-field differences, and the physician chooses (load the saved version, or explicitly replace it); signing is a separate click and is disabled while a conflict is open.
A saved copy of an OLDER AI draft found at load is shown as a conflict and its revision is not adopted by the classic screen. (The workspace shows such a copy in a banner with its differing fields and then saves the new draft over it; it
is superseded by the new AI draft, and its differences stay listed.) Known limits: a classic save sends no review decisions, so decisions a workspace window saved are not carried over; confirmations of items that merely
re-appear after a conflict are asked for again.

## Round 6: the follow-up choice survives resume; a signature is exactly what was reviewed

- **"Completed by this visit" is part of the working copy.** Both interfaces used the appointment's default (the recall booked for this visit is pre-ticked) on every load and never read the saved
  `fulfilled_recalls`, so unticking, saving and reloading ticked the box again and the signature closed the recall. Now a working copy that is applied (resume, "Load the saved version", workspace
  `loadServerVersion`) also sets the follow-up choice from it. An empty saved list is a decision ("completes none"), not "nothing saved": the default is kept only when no working copy exists, and a
  saved copy of an OLDER AI draft (not applied) changes nothing. The conflict list now also shows a difference in this choice (`diffContent`).
- **Audit of every saved field** (findings, billing, orders, medications, follow_up, fulfilled_recalls): all but the follow-up choice were already laid over the draft on resume; the choice is the only one that was missing.
- **Classic: no edits while a signature is on its way.** `sign()` re-saved `noteRef.current` (which could include an edit made after the click) but sent the note it captured at the click, so a note edited
  while the request waited was signed as it was before the edit while the working copy held the edit. Now (1) the page body is a disabled fieldset while "Signing..." (fields, tick boxes, recall boxes, dictation),
  and (2) if the content at the moment of sending differs from the content at the click, nothing is sent ("changed after you pressed Review & Sign"), the change stays on screen and is autosaved normally.
  The workspace already locked its fields during signing (`editable`); its test only checks it.
- Tests (`encounter_combined.js`, section U; `U_ONLY=2` skips U1/U1b): U1 classic + workspace (pre-ticked, untick -> `[]` stored -> reload still unticked, other interface resumes the same choice, tick B, tick A, conflict
  resolution keeps the saved choice, sign with none ticked leaves both recalls open), U1b (both ticked survive reload and close both recalls on sign), U2 classic with a held physician-draft PUT and with a held `/sign`
  POST (the field cannot be edited; signed Lens OS equals the latest working copy; one note, one claim) and the workspace with a held `/sign`.

## Round 7: the follow-up boxes obey the signing lock (workspace)

- Defect: the workspace passed only `open` and `provider` to `Context`, so "Completed by this visit" stayed clickable while a signature was in flight; the box could show a value the server never received.
- Fix: `Context` takes `editable` (the same state that locks every note field: open, provider, no draft being made, no signature submitting) and disables the boxes; `setFulfil` itself refuses while not editable or while `signing.current` is set (covers the moment between the click and the re-render); `mutate`, `decide` and `undecide` got the same ref guard; `doSign` aborts without sending if the follow-up choice differs from the one at the click. After a failed signature the lock lifts (sign state leaves "submitting") and edits are possible and saved again.
- Audit of controls that change signed content: note fields, medications, orders, billing rows, follow-up text, finding confirmations / undo / remove / restore, the recall boxes, structuring (already blocked while signing) and Save & exit (disabled while submitting). The recall boxes were the only one outside the lock. Classic: its whole body is a disabled fieldset while signing (round 6).
- Test V (`encounter_combined.js`): the real `POST /sign` is held; on desktop, tablet landscape and tablet portrait, with the booked recall ticked and with none ticked, both boxes are disabled, click / check / uncheck / keyboard change nothing, and the displayed choice, the request, the saved working copy and the real recall status agree. Plus a failed (503) signature: the boxes are free again, a new choice is saved and signed.

## Tests

`e2e/encounter_real.js`: workspace on a real Next.js + FastAPI + PostgreSQL stack (works with and without the PR 76 routes; `E2E_DRAFT_API=1` for a backend that has them):
right patient, measurements/missing values, changes since last visit, imaging, dictation states, structuring failure + retry, review warning, newer AI draft, server refusal, double-click sign,
signed read-only + reload, missing intake, late answer after patient switch, **session expiry** (sessions revoked in the database, the old token gets 401 on sign, the screen reaches the
signed-out page whether the background check or the sign attempt notices first, no signed note, no new claim), classic fallback, five layouts.
`e2e/encounter_combined.js` (needs PR 75 + PR 76 backend): routine; uncertainty confirmed item by item with the server reporting nothing open; editing Lens OS to a number nobody dictated opens
a new, resolvable warning; intentional override with explicit confirmation; editing an already-confirmed value reopens it; the server refuses a signature whose value differs from the confirmed
one; autosave without a button + refresh; resume with saved time; a second login saving first (conflict, nothing overwritten, stale sign refused); newer AI draft replacing the one being edited;
delayed save answers; save failure + retry; Save & exit; patient switch with a save in flight; sign failure then success; signed = server refuses further draft writes.
Round 3 additions: the original defect (2+ NS confirmed, edited to 4+ NS) with a SAVED and an UNSAVED draft (confirmation drops at once, new item, explicit confirm, one signed note, one claim);
two items with one corrected (the unrelated confirmation stays); rapid typing (56 keys at 25 ms = 1 save request, "Saved" ~1.2 s after the last key); bare-id `/sign` refused (422, no note/claim);
the same defect on the classic screen. Backend default is now strict (`EHR_LEGACY_UNBOUND_ACK` unset = refuse bare ids).
Round 4: R1-R5 (two classic windows; classic + workspace with a changed warned value; explicit keep-mine; newer AI draft; failed first look) and S1-S2 (two alerts about one medication, workspace and classic;
responses rewritten in the browser because the backend change is not in this tree). `imaging_real.js` 6e: a slow and a failed refresh after saving a read ("Read recorded." only once the page shows the new read/history).
Round 5: T1 (classic and workspace: a confirmed discrepancy, the technician then changes the finding: no signature, item open again, one note + one claim only after a new explicit confirmation), T2 (classic) and T3 (workspace):
a real request is held while another window saves; no overwrite, conflict shown, nothing signed, separate sign after resolution. `T_ONLY=2` skips the T1 loop.
Run: `NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_DRAFT_API=1 E2E_REBUILD=1 E2E_SCRIPTS="encounter_real.js encounter_combined.js" bash e2e/real_stack.sh`.
Classic screen: the same with `NEXT_PUBLIC_ENCOUNTER_WORKSPACE=0`; `encounter_real.js` then only checks that the classic page is what opens. Scripts that drive both screens ask `e2e/visit.js` which one opened; it fails when the build opens the other one than it was asked for.
Not testable here: real microphone/Whisper (model download blocked), a real Anthropic scribe. Interaction counts (clicks/keys by automation; dictation excluded; NOT physician time):
routine, nothing flagged = 3 clicks, 0 keys; one flagged item + one typed correction = 5 clicks, 5 keys.
