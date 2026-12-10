-- Hardening phase (2026-12-10): signed records locked in the database itself, task routing with explanation
-- and resolution, telemetry, demo-vs-production claims, audit metadata, and indexes for the hot queries.

-- 1. A signed visit cannot be changed by any code path: findings are frozen and the status cannot go back.
--    (Corrections after signing are new note versions: /amend. Notes were already insert-only by grants.)
CREATE FUNCTION findings_locked() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM encounters e WHERE e.encounter_id = OLD.encounter_id AND e.status IN ('signed', 'billed')) THEN
    RAISE EXCEPTION 'encounter is signed: findings cannot be changed (add an amendment)' USING ERRCODE = 'check_violation';
  END IF;
  RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER findings_locked BEFORE UPDATE OR DELETE ON clinical_findings
  FOR EACH ROW EXECUTE FUNCTION findings_locked();

CREATE FUNCTION signed_stays_signed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status IN ('signed', 'billed') AND (NEW.status NOT IN ('signed', 'billed')
      OR NEW.signed_by IS DISTINCT FROM OLD.signed_by OR NEW.signed_at IS DISTINCT FROM OLD.signed_at
      OR NEW.patient_id <> OLD.patient_id OR NEW.provider_id <> OLD.provider_id
      OR NEW.date_of_service <> OLD.date_of_service) THEN
    RAISE EXCEPTION 'encounter is signed: it cannot be reopened or reassigned' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER signed_stays_signed BEFORE UPDATE ON encounters
  FOR EACH ROW EXECUTE FUNCTION signed_stays_signed();

-- 2. Every outstanding item has an owner role, a reason and a way to close it; failures never vanish.
ALTER TABLE tasks DROP CONSTRAINT tasks_kind_check;
ALTER TABLE tasks ADD CONSTRAINT tasks_kind_check CHECK (kind IN
  ('order', 'referral', 'follow-up', 'rx', 'claim-review', 'claim-rejected', 'insurance', 'clinical', 'system'));
ALTER TABLE tasks ALTER COLUMN patient_id DROP NOT NULL;      -- 'system' tasks (a failed job) may have no patient
ALTER TABLE tasks ADD COLUMN detail text,                     -- why it exists / what to do
                  ADD COLUMN resolution text,                 -- what the person did
                  ADD COLUMN done_by uuid;

-- 3. Telemetry per visit (no PHI): timings and counts measured in the browser and on the server.
ALTER TABLE encounters ADD COLUMN telemetry jsonb;

-- 4. Claims say which world they live in. 'test' = built and sent only to the test adapter; never a payer.
ALTER TABLE billing_claims ADD COLUMN environment text NOT NULL DEFAULT 'test' CHECK (environment IN ('test', 'production')),
                           ADD COLUMN coding_version text;

-- 5. Audit: named clinical/administrative actions and non-PHI metadata (endpoint, role, counts).
ALTER TABLE audit_logs DROP CONSTRAINT audit_logs_action_check;
ALTER TABLE audit_logs ADD CONSTRAINT audit_logs_action_check CHECK (action IN
  ('CREATE', 'READ', 'UPDATE', 'DELETE', 'SIGN', 'AMEND', 'APPROVE', 'ADMIN'));
ALTER TABLE audit_logs ADD COLUMN detail jsonb;

-- 6. Indexes for what every screen asks (measured with bench.py).
CREATE INDEX patients_name ON patients (clinic_id, lower(last_name) text_pattern_ops, lower(first_name));
CREATE INDEX patients_dob ON patients (clinic_id, dob);
CREATE INDEX encounters_day ON encounters (clinic_id, date_of_service);
CREATE INDEX encounters_patient ON encounters (patient_id, date_of_service DESC);
CREATE INDEX notes_encounter ON notes (encounter_id, version);
CREATE INDEX tasks_queue ON tasks (clinic_id, role, status);
CREATE INDEX tasks_patient ON tasks (patient_id, status);
CREATE INDEX allergies_patient ON allergies (patient_id);
CREATE INDEX medications_patient ON medications (patient_id, status);
CREATE INDEX problems_patient ON problems (patient_id, status);
CREATE INDEX recalls_patient ON recalls (patient_id, status);
CREATE INDEX appointments_day ON appointments (clinic_id, starts_at);
CREATE INDEX eligibility_patient ON eligibility_checks (patient_id, checked_at DESC);
