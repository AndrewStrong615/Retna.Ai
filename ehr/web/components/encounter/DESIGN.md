# Encounter workspace: signing readiness and redesign

Companion to `ehr/web/ENCOUNTER_WORKSPACE.md` (kept here so this change stays inside the workspace folders).

**Defect.** The screen could show "Nothing flagged", "Ready to sign" and "Fix before signing: at least one ICD-10 diagnosis is needed to bill" at once, with Review & sign enabled;
the server then refused (422) and the screen still said Ready. Reproduced before the change on a dry AMD visit (the mock parser codes no diagnosis) and on a routine visit after the
physician removed the last ICD code (`before/billing_*` screenshots). Cause: three independent sources (server review items, the scribe's `/process` problems, the sign refusal) each
drove part of the screen, and nothing re-evaluated billing after an edit.

**Fix: one readiness model** (`lib/encounter/readiness.ts`, pure, no imports). Every blocker is a `Req` in one of five groups: `state` (not provider, no draft, draft being made,
newer draft/version, save in flight or failed), `review` (open server review items), `clinical` (no assessment), `billing` (at least one ICD-10; ICD/CPT/modifier formats; <= 4 modifiers,
<= 12 diagnoses: the same rules as backend `scribe.check`, re-run on the live note after every edit) and `server` (problems the server reported). `ready` = no blocker; the action bar,
the review panel title, the sign button and the sign dialog's confirm button all read the same object, so "Ready" and a blocker can no longer be shown together.
- Server problems (review round 2): the side-modifier message ("procedure X needs exactly one of -RT / -LT / -50") marks code X as a lateral procedure for the rest of the visit,
  and EVERY line with that code is then checked live and on its own (`sideReqs`: {RT, LT, 50} ∩ modifiers must have exactly one element, as `scribe.check`); one blocker per invalid
  line ("line 2 of 2 with this code"), so a valid 67028-RT never hides an invalid 67028, reordering changes nothing, and a removed line that comes back is checked again. Any other
  server message keeps blocking until the physician deliberately chooses "check again when I sign" or the server answers again (new draft or new refusal); an unrelated edit never
  clears it (round 1 cleared it on any edit: that was the gap). Server texts a live rule already covers are not shown twice; unknown texts are never dropped.
- Direct fixes, never an automatic code: "Restore H25.13 · today's draft" (a code the draft made from TODAY's dictation and the physician removed), the diagnosis box (below), "Choose the side" (focuses that procedure line's side), "Write the assessment", "Go to first" in the action bar.
- Problem-list diagnoses (review round 2) are history, not today's assessment. The missing-code requirement quotes today's assessment and does NOT offer problem-list codes as the fix:
  they sit behind "Choose from the problem list (n, earlier visits)", unranked (no clinical matching in the browser), each labelled "recorded <date>". Picking one adds nothing; a
  second step says "Add <code> only if today's assessment supports it" with "It applies today: add <code>" or Cancel. The sign summary marks such codes "added by you from the
  problem list". The same two-step picker is used in the codes section.
- The sign dialog shows "Cannot sign yet: <headline>" whenever readiness drops while it is open (its Sign button follows the same `ready`).
- The server stays the final authority: `/sign` re-checks everything; its 409/422 answer becomes a `server` blocker.

**Layout.** One header (identity, age, DOB, reason, allergies, status, timer) with one measurement strip (VA sc/cc, IOP, pupils, dilation; "not recorded" in amber italics, never blank)
and one "Since <date>" change line. Left: patient context as plain sections (hideable). Centre: review items and requirements first, then the exam as one OD | OS table (unexamined
fields hatched and labelled "not examined"; sources behind "Show sources"), then Assessment | Plan, follow-up with "Completed by this visit" next to it, then codes/Rx/orders folded
(opened automatically when billing needs something). Right: dictation (collapses to a 2-line transcript once a draft exists; "Conversation" shown as not available, no fake ambient
capture) and imaging grouped by kind + eye, current study first with "Compare with <date>", earlier ones on a timeline; no automated image reading; every image protection kept.
Removed: the layout bar, duplicate resume/saved lines, the separate sign-rejected banner (now inside the review panel), per-cell source lines. Palette: neutral ink, one teal accent,
OD blue / OS violet, amber = needs attention, red = stop; no gradients; 40 px controls (44 px on touch).

**What the physician needs, up front (2026-12-22, replaces the layout above where they differ).** The middle of the page always holds what is read next: who and why, the
allergies on a line of their own, one card per eye with today's numbers and the change since the last visit, then the last visit, the treatments and the scans; once there is a note it
takes that place, the scans follow it and the last visit moves beside it (below it on an upright tablet). Every fact is on the page once and nothing is behind a drawer. The scans panel keeps
one place in the React tree, so making the note, signing it or turning the tablet never loads it again (one tree for both widths; the dictation card does move, its words are kept). A value is never broken and never touches the next one,
at any size (tested with "20/100 -2"); a follow-up nobody booked says "was due"; numbers are compared only with visits before this one. Gone: the "Conversation · not available" control, the empty "Draft" box, activity lines, version
number, the intake banner (the pill and one line say it). The dark bar is hidden beside the dictation card until there is a note, and the bottom menu has one fixed height (`--navh`).

**The direction (2026-12-22).** One earlier number hid a pressure that went 17, 20, 24. Under each number stands a small line of that eye's last visits (`Trend.tsx`, rules in `lib/encounter/trend.ts`):
the first value named, this visit the large dot, a hairline for a treatment, a gap for a visit without the measurement. Nothing to press, no colour that judges, no line with fewer than three values, and one line of
words under the cards that says how to read it. The same in words for a screen reader and on hover.

**One next step (2026-12-26, "too many buttons").** The page shows the button for the next step and nothing else beside it; everything needed rarely stands behind one small button with three dots (`Menu.tsx`), one
per place: beside the patient's name (full chart, save and leave, cancel this visit, the old screen), in the assistant's line (read aloud, ask by voice, turn off), at the exam (every field, the words it came from).
"Review & sign" is not shown while something is open: "Go to first" stands in its place. "Make the note" is dark only while words wait, and the microphone steps back then. Warnings, differences from the chart, open
questions and Stop are never folded away.

**Measurements** (`e2e/encounter_ux.js`, same synthetic encounter, before = old build, after = this build; automation, NOT physician time):

| | before | after |
|---|---|---|
| Routine visit after dictation | 3 clicks, 0 keys | 3 clicks, 0 keys |
| Discrepancy + correction | 5 clicks, 5 keys | 5 clicks, 5 keys |
| Exam values visible without scrolling, 1920 / 1568 / 1366 / 1194 / 834 / 200% zoom | 4 / 2 / 0 / 0 / 0 / 0 | 8 / 8 / 6 / 8 / 8 / 0 |
| Exam values visible when the draft appears (1568) | 6 | 12 |
| Exam table top (1568) | 876 px | 401 px |
| Page height (1568) | 1716 px | 1259 px |
| Billing defect (both scenarios) | Ready + "Nothing flagged" + sign enabled + 422 | "1 item to resolve: 1 billing requirement", sign disabled, fixes offered |
| Edit to "Saved" / input to frame / failed save to saved | 1292 / 30 / 136 ms | 1291 / 31 / 124 ms |

Assessment moved down (exam first): 586 -> 773 px at 1568. At 200% zoom the exam is still below the fold.

**Backend capabilities that would remove client mirroring** (not built: backend is out of scope here):
1. The physician-draft review (`GET/PUT /encounters/{id}/physician-draft`) should return `scribe.check` problems for the saved content, so billing readiness comes from the server
   instead of rules mirrored in `readiness.ts` (visit code and laterality-by-procedure rules need the coding resource and are only checked at sign).
2. (Built 2026-12-23: `POST /diagnosis-codes`, see "Diagnosis box".)
3. The claim code-set check (`claim_warnings`) exposed before sign.

**Readiness audit (review round 2).** Every path to "Ready to sign" goes through `readinessOf`; tested: refusal then unrelated edit (still blocked: unit + S3), duplicate billing
lines (unit + S6 on the real server), remove/restore diagnoses (unit + S2), unresolved review items (unit + combined), stale revisions and other windows (combined T/U, S8: a newer
version saved while the sign dialog is open is refused, nothing signed), failed autosave and delayed answers (combined: sign blocked while unsaved), sign retries and double clicks
(encounter_real), lost authorization (encounter_real session expiry), server rules the browser cannot know (S6: the first refusal is the server's; the screen then blocks).
Known gap: problems from a refused signature live in the page only; after a reload they are gone until the server refuses again (the server still refuses: nothing is signed).

**Missing assessment (review round 3).** Root cause: `useEncounter` removed the server's required assessment item from `openReview` whenever `assessment_missing` was set, and
suppressed its own `assessmentMissing` whenever a required item existed, so the blocker left BOTH inputs of `readinessOf` (ready = true, 0 blockers, headline "Ready to sign.",
with billing valid so no other blocker hid it). Fix: `reviewInputs()` in `readiness.ts` is the one place that builds those inputs and drops nothing: the server's item stays an open
review item; the browser always looks at the text itself (blank or whitespace-only is missing, whatever the server last said); `readinessOf` adds its own clinical requirement only when
no review item already covers `assessment_text`, so the blocker is counted exactly once. The review row for it has a "Write assessment" button that focuses the field. The blocker
leaves only when the text is filled and the server's current review no longer lists it (until then: "Checking your latest edit"). Tests: unit 3.1-3.14 (12 cases), real stack S9
(real server review, billing valid, whitespace, restore, sign) and S10 (synthetic reviews through the real component: flag without item, flag + item, delayed review, requirement
arriving while the sign dialog is open). The old code fails S9 on the real stack.

**More backend capabilities** (review round 2): (4) the coding set's lateral-procedure list (today the browser learns a code is lateral only from a server message); (5) an
authoritative "does this diagnosis fit today's assessment / encounter" check, if wanted, belongs in the backend's coding review, not in browser text matching; (6) refusal problems
stored with the working draft, so they survive a reload.

**Remaining limits.** No real microphone or ambient capture here; a server refusal about unchanged content needs an explicit "check again"
click; billing rules are mirrored and could drift from `scribe.check` (unit tests pin them); problem-list suggestions may include codes unrelated to today's visit (the physician chooses).
Tests: `e2e/readiness_unit.mjs` (22, `node e2e/readiness_unit.mjs`), `e2e/encounter_readiness_real.js` (27: dry AMD fixed by a problem-list code and by a typed code; removed code restored;
server visit-code refusal re-checked after an edit; server recall refusal re-checked by the button; no assessment), `e2e/encounter_a11y.js` (axe WCAG 2.1 A/AA on 4 states + keyboard walk;
needs axe-core: `AXE_PATH=<path to axe.min.js>`).


# Ambient conversation capture (zero-touch visit), flag `NEXT_PUBLIC_AMBIENT=1`

On top of the workspace (needs `NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1`). Off by default; with the flag on, the screen still falls back to
dictation when the server's `GET /ambient/v1/capabilities` answers 404 or `enabled: false` (today's backend).
Contract: ambient-ehr/1.0 (`ehr/backend/docs/AMBIENT_EHR_API.md`, PR 84) mirrored in `lib/ambient/contract.ts`; the engine draft is
AmbientDraft 1.2 and a draft of another major version is refused, as is any answer for another encounter.

Flow: "Patient agreed · Record" (one click records verbal patient consent; guardian / representative / written / electronic one tap
further) -> the microphone is opened BEFORE a server session is created (denied mic = no session) -> local Whisper
(`lib/ambient/transcriber.ts`, the existing worker) emits ordered, versioned segments: id per utterance, `seq`, `start_ms`, provisional
`final:false` re-transcriptions with rising `revision`, then the same id `final:true` -> single-flight, in-order upload with back-off
(offline: kept and resent; nothing is held in browser storage but the session id) -> a quiet progress line (facts, issues, last
update) -> Stop makes the draft (`finalize`, same path as dictation in `useEncounter.structure`) -> review only what is open -> sign.

Safety rules kept: nothing signs while recording or paused; an identity hold (draft `identity.holds`) shows a red banner at the top
of the note and blocks signing until the physician takes the server action (`identity-resolutions`, attestation box, reason for
"wrong patient"); spoken words never resolve it. A draft made before a transcript or identity change must be made again. Finalize
never replaces edits silently: with physician edits it asks first ("Make a new draft"), and the server keeps typed values. A
discarded or withdrawn session's draft cannot be signed. Durable drafts, revision conflicts and sign locks are the workspace's own.
One window owns the microphone (Web Lock per encounter); other windows follow by BroadcastChannel and server polls.
Every fact in "From the conversation" opens to its quote, speaker and time; blocking discrepancies come first ("Check first");
what others said is listed apart and is not in the note unless the physician says it. `simulated: true` from the server is
always labelled "Simulated test data".

Failures: mic denied / missing, speech model not loaded, network loss (queued, resent), sign-in ended (recording stops, unsent count
said), session expired (retention), interrupted recording after a reload or crash (Resume / Stop / Discard), recording in another
window. Each has a plain message and one way out.

Test mock (`lib/ambient/mock.ts`): only in builds with `NEXT_PUBLIC_AMBIENT_ADAPTER=test-mock`, and refuses to run unless served
from localhost; scripted scenarios (routine / complicated / wrong_patient / conflict) through the REAL `/process`, drafts and `/sign`.
Its finalize sends only the physician's sentences to `/process`, so server-side ambient review items are not exercised by it.

Tests: `e2e/ambient_real.js` (mock service, real stack, 54 checks: routine, complicated, wrong patient right/wrong, conflicting
IOP, failures E1-E5, two windows, iPad, axe on 5 states; metrics in `$E2E_SHOTS/ambient_metrics.json`), `e2e/ambient_http_contract.js`
(the real HTTP adapter: capabilities 404 -> dictation; request bodies of start / identity resolution / finalize checked against
the contract; finalize through the real `/process`). Measured (routine, mock, cloud CPU): 4 clicks = 2 safety (consent, sign
confirmation) + 2 admin (Stop, Review & sign), 0 typed characters, Stop -> ready ~0.35 s, Stop -> signed ~0.55 s of machine time,
interaction latency 16-32 ms. Not measured here: real Whisper on a real microphone (the model host is not reachable from CI), and
speaker separation (Whisper does not diarize: the speaker toggle in HTTP mode is the physician's; the server attributes).

## Diagnosis box, visit code, missed procedure (2026-12-23, `Codes.tsx`, backend `app/diagnosis_search.py`)
A note without a diagnosis used to ask for a code, its description and an eye, all from memory. Now one box holds the matches for today's assessment (the official ICD-10-CM names, eye and
stage included): one press takes a code, another press gives it back. Typing looks for words or the start of a code; a code that is not on the list is typed with its name behind it.
- Nothing is filed without a press. Enter takes a code only when there is no doubt (the code itself, or one row left). No eye said = every eye is offered, none is chosen.
- Rows that are being replaced cannot be pressed, so a press never lands on a row that just moved. The card stays after the first press (ticked, "Done" puts it away): a second diagnosis is one press too.
- The box stands in the card that asks for the diagnosis, so the codes section no longer opens by itself for it (two boxes for one answer). It is in the codes section as well.
- The visit code is a choice; a missed procedure asks for its eye, a missed test for "Add": choosing alone adds nothing, because the arrow keys walk through the list too. Names are the app's own words, never the AMA's. What was not dictated is asked
  about once by the server, and a changed or added code goes to billing review, as before.
- Vision and pressure stand on the eye cards only; in the exam table they appear when the dictation said another number. The grey "Note: vitreous_os: ..." lines are gone: the question above
  quotes the same words. Everything else the server noticed and does not ask about still gets one plain line.
- The second half of a double click is no press, and nothing above the rows appears or goes when a code is taken ("Restore" stands below them): two reviewers filed a second, wrong code that way.
- What a code says and nobody said (macular edema with a vein occlusion, which lid) stands under "More codes", never first as if it had been said.
