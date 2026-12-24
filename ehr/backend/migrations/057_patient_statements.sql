-- Bills printed for patients (app/statements.py). One row per printed page: what it asked for and every word that stood on it, so that a month later nobody has to remember who has had one,
-- and so that a page that asks for too much by now is noticed. What was printed stays as it was: no change, no deletion.
CREATE TABLE patient_statements (
  statement_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  batch        uuid,                                               -- all pages of one press on "Print statements"; NULL = printed for one patient
  amount       numeric(10, 2) NOT NULL CHECK (amount >= 0),        -- what it asks for; 0 = a letter that takes back the one before it
  content      jsonb NOT NULL,
  printed_by   uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  printed_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX patient_statements_patient ON patient_statements (patient_id, printed_at DESC);
CREATE INDEX patient_statements_batch ON patient_statements (clinic_id, printed_at DESC) WHERE batch IS NOT NULL;
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON patient_statements FOR EACH ROW EXECUTE FUNCTION chart_joined();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON patient_statements FOR EACH ROW EXECUTE FUNCTION audit_write('statement_id');
ALTER TABLE patient_statements ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON patient_statements USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
-- printed_by and printed_at cannot be written: they are the caller and the moment
GRANT SELECT, INSERT (statement_id, patient_id, batch, amount, content) ON patient_statements TO ehr_app;
