-- The page a patient takes home, written from the signed note (app/summary.py). Until now they left with nothing in writing, not even how to use new drops.
-- The page is made anew each time it is opened. What was printed stays here as it was, so a correction can be compared with the paper in the patient's hands.
CREATE TABLE visit_summaries (
  summary_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL,
  patient_id   uuid NOT NULL,
  encounter_id uuid NOT NULL,
  kind         text NOT NULL CHECK (kind IN ('printed', 'told')),   -- told: the front desk got the task to tell the patient; the page as it was then
  content      jsonb NOT NULL,                               -- the page; content.version changes with its words
  made_at      timestamptz NOT NULL DEFAULT clock_timestamp(),
  made_by      uuid NOT NULL REFERENCES users,
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);
CREATE INDEX visit_summaries_encounter ON visit_summaries (encounter_id, made_at DESC);
CREATE INDEX visit_summaries_patient ON visit_summaries (patient_id, made_at DESC);
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON visit_summaries FOR EACH ROW EXECUTE FUNCTION audit_write('summary_id');
ALTER TABLE visit_summaries ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON visit_summaries USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON visit_summaries TO ehr_app;           -- what was printed is never changed

-- The clinic's own name, address and phone could not be entered anywhere, and there was no place for a phone number. The API lets an administrator only (PATCH /clinic/details).
ALTER TABLE clinics ADD COLUMN phone text;
GRANT UPDATE (name, address_line, city, state, zip, phone) ON clinics TO ehr_app;
