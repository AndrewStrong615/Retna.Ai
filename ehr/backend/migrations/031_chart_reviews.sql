-- "Asked the patient": who went through the allergy or medication list with the patient, when, and whether it was empty.
-- An empty list alone cannot say whether the patient has no allergies or nobody asked. Rows are permanent (no UPDATE grant).
CREATE TABLE chart_reviews (
  review_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL,
  patient_id  uuid NOT NULL,
  list        text NOT NULL CHECK (list IN ('allergies', 'medications')),
  none        boolean NOT NULL,                        -- the list was empty: "no known allergies" / "takes no medication"
  reviewed_by uuid NOT NULL REFERENCES users,
  reviewed_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX chart_reviews_latest ON chart_reviews (patient_id, list, reviewed_at DESC);
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON chart_reviews
  FOR EACH ROW EXECUTE FUNCTION audit_write('review_id');
ALTER TABLE chart_reviews ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON chart_reviews USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON chart_reviews TO ehr_app;
