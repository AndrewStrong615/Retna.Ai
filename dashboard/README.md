# Aetheris clinic dashboard (demo)

A clinic-side web app (PWA) for the Aetheris handheld: today's scan queue, a two-eye review workspace,
a printable signed report with CPT 92229 billing, referrals, billing/HEDIS and the device fleet.

**Demo only.** Every patient, scan, code and signature is mock data; the retinas are drawn in code
(`src/Retina.tsx`), never real photos. Aetheris is not a cleared medical device. Nothing talks to a
scanner yet: answers use the device's own words (clear / refer / unsure / retake, as in `rig/pi_screen.py`).

    cd dashboard
    npm install
    npm run dev       # http://localhost:5173
    npm run check     # self-check of the mock data and rules (Node >= 22.18)
    npm run build     # static files in dist/ (relative paths: serve from any folder, e.g. the Pi)

Stack: React, TypeScript, Tailwind CSS v4, Lucide icons, Vite. PWA = `public/manifest.webmanifest` +
`public/sw.js` (network first, offline fallback). "Download PDF" opens a report preview; its
"Print / Save as PDF" button uses the browser's print dialog (print CSS keeps only the report sheet).

Files: `src/data.ts` (mock data, `overall()` rule, billing rows), `src/App.tsx` (shell and the five pages),
`src/Detail.tsx` (scan workspace, report and referral modals), `src/Retina.tsx` (drawn fundus, image modes,
heat map), `src/ui.tsx` (badge, modal, buttons), `src/Account.tsx` (demo sign-in / sign-up and the Settings page).

Sign-in is a demo: any email and password work, the profile and preferences are kept in this browser's
localStorage only (no server, no password stored). Replace with a real auth backend before any real patient data.

Import (`src/Import.tsx`): "Import photos" on the queue adds a scan from two saved fundus photos (OD, OS), shrunk to
1024 px and kept in localStorage (~5 MB: a handful of scans; "Reset demo" in Settings clears them). The dashboard runs no
AI, so imported eyes stay "Unsure" until a clinician grades them in the workspace, and they are never billed as CPT 92229.
"Many, from your system": a CSV patient list exported from the clinic's own EHR / PACS (name, DOB YYYY-MM-DD, sex, MRN,
right and left photo file names; common column names such as "Patient Name" or "Right Eye" also work) plus the photos;
each row shows Ready or its problem before import (`src/importcsv.ts`, checked by `npm run check`).
Exports: "Export CSV" on the queue and archive (one row per scan), "Download eye images (PNG)" in the workspace
(each eye as shown: image mode, heat map, brightness/contrast), the signed report via Print / Save as PDF, and the Export menu (queue, archive, and "Export this scan" in the workspace) offers CSV, FHIR and PNG: an HL7
FHIR R4 Bundle (Patient, one Observation per eye, DiagnosticReport) most EHRs can take in (`src/fhir.ts`). A file only:
a real link would send it to the EHR's FHIR server with SMART on FHIR sign-in.
Referrals & follow-up: every refer, unsure and ungradable scan stays on the list until the patient is seen by eye care.
Each has a due date (refer and ungradable 30 days, unsure 60; `DUE_DAYS` in data.ts), overdue rows come first, staff log
calls / letters / bookings ("Log contact"), and "Export call list" downloads the overdue patients as CSV.
AI Safety & Quality (`src/Safety.tsx`): clinician-vs-AI agreement from the over-read recorded at sign-off (AI cleared
but clinician did not = review first), a weekly drift alarm per device (last week's refer / unsure / retake share more than
3 standard errors from that device's earlier weeks), unreadable photos by operator and reason with the fix for each
(`RETAKE_FIX`, also shown in the scan workspace), and the same numbers by age group and sex. Weekly and operator numbers are
fixed mock totals; with a backend they would come from real scans.
Round 3 (all mock): change over time (last visit beside today, cyan rings on spots that are new; earlier visits are a
prefix of today's drawn lesions), next-screening forecast from HbA1c / diabetes years / blood pressure (`nextScreen`, a demo
rule, not validated), second opinion (pick a remote eye doctor, a made-up grade comes back), a patient letter in English
and Spanish (`src/Letter.tsx`, add a language = add a block to `TEXT`), Care Gaps page (registry patients with no eye exam
this year, next primary-care visit, CSV), "Text overdue patients" (logs a reminder, sends nothing), revenue strip on
Revenue & HEDIS. Research previews: clinic self-calibration (AdaBN) status per device, other-eye check (one eye clear, the
other refer with very different findings), glaucoma slot (no model yet), and a learning loop on the Safety page (doctor
corrections kept and exported as CSV for offline re-checking).
Live copy: https://andrewstrong615.github.io/Retna.Ai/ (GitHub Pages, published by `.github/workflows/pages.yml`).
