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
    python -m app.seed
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
password `demo-password-1234`. First login shows a TOTP secret: add it to an authenticator app.
The website forwards `/api/*` to the backend at `API_URL` (default http://localhost:8000). iPad: use the laptop's IP.

On Mac/Linux the same steps work with `cp` instead of `copy` and `/` instead of `\`.

Dictation needs a microphone and, the first time, downloads the Whisper model (~80 MB, `onnx-community/whisper-base.en`)
from huggingface.co into the browser cache; after that, speech is transcribed on the device with no network round trip.
To avoid even that download, host the model files yourself (transformers.js `env.localModelPath`). Without a microphone,
type the dictation into the same box. The microphone needs https (or localhost).

Scribe: `SCRIBE_PROVIDER=mock` (default) is an offline keyword parser for demos. `SCRIBE_PROVIDER=anthropic` sends the
de-identified text to Claude (`SCRIBE_MODEL`, default `claude-sonnet-5-5`; needs `ANTHROPIC_API_KEY` or `ant auth login`)
with the blueprint's prompt and a pydantic schema (structured outputs), and opts into Anthropic's server-side refusal
fallback. Either way `scribe.check()` re-applies the coding rules in code (laterality modifier on lateral procedures,
valid visit code, NCCI pairs) and `/sign` refuses a claim that fails them.

Billing: signing a visit creates the claim and, after the commit, pushes it onto the Redis queue. `app.worker` turns it
into an X12 837P (005010X222A1, test indicator `T`) and hands it to the clearinghouse interface. `CLEARINGHOUSE=stub`
(default) writes `outbox/<claim>.837` and marks it accepted; nothing leaves the machine. A Waystar (or other) client
slots in behind the same `submit()` once there is a contract, BAA, payer enrolment and API credentials; it must then
also read 999/277CA acknowledgements. Signing needs at least one ICD-10 code (an 837 without HI is invalid).
The Claims page (biller/admin/provider) shows each claim's status.

Tests (real Postgres, drops/recreates database `ehr_test`):

    EHR_TEST_ADMIN_URL=postgresql://postgres:postgres@localhost/postgres python -m pytest -q tests

## Public demo (GitHub Pages)

https://andrewstrong615.github.io/Retna.Ai/ is a browser-only demo: `NEXT_PUBLIC_DEMO=1` builds ehr/web as a static
site whose API calls go to `lib/demo.ts` (made-up patients in localStorage, the mock scribe, a pretend clearinghouse
that accepts each claim after ~4 s). No server, no database, no real MFA: any password and any 6 digits work.
Deployed by `.github/workflows/pages.yml` on every push to `ehr/web/` on the default branch. To try it locally:
`NEXT_PUBLIC_DEMO=1 npm run build`, then serve `out/`.

## How the safeguards work

- **Tenant isolation**: every table carries `clinic_id`; RLS policy `clinic_id = current_clinic()`. The API
  connects as `ehr_app` (no BYPASSRLS, not the owner) and sets the clinic per transaction from the JWT, so a
  query bug cannot return another clinic's rows. Composite foreign keys stop cross-clinic links.
- **Audit**: writes (CREATE/UPDATE/DELETE) are logged by database triggers, so no code path can skip them;
  reads are logged by `audit.read()` in the same transaction as the query. `audit_logs` has no UPDATE/DELETE
  grant and a trigger that rejects UPDATE, DELETE and TRUNCATE even from the owner.
- **Auth**: argon2id passwords; password alone gives a 5-minute token usable only for MFA; TOTP is forced for
  every account (stricter than providers-only); access tokens last 15 minutes. MFA re-enrolment is refused
  once enabled.
- **De-identification** (`deid.py`): before the scribe call, the patient's own name and DOB are masked, plus dates,
  phones, e-mails, SSNs, long ID numbers, street addresses, URLs and ages 90+. The review screen shows exactly what was
  sent. Pattern masking can miss things (a relative's name), so the LLM vendor still needs a BAA.
- **Transactions**: each request commits before its response is sent; any error rolls back data and audit rows.

## Not covered by code (needed before any real patient)

HIPAA compliance is not something code alone gives. Still needed: a signed BAA with every vendor that touches
PHI (cloud host, database, LLM API, transcription if server-side, clearinghouse); encryption at rest via the
host (RDS/Aurora + S3 with customer-managed KMS keys) and TLS 1.2+ at the load balancer; secrets in a secret
manager (not `.env`); TOTP seeds encrypted (KMS); login rate limiting and lockout; backups and disaster recovery;
a risk assessment, policies, staff training and breach procedures. Until then: synthetic data only.
