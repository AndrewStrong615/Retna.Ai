-- Phase 1 schema: multi-tenant ophthalmology EHR core.
-- Run as the table OWNER (see app/migrate.py). The API connects as ehr_app, a
-- separate role without BYPASSRLS, so every query it makes is filtered by the
-- row-level security policies below.

CREATE EXTENSION IF NOT EXISTS pgcrypto;  -- gen_random_uuid()

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ehr_app') THEN
    -- Dev password only; set a real one from a secret store in any deployment.
    CREATE ROLE ehr_app LOGIN PASSWORD 'ehr_app_dev' NOBYPASSRLS;
  END IF;
END $$;

-- The tenant and user of the current request, set per transaction by the API
-- (app/db.py) with set_config(..., true). Unset -> NULL -> RLS matches no rows.
CREATE FUNCTION current_clinic() RETURNS uuid LANGUAGE sql STABLE AS
  $$ SELECT nullif(current_setting('app.clinic_id', true), '')::uuid $$;
CREATE FUNCTION current_app_user() RETURNS uuid LANGUAGE sql STABLE AS
  $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;

CREATE TABLE clinics (
  clinic_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name       text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
  user_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id     uuid NOT NULL REFERENCES clinics,
  email         text NOT NULL UNIQUE,
  full_name     text NOT NULL,
  role          text NOT NULL CHECK (role IN ('provider', 'technician', 'biller', 'admin')),
  password_hash text NOT NULL,           -- argon2id
  mfa_secret    text,                    -- TOTP seed; encrypt with KMS in production
  mfa_enabled   boolean NOT NULL DEFAULT false,
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE patients (
  patient_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id           uuid NOT NULL REFERENCES clinics,
  first_name          text NOT NULL,
  last_name           text NOT NULL,
  dob                 date NOT NULL,
  insurance_payer_id  text,
  insurance_member_id text,
  created_at          timestamptz NOT NULL DEFAULT now(),
  UNIQUE (patient_id, clinic_id)          -- target of the composite FKs below
);

-- clinic_id is repeated on every child table so RLS is one simple predicate,
-- and the composite FKs make it impossible to attach a row to another clinic's parent.
CREATE TABLE encounters (
  encounter_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id       uuid NOT NULL,
  patient_id      uuid NOT NULL,
  provider_id     uuid NOT NULL REFERENCES users,
  date_of_service date NOT NULL DEFAULT current_date,
  status          text NOT NULL DEFAULT 'queued'
                  CHECK (status IN ('queued', 'in-progress', 'signed', 'billed')),
  chief_complaint text,
  created_at      timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  UNIQUE (encounter_id, clinic_id)
);

CREATE TABLE clinical_findings (
  encounter_id  uuid PRIMARY KEY,
  clinic_id     uuid NOT NULL,
  -- Vitals (technician)
  va_sc_od text, va_sc_os text,                       -- e.g. 20/40, CF, HM, LP, NLP
  iop_od smallint CHECK (iop_od BETWEEN 0 AND 80),     -- mmHg
  iop_os smallint CHECK (iop_os BETWEEN 0 AND 80),
  dilation_time timestamptz,
  -- Anterior segment
  lids_od text, lids_os text, conjunctiva_od text, conjunctiva_os text,
  cornea_od text, cornea_os text,
  anterior_chamber_od text, anterior_chamber_os text,   -- not in the blueprint list; needed for 'trace cell OD'
  lens_od text, lens_os text,
  -- Posterior segment
  macula_od text, macula_os text, optic_nerve_od text, optic_nerve_os text,
  periphery_od text, periphery_os text,
  -- Plan
  assessment_text text, plan_text text,
  updated_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);

CREATE TABLE billing_claims (
  claim_id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id            uuid NOT NULL,
  encounter_id         uuid NOT NULL,
  cpt_codes            jsonb NOT NULL DEFAULT '[]',
  icd10_codes          jsonb NOT NULL DEFAULT '[]',
  modifiers            jsonb NOT NULL DEFAULT '[]',
  total_charges        numeric(10, 2) NOT NULL DEFAULT 0,
  clearinghouse_status text NOT NULL DEFAULT 'pending',
  created_at           timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);

CREATE TABLE audit_logs (
  log_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  clinic_id  uuid,
  user_id    uuid,                        -- NULL = system job (migration, seed)
  action     text NOT NULL CHECK (action IN ('CREATE', 'READ', 'UPDATE', 'DELETE')),
  table_name text NOT NULL,
  record_id  text NOT NULL,
  "timestamp" timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX ON audit_logs (clinic_id, "timestamp");

-- Immutable: no role may change or remove an audit row, not even the owner
-- (only a superuser dropping this trigger could, and that is itself visible in the DB log).
CREATE FUNCTION audit_logs_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'audit_logs is append-only'; END $$;
CREATE TRIGGER audit_logs_no_change BEFORE UPDATE OR DELETE ON audit_logs
  FOR EACH ROW EXECUTE FUNCTION audit_logs_immutable();
CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs
  FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_immutable();

-- Every write to a clinical table is logged by the database itself, so no code path
-- can skip it. Reads cannot fire triggers; the API logs those (app/audit.py).
CREATE FUNCTION audit_write() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public AS $$
DECLARE r jsonb := to_jsonb(CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END);
BEGIN
  INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id)
  VALUES ((r->>'clinic_id')::uuid, current_app_user(),
          CASE TG_OP WHEN 'INSERT' THEN 'CREATE' ELSE TG_OP END,
          TG_TABLE_NAME, r->>TG_ARGV[0]);
  RETURN NULL;
END $$;
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON patients
  FOR EACH ROW EXECUTE FUNCTION audit_write('patient_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON encounters
  FOR EACH ROW EXECUTE FUNCTION audit_write('encounter_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON clinical_findings
  FOR EACH ROW EXECUTE FUNCTION audit_write('encounter_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON billing_claims
  FOR EACH ROW EXECUTE FUNCTION audit_write('claim_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON users
  FOR EACH ROW EXECUTE FUNCTION audit_write('user_id');

-- Row-level security: a request only ever sees and writes its own clinic's rows.
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['users', 'patients', 'encounters', 'clinical_findings',
                           'billing_claims', 'audit_logs'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (clinic_id = current_clinic()) '
                   'WITH CHECK (clinic_id = current_clinic())', t);
  END LOOP;
END $$;

GRANT USAGE ON SCHEMA public TO ehr_app;
GRANT SELECT ON clinics TO ehr_app;
GRANT SELECT, INSERT, UPDATE ON users, patients, encounters, clinical_findings, billing_claims TO ehr_app;
GRANT SELECT, INSERT ON audit_logs TO ehr_app;   -- no UPDATE/DELETE: append-only

-- Login happens before the clinic is known, so RLS would hide the user row.
-- This narrow definer function returns exactly one user by email, nothing else.
CREATE FUNCTION auth_lookup(p_email text)
RETURNS TABLE (user_id uuid, clinic_id uuid, role text, password_hash text,
               mfa_secret text, mfa_enabled boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS
  $$ SELECT user_id, clinic_id, role, password_hash, mfa_secret, mfa_enabled
     FROM users WHERE email = lower(p_email) $$;
REVOKE ALL ON FUNCTION auth_lookup(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_lookup(text) TO ehr_app;
