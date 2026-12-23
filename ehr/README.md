# Aetheris EHR (dev scaffold)

Ophthalmology EHR + practice management, replacing `dashboard/`. **Synthetic patients only.**
Built in three phases, all in.

| Phase | What | State |
|---|---|---|
| 1 | Postgres schema, row-level security per clinic, immutable audit log, password + forced TOTP MFA, JWT | done |
| 2 | Visit: Next.js PWA, in-browser Whisper (transformers.js), de-identification, LLM structuring + coding (pydantic), sign | done |
| 3 | Redis billing worker, X12 837P generator, clearinghouse client behind an interface (stub, no real push) | done |
| 4 | One patient's day end to end: front desk (register with duplicate check, book, check in with 270/271), technician intake (conflicting values never overwritten silently), prepared one-screen physician visit (context with sources and dates, allergies, alerts), dictation with waveform, draft with evidence per finding and uncertain / contradicting / unsupported / wrong-eye items that block signing, decision support (allergy incl. sulfa class, timolol + asthma), versioned notes + amendments, tasks, recalls, medications (eRx not live), claim policy (clean claims auto-queued, NCCI to biller review), 999 + 277CA, 835, metrics page | done |

What is still missing, module by module, is in [PLAN.md](PLAN.md) (capability matrix and next phases).
Roles: `frontdesk`, `technician`, `provider`, `biller`, `admin`; each sees only its own areas.

## Run on Windows (PowerShell or Command Prompt)

Needs Docker Desktop (running), Python 3.11+ and Node.js 20+. Three terminals, all from `C:\Users\a1str\Retna.Ai`:

    # terminal 1: database + queue, then the API
    git pull
    cd ehr
    docker compose up -d
    cd backend
    pip install -r requirements.txt
    copy .env.example .env
    python -c "import secrets; print(secrets.token_hex(32))"   # paste this into .env as JWT_SECRET
    python -m app.migrate
    python -m app.seed                                          # demo clinics in America/Chicago (EHR_DEMO_TIME_ZONE changes it)
    uvicorn app.main:app --reload                               # http://localhost:8000/docs

    # terminal 2: billing worker
    cd ehr\backend
    python -m app.worker

    # terminal 3: the website
    cd ehr\web
    npm install
    npm run dev                                                 # open http://localhost:3000

The backend reads `ehr/backend/.env` by itself (`app/__init__.py`), so no shell tricks are needed.
If a step fails: `docker compose up -d` needs Docker Desktop open; `python -m app.migrate` fails with
"connection refused" until the database has started (wait 10 s, run it again); `npm` not found = install Node.js.

Log in as `provider@demo.example` (also `frontdesk@`, `technician@`, `biller@`, `admin@`; second clinic `@other.example`),
password `demo-password-1234`. First login shows a QR code: scan it with an authenticator app. Real staff are added on the
administrator's Staff page instead (one-time code, see "Staff accounts" below).
The website forwards `/api/*` to the backend at `API_URL` (default http://localhost:8000). iPad: use the laptop's IP.

On Mac/Linux the same steps work with `cp` instead of `copy` and `/` instead of `\`.

Dictation needs a microphone. The speech model (Whisper base, English, 77 MB) and its engine are served by the app itself: `npm run build` and
`npm run dev` put them into `web/public/speech/` once (`web/speech_files.mjs`, one fixed version, every file checked), so a clinic's network needs no other
website. Each browser loads them once from there; speech is transcribed on the device with no network round trip.
To avoid even that download, host the model files yourself (transformers.js `env.localModelPath`). Without a microphone,
type the dictation into the same box. The microphone needs https (or localhost).

Modes (`APP_MODE`): `development` (default), `demo`, `test` or `production`. The API refuses to start in production with
the mock scribe, the stub clearinghouse, the demo coding subset, a JWT secret under 32 characters, or without
`AI_PHI_APPROVED=1` (the person deploying confirms the AI vendor arrangement, e.g. a BAA, covers PHI). `GET /status`
says which parts are simulated; the visit screen labels a mock draft "Simulated draft: keyword parser, not AI" and the
Claims page labels every stub claim "TEST claim: not sent to a payer".

Scribe: `SCRIBE_PROVIDER=mock` (default) is an offline keyword parser for demos. `SCRIBE_PROVIDER=anthropic` sends the
de-identified text to Claude (`SCRIBE_MODEL`, default `claude-sonnet-5-5`; needs `ANTHROPIC_API_KEY` or `ant auth login`)
with the blueprint's prompt and a pydantic schema (structured outputs), and opts into Anthropic's server-side refusal
fallback. Timeout `SCRIBE_TIMEOUT_S` (60), 2 SDK retries; every failure (timeout, rate limit, network, credentials,
refusal, reply not matching the schema) is shown to the physician as a named error with the dictation kept on screen,
and never answered with mock output. Each draft stores the model that served it, `scribe.PROMPT_VERSION` and whether it
was simulated. While the physician talks, the screen asks for a provisional draft (`/process?provisional=true`): shown
as "Provisional", never stored, never signable; "Done" makes the stored draft that Sign must name (`draft_version`).
Either way `scribe.check()` re-applies the coding rules in code (laterality modifier on lateral procedures,
valid visit code, NCCI pairs) and `/sign` refuses a claim that fails them.

Coding rules are data: `app/coding_data/demo-2026.json` (`CODING_RESOURCES=demo`) holds the visit codes, lateral
procedures, NCCI pairs, fees and known ICD-10 codes, with a version and the dates of service it covers. It is a small
demo subset, marked not authoritative on every claim; a licensed set (CMS NCCI files, AMA CPT, CDC ICD-10-CM, the
clinic's fees) replaces the file, not the code. A date of service no set covers is refused.
The clinic's own prices are entered under Claims, Prices (`app/charges.py`, migration 041) and win over the set's; a code without a price
holds the claim. An injected drug is a line of its own, from the signed treatment; what the chart does not settle, the biller is asked.

Billing: signing a visit creates the claim ('pending') in the same transaction; the claim row is the worker's job
(transactional outbox, migration 008). After the commit the API nudges the worker through Redis; if Redis is down the
worker still finds the claim when it polls Postgres (`CLAIM_POLL_SECONDS`). Each attempt leases the claim
('submitting'), submits with no transaction open, then records the answer only if it still holds the lease. "Not sent"
failures (`clearinghouse.NotSent`) retry with back-off up to `CLAIM_MAX_ATTEMPTS`; any failure where the clearinghouse
may have received the file, a build error, or a worker that died mid-submission (lease expired) becomes 'error' with a
biller task, never an automatic resend. Every step writes a CLAIM audit row. Run the worker with
`python -m app.worker` (one or more; they never submit a claim twice) with `WORKER_DATABASE_URL` set: it connects as
its own role `ehr_worker` (migration 009), the only role allowed to call `claim_jobs_due()` (which claims are due, in
which clinic: ids only); `ehr_app` cannot. `ehr_worker` has only the column grants the worker uses (no password hashes,
MFA seeds, notes or findings; no DELETE; cannot change claim codes) and reads/changes each claim under that clinic's RLS.
Deploying: migration 009 creates `ehr_worker` with the development password `ehr_worker_dev` (public in this repo).
Before the worker runs anywhere real, set a generated password from your secret manager, as the owner:
`ALTER ROLE ehr_worker PASSWORD '<from the secret store>';`, and give the worker process (only it, never the API) that
URL in `WORKER_DATABASE_URL`. With `APP_MODE=production` the worker refuses to start on `ehr_worker_dev`. Rotate it the
same way. (`ehr_app` and the owner also ship with dev passwords: replace those too.) `app.worker` turns it
into an X12 837P (005010X222A1, test indicator `T`) and hands it to the clearinghouse interface. `CLEARINGHOUSE=stub`
(default) writes `outbox/<claim>.837` and marks it accepted; nothing leaves the machine. A Waystar (or other) client
slots in behind the same `submit()` once there is a contract, BAA, payer enrolment and API credentials; it must then
also read 999/277CA acknowledgements. Signing needs at least one ICD-10 code (an 837 without HI is invalid).
The Claims page (biller/admin/provider) shows each claim's status.

Tests (real Postgres, drops/recreates database `ehr_test`):

    EHR_TEST_ADMIN_URL=postgresql://postgres:postgres@localhost/postgres python -m pytest -q tests

`tests/test_signing.py` (what may be signed), `test_rbac.py` (every role, every tenant, API and database),
`test_ai_modes.py` (AI failures, modes, de-identification, coding), `test_lifecycle.py` (the brief's 24-step day),
`test_authz.py` (every route x every role, other clinics' ids on every route, RLS and grants per table) and
`test_integrity.py` (fields a physician submits at Sign, signed visits frozen in API and database, rollback, pooled
connections, audit of failed requests, the billing pipeline, production refusals) and `test_auth_throttle.py` (sign-in
limits, lockout and expiry, concurrent guesses, no account enumeration, trusted proxies, TOTP replay incl. racing
requests, database failures, no credentials in logs) and `test_sessions.py` (sessions: rotation, reuse, racing
refreshes over HTTP and in the database, logout / logout-all / own-session revocation, idle and absolute expiry,
password / MFA / disabled-account revocation, other users' and clinics' sessions, hidden tables, database failures,
cookie attributes, no tokens stored). Real stack (`e2e/real_stack.sh`): `recalls_real.js`, `auth_real.js` and
`sessions_real.js` (cookie flags, new tab, one refresh per page, two tabs, Sessions page, sign out, idle, sign out
everywhere) and `refresh_real.js` (startup: valid, expired access token, revoked, expired, disabled, role changed, 503 / network /
hung refresh, recovery, nothing rendered before /auth/me; tabs: three tabs refreshing at once with and without Web
Locks, lock exclusivity under load, closed / crashed / suspended holder, replayed token) and `refresh_recovery_real.js`
(a tab suspended past its lease after the server rotated, a delayed or lost answer, a late answer arriving after a
newer rotation (Web Locks and IndexedDB), network failure before the server got the request, old tokens outside the protocol, expired recovery window, disabled / revoked sessions) in a real
browser against `next start` + FastAPI + Postgres. `test_refresh_recovery.py` covers the same protocol over HTTP and
straight at PostgreSQL. `E2E_SCRIPTS="refresh_recovery_real.js" bash e2e/real_stack.sh` runs one script.
Browser end to end on the demo build: `NEXT_PUBLIC_DEMO=1 NEXT_PUBLIC_BASE_PATH=/Retna.Ai npm run build`, serve `out/`
as `/Retna.Ai`, then `node e2e/demo_workspace.js` (needs `playwright`; `e2e/demo.js` drives the old visit screen, so it
needs a build with `NEXT_PUBLIC_ENCOUNTER_WORKSPACE=0`). `.github/workflows/ehr-ci.yml` runs them as three jobs on
every pull request (EHR backend, EHR web build, EHR browser e2e; skipped, which counts as passed, when `ehr/` is
untouched); to block merging on a failure they are required status checks of the default branch (branch protection).
Speed: `python bench.py` (5,000 synthetic patients, 20 visits; medians per step).

## Public demo (GitHub Pages)

https://andrewstrong615.github.io/Retna.Ai/ is a browser-only demo: `NEXT_PUBLIC_DEMO=1` builds ehr/web as a static
site whose API calls go to `lib/demo.ts` (made-up patients in localStorage, the mock scribe, a pretend clearinghouse
that accepts each claim after ~4 s). No server, no database, no real MFA: any password and any 6 digits work.
Deployed by `.github/workflows/pages.yml` on every push to `ehr/web/` on the default branch. To try it locally:
`NEXT_PUBLIC_DEMO=1 npm run build`, then serve `out/`.

## How the safeguards work

- **Tenant isolation**: every table carries `clinic_id`; RLS policy `clinic_id = current_clinic()`. The API
  connects as `ehr_app` (no BYPASSRLS, not the owner) and sets the clinic per transaction from the JWT, so a
  query bug cannot return another clinic's rows. The billing worker uses its own role `ehr_worker` (also RLS-bound). Composite foreign keys stop cross-clinic links.
- **Audit**: writes (CREATE/UPDATE/DELETE) are logged by database triggers, so no code path can skip them;
  reads are logged by `audit.read()` in the same transaction as the query. `audit_logs` has no UPDATE/DELETE
  grant and a trigger that rejects UPDATE, DELETE and TRUNCATE even from the owner.
- **Auth**: argon2id passwords; password alone gives a 5-minute token usable only for MFA; TOTP is forced for
  every account (stricter than providers-only); access tokens last 15 minutes. MFA re-enrolment is refused
  once enabled.
- **Sign-in throttling and code replay** (migration 010, `app/auth.py`): every password or code attempt is first
  reserved in PostgreSQL (`auth_gate`, its own committed transaction, serialized per account and per IP), then checked,
  then finished once (`auth_finish`). Counters are shared by every API instance; no Redis, no process memory. Limits:
  **code**: 5 wrong codes in 5 minutes per account, the 6th attempt is refused (even with the right code) and locks
  MFA for that account for 15 minutes (only a password holder can cause this); **password**: 10 failures in 15
  minutes per email, then a 15-minute lock (unknown emails are counted and answered exactly like real ones);
  **IP**: 30 failures (both steps) in 15 minutes, then a 15-minute block. A success clears that account's counter
  for that step, never an IP's. Locks always expire; an admin can lift a user's locks early (`POST
  /users/{id}/unlock`, own clinic only, audited). Refused attempts answer 429 with the same words for every account
  and a `Retry-After`. An accepted code is stored as its 30-second step in `totp_used` (unique per user and step; the
  code itself is never stored); that step and any earlier one are refused afterwards, so a code works once, even
  for two requests sent at the same instant (one gets 401). Failure behaviour: every database step of both sign-in
  steps (account lookup, reserving the attempt, checking the code + claiming its step, recording success or failure)
  answers 503 "sign-in is unavailable" (`Retry-After: 30`, no SQL or exception text) when the database cannot answer
  (no connection / pool timeout, lock or statement timeout, shutdown, deadlock, read-only failover), and no token is
  issued; a token is issued only after the success has committed. An attempt whose result could not be recorded stays
  'pending' and counts as a failure. Other database errors (a missing grant, a bug) are 500, also without a token. Events for real accounts are `AUTH` rows in `audit_logs` (step, result, reason, IP; written by the
  database functions); unknown emails appear only in `auth_attempts`, as a hash. No password, code or secret is
  logged. The API role has no access to these tables, only to the functions. Retention: `auth_attempts` grows
  with every attempt; purge rows older than e.g. 90 days as the owner (nothing reads them after 15 minutes except
  for investigation).
- **Client address** (`TRUSTED_PROXIES`, default loopback): the per-IP limit uses `X-Forwarded-For` only from a
  trusted proxy, read from the right. Next.js forwards `/api/*` but passes a client's own `X-Forwarded-For` through
  unchanged (it only fills the header in when it is missing; checked on Next 16.5.1), so in production the TLS proxy
  in front of Next.js must set or append the real address (nginx `proxy_set_header X-Forwarded-For
  $proxy_add_x_forwarded_for;`, Caddy and cloud load balancers do it by default). Without one, a client could invent
  addresses to dodge the per-IP limit (the per-account limits still hold). Run uvicorn with `--no-proxy-headers` so
  the app is the only place that reads the header (`e2e/real_stack.sh` does), and list in `TRUSTED_PROXIES` the
  Next.js host and any proxy between it and the API. `APP_MODE=production` refuses to start without
  `TRUSTED_PROXIES` set (`none` trusts no proxy, which counts every request through Next.js as one address: then 30
  failures from anyone block everyone for 15 minutes, so do not use it behind Next.js).
- **Staff accounts** (migration 042, `app/staff.py`, web `/staff`, admin only): add a person, correct name / email / NPI (check digit),
  change a role, reset a sign-in, close or reopen an account, lift a lock. Nobody sets or sees another person's password: adding and
  resetting give a one-time code (12 characters, 60 random bits, HMAC stored, 8 hours, one per person) to hand over in person. On the
  sign-in page ("I have a one-time code") the person chooses a password and scans their own authenticator key; both are saved
  together with the code's use, or nothing is (`/auth/setup`, `/auth/setup/finish`). Until then the account has no password at all, and
  after a reset the old password, phone, sessions, refresh tokens and half-finished sign-ins are dead. Wrong codes count like wrong
  passwords. What gives access (add, reset, role, email, reopen, unlock) needs the administrator's own 6-digit code from the last 15 minutes: 428,
  then `POST /auth/confirm`. Nobody changes their own role or address, closes, resets or unlocks themselves, and changes of one clinic queue
  behind one lock, so an administrator who can sign in is always left. A clinic with a single administrator who loses their phone needs the
  database owner: the page says so and asks for a second one. The first administrator of a new clinic still has to be made in the database.
  Everybody changes their own password on the Sessions page (`/auth/password`; every device is signed out).
- **Sessions** (migration 011, `app/auth.py`, Phase 0.4): the TOTP step starts a server-side session (`auth_sessions`)
  in the same transaction that claims the code. The browser gets a 15-minute access token (in the tab's
  sessionStorage, naming its session) and a refresh token (256 random bits) in an HttpOnly, SameSite=Strict cookie
  sent only to `/api/auth`; the database stores only its sha256. Every authenticated request checks its session in
  PostgreSQL, so logout or revocation takes effect at once. `POST /auth/refresh` rotates the token (row lock + at most
  one unused token per session); a used token presented again ends the session (`refresh_reuse`, AUTH audit row).
  Ends: `POST /auth/logout` (refresh cookie and/or access token, safe to repeat, clears the cookie with the same
  attributes), `POST /auth/logout-all`, `POST /auth/sessions/{id}/revoke` (own sessions only, `GET /auth/sessions`
  lists them), idle (`SESSION_IDLE_MINUTES`, default 30), absolute (`SESSION_ABSOLUTE_HOURS`, default 12; refreshing
  never extends it), and a trigger on a new password hash, a replaced MFA secret or `POST /users/{id}/disabled`
  (admin, own clinic, not oneself). Activity = any authenticated request except the page's own polls (header
  `X-Aetheris-Background: 1`), written at most once per `SESSION_ACTIVITY_WRITE_SECONDS` (60). Refresh and logout also
  need `X-Requested-With: aetheris` (no cross-site form can send it). Database unreachable -> 503, never access.
  Production: cookies are Secure (HTTPS only) and `COOKIE_SECURE=0` is refused; set `REFRESH_COOKIE_PATH` if the API
  is not served under `/api`; access tokens from before this migration are refused (everyone signs in again).
  Migration 012: a role (or clinic) change ends every session of that user (trigger, `role_changed`, audited with
  from/to whoever makes it) and every request's check also compares the token's role with the database's; admins change
  roles only via `POST /users/{id}/role` (own clinic, never their own). The billing worker runs `session_purge()` hourly:
  sessions that ended (or passed their absolute expiry) more than 30 days ago are deleted with their token hashes; their
  AUTH audit rows stay. The web app asks `GET /auth/me` on every page load before showing anything, and tabs take turns
  rotating the cookie (`lib/tablock.ts`: Web Locks, else an atomic IndexedDB lease).
  Migration 013 (interrupted rotations): a lease alone cannot make rotation safe (a tab can be suspended, or an answer
  lost, AFTER the server rotated), so the server recognises a retry of its own rotation. The web app names each refresh
  operation with a random id (`X-Aetheris-Refresh-Op`, kept in localStorage until a 200 or 401; worthless without the
  HttpOnly cookie) and the new token is HMAC(server key, old token, op id) instead of random. The same old cookie with
  the same op id, within `REFRESH_RECOVERY_SECONDS` (default 120, 0 = off) of the rotation, while the new token is
  still unused and the session still usable, gets that SAME new token again (`refresh_recovered` audit row; nothing
  rotated twice). Any other use of an old token (no op id, another op id, after the new token was used, after the
  window) is reuse and ends the session as before. A thief holding the old cookie AND the op id within the window gets
  the same token as the user, so whichever of them uses it second still ends the session.
  Late answers: each token has its own cookie name (`aetheris_refresh_<16 hex>`, derived from the token), so the answer
  of an old rotation that arrives after another tab already rotated again adds a second cookie instead of overwriting
  the newer one. The refresh then carries both; the server uses the live (unused) one and leaves used tokens of the SAME
  session that came with it alone (older links of the chain the live token proves). A used token of ANOTHER session is
  never covered: that session ends as reuse, and the live session carries on. Every answer that sets a token deletes the
  refresh cookies its request carried; logout, sign-out everywhere and refused refreshes delete all of them. A used
  token presented without the live one is still reuse. At most 8 refresh cookies per request are read.
- **Nothing left behind** (`app/logsafe.py`, `web/lib/cover.ts`): patients are searched with `POST /patients/search`, because
  every server on the way writes the address of a request into its log. The API's access log drops everything after "?" and the
  token of an image link; in production an unexpected error is logged with its type, database code and code location, never
  its text (it can quote a value). Every answer says `Cache-Control: private, no-store`: without it a browser writes charts into
  its cache folder, where they stay after sign-out. A page the browser puts back from memory (Back button) stays covered
  until the server says the same person is still signed in; what they had typed is still there then.
  `e2e/privacy_real.js` signs in, opens a chart, signs out, presses Back, and searches the browser's files for the name.
  Not covered: a page printed or saved by hand, screenshots, and the TLS proxy's own log settings, and Next.js printing the
  address of a request it could not pass on (both can see an image link: signed, bound to the session, about 2 minutes, no name in it).
- **De-identification** (`deid.py`): before the scribe call, the patient's own name and DOB are masked, plus dates,
  phones, e-mails, SSNs, long ID numbers, street addresses, URLs and ages 90+. The review screen shows exactly what was
  sent. Pattern masking can miss things (a relative's name), so the LLM vendor still needs a BAA.
- **Transactions**: each request commits before its response is sent; any error rolls back its data. The reads it made
  and a `FAILED` row (route, ids, status, AI error kind; no PHI) are then written in their own transaction, so a failed
  request still leaves a trace. The API role may only write audit rows in its own name.
  An admin sees on the chart who opened it, had it on a screen that loaded it by itself, saw the name on a list or changed something, per day (`GET /patients/{id}/access`).
  A screen left open is logged once per half hour unless what it shows changed, not at every 20-second refresh; what a person asks for is always logged.
- **Signing** (`signing.py`): the server re-derives every review item from the draft it stored and the original
  dictation, and compares the physician's final note with it. Only acknowledgements of items that are really open
  count; editing a flagged field does not clear it; clearing a finding drops only that finding's own items; a final
  value that differs from the technician's is a contradiction; an assessment is required. The signed note stores each
  finding's source (dictation with its quote, chart, or physician) and every correction. In the database (triggers, migrations 005-006),
  nothing of a signed visit changes: findings, glasses/contact Rx, imaging studies and their reads (no insert, update
  or delete; two exceptions: the first read of images nobody had read, migration 025, and an image filed in error may be
  withdrawn, migration 029), the encounter row (only signed -> billed), and its notes (only amendments). A claim's codes and charges
  are fixed when it is created. A physician's code changes from the reviewed draft, malformed codes and an eye
  procedure without a diagnosis for that eye go to the biller (or are refused); unknown fields are refused.
- **Billing worker**: the claim row is locked while it is submitted, so a job queued twice is sent once; only a
  rejection or an error makes a biller task ('submitted' is not a rejection); an error is never retried by itself (the
  clearinghouse may have the file): the biller resubmits it.
- **What patients owe** (`app/payments.py`, migration 023): the payer's answer leaves a share to the patient. The front desk and
  billers see it on the schedule, in the chart ("Account") and under "Balances" (oldest first), and record what the patient
  paid by card, cash or check. The EHR only records it: no card is charged. A payment is never edited: a mistake is voided
  with a reason and both rows stay; a refund needs a reason and cannot exceed what came in; saving twice records it once. A
  copay taken before the payer answers shows as "paid ahead" and counts when it does. If a claim is corrected, the first
  claim's share stands until the payer pays the new one, and stays if the new one is denied: if the payer also took its first
  payment back, the biller has to sort that out by hand. Not built: statements to patients, payment
  plans, receipts.
- **Write-offs and self-pay** (migration 037; rules on the Balances page, changed by an admin): a biller may write off what a
  patient owes, with a reason, up to `clinics.writeoff_limit` ($50 by default) per patient in 365 days, an admin above that; never
  more than is owed now, never automatically. It is a row of `patient_payments` with method `writeoff`, so it never counts as
  money received and cannot be refunded; it belongs to one visit's charge and ends when a corrected claim replaces that charge or an insurer answers it. A visit signed without an insurer on the chart waits in review and is not sent; the
  biller adds the insurance or bills the patient (`POST /claims/{id}/bill-patient`): the clinic's fees less
  `clinics.self_pay_discount` (0% by default). Never for a visit an insurer has decided or is deciding (contracts decide what may be
  charged after a denial). Insurance found later: correct the claim, and the patient's charge ends. Not built: good-faith
  estimates before the visit (US law asks for them for self-pay patients), NDC numbers of drugs, payer-specific drug rules.
- **Claim corrections** (`app/claims.py`, migration 017): a claim in review, rejected, failed, denied or paid is corrected on
  the Claims page ("Correct"). The correction is a new claim row with a reason; the old row (codes, denial, payment) is
  frozen and stays in "History", and the signed note does not change. The new claim always waits for approval. If the
  payer already processed the old one, the 837 says so (CLM05-3 = 7 + the payer's claim number in REF*F8); if the payer
  never took it, it goes out as an original. A code, or the eye of a code, that the physician never signed cannot be
  approved until the physician confirms it: they get a task, and "yes" adds an amendment to the note, "no" goes back
  to the biller as a task. A yes covers that whole claim and replaces the earlier set ("right eye" does not also
  leave the left eye billable). "Resend" repeats an unchanged claim and
  exists only for rejected or failed ones. An approved prior authorization for the code and eye is sent as REF*G1.
  Every unpaid claim stays on the Claims page however old it is. One the payer has not answered 30 days after it was sent
  appears under "No answer" (migration 020): the biller asks the payer, then notes the answer and a day to ask again, or
  replaces the claim; when and how it was first sent stays on file. The 30 days are a fixed rule, not per payer.
  A late answer to a claim that was already replaced is posted from the claim's history; the biller gets a task, and a
  replacement that was not sent yet must then be corrected so that it names the payer's number.
  A claim that will not be paid (denial accepted, or the correction is no longer needed) is closed with a reason
  (`POST /claims/{id}/close`): off the work lists, history kept, and correcting it bills it again.
  Each service line points at the diagnoses of its own eye (the code's official name decides which eye, not the pick).
  A paid claim that should never have been billed is taken back (`POST /claims/{id}/void`, migration 027): the 837 says CLM05-3 = 8
  with the payer's number. The earlier payment stands until the payer answers; then the patient owes nothing for the visit, the
  biller is told if the patient has paid too much, and billing the visit again starts a new original claim. If the payer had
  paid the visit twice, the other payment still stands and is taken back on its own.
  Each claim remembers the insurer and member ID it was sent to (migration 028). A correction, resend or take-back stays with that
  insurer; if the chart names another one by then, the biller must say which one covered the visit, and the other insurer gets a new
  original claim, refused while the first one's payment stands and asked about while it is undecided. A claim not sent yet follows the
  chart. Known limit: claims sent before 028 do not know their insurer, so a correction still follows the chart (with a warning).
  Not built: a second insurance (secondary claims), billing the patient for a closed claim, appeals, payer-specific correction rules (Medicare Part B, for one, does not
  take frequency 7), adjustments between an old payment and its replacement. A signed claim whose diagnostic test
  lacks its eye (RT/LT) must be given one when it is corrected: the correction checks every line as a procedure.
- **Roles**: `/tasks` shows the caller's own queue (only an admin may ask for another role's). Billers and the front
  desk get a chart with their sections only (no notes, problems, imaging); billers cannot open encounters or the
  schedule. SIGN, AMEND, APPROVE and admin reads of the audit trail and reports are audit events with non-PHI metadata.
- **Nothing disappears**: failures become tasks with an owner role, an explanation and a resolution note: insurance not
  verified (front desk), claim rejected or denied (biller), overridden allergy alert (clinical staff), prescription not
  sent (technician), no follow-up in the plan (front desk), failed billing job (admin, `system`).
- **Tasks end with an answer**: closing one says what was done; "waiting" keeps it open with a note and a day to look
  again; an order, referral or prescription that was not done goes back to the physicians. A referral ends
  when its report is back (not when it was sent), and a physician then gets the task to read it. Something urgent can
  wait at most 7 days at a time, and the physicians are told (only the latest hold stays in their queue); so are they when an
  order, referral, prescription or clinical question is put off again after 90 days.
- **Next-day returns**: "return tomorrow" or "RTC 24 hours" is a follow-up due that day, beside a later return in the same plan.
- **Urgent orders first**: an order or referral the physician's own words want within 3 days (today, urgent, as soon as
  possible, tomorrow, "within 48 hours") is marked urgent and stays first in the queue until it is closed; one that could
  not be done stays urgent for the physicians. Pattern matching (`order_due`): silence is not proof.
- **Silence is news too**: an order, referral, prescription or allergy question the staff still have open past its time is on every physician's
  Tasks page (`GET /tasks/overlooked`, derived): an urgent one the day after it was wanted, a prescription after 2 days, others after 14, or
  when their own words say ("within 1 week", "in 6 months" plus 2 weeks). It leaves when the staff close it or choose a new day. A return visit a signed plan ordered that is still
  not booked is there too, once a quarter of the interval has passed after the due date (30 days at most; "return tomorrow": the day after, as urgent). One booked later than that is booked, and the
  physicians get a task with the day (the front desk is told before saving). The limits are guesses.
- **Images to read**: a study filed outside a visit (a scan taken after signing, an outside photo) is on every physician's
  Tasks page, oldest first, until a read is recorded (`GET /imaging/unread`). A referral's report is filed the same way: the front desk adds the PDF
  or photos of its pages when closing the referral (`POST /tasks/{id}/report`), and it stays on that list until it is read. A technician closes an order
  (blood test, MRI) the same way; without a file the physicians get the task "Read the result", unless the technician says there is nothing left to read. The file's
  patient name is not checked by the system. If its last page is removed from the chart, the referral opens again.
- **Speech**: the real app transcribes on the device (Whisper in the browser, with the model served by this app). The public demo is built without the model files and takes them from their public home.
  The browser's own speech recognition (Chrome sends audio to Google) is used only in the demo build, never with PHI.

## Imaging Center (Phase 2A, migration 014)

Studies belong to a patient and, optionally, to one of that patient's visits (the database refuses a visit of another
patient). Each holds image files (DICOM, JPEG, PNG) kept in object storage; the database keeps who/when/what, a checksum,
whitelisted metadata and the status (uploading -> stored | failed; stored -> replaced | deleted). Screens: the chart's
Imaging card, the visit screen (this visit's studies first, then prior ones), `/imaging?id=<study>` (viewer), and a
side-by-side review of any images of one patient (oldest first, each labelled with its own eye and date; no automated
comparison or interpretation exists). Roles: provider/technician upload, provider/technician/admin view, provider/admin
remove (with a reason; the row stays, the file deletion is queued and confirmed, see below). Front desk and billers see
no imaging.

| Setting | Meaning |
|---|---|
| `IMAGING_STORAGE` | `local` (default; a folder, development and tests only, shown on screen as "not for real patients"; production refuses to start with it) or `s3` |
| `IMAGING_LOCAL_DIR` | folder for `local` (default `backend/imaging-dev-store/`, git-ignored) |
| `IMAGING_S3_BUCKET`, `IMAGING_S3_PREFIX`, `IMAGING_S3_REGION`, `IMAGING_S3_ENDPOINT` | the bucket; an endpoint for S3-compatible stores (MinIO etc.). Credentials: the standard AWS chain (env, profile, instance role), never in code |
| `IMAGING_S3_SSE`, `IMAGING_S3_KMS_KEY_ID` | `aws:kms` (default) or `AES256`; `none` is refused in production |
| `IMAGING_MAX_BYTES` (64 MiB), `IMAGING_LINK_SECONDS` (120), `IMAGING_STALE_MINUTES` (15) | upload size limit; signed image link lifetime; an upload still "uploading" after this long is marked failed and its object queued for deletion |
| `IMAGING_CLEANUP_BACKOFF_SECONDS` (30), `IMAGING_CLEANUP_MAX_BACKOFF_SECONDS` (3600), `IMAGING_CLEANUP_ALERT_AFTER` (3) | storage deletion retries: first wait, longest wait, failed attempts before an admin task |

Safety rules (code + database): the patient always comes from the study row, never from the client; a file's eye is the
file's own DICOM laterality when it states one, and the uploader may not override it; a photo must have its eye stated
(OD, OS, OU, or explicitly unknown / not applicable, no default); an image must fit its study's eye; Study / Series /
SOP Instance UIDs and accession numbers are unique per clinic, so a DICOM study can never be filed under two patients;
a DICOM file's patient identity is compared with the chart (below); nothing is added to, removed from or replaced in a
signed visit's study; an upload never marks a study as read.

Patient identity in DICOM files (`app/dicom.py identity()`): the structured Patient Name is parsed into its components
(family^given^middle^prefix^suffix) for each representation (alphabetic, ideographic, phonetic); "Family, Given" is read
as two components. Comparison is Unicode-aware: NFKC + case folding, keeping every letter, combining mark (e.g.
Devanagari vowel signs: सीता and सती differ) and digit; only spaces and punctuation are ignored. Each representation is
judged as a whole (family AND given in the same one), and only representations in the chart's script are compared.
Per field: agree; conflict; uncertain (same letters apart from accents in Latin script, e.g. Muller / Müller, or a given
name with extra words, e.g. "Ada Marie" vs "Ada"); missing. `match` = family, given (in one representation) and birth
date all agree; `mismatch` = any field conflicts or is uncertain, or the names agree only across different
representations: refused with the field names, and stored only with a confirmation (`mismatch_confirmed`); `incomplete`
= no disagreement but a field missing or unreadable (stored, shown as "partly checked"); `not_in_file`. Only field
names are stored (`identity_detail`), never the values. DICOM Patient ID is not used: there is no documented mapping
from a device's IDs to this EHR's patients.
Confirming a mismatch: the 409 carries a server-signed confirmation token bound to the file's SHA-256, the patient, the
study, the user and session, and the exact findings (15 minutes). The client sends it back as `X-Identity-Confirmation`
with a reason in `X-Identity-Confirmation-Reason` (percent-encoded, 5-500 characters; a header, so it stays out of URL
logs). Any other file, study, user or finding is refused. Who confirmed, when and why is stored in
`identity_detail.confirmation` and in an audit row (`identity_confirmed`, reason, checksum, findings). The browser
clears the warning and the reason whenever the file, study, eye or form changes.

Replacements: an image has at most one successor (unique index `imaging_instances_one_successor`; a second concurrent
replacement is refused with 409). The successor becomes 'stored' only in the transaction that turns the original from
'stored' to 'replaced'; if the original was removed or replaced meanwhile, the new file is marked failed, its objects
are queued for deletion, the API answers 409 saying so, and no "replaced by" audit row is written (the database also
refuses to store a replacement whose original is not 'replaced').

An image filed in error and found after signing (migration 029): a provider withdraws it (`POST /imaging/instances/{id}/remove`,
reason required). `withdrawn` is final: no link serves it, the file is kept (the signed note may rest on it), the signed note
does not change, and a provider task asks to check the note. A read made on it goes out of date and the study returns to the
list of images to read: the images left are read again, or the study is closed without a read. Once a
study's last image, or the last image of its scan, is removed or withdrawn, the study no longer holds its DICOM and accession numbers (`released`, migration
030), so the same file can be uploaded to the right patient, with the usual name and birth date check.

Reads (interpretations) and changing images: every read is kept in `imaging_reads` (append-only, with the ids of the
images stored when it was recorded). When a study's images change after its read (an image stored, replaced or
removed), the database marks the read out of date (`read_outdated_at`, `read_outdated_reason`), opens a provider task
"Imaging changed after it was read: re-review", and refuses to sign the visit until the provider records a new read
(`PUT /imaging/{study_id}`, also on the viewer page). A current read can never be overwritten; the out-of-date one stays in
the history. The API shows `read_status` none / current / outdated and the history (`reads`); a signed visit's images
and reads cannot change. Images nobody read before signing go on the physicians' "Images to read" list; their one late read is marked
"after signing" everywhere and does not touch the signed note (migration 025).

Image-set revisions (PR 72 review 3): every change to a study's stored images bumps `image_revision` and is listed in
`imaging_revisions` (what changed, which image, when). A read is saved only against the revision the viewer showed
(`{"interpretation": ..., "image_revision": n}`): the study row is locked and the revision compared in the same
transaction (image changes lock the same row), so a read can never be recorded against images the provider did not
see; a stale save gets 409 `images_changed` listing the changes, and the viewer keeps the typed text, refreshes the
images and requires "I have reviewed the images as they are now" before saving again. Each review is its own event in
`imaging_reads` (one per image revision, with reviewer, time and image ids), so the same words may be recorded again
for a new image set. When every image of a read study is removed, the provider closes it without a read
(`POST /imaging/{study_id}/resolve-no-images`, reason 5-500 characters, provider only, audited): `read_status`
`resolved_no_images`, the earlier read and the removal reasons stay, no read is made up, and only then can the visit
sign. A study read at the device with nothing ever uploaded (revision 0) can still be read as before.

Required imaging text is never blank (PR 72 final round): a read, a no-image resolution reason (5+ characters), a
removal reason (3+) and an identity-confirmation reason (5+) are trimmed at both ends (every Unicode whitespace
character plus zero-width space, word joiner and byte-order mark: `app/textcheck.py`) before their length is checked,
and the trimmed text is stored; inner line breaks and spacing are kept. The database refuses blank or untrimmed text
written directly (`imaging_text_ok`, same character list); reads recorded before migration 014 are kept as written.

Signing and images: a visit is signed with exactly the images stored at that moment. Signing is refused while an image
of the visit is still uploading ("wait until it is stored, then sign"); once signed, nothing can be added, finish
uploading, be replaced or removed. The database enforces it race-free (the image trigger locks the encounter row FOR
SHARE, signing updates it, `encounter_sign_waits_for_images` checks for pending uploads). An upload that dies leaves an
'uploading' row that blocks signing until it is marked failed (`IMAGING_STALE_MINUTES`).

Removing an image is two facts, reported separately. (1) Removal from the record: the row becomes 'deleted' (who, when,
why kept) and links stop serving it at once. (2) Deletion from storage: the same transaction writes one job per object
to `imaging_object_cleanup` (a durable outbox); the API tries them right after committing and answers
`file_deletion: done` only when the store confirmed every delete, else `pending`. The worker (`python -m app.worker`)
retries pending jobs with back-off until they succeed (deletes are idempotent, so a repeat is harmless); after
`IMAGING_CLEANUP_ALERT_AFTER` failures an admin task is opened, and admins see the queue (`GET /imaging/storage/cleanup`,
kinds of error only, no keys) and can retry now (`POST /imaging/storage/cleanup/retry`). Failed uploads' partial
objects go through the same queue. With a versioned S3 bucket a delete only adds a delete marker: use an unversioned
bucket or a lifecycle rule that expires noncurrent versions. Images are never given a public or
presigned URL: the API issues signed links (one image, one part, this session, ~2 minutes), and the content route
re-checks the session, the clinic (RLS) and the image's status on every use and audits it.

DICOM, what is and is not done: Part 10 files are parsed with pydicom; kept are the Study / Series / SOP Instance UIDs,
SOP Class, modality (OP, OPT, OPV, OPM, XC, OT, SC; others such as CT or MR are refused), image and series laterality,
dates, body part, device, series number/description, size and frames; missing items are listed, not filled in. The
original file is stored byte for byte; a PNG preview (middle frame of a volume, plain min-max scaling, a display aid
only) is made when the pixels can be decoded (uncompressed and baseline JPEG; otherwise "no preview" with the reason).
NOT implemented: DICOMweb (QIDO/WADO/STOW), DIMSE (C-STORE / C-FIND / modality worklist), device integration,
compressed transfer syntaxes other than baseline JPEG for previews, structured reports, a diagnostic viewer
(windowing, measurements), provider reads of individual images. Full DICOM interoperability is not claimed.

## Backups

`python -m app.backup` (`backend/app/backup.py`) copies the whole database and every image file into one encrypted folder, and restores it.
Needs [`age`](https://age-encryption.org) and the PostgreSQL client tools of the server's version.

1. Once: `age-keygen -o ehr-backup-key.txt` on another machine. Keep that file off the server, in two safe places: without it no copy
   can ever be opened. Only the public key (`age1...`) goes on the server, which therefore cannot read its own copies.
2. Every night: `python -m app.backup create --to /backups --recipient age1...` with the owner's `OWNER_DATABASE_URL` and the `IMAGING_*`
   settings (S3 credentials also need `s3:ListBucket`). The clinic can keep working. Exit code 1 means look at the output; have the scheduler tell a person, also when it did not run.
3. Regularly: `python -m app.backup drill --from /backups/ehr-<time> --identity ehr-backup-key.txt` restores the copy into a throwaway
   database, compares every row, rule, permission and image with what was copied, and drops it again. Put a clinic's real data only on a
   server allowed to hold it. A copy that was never drilled is a hope, not a backup.
4. After a disaster: stop the EHR and its worker, create an empty database, set `RESTORE_DATABASE_URL` to its owner's URL, then
   `python -m app.backup restore --from ... --identity ...` with the same `IMAGING_*` settings as the EHR. Nothing is ever overwritten. The EHR cannot connect until the copy is
   verified and made safe: everyone is signed out, claims that were on their way are held for the biller (they may have been sent),
   every new claim waits for review until `clinics.auto_submit_clean_claims` is set back to true (a visit signed after the copy is open again),
   recordings in progress are erased, and each clinic's admin, biller and physicians get a task saying what to check.
   If the image store failed meanwhile, run it again with `--images-only`: it puts back only files the restored records still name.

Limits: work done after the copy is lost (point-in-time recovery is the database host's job, e.g. RDS); an image removed or an account closed
after the copy comes back, which the admin's task says; every copy holds all images again; old copies are not deleted by the tool;
secrets (`JWT_SECRET`, keys, passwords) are not in the copy; someone holding the public key and write access could put a made-up copy in
the folder, so protect the folder (e.g. S3 Object Lock). Proven on synthetic data only (`tests/test_backup.py`).

## Not covered by code (needed before any real patient)

Before the first patient of a clinic, check its time zone (it decides the date of service; clinics from before migration 024 are on UTC):
`UPDATE clinics SET time_zone = 'America/Chicago' WHERE clinic_id = '...';` as the database owner.

HIPAA compliance is not something code alone gives. Still needed: a signed BAA with every vendor that touches
PHI (cloud host, database, LLM API, transcription if server-side, clearinghouse); encryption at rest via the
host (RDS/Aurora + S3 with customer-managed KMS keys) and TLS 1.2+ at the load balancer; secrets in a secret
manager (not `.env`); TOTP seeds encrypted (KMS); backups scheduled, stored off-site and drilled (the tool is there, see "Backups");
a risk assessment, policies, staff training and breach procedures. Until then: synthetic data only.
