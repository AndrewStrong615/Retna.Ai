-- Phase 3: what an 837P claim needs that phase 1 did not store.
ALTER TABLE clinics ADD COLUMN npi text, ADD COLUMN tax_id text, ADD COLUMN address_line text,
  ADD COLUMN city text, ADD COLUMN state text, ADD COLUMN zip text;
ALTER TABLE users ADD COLUMN npi text;                       -- rendering provider
ALTER TABLE patients ADD COLUMN sex text CHECK (sex IN ('M', 'F', 'U')) DEFAULT 'U';
ALTER TABLE billing_claims ADD COLUMN clearinghouse_ref text, ADD COLUMN status_detail text,
  ADD COLUMN submitted_at timestamptz;
-- pending (signed, not yet queued) -> queued -> submitted -> accepted | rejected; error = our side failed
ALTER TABLE billing_claims ADD CONSTRAINT clearinghouse_status_ok
  CHECK (clearinghouse_status IN ('pending', 'queued', 'submitted', 'accepted', 'rejected', 'error'));
CREATE SEQUENCE x12_control_seq;                              -- ISA/GS interchange control numbers
GRANT USAGE ON SEQUENCE x12_control_seq TO ehr_app;
