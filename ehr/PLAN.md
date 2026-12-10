# Aetheris EHR: capability matrix and build plan

> **History.** This file is the phase plan as written during the build (phase 0 audit and PRs 62-65). The **verified
> current status** and the roadmap from here are in [MASTER_ROADMAP.md](MASTER_ROADMAP.md) (audit of 2026-12-10,
> commit f8ae2e9). Where the two differ, MASTER_ROADMAP.md wins. Corrections found by that audit:
> - "done" below means "works on the happy path with backend tests", not production-ready. Scheduling, technician
>   intake and patient registration are partial (no provider calendars, double-booking check, refraction, IOP
>   method/time, MRN or scored duplicate matching).
> - Signing closes every due recall of the patient, not only the one the visit fulfils (MASTER_ROADMAP C-1).
> - A claim cannot be corrected: codes are fixed and only one claim per encounter is allowed (C-2).
> - A claim left 'pending' when Redis is down is never re-queued (C-3); login and MFA have no throttling (C-4).
> - Glasses/contact Rx, imaging order and read, prior auth, recall booking and audit review exist as API routes only.
> - CI's browser test runs the in-browser demo backend, not the real API. The Claude scribe and Whisper have never
>   run on real input here, and the under-60-second goal has never been measured.

Phase 0 audit of `ehr/` (2026-12-10), against the master brief. Andrew's priority: **complete end-to-end
workflows before feature count**, held to three targets: under 60 s of physician interaction per routine
visit, near-zero duplicate entry, one system for the whole practice. Synthetic data only. Every third-party
integration is an adapter with a test harness, labelled **not live**, until a contract and credentials exist.

Legend: **done** = works end to end with tests; **partial** = backend or UI only, or simplified; **adapter** =
interface + stub + tests, no real network; **missing**.

| Area (brief section) | State after this PR | Notes / what is left |
|---|---|---|
| Tenancy, RLS, audit (16) | done | RLS on every table; write audit by triggers; read audit in API; append-only. Encryption at rest / KMS / backups are deployment work. |
| Auth, MFA, roles (16, 19) | done | argon2 + forced TOTP, 15-min JWT; roles provider, technician, frontdesk, biller, admin. Patient accounts: missing (portal, phase 8). |
| Patient registration + search (B, 6) | done | duplicate check on name + DOB before creating; demographics + contact + insurance. |
| Allergies, medications, problems (6, 7) | done (manual entry + reconciliation) | sources and dates on every row; no external drug database. |
| Scheduling (A, 12) | done | book, list by day, no-show / cancel, check-in. Provider calendars / waitlist: missing. |
| Eligibility 270/271 (A, 13) | adapter | stub payer; runs at check-in; result stored and shown. |
| Technician intake (C) | done | VA sc/cc, IOP, pupils, dilation; conflicting re-entry refused unless confirmed; intake complete flag. Device import: missing. |
| Prepared encounter + context (A, 4A) | done | header: allergies, alerts, tech measurements; context: problems, active meds, last signed visit, open recalls/tasks, eligibility, each with source + date. Deterministic, not AI-written. |
| Voice dictation (4B) | done | big mic, waveform, timer, pause/resume, live text; on-device Whisper (real app) or browser speech (demo only: Chrome sends audio to Google). |
| Clinical structuring (5) | done (mock) / adapter (Claude) | pydantic schema with evidence quote per finding, uncertain items, missing items, contradictions; checked in code (evidence must be in the dictation, laterality of the quote must match the field, dictated IOP vs tech IOP). Unresolved uncertain items block signing. |
| Note versioning + signing (5, 6) | done | AI draft, signed note and amendments stored as append-only versions with the original transcript; signed notes never edited. |
| Orders, Rx drafts, follow-up (8, 10) | partial | orders (imaging/procedures), medication drafts and follow-up come from dictation, are reviewed, and become tasks / recalls / medications at sign. eRx: adapter only (status "not transmitted"). |
| Clinical decision support (11) | partial | allergy vs drug (incl. sulfa class), timolol with asthma/COPD, IOP disagreement, overdue recall; rule table versioned. No maintained knowledge base. |
| Imaging (9) | partial | studies ordered/read per eye; no image storage (S3/DICOM) yet. |
| Coding + NCCI (13) | partial | versioned rule set by date of service (`coding_data/`), deterministic checks (visit code, laterality, NCCI pairs, unknown ICD-10, code without fee); the shipped set is a demo subset marked not authoritative. Payer-specific rules: missing. AI suggests, rules check, physician signs, biller approves flagged claims, submission is a separate status. |
| Claims lifecycle (13) | adapter | sign -> policy: clean claims auto-queued, flagged ones to biller review -> 837P -> stub clearinghouse -> 999 + 277CA tracked -> 835 remit; one claim per encounter (idempotent). |
| Telemetry (24) | partial | per visit, measured in the browser: active input, dictation, review, idle and background seconds; open-to-context, dictation start, first words, stop-to-final-text and structuring latencies; edits and typed entries. Reports: medians. Not yet measured on real visits, so the under-60 s goal is unproven. |
| Signing safety (hardening, 2026-12-10) | done | server-side re-review at Sign (`signing.py`), provenance and corrections stored, DB triggers lock signed visits, draft version required, provisional drafts never stored. |
| CI (hardening) | done | `.github/workflows/ehr-ci.yml`: three jobs (EHR backend on Postgres 16, EHR web build, EHR browser e2e), skipped when `ehr/` is untouched. Required status checks on the default branch (see the PR 65 review). No linter configured yet. |
| PR 65 review (2026-12-10) | done | migration 006 (everything of a signed visit locked, claim codes fixed, failed requests audited, audit rows in own name, clinics RLS, users: MFA columns only), billing worker row lock, code format checks, production second locks; `test_authz.py`, `test_integrity.py`. |
| Patient portal (14) | missing | phase 8. |
| Interoperability: FHIR, HL7, C-CDA, DICOM, migration (15) | missing | phase 8-9. |
| Production hardening (9) | missing | phase 9: hosting, KMS, backups, monitoring, BAAs, policies. |

## Phases (each one PR, merged only after Andrew says so)

1. **This PR: one patient's day, end to end** (brief section 23 scenario 1-24): register/match -> book ->
   check-in with eligibility -> tech intake -> prepared one-screen visit -> dictate -> structured note with
   evidence and uncertainty -> resolve -> sign (versioned) -> tasks, recall, meds -> claim policy -> 837 ->
   acks -> remit -> chart timeline. Backend + web + demo site.
2. Imaging center (object storage, DICOM metadata, comparison) and eRx adapter with test harness.
3. Billing depth: real fee schedules / NCCI files by date of service, rejections and corrections UI, patient
   balances and statements.
4. Patient portal (separate patient role, released results only, secure messages).
5. Interoperability and migration: FHIR R4 import/export, HL7 v2 ADT, patient matching with reconciliation report.
6. Hardening: hosting, KMS, backups, monitoring, load tests, accessibility audit.

Not claimed: this is not ready to replace a clinic's EHR, and not HIPAA-compliant by code alone.
