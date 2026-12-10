# Aetheris EHR: system audit and master development roadmap

Audit of `ehr/` at commit `f8ae2e9` (default branch `claude/new-session-y2tfsa`, after PR 65), 2026-12-10.
This is the **verified current status**. `PLAN.md` holds the earlier phase plan and capability matrix (history).
Retinal scanner / Aetheris handheld work is out of scope here.

How it was checked: every backend route, migration, module and web page was read; key flows were traced
UI -> API -> logic -> database; the backend suite was run against Postgres 16 (**62 passed, 21 s**). Nothing was run
against a real AI service, real Whisper model, real clearinghouse, real payer or real eRx network: none is connected.
Synthetic data only. Nothing in this repository is HIPAA-compliant or production-ready today.

---

## 1. Executive summary

Aetheris today is a **well-guarded vertical slice** of an ophthalmology EHR, not an EHR. One happy path works end to
end on the real stack with tests: register -> book -> check in (stub eligibility) -> technician VA/IOP -> physician
dictation -> structured draft with evidence and blocking review items -> server-side re-review -> sign -> problems,
medications, tasks, recall, claim -> 837P file -> stub acknowledgement -> stub 835.

What is genuinely strong: tenant isolation (RLS on every table, composite foreign keys, tested per route and per
table), append-only audit with database triggers, signed-visit locks in the database, server-side re-review at
signing (the browser cannot skip a warning), honest labelling of simulated parts, production-mode refusals.

What is weak or missing:
- **The AI is unproven.** The only scribe that has ever produced a draft is a keyword parser. The Claude path is
  unit-tested with fakes only; the in-browser Whisper model has never transcribed real speech in this project. There
  is no accuracy evaluation of either. The under-60-second goal has never been measured on a real or simulated visit.
- **Clinical depth is thin.** Exam fields are free text in one row; no refraction entry for technicians, no IOP
  method/time, no gonioscopy/pachymetry/HPI/ROS, no structured medications (RxNorm) or allergies, no MRN.
- **Several backend features have no screen**: glasses/contact Rx, imaging order and read, prior authorization,
  recall booking, audit review. Dictated orders become tasks, not orders with results, so the order -> result loop
  does not exist.
- **Billing is a demonstration.** Stub clearinghouse, stub 270/271, stub 835, demo code subset; a denied or
  wrong claim **cannot be corrected** (see C-2); no payment ledger, patient balances, statements, fee schedules per
  payer or secondary insurance.
- **Whole areas do not exist**: patient portal, interoperability (FHIR/HL7/C-CDA/DICOM), migration, staff/user
  administration, locations, provider calendars, reminders, deployment, backups, monitoring.
- **CI's browser test runs against the in-browser demo backend (`lib/demo.ts`), not the real API.** The real
  Next.js <-> FastAPI path has no automated end-to-end test, and `demo.ts` re-implements scribe/review/sign logic
  in TypeScript (490 lines), so the public demo can drift from the product.

Four verified defects in shipped flows should be fixed before new features (section 4, C-1 to C-4).

---

## 2. Current architecture (as built)

```
Browser (Next.js 16 PWA, client components)          Redis           Billing worker (python -m app.worker)
  Whisper base.en in a Web Worker (transformers.js)    claims queue -> 837P (x12.py) -> clearinghouse.py (stub:
  token in sessionStorage, 15-min JWT                                   writes outbox/*.837, fake 999/277CA/835)
        | /api/* rewrite (same origin)
FastAPI (ehr/backend/app/main.py, 1,167 lines, all routes + SQL)
  auth.py   argon2 + forced TOTP, HS256 JWT (pending 5 min, access 15 min), no refresh
  db.py     psycopg pool; one transaction per request; set_config(app.clinic_id/user_id, local)
  audit.py  READ rows per returned record; FAILED rows after rollback
  scribe.py mock keyword parser | Claude structured outputs; review() checks evidence/laterality/hedges/IOP
  signing.py server re-review at /sign; provenance + corrections
  deid.py   regex masking before the LLM
  cds.py    4 demo rules (allergy class, beta blocker + asthma/COPD, overdue recall)
  coding.py versioned JSON rule set (demo subset, not authoritative)
  erx.py    NoErx (refuses), FakeNetwork (tests)
        |
Postgres 16: 18 tables, RLS per clinic, audit triggers, signed-visit lock triggers (migrations 001-006)
```

Deployment: none. `docker-compose.yml` runs Postgres + Redis for development only. No Dockerfile for API/web/worker,
no hosting, TLS, secrets manager, backups, log shipping or alerting. GitHub Pages hosts the demo build only.

---

## 3. Feature-by-feature status matrix

Status codes (exact): **1** IMPLEMENTED AND TESTED · **2** IMPLEMENTED BUT INSUFFICIENTLY TESTED · **3** PARTIALLY
IMPLEMENTED · **4** MOCK / DEMO / STUB · **5** NOT IMPLEMENTED · **6** EXTERNALLY BLOCKED.
Paths are under `ehr/`. "API only" = route exists, no web screen calls it.

### A. Patient records

| Feature | St. | Where | Tests | What works / what does not | Next action |
|---|---|---|---|---|---|
| Registration | 1 | `main.py` POST/PATCH `/patients`; `components/PatientPicker.tsx` | test_lifecycle, test_rbac | Create/edit demographics, phone, email, address, emergency contact, one payer + member ID. No MRN, no preferred language, race/ethnicity, guarantor, photo, documents. | Add MRN + USCDI demographics (roadmap 1.2). |
| Identity match / duplicate detection | 3 | `create_patient` | test_lifecycle (409 path) | Exact last name + DOB only; override with `confirm_new`. Misses typos, maiden names, swapped DOB; ignores first name/phone. No merge/unmerge. | Scored matching + merge with audit (1.2). |
| Search | 2 | `list_patients`, Ctrl K | indirect | Last-name prefix, "last, first", exact DOB. No MRN/phone search, no fuzzy. | With 1.2. |
| Insurance / coverage | 3 | `patients.insurance_*` | test_phase4 | One payer ID string per patient. No coverage table, subscriber relationship, secondary/tertiary, effective dates, card images. | Coverage model (3.1). |
| Medical + ocular history | 5 | none | none | No PMH, POH, surgical, family, social history fields at all. | 1.3. |
| Diagnoses / problem list | 2 | `problems` (004), `/patients/{id}/problems`, sign | test_lifecycle | Manual add; signed ICD-10 codes added. No resolve/edit route, no onset, no SNOMED, code optional. | Edit/resolve + history (1.3). |
| Medications | 3 | `medications` (004), add/stop routes, `ChartLists.tsx` | test_lifecycle, test_integrity | Free-text name/eye/sig, start from signed visit, stop. No RxNorm, dose/route/frequency structure, start/stop reason, prescriber, external med history. | 2.1. |
| Allergies | 3 | `allergies` (004) | test_lifecycle | Free-text substance; class matching for 4 drug classes. No NKDA state, no edit/inactivate, no coded allergen. | 2.1. |
| Longitudinal chart | 2 | `GET /patients/{id}`, `app/patient/page.tsx` | test_rbac | Timeline of visits, signed notes, imaging, Rx, claims; role-shaped. No trends (IOP/VA over time), no document view. | IOP/VA trend in 1.5. |
| Reconciliation + provenance | 3 | `source`, `recorded_at` columns; note `provenance` | test_signing | Each list row says who/when; signed findings carry source and corrections. No reconciliation workflow (reviewed-by, date, discrepancies). | 2.1. |

### B. Scheduling and front desk

| Feature | St. | Where | Tests | Works / does not | Next |
|---|---|---|---|---|---|
| Book appointment | 2 | `/appointments`, `app/schedule/page.tsx` | test_phase4, test_lifecycle | Patient + provider + start time + reason. No duration, appointment type, room, location; **double booking not checked**. | 2.2. |
| Provider availability / templates | 5 | none | none | No calendars, blocks, holidays. | 2.2. |
| Cancel / no-show | 2 | `/appointments/{id}/status` | test_phase4 | Sets status. No reason, no fee, no slot release logic. | 2.2. |
| Reschedule | 5 | none | none | Cancel + rebook by hand. | 2.2. |
| Waitlist | 5 | none | none | | 2.2. |
| Reminders (SMS/e-mail) | 5 / 6 | none | none | Needs an SMS/e-mail vendor with a BAA. | 4.x after portal. |
| Check-in | 1 | `/appointments/{id}/check-in` | test_lifecycle | Runs eligibility, opens encounter, makes a task if insurance fails. Encounter date = today even for another day's appointment. | Bind DOS to appointment date (Phase 0 small fix). |
| Eligibility 270/271 | 4 | `x12.build_270`, `StubClearinghouse.eligibility` | test_phase4 (270 segments) | 270 built; answer is made up (active unless member ID missing/starts with X). No 271 parsing. | 6: clearinghouse contract (5.2). |
| Patient flow tracking | 3 | `encounters.status`, `intake_done_at`; worklist | test_lifecycle | queued -> intake done -> signed. No rooms, waiting-time clock, dilation timer, checkout. | 2.2. |
| Recall list + booking | 3 | `/recalls`, `/recalls/{id}/schedule` (API only) | test_phase4 | Created at sign; listed on chart. **No screen to work the recall list**; booking picks the alphabetically first provider if none given. | 2.2. |

### C. Technician workflow

| Feature | St. | Where | Tests | Works / does not | Next |
|---|---|---|---|---|---|
| Intake screen | 2 | `app/intake/page.tsx`, `PUT /findings` | test_phase1, test_lifecycle | VA sc/cc, IOP, pupils, EOM, med/allergy lists. No chief complaint/HPI entry, no history, no visual fields field on screen (API accepts it). | 1.1. |
| Visual acuity | 3 | `va_*` text, pattern `20/x\|CF\|HM\|LP\|NLP` | test_phase1 | Distance sc/cc only. No near, pinhole, method (Snellen/ETDRS), test distance, "20/20-2". | 1.1. |
| IOP | 3 | `iop_od/os` smallint | test_lifecycle | Value only. **No method (Goldmann/iCare/NCT), no time of measurement** (both clinically required, esp. glaucoma). | 1.1. |
| Refraction (auto/manifest) | 5 | none for tech; final glasses Rx API only | test_phase4 (API) | Technicians cannot record refraction. Final Rx has no screen. | 1.1. |
| Pupils / visual fields | 3 | text fields | indirect | Free text. No APD grading, confrontation fields structure. | 1.1. |
| Measurement validation | 3 | pydantic ranges, VA regex | test_integrity | Range checks; conflicting re-entry needs confirm (409). No plausibility (IOP 60 without confirm), no OD/OS swap check. | 1.1. |
| Timestamp + source per measurement | 3 | `updated_at` per row; audit log | indirect | Only per-row update time and the audit trail; no per-value who/when/device. | 1.1 (measurement table). |
| Transfer to physician encounter | 1 | `context()`, `/process` baseline | test_lifecycle | Same encounter row; physician sees values; dictated IOP vs tech IOP flagged. | Keep. |
| Device import (autorefractor, tonometer, OCT) | 5 / 6 | none | none | Needs device interfaces / vendor SDKs. | 4.3. |

### D. Physician workflow and AI

| Feature | St. | Where | Tests | Works / does not | Next |
|---|---|---|---|---|---|
| Prepared encounter context | 2 | `context()` | test_lifecycle | Active lists, last 3 signed visits, recalls, open tasks, eligibility, alerts, each with source/date. Computed when opened, deterministic. No trends, no imaging summary, no outside records. | 1.5. |
| Dictation UI | 2 | `visit/page.tsx`, `useDictation.ts`, `whisper.worker.ts` | e2e on demo only | Mic, waveform, pause, live text, typed fallback. | 1.4. |
| Transcription (Whisper in browser) | 2 | `whisper-base.en` via transformers.js | **none with real audio** | Never run on real speech here (cloud cannot reach huggingface.co). base.en is a small general model: ophthalmic terms ("2+ NS", "C/D 0.4", "trace cell") are a known risk. No word-error-rate measurement. | Eval set + WER (1.4). |
| AI structuring (Claude) | 2 | `scribe._claude`, `PROMPT` | test_ai_modes (fake client) | Schema-validated structured output, named errors, no mock fallback, model/prompt version stored. **Never run against the live API in this project**; no accuracy evaluation. Uses a beta fallback flag that needs re-checking against current API docs. | 1.4. |
| Mock scribe | 4 | `scribe._mock` (+ a TS copy in `demo.ts`) | many | Keyword parser; labelled simulated; refused in production. | Keep for tests/demo only. |
| Missing-info detection | 3 | `scribe.review` | test_signing | Only assessment and plan/follow-up. Not: dilation status for posterior exam, laterality of diagnosis, required elements for the billed visit code. | 1.4. |
| Contradiction detection | 3 | `review`, `signing.review_final` | test_signing, test_integrity | Dictated IOP vs tech IOP; final value vs tech pupils/EOM/fields. Not: VA, finding vs diagnosis (e.g. "lens clear" + cataract code), drug vs problem beyond CDS, negations. | 1.4. |
| OD/OS/OU handling | 1 | `_side`, laterality items, `-RT/-LT/-50` check, eye on dx | test_signing, test_integrity | Quote side vs field; modifier required on lateral procedures; procedure side vs diagnosis eye -> biller review. | Keep; extend to orders. |
| Clinical provenance | 1 | `signing.review_final` provenance + corrections | test_signing | dictation (with quotes) / chart / physician per field. | Keep. |
| Review and correction | 3 | visit page | test_signing, e2e demo | Edit findings, remove items, acknowledge items. **Cannot add a medication, order, procedure or diagnosis by hand** (only by re-dictating). | 1.5. |
| Signing + versions + amendments | 1 | `/sign`, `/amend`, triggers 005-006 | test_signing, test_integrity | Latest draft required; server re-review; DB locks; amendments append-only. Amendment is free text only and does not flow to claim/problems. | Amendment -> corrected claim (3.2). |
| Diagnoses, plan, orders, follow-up | 3 | `/sign` side effects | test_integrity, test_lifecycle | Diagnoses -> problems; meds -> medication list + task; orders -> tasks; follow-up -> recall. **Signing closes every due recall of the patient** (C-1). Orders never become orders/results. | C-1 now; 2.3. |
| Clinical decision support | 4 | `cds.py` 4 rules | test_integrity | Demo rule set, honestly labelled. No licensed drug database. | 6 (2.1 vendor). |
| Telemetry / 60-s metric | 3 | visit page timers, `/reports/metrics` | test_integrity (bounds) | Browser-reported active seconds (client-trusted, excludes dictation and idle). Never measured on a real visit. | 1.6. |

### E. Medication and care management

| Feature | St. | Where | Tests | Works / does not | Next |
|---|---|---|---|---|---|
| Medication reconciliation | 3 | lists + stop | test_lifecycle | Add/stop; no "reviewed" step or discrepancy list. | 2.1. |
| Allergy checking | 4 | `cds.py` | test_integrity | 4 hand-written classes. | 2.1 + vendor. |
| Prescription drafts | 3 | MedDraft from dictation; `/check-meds` | test_integrity | Name/eye/sig text. No quantity, refills, days supply, DAW, pharmacy. | 2.1. |
| E-prescribing | 6 | `erx.NoErx` | test_integrity (FakeNetwork) | Refuses honestly; task "print or call in". Needs Surescripts-certified vendor, identity proofing, EPCS. | 5.2. |
| Glasses / contact Rx | 3 | `/encounters/{id}/prescriptions` (API only) | test_phase4 | Validated sph/cyl/axis/add/BC/dia. **No screen, no print/PDF**, 1-year expiry hard-coded. | 2.1. |
| Procedures / orders | 3 | orders -> tasks | test_integrity | A task with a title. No order entity, status, scheduling, result. | 2.3. |
| Imaging orders | 3 | `/encounters/{id}/imaging` (API only) | test_phase4 | Row per study; **dictated imaging orders do not create these rows**. | 2.3. |
| Referrals | 3 | task to front desk | test_lifecycle | No recipient, letter, status, loop closure. | 2.3. |
| Results tracking | 5 | none | none | No results inbox for the physician; providers receive no tasks at all. | 2.3. |
| Follow-up management | 3 | recalls + tasks | test_phase4 | See C-1. | C-1, 2.2. |
| Prior authorization | 4 | `/patients/{id}/prior-auths` (API only), stub | test_phase4 | Stub approves/denies instantly. No screen, no documents, no status polling. | 3.3, vendor. |

### F. Ophthalmic imaging

| Feature | St. | Where | Tests | Works / does not | Next |
|---|---|---|---|---|---|
| Study association | 3 | `imaging_studies` | test_phase4, test_integrity | Kind (4 types) + eye per encounter. | 4.2. |
| Metadata / report (read) | 3 | `PUT /imaging/{id}` (API only) | test_integrity (never overwritten) | Free-text read; no structured report, no screen. | 4.2. |
| Viewing / storage | 5 | `image_key` never written | none | No files, no object storage, no viewer, no comparison. | 4.2. |
| Access control | 2 | RLS + role checks | test_authz | Same as other clinical rows. | — |
| DICOM | 5 / 6 | none | none | Needs a DICOM store (e.g. Orthanc/DICOMweb) and device modality worklists. | 4.3. |

### G. Billing and revenue cycle (all demonstration unless stated)

| Feature | St. | Where | Tests | Works / does not | Next |
|---|---|---|---|---|---|
| Eligibility and benefits | 4 | see B | | Made-up answers. | 6. |
| Diagnosis / procedure coding | 3 | AI suggestion + `scribe.check`, `claim_warnings` | test_integrity | Format, visit-code list, laterality modifier, 2 NCCI pairs, unknown ICD -> review. No documentation-to-level rules (92004/92014 vs E/M MDM). | 3.2. |
| Authoritative code sets | 6 | `coding_data/demo-2026.json` (14 ICD-10, 19 fees) | test_ai_modes | Demo subset, marked not authoritative, refused in production. Needs CMS NCCI, CDC ICD-10-CM, AMA CPT licence. | 3.2. |
| Payer-specific validation | 5 | none | none | | 3.2. |
| Claim generation (837P) | 2 | `x12.build_837p` | test_phase3, test_integrity | Builds segments. **Never validated against an X12 validator or a clearinghouse**; subscriber always self, POS 11 fixed, no subscriber address (N3/N4), same diagnosis pointers on every line, frequency code always 1. | 3.2. |
| Claim submission | 4 / 6 | worker + `StubClearinghouse` | test_integrity | Writes a file; says accepted. Waystar slot raises. | 5.2. |
| 999 / 277CA | 4 | stub strings | test_integrity | Text fields; nothing parses real acknowledgements. | 3.2 + vendor. |
| Rejections / denials | 3 | tasks, `/resubmit` | test_phase4 | Resubmits the **identical** claim; codes cannot change and a second claim is forbidden (C-2). | C-2. |
| Payment posting (835) | 4 | `/claims/{id}/remit` + stub | test_phase4 | Per-claim button asks the stub; pays 80% minus copay. Real 835s arrive as batch files with line-level CAS adjustments. | 3.3. |
| Fee schedules / patient responsibility | 3 | one fee table; copay from stub 271 | test_phase4 | No per-payer fees, deductibles/coinsurance, contractual adjustments. | 3.3. |
| Patient statements / balances / collections | 5 | none | none | | 3.3. |
| Financial reporting | 5 | `/reports/metrics` counts only | test_integrity | No A/R aging, denial rates, collections. | 3.4. |
| Biller review queue | 2 | `/claims`, approve | test_lifecycle | Approve only; cannot edit (by design) and cannot correct (C-2). | C-2. |

### H. Patient portal

| Feature | St. | Notes |
|---|---|---|
| Accounts, appointments, results/records, visit instructions, messaging, forms/consent, proxy access | 5 | Nothing exists: no patient role, no patient-facing app, no consent records. Messaging/notifications need a vendor with a BAA (6). Roadmap 4.1. |

### I. Practice administration

| Feature | St. | Where | Notes |
|---|---|---|---|
| Staff/provider management | 5 | `seed.py` only | No create/deactivate user, reset password/MFA, NPI entry. API role may only update MFA columns (good), so this needs an admin service path. |
| Roles and permissions | 1 | `require_role`, `CHART_SECTIONS`, RLS | Tested per route x role (test_authz). Fixed 5 roles; no custom roles, no per-patient restriction (VIP/sensitive), no break-glass. |
| Locations, rooms, schedules | 5 | none | Clinic = tenant; no multi-location. |
| Configuration | 3 | env vars; `clinics.auto_submit_clean_claims` | No admin UI; clinic time zone absent (dates use server time zone). |
| Operational dashboards | 3 | `app/reports/page.tsx` | Physician-time medians and claim counts only. |
| Audit review | 3 | `GET /audit` (API only, last N rows) | No UI, no filter by patient/user/date, no accounting-of-disclosures report. |
| Task queues and escalations | 3 | `tasks`, `/tasks` | Per-role queues with detail and resolution. No assignee, SLA, escalation, provider inbox. |
| Reporting | 5 | | No clinical quality measures (MIPS), no exports. |

### J. Interoperability and migration

| Feature | St. | Notes |
|---|---|---|
| FHIR R4 (API or export) | 5 | The old `dashboard/` had a file-only FHIR export; removed with it. |
| HL7 v2 (ADT, ORU, SIU) | 5 | |
| C-CDA | 5 | Also an ONC certification topic if ever pursued. |
| DICOM | 5 | See F. |
| Import / export, migration, mapping, reconciliation | 5 | No importer, no mapping layer, no reconciliation report. Bulk export for a clinic leaving: none. |

### K. Security, reliability, production readiness

| Feature | St. | Where | Tests | Works / does not |
|---|---|---|---|---|
| Tenant isolation | 1 | RLS all tables incl. clinics (006), composite FKs, per-transaction clinic | test_authz, test_rbac, test_integrity | Strongest part of the system. |
| RBAC | 1 | as above | test_authz (route x role table) | Coarse but enforced server-side. |
| Audit trail | 2 | triggers, `audit.read`, FAILED rows | test_phase1, test_integrity | Writes and reads logged; append-only even for owner. Not tamper-evident (no hash chain/off-site copy); READ row per record will grow fast; no retention plan. |
| Authentication | 3 | `auth.py` | test_phase1, test_authz | argon2 + forced TOTP. **No rate limiting or lockout on password or TOTP, TOTP codes reusable within their window, TOTP seeds stored in plain text, no refresh/logout/revocation, no user deactivation** (C-4). 15-minute hard expiry signs physicians out mid-visit. |
| Encryption | 5 / 6 | none in app | none | Relies on a future host (TLS, encrypted disks/KMS). |
| Secrets | 3 | `.env`, `config.py` | test_integrity (weak JWT refused) | Dev DB passwords in migration 001 and compose; no secret manager. |
| Error handling | 2 | named ScribeError, 409 for DB locks, FAILED audit | test_ai_modes, test_integrity | Unique-violation races (two concurrent /process or /sign) surface as 500, not 409. |
| Idempotency / retries | 3 | claim row lock, one claim per encounter | test_integrity | Duplicate sign/claim prevented. **A claim stuck 'pending' (Redis down at sign) is never re-queued** (C-3). Worker calls the clearinghouse inside the DB transaction: a crash after the vendor accepts but before commit re-submits on restart (fine for the stub, not for a real vendor). |
| Background job monitoring | 3 | `system` tasks, prints | test_integrity | No metrics, dead-letter queue or alerting. |
| Backups / DR | 5 | none | | |
| Automated testing | 2 | 62 backend tests; tsc + build; e2e on demo | CI 3 jobs | Good backend coverage of safety rules. **No test of the real web app against the real API**, no web unit tests, no load test in CI, no lint. Required status checks not yet confirmed set. |
| Deployment / monitoring | 5 | none | | No container images, IaC, environments, logging, uptime, on-call. |
| Privacy / compliance processes | 6 | README lists them | | Risk assessment, policies, training, BAAs, breach plan: none exist. |
| Independent security + clinical validation | 6 | none | | Needs an outside penetration test and a clinical safety review/pilot. |

---

## 4. Findings ranked by severity

Verified by reading the code at `f8ae2e9`; file and line references are to that commit.

### CRITICAL (fix before any further feature work)

- **C-1 Signing closes every due recall of the patient.** `main.py` sign: `UPDATE recalls SET status = 'done'
  WHERE patient_id = %s AND status = 'due'`. A cataract visit silently closes a glaucoma or anti-VEGF recall.
  Lost follow-up is a direct patient-harm path. Fix: close only recalls the physician marks as fulfilled (or same
  reason/problem), show the others in context. Small.
- **C-2 A claim can never be corrected.** Codes are fixed by trigger (`claim_content_fixed`, 006) and there may be
  only one claim per encounter (`one_claim_per_encounter`, 004); `/resubmit` re-sends identical content, and an
  amendment does not create a claim. The trigger's own message ("correct them with an amendment and a new claim")
  describes a path that does not exist. A biller with a wrong code can only approve it or leave it. Fix: claim
  versions (replacement claim, frequency code 7 / void 8, link to the original, new codes from an amendment or a
  biller correction with reason and physician attestation where needed). Medium.
- **C-3 Claims can stall silently.** If Redis is down at sign or approve, `worker.enqueue` prints and returns; the
  claim stays 'pending' forever with no task. Fix: a periodic sweeper that re-queues 'pending' claims older than N
  minutes and raises a system task. Small.
- **C-4 Login brute force.** No throttling/lockout on `/auth/login` or `/auth/mfa/verify`; a pending token allows
  unlimited TOTP guesses for 5 minutes and new pending tokens are free once a password is known; accepted TOTP codes
  can be replayed within the window. Fix: per-account and per-IP limits, lockout with admin unlock, used-code
  tracking. Small to medium. (Plain-text TOTP seeds: MAJOR, needs KMS in 5.1.)

### MAJOR

- **M-1 AI accuracy is unmeasured.** No gold dictation set, no word-error rate for Whisper, no field-level precision
  /recall for the scribe, no laterality-error rate. The product's core promise rests on it.
- **M-2 The real web <-> API path has no automated test.** CI e2e runs `lib/demo.ts`; the demo duplicates review,
  recall and coding logic in TypeScript and can diverge (it already re-implements `review`, `recall_due`, the mock
  parser).
- **M-3 Orders are not orders.** Dictated imaging/tests/referrals become free-text tasks; `imaging_studies` rows
  are created only through an API no screen calls; nothing returns a result to the ordering physician.
- **M-4 Backend features with no UI:** glasses/contact Rx, imaging order/read, prior auth, recall worklist, manual
  eligibility re-run, audit review. Users cannot reach them.
- **M-5 Physician cannot add items in review** (medication, order, procedure, diagnosis) without re-dictating, and
  amendments are free text that never reach problems/claims.
- **M-6 Technician data model is too thin for ophthalmology:** no refraction, IOP method/time, near/pinhole VA,
  per-measurement source/time; exam is one row of free text, so trends, quality measures and FHIR mapping are hard.
- **M-7 Session model breaks the 60-second visit:** 15-minute tokens without refresh force a full password + TOTP
  re-login mid-clinic; any unprocessed dictation on screen is lost on redirect.
- **M-8 Worker submits inside the DB transaction** (see K, idempotency). Must become an outbox with an idempotency
  key before any real clearinghouse.
- **M-9 No deployment, backups, monitoring or secrets management** (all of K's production items).
- **M-10 main.py is a 1,167-line module** holding routes, SQL, business rules and side effects (sign alone ~150
  lines doing eight jobs). Every new workflow increases the blast radius; there is no service layer, no typed API
  client for the web (pages use `any`).

### MODERATE

- Dates use the database server's time zone (`current_date`, `starts_at::date`); clinics have no time zone.
- Check-in on another day's appointment creates an encounter dated today.
- No double-booking check; recall booking falls back to the alphabetically first provider.
- Concurrent `/process` or `/sign` on one encounter can hit a unique violation and return 500 (no row lock).
- `recall_due` counts from today, not the date of service; "month" = 30 days.
- 837P gaps (subscriber address, per-line diagnosis pointers, frequency codes, payer IDs = free text).
- Visit-code choice not tied to documented elements (compliance risk once real coding is on).
- Audit: no hash chain or off-site copy; per-record READ volume will need partitioning and retention.
- De-identification is regex-only (relatives' names, rare identifiers slip through): BAA still required (stated).
- Whisper model downloads from a third-party hub at first use; should be self-hosted for a clinic.
- CDS and coding sets are demo data (honestly labelled) and will need licensed sources.

### MINOR

- Hard-coded glasses Rx expiry (1 year); state rules differ.
- `/tasks/{id}/done` resolution optional; no cancel route despite a `cancelled` status.
- Patient search DOB branch relies only on RLS (no explicit clinic filter): correct, inconsistent with the other branch.
- Telemetry is client-reported and can be inflated or deflated by a modified browser.
- No linter/formatter configured for Python or TypeScript.

---

## 5. The physician experience against the under-60-second goal

Intended flow vs today (real app, not demo):

| Step | Today | Interruptions / waste found | What must change |
|---|---|---|---|
| 1 Prepared before opening | Context is assembled on open (deterministic, fast) | Nothing is pre-checked: missing intake, stale eligibility, overdue imaging reads are found by the physician | Pre-visit readiness check and badges on the worklist (1.5) |
| 2 History + tech measurements | Lists, last 3 visits, VA/IOP shown with source | No history, no refraction, no trends, no imaging | 1.1, 1.3, 1.5 |
| 3 Natural dictation | Mic button; Whisper base.en | Accuracy unknown; 80 MB first-load; session can expire mid-dictation | 1.4, M-7 |
| 4 AI draft | "Done: structure note" click, then wait | Extra click; latency of a real model unknown (only mock measured) | Auto-structure on mic stop; measure p50/p95 |
| 5 Flags | Unsupported / laterality / hedge / IOP / assessment | Each flag is a separate click; false positives unmeasured (every un-quoted finding is flagged) | Measure flag precision; group acknowledgements by kind |
| 6 Review + correct | Edit text, remove items | Cannot add a med/order/dx/procedure; glasses Rx and imaging reads live elsewhere (no screen) | 1.5, M-4 |
| 7 Sign | One click, server re-review | 15-min token may force re-login + TOTP | M-7 |
| 8 Downstream | Tasks, recall, problems, claim automatically | Recall bug C-1; orders are tasks only; eRx not live (printing is a manual handoff) | C-1, 2.3, 5.2 |
| 9 Next patient | "Open next patient" button | Works | — |

Minimum physician clicks today for a clean routine visit: open (1), mic start (1), mic stop (1), structure (1), one
per flagged item (n), sign (1), next (1) = **6 + n**. Plus a glasses Rx or imaging read is impossible in the UI. The
60-second figure has never been measured; the metric counts only touch/typing seconds, excluding dictation and idle
time, so a reported "45 s" would not mean 45 s of the physician's attention. Reaching the goal safely needs: a
measured, accurate scribe (fewer false flags), one-screen completion of routine items (Rx, reads, add/remove),
no forced re-logins, auto-structuring, and a timed study on synthetic scripted visits before any clinic.

---

## 6. Mock and simulated functionality (complete list)

| Part | How it is simulated | Label in product | Real replacement needs |
|---|---|---|---|
| Scribe `mock` | keyword parser | "Simulated draft" | Claude with a BAA + an evaluation |
| Browser speech (demo build) | Web Speech API (Chrome sends audio to Google) | demo only | n/a (never with PHI) |
| Public demo backend | `lib/demo.ts` in localStorage, any password/MFA | demo banner | n/a |
| Clearinghouse | `StubClearinghouse` writes `outbox/*.837`, says accepted | "TEST claim" | contract, BAA, payer enrolment, API spec |
| 270/271 | made-up coverage, $40 copay | "stub 271" | same |
| Prior auth | instant approve/deny by drug name | "PA-STUB" | payer portals / vendor |
| 835 remittance | 80% of charges minus copay | "stub 835" | 835 file ingestion |
| eRx | refuses (`NoErx`); `FakeNetwork` in tests | "not sent" | certified eRx vendor, EPCS |
| Coding resources | 14 ICD-10, 19 fees, 2 NCCI pairs | "not authoritative" | CMS NCCI, CDC ICD-10-CM, AMA CPT licence, fee schedules |
| CDS rules | 4 hand-written rules | rules version string | licensed drug-interaction database |
| Seed data | 2 clinics, made-up NPIs/patients | — | — |

## 7. Security and clinical safety gaps (summary)

Security: C-4 (brute force, TOTP replay), plain-text TOTP seeds, no session revocation or user deactivation, no
rate limiting anywhere, dev credentials in migration/compose, no CSP or security headers configured in Next.js, token
in sessionStorage (any XSS reads it), no encryption/KMS, no tamper-evident audit, no penetration test.
Clinical safety: C-1 (lost recalls), unmeasured transcription and structuring accuracy, no negation handling, no
finding-vs-diagnosis contradiction check, orders without results (nothing ensures a test is done and read), demo CDS,
no refraction/IOP method data, no clinical safety case or hazard log, no pilot.

## 8. External integrations needed (each EXTERNALLY BLOCKED until a contract exists)

| Integration | For | Typical options (to evaluate, not chosen) | Blocker |
|---|---|---|---|
| Cloud host + managed Postgres/object storage | everything | AWS/GCP/Azure with BAA | BAA, budget |
| LLM API | scribe | Anthropic (BAA / zero-retention terms) | BAA |
| Clearinghouse | 837/270/271/276/277/835 | Waystar, Availity, Change/Optum | contract, enrolment |
| eRx + EPCS | prescriptions | Surescripts-certified vendor (e.g. DoseSpot) | certification, identity proofing |
| Drug database | allergy/interaction CDS | First Databank, Medi-Span, RxNorm (free, partial) | licence |
| Code sets | coding | AMA CPT (licence), CMS NCCI, CDC ICD-10-CM | AMA licence |
| SMS/e-mail | reminders, portal | Twilio / SendGrid with BAA | BAA |
| DICOM / devices | imaging | Orthanc/DICOMweb, device vendors | device access |
| HIE / FHIR partners | interoperability | Carequality/CommonWell via vendor | agreements |

---

## 9. Master development roadmap

Changed from the proposed order on the evidence above: a **Phase 0** fixes defects in what already ships, and AI
evaluation moves into Phase 1 (the core promise cannot wait for Phase 5). Vendor paperwork (Phase 5.2) has the
longest lead time and should start in parallel as a non-code track.

Complexity: S (days), M (1-2 weeks), L (3-6 weeks), VL (months). Every item: one PR, synthetic data, tests in CI.

### Phase 0: Fix what ships (before new features)

| # | Item | Objective / why | Reuse | Missing work | Acceptance criteria | Tests | Size |
|---|---|---|---|---|---|---|---|
| 0.1 | Recall closure (C-1) | No silently lost follow-up | `recalls`, sign | Close only recalls chosen at sign; list other due recalls in context | Signing a visit leaves unrelated recalls 'due'; closing one is audited | integration test with 2 recalls | S |
| 0.2 | Stalled-claim sweeper (C-3) | No claim stuck forever | worker, system tasks | Re-queue 'pending' > 10 min; task after 3 tries | Redis down at sign -> claim submitted after Redis returns, no manual step | worker test with failing Redis | S |
| 0.3 | Login + MFA throttling (C-4) | Stop guessing | auth.py | per-account/IP limits, lockout, used-TOTP table | 6th wrong TOTP in 5 min locked; replayed code refused | auth tests | S-M |
| 0.4 | Sessions (M-7) | No mid-visit logout | auth.py | refresh token (rotating, revocable), logout, idle timeout policy | 2-hour clinic session with 15-min access tokens and no re-entry of TOTP; revoked refresh refused | auth tests + e2e | M |
| 0.5 | Small correctness | Trust in dates/races | main.py | DOS from appointment; clinic time zone; row lock on /process and /sign (409 not 500); recall from DOS | listed cases tested | unit/integration | S |
| 0.6 | Real-stack e2e (M-2) | Test the product, not the demo | e2e/demo.js | Playwright run against API + Postgres + Next.js in CI; keep the demo run | CI job "EHR real e2e" required; covers the patient day | new job | M |

### Phase 1: Core EHR foundation

| # | Item | Objective / why | Reuse | Missing work | Acceptance | Tests | Size |
|---|---|---|---|---|---|---|---|
| 1.1 | Technician measurements | Ophthalmic-grade data with provenance | intake page, `clinical_findings`, conflict 409 | `measurements` table (kind, eye, value, unit, method, device, taken_at, taken_by); VA near/pinhole/method; IOP method + time; auto/manifest refraction; plausibility checks; UI | Every value on the physician screen shows who/when/how; IOP without method refused | API + UI e2e | L |
| 1.2 | Patient identity | Safe matching | PatientPicker, 409 duplicates | MRN, USCDI demographics, scored duplicate search (name similarity, DOB transpositions, phone), merge/unmerge with audit | Seeded near-duplicates found; merge keeps all history and audit | matching unit tests | M |
| 1.3 | History + problem list | Context the AI and doctor need | lists, ChartLists | PMH/POH/surgical/family/social; problem edit/resolve/history | Problem resolved at a visit shows on next context | integration | M |
| 1.4 | AI evaluation harness (M-1) | Prove the core promise | scribe, review, test_ai_modes | 100+ synthetic scripted ophthalmic dictations with gold notes (incl. negations, hedges, OU, laterality traps) and recorded synthetic audio; WER for Whisper (base vs small vs medical prompt); field precision/recall, laterality errors, flag precision for Claude; run on every prompt/model change | Published report; thresholds agreed (e.g. 0 laterality errors unflagged, flag precision >= 80%); CI blocks a prompt change that regresses | eval script, nightly job | L |
| 1.5 | One-screen review | Finish a routine visit in one place | visit page, signing.py | Add med/order/dx/procedure by hand (same server checks); glasses Rx + imaging read on the visit; IOP/VA trend; auto-structure on mic stop; group acknowledgements; readiness badges on worklist | A scripted routine visit (incl. a glasses Rx) completes without leaving the screen | e2e (real stack) | L |
| 1.6 | 60-second measurement | Make the goal real | telemetry | Timed scripted-visit protocol (synthetic actors), server-side timing of clicks/events, report median and p90 of active + wall time | Report from >= 20 scripted visits; target stated with its definition | e2e timing | M |
| 1.7 | Split main.py (M-10) | Room to grow | existing code | routers per area, service functions for sign side effects, typed OpenAPI client for web | No behaviour change: all tests pass unchanged | existing suite | M |

### Phase 2: Complete patient lifecycle

| # | Item | Objective | Reuse | Missing work | Acceptance | Size |
|---|---|---|---|---|---|---|
| 2.1 | Medications, allergies, Rx | Safe prescribing data | lists, cds, erx adapter | RxNorm codes (free NLM data), structured sig, NKDA, reconciliation step with reviewer/date, Rx print/PDF (glasses + drugs), CDS behind a drug-database interface | Reconciliation recorded per visit; printed Rx carries prescriber/NPI | M-L |
| 2.2 | Scheduling | Run a real day | appointments, recalls | provider templates, appointment types/durations, double-booking guard, reschedule, waitlist, recall worklist screen, patient-flow board (rooms, dilation timer) | Overbooking refused unless allowed; recall list workable end to end | L |
| 2.3 | Orders and results (M-3) | Nothing ordered is forgotten | tasks, imaging_studies | `orders` entity (status ordered -> scheduled -> done -> resulted -> reviewed), dictated orders create it, results inbox for the ordering provider, referral letters + loop closure | Every order reaches 'reviewed' or an escalation task; provider inbox shows unread results | L |
| 2.4 | Amendments that flow | Corrections reach the chart | /amend | structured amendment (fields/codes) feeding problems and claim correction (with 3.2) | Amended diagnosis appears on chart and creates a replacement claim draft | M |

### Phase 3: Practice operations

| # | Item | Objective | Missing work | Acceptance | Size |
|---|---|---|---|---|---|
| 3.1 | Coverage model | Real insurance | coverage table (primary/secondary, subscriber, dates, card images) | 837 subscriber loops built from it | M |
| 3.2 | Claims that can be fixed (C-2) + 837 correctness | Revenue cycle integrity | claim versions (original/replacement/void, frequency codes), biller correction with reason, per-line dx pointers, subscriber address, outbox + idempotency key (M-8), 999/277CA parsers, validation against a public X12 validator | Denied claim corrected and resubmitted as frequency 7 linked to the original; validator passes all fixtures | L |
| 3.3 | Payments and patient balances | Money in | 835 batch ingestion with CAS lines, ledger (charges/payments/adjustments), per-payer fee schedules, patient statements, prior-auth screen | Ledger balances per claim to zero after full remit; statements generated | L |
| 3.4 | Administration and reporting | Run the practice | user/staff management (create, deactivate, reset MFA), locations, clinic settings UI, audit review UI with filters and disclosure report, task assignee/SLA/escalation, A/R aging, denial rates | Admin can onboard and offboard a user without SQL; deactivated user's sessions die | L |

### Phase 4: Healthcare ecosystem

| # | Item | Missing work | Size |
|---|---|---|---|
| 4.1 | Patient portal | patient identity proofing, accounts + proxy, appointments, released results/notes, visit instructions, messages, forms + consent records | VL |
| 4.2 | Imaging | object storage (encrypted), viewer, structured reports, comparison over time | L |
| 4.3 | Interoperability | FHIR R4 read/write (US Core), C-CDA export, HL7 v2 ADT/SIU/ORU, DICOM (DICOMweb + modality worklist), bulk export | VL |
| 4.4 | Migration | importers (CSV/FHIR/C-CDA), mapping layer, reconciliation report, dry-run mode | L |

### Phase 5: Production readiness (5.2 starts now, as paperwork)

| # | Item | Missing work | Size |
|---|---|---|---|
| 5.1 | Platform | containers, IaC, staging/prod, managed Postgres with encryption + PITR, KMS for TOTP seeds and secrets, TLS, CSP/security headers, logs/metrics/alerts, dead-letter queue, restore drills, load test in CI | L-VL |
| 5.2 | Vendors | BAAs (host, LLM, SMS), clearinghouse, eRx + EPCS, drug database, AMA CPT licence | 6 (time, money) |
| 5.3 | Compliance | HIPAA risk assessment, policies, training, breach procedure, audit retention, accessibility audit (WCAG 2.1 AA) | L |
| 5.4 | Independent validation | penetration test; clinical safety case and hazard log; supervised pilot with a clinician on synthetic then de-identified workflows | 6 |

### Dependencies and blockers

0.x before everything. 0.6 before 1.5 (UI changes need real-stack e2e). 1.1 before 1.5 and 4.3 (FHIR needs structured
measurements). 1.4 before any real-PHI pilot and before trusting 1.6. 1.7 before Phase 2's larger features. 2.3 before
4.2 (images attach to orders). 3.1 before 3.2. 3.2 before any real clearinghouse. 5.1 and 5.2 before any real patient.
External blockers: every item in section 8.

### Measurable acceptance criteria for "production candidate" (none met today)

- 0 open CRITICAL/MAJOR findings; outside penetration test with no high findings open.
- Scribe eval: no unflagged laterality error, field-level F1 and flag precision at agreed thresholds, on a fixed set.
- Median physician active time < 60 s and wall time stated, on >= 20 timed scripted routine visits.
- Real-stack e2e covers every role's day; restore from backup tested within an agreed RTO/RPO.
- All simulated parts in section 6 either replaced by contracted services or refused by production mode (already
  enforced for scribe, clearinghouse and coding).

---

## 10. Recommended immediate next task

**Phase 0 as one PR: 0.1 recall closure, 0.2 stalled-claim sweeper, 0.3 login/MFA throttling and TOTP replay, 0.5
small correctness fixes**, each with tests, no new features. All are small, verified defects in shipped flows, and
fixing them first keeps the safety story honest. Then 0.6 (real-stack e2e) and 0.4 (sessions), then C-2 via 3.2's
claim-version part, then 1.4 (AI evaluation).
