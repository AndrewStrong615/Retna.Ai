-- The target pressure of an eye, as a physician set it: with one press on their own signed words, or typed. The newest row of an eye counts; mmhg NULL
-- takes the target away. Rows are never changed or deleted, so an old visit still shows the target it was judged by.
-- (Reading it out of the notes alone was tried first: two reviewers got wrong or outdated targets out of ordinary sentences, app/pressure.py.)
CREATE TABLE iop_targets (
  target_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id  uuid NOT NULL DEFAULT current_clinic(),
  patient_id uuid NOT NULL,
  eye        text NOT NULL CHECK (eye IN ('OD', 'OS')),
  mmhg       smallint CHECK (mmhg BETWEEN 5 AND 30),
  set_by     uuid NOT NULL REFERENCES users,
  set_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX iop_targets_patient ON iop_targets (patient_id, eye, set_at DESC);
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON iop_targets FOR EACH ROW EXECUTE FUNCTION audit_write('target_id');
ALTER TABLE iop_targets ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON iop_targets USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON iop_targets TO ehr_app;
