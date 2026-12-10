# Aetheris EHR (dev scaffold)

Ophthalmology EHR + practice management, replacing `dashboard/`. **Synthetic patients only.**
Built in three phases, all in.

| Phase | What | State |
|---|---|---|
| 1 | Postgres schema, row-level security per clinic, immutable audit log, password + forced TOTP MFA, JWT, patients / encounters / tech handoff (VA, IOP) | done |
| 2 | 45-second visit: Next.js PWA, in-browser Whisper (transformers.js), de-identification, LLM structuring + coding (pydantic), sign | done |
| 3 | Redis billing worker, X12 837P generator, clearinghouse client behind an interface (stub, no real push) | done |

## Run (backend)

    cd ehr && docker compose up -d                  # Postgres 16 on :5432, Redis on :6379
    cd backend && pip install -r requirements.txt
    cp .env.example .env && set -a && . ./.env && set +a   # set a real JWT_SECRET
    python -m app.migrate && python -m app.seed
    uvicorn app.main:app --reload                   # docs at http://localhost:8000/docs
    python -m app.worker                            # billing worker (another terminal)

Log in as `provider@demo.example` (also `technician@`, `biller@`, `admin@`; second clinic `@other.example`),
password `demo-password-1234`. First login returns a TOTP secret: add it to an authenticator app.

Frontend (second terminal; forwards `/api/*` to the backend at `API_URL`, default http://localhost:8000):

    cd ehr/web && npm install && npm run dev        # http://localhost:3000 (iPad: use the laptop's IP)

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
