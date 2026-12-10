-- PR 65 review (2026-12-10): close the database paths that could still change a signed visit or a claim's codes,
-- record failed requests in the audit log, and tighten what the API role may write.

-- 1. Everything that belongs to one visit is frozen once it is signed: findings (now also INSERT, e.g. a findings
--    row for a signed visit that had none), glasses/contact Rx and imaging studies (incl. their reads). The only way
--    to add to a signed visit is a note of kind 'amendment' (/amend).
CREATE OR REPLACE FUNCTION encounter_locked() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM encounters e WHERE e.status IN ('signed', 'billed') AND e.encounter_id IN
             (CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.encounter_id END,
              CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE NEW.encounter_id END)) THEN
    RAISE EXCEPTION 'encounter is signed: % cannot be changed (add an amendment)', TG_TABLE_NAME
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
END $$;
DROP TRIGGER findings_locked ON clinical_findings;
DROP FUNCTION findings_locked();
CREATE TRIGGER encounter_locked BEFORE INSERT OR UPDATE OR DELETE ON clinical_findings
  FOR EACH ROW EXECUTE FUNCTION encounter_locked();
CREATE TRIGGER encounter_locked BEFORE INSERT OR UPDATE OR DELETE ON prescriptions
  FOR EACH ROW EXECUTE FUNCTION encounter_locked();
CREATE TRIGGER encounter_locked BEFORE INSERT OR UPDATE OR DELETE ON imaging_studies
  FOR EACH ROW EXECUTE FUNCTION encounter_locked();

-- 2. A signed encounter row: nothing may change except signed -> billed (the clearinghouse accepted the claim).
--    005 only guarded status, signer, patient, provider and date; chief complaint, telemetry etc. were still open.
CREATE OR REPLACE FUNCTION signed_stays_signed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status IN ('signed', 'billed') AND (
       (to_jsonb(NEW) - 'status') IS DISTINCT FROM (to_jsonb(OLD) - 'status')
       OR NOT (NEW.status = OLD.status OR (OLD.status = 'signed' AND NEW.status = 'billed'))) THEN
    RAISE EXCEPTION 'encounter is signed: it cannot be reopened or changed (add an amendment)'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

-- 3. Notes of a signed visit: only amendments. Amendments only on a signed visit.
CREATE FUNCTION notes_after_signing() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s text;
BEGIN
  SELECT status INTO s FROM encounters WHERE encounter_id = NEW.encounter_id;
  IF s IN ('signed', 'billed') AND NEW.kind <> 'amendment' THEN
    RAISE EXCEPTION 'encounter is signed: only an amendment can be added' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.kind = 'amendment' AND s NOT IN ('signed', 'billed') THEN
    RAISE EXCEPTION 'only a signed note can be amended' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER notes_after_signing BEFORE INSERT ON notes FOR EACH ROW EXECUTE FUNCTION notes_after_signing();

-- 4. A claim's content is what the physician signed: codes, charges and the visit it bills never change after it is
--    created. Status, acknowledgements, payment and approval fields still move as the claim travels.
CREATE FUNCTION claim_content_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.cpt_codes, NEW.icd10_codes, NEW.modifiers, NEW.total_charges, NEW.encounter_id, NEW.clinic_id,
      NEW.environment, NEW.coding_version, NEW.review_reasons)
     IS DISTINCT FROM
     (OLD.cpt_codes, OLD.icd10_codes, OLD.modifiers, OLD.total_charges, OLD.encounter_id, OLD.clinic_id,
      OLD.environment, OLD.coding_version, OLD.review_reasons) THEN
    RAISE EXCEPTION 'claim codes and charges are fixed at signing; correct them with an amendment and a new claim'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER claim_content_fixed BEFORE UPDATE ON billing_claims FOR EACH ROW EXECUTE FUNCTION claim_content_fixed();

-- 5. Failed requests are audited too (the request's own transaction is rolled back, so its READ rows would vanish).
ALTER TABLE audit_logs DROP CONSTRAINT audit_logs_action_check;
ALTER TABLE audit_logs ADD CONSTRAINT audit_logs_action_check CHECK (action IN
  ('CREATE', 'READ', 'UPDATE', 'DELETE', 'SIGN', 'AMEND', 'APPROVE', 'ADMIN', 'FAILED'));

-- 6. The API role may only write audit rows in its own name (it could attribute rows to another user before).
--    Trigger-written rows come from audit_write(), a SECURITY DEFINER function, so they are not affected.
DROP POLICY tenant ON audit_logs;
CREATE POLICY tenant_read ON audit_logs FOR SELECT USING (clinic_id = current_clinic());
CREATE POLICY tenant_write ON audit_logs FOR INSERT
  WITH CHECK (clinic_id = current_clinic() AND user_id IS NOT DISTINCT FROM current_app_user());

-- 7. Clinics: the API role saw every clinic's row (name, NPI, tax ID). Now only its own.
ALTER TABLE clinics ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON clinics USING (clinic_id = current_clinic());

-- 8. Users: the API only ever changes a user's MFA columns; role, clinic, email and password are not writable by it.
REVOKE UPDATE ON users FROM ehr_app;
GRANT UPDATE (mfa_secret, mfa_enabled) ON users TO ehr_app;
