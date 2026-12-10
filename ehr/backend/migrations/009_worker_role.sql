-- PR 68 review: claim_jobs_due() (owner rights) lists claim and clinic ids of EVERY clinic. Migration 008 let the API
-- role ehr_app call it, so a bug or injection in the API could enumerate other clinics' claim ids. Now only the billing
-- worker's own role may call it, and that role gets only what the worker does (app/worker.py), all still under RLS:
-- the tenant policies have no TO clause, so they bind ehr_worker exactly as they bind ehr_app.

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ehr_worker') THEN
    -- Dev password only; set a real one from a secret store in any deployment.
    CREATE ROLE ehr_worker LOGIN PASSWORD 'ehr_worker_dev' NOBYPASSRLS;
  END IF;
END $$;

REVOKE EXECUTE ON FUNCTION claim_jobs_due(integer) FROM ehr_app;
GRANT EXECUTE ON FUNCTION claim_jobs_due(integer) TO ehr_worker;

GRANT USAGE ON SCHEMA public TO ehr_worker;
GRANT USAGE ON SEQUENCE x12_control_seq TO ehr_worker;                      -- 837 control numbers
-- reads that build the 837 (worker.CLAIM_SQL); column lists keep password hashes and MFA seeds out of reach
GRANT SELECT ON clinics TO ehr_worker;
GRANT SELECT (user_id, clinic_id, full_name, npi) ON users TO ehr_worker;
GRANT SELECT (patient_id, clinic_id, first_name, last_name, dob, sex, insurance_payer_id, insurance_member_id)
  ON patients TO ehr_worker;
GRANT SELECT (encounter_id, clinic_id, patient_id, provider_id, date_of_service, status) ON encounters TO ehr_worker;
GRANT UPDATE (status) ON encounters TO ehr_worker;                          -- signed -> billed
GRANT SELECT ON billing_claims TO ehr_worker;
GRANT UPDATE (clearinghouse_status, clearinghouse_ref, status_detail, ack_999, ack_277ca, submitted_at,
              attempts, next_attempt_at, last_attempt_at, last_error, lease_until) ON billing_claims TO ehr_worker;
GRANT SELECT (kind, status, title), INSERT ON tasks TO ehr_worker;         -- biller/admin tasks (no duplicates)
GRANT INSERT ON audit_logs TO ehr_worker;                                   -- CLAIM rows; append-only
