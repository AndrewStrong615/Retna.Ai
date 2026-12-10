# Aetheris EHR (dev scaffold)

Ophthalmology EHR + practice management, replacing `dashboard/`. **Synthetic patients only.**
Built in phases; this is phase 1.

| Phase | What | State |
|---|---|---|
| 1 | Postgres schema, row-level security per clinic, immutable audit log, password + forced TOTP MFA, JWT, patients / encounters / tech handoff (VA, IOP) | done |
| 2 | 45-second visit: Next.js PWA, in-browser Whisper (transformers.js), de-identification, LLM structuring + coding (pydantic), sign | next |
| 3 | Redis billing worker, X12 837 generator, clearinghouse client behind an interface (stub, no real push) | later |

## Run (backend)

    cd ehr && docker compose up -d                  # Postgres 16 on :5432
    cd backend && pip install -r requirements.txt
    cp .env.example .env && set -a && . ./.env && set +a   # set a real JWT_SECRET
    python -m app.migrate && python -m app.seed
    uvicorn app.main:app --reload                   # docs at http://localhost:8000/docs

Log in as `provider@demo.example` (also `technician@`, `biller@`, `admin@`; second clinic `@other.example`),
password `demo-password-1234`. First login returns a TOTP secret: add it to an authenticator app.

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
- **Transactions**: each request commits before its response is sent; any error rolls back data and audit rows.

## Not covered by code (needed before any real patient)

HIPAA compliance is not something code alone gives. Still needed: a signed BAA with every vendor that touches
PHI (cloud host, database, LLM API, transcription if server-side, clearinghouse); encryption at rest via the
host (RDS/Aurora + S3 with customer-managed KMS keys) and TLS 1.2+ at the load balancer; secrets in a secret
manager (not `.env`); TOTP seeds encrypted (KMS); login rate limiting and lockout; backups and disaster recovery;
a risk assessment, policies, staff training and breach procedures. Until then: synthetic data only.
