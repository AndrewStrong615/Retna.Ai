# Aetheris physician encounter: interactive preview

A standalone, synthetic-data preview of ONE screen: the physician encounter. React 19 + strict TypeScript + Vite,
no dependency on `ehr/web` or `ehr/backend`, no network calls, no microphone, no real signature. It is a design and
interaction prototype. It cannot show clinical accuracy, readiness for patient care or real physician speed.

**Visual reference note:** the "Aetheris ophthalmology encounter workspace.png" mockup was not attached to this
session, so the layout follows the written spec (column widths 26/43/31, frame, strip, footer). Nothing was compared
against the image, and no pixel accuracy is claimed.

## Run it

    cd ehr/prototypes/physician-encounter
    npm ci                 # own lockfile, installs only here
    npm run dev            # http://127.0.0.1:4312 (strict port; fails instead of picking another)
    npm run verify         # typecheck, unit tests, build, browser tests

Scripts: `typecheck`, `test` (vitest, reducer), `build`, `preview` (serves `dist` on 4312), `test:e2e`
(Playwright, starts its own preview server and uses a fresh browser profile per test), `shots` (screenshots).
Browser: if Chromium is not installed, `npx playwright install chromium`, or point at one with `PW_CHROMIUM=/path`.
Screenshots go to `$SHOT_DIR` (default `/tmp/aetheris-encounter-shots`), outside Git.

## Walkthrough

1. **Default view** = the reference moment: dictation finished, draft ready, ONE review item ("Return interval
   unclear", with the dictated words that justify it). Review & sign is blocked and says why, in the footer.
2. **Decide**: Keep 6 months / Use 4 months / Remove follow-up (or edit the field). Footer turns ready; Review & sign
   opens a confirmation; "Simulate signature" gives a read-only record and "Open next patient" (second synthetic patient).
3. **Source**: "Source" beside any entry shows the dictated words, technician, prior note or your edit and the original.
4. **Open chart** (drawer), **Compare with prior** (illustrative imaging, same eye across dates), pressure trend with a data table.
5. **Demo menu** (top bar, kept off the physician screen): Reset to start (then dictate from zero), Load reference
   screen, Switch patient, scenario toggles (missing intake, failed draft, stale revision, no prior imaging, save
   failure, signature rejection, long text) and the interaction counter (excludes this menu).

## Measured routine flow (browser test "routine visit...")

From an empty encounter: 5 clicks (Start, Finish, one review decision, Review & sign, Simulate signature),
0 keystrokes, 0 navigation keys, 1 review decision. Dictation (~19 simulated seconds) and waiting are simulated and
NOT counted as physician time; automation time is not physician time.

Exception flows (same test file, real key events): one corrected finding + the alternative review choice = 5 clicks,
12 typed keys, 1 decision; missing technician intake with two typed IOP values = 5 clicks, 4 typed keys, 1 decision.
These are interaction counts, not measured physician time: no physician used this prototype, and no stopwatch
claim (such as "under 60 seconds") is made or supported by these tests.

## Signing and saving rules (v2)

- A signed record is immutable in the reducer (the single entry point `reducer()` ignores every clinical action once
  `phase === "signed"`, and while a signature request is in flight), and the inputs are disabled in the UI.
- The signed state is written through to storage at once. Reload shows it signed and read-only. Only the demo
  "Reset to start" / "Load reference screen" or a patient switch leaves it.
- Storage keeps the scenario flags, missing-intake state, physician-entered IOP and not-obtained mark, review
  resolutions, per-field source, transcript, imaging view. Reload rebuilds from an EMPTY encounter plus the record,
  never from the reference draft, so missing data is never replaced by default findings.
- A save is reported as saved only after the value is read back from storage. A throwing or lossy store shows
  "Save failed" plus a notice, and signing is blocked.
- A corrupt, foreign or old-version record is rejected as a whole: an empty encounter plus a visible notice.
- Limits: if the browser cannot store the signed record, a reload shows the last stored draft (a notice says so). If
  clearing storage fails on Reset, a reload may bring the old record back (not surfaced yet). Two tabs on the same
  patient share one stored record and are not synchronised.

## Layout

Wide (>= 1280 px): three columns. 900-1279 (iPad landscape): note + dictation/imaging, context in a drawer.
< 900 (portrait, 200% zoom): one reading column, drawers for context and for dictation/imaging. Identity bar and
sticky footer stay on screen.

## Code map

- `src/types.ts` view models. `src/fixtures.ts` synthetic patients, scripts, drafts. `src/adapter.ts` the ONLY
  place that stands in for a backend (supports only the pre-authored scripts; refuses anything else).
- `src/reducer.ts` one pure reducer = single source of truth. Async results carry an epoch + request id, so a late
  result for another patient or older request is ignored. `src/selectors.ts` sign blockers. `src/store.ts` optional
  save/resume (localStorage, namespaced + versioned per patient and encounter; "Reset" removes it).
- `src/components/*` plain React components (EncounterHeader, MeasurementStrip, PatientContext, PressureTrend,
  NoteEditor, ReviewItem, EvidencePanel, DictationControls, ImagingPreview, ChartDrawer, SignBar), `src/ui/*`
  Dialog (focus trap/restore) and icons, `src/tokens.css` design tokens.

## What is simulated

Dictation and transcript, draft generation, source evidence, save, signature, server rejection, stale revision,
imaging (drawn circles, no findings), eligibility of all data. Disabled rail items and search are visibly disabled.

## Known limits (honest list)

- No direct comparison with the reference image (not supplied).
- Contrast was checked by an in-page script on text nodes (flat backgrounds only), not by a full audit tool; no
  screen-reader (NVDA/VoiceOver) run; the `aria-live` announcements are unverified by real assistive tech.
- Touch targets were measured for primary controls only; real iPad touch/Safari was not tested (Chromium only).
- Transcript editing is only supported for the demo script: any other text correctly fails with an actionable error.
- Review rules here are fixture data. Real ones live server-side (see INTEGRATION.md).
