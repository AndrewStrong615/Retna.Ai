-- Treatments given, one row per eye: what was injected or lasered, with which drug, when. Before, "injected faricimab OD" survived only as a billing
-- code: the drug was nowhere, and the next visit did not show it. A signed visit's rows come from the procedures the physician signed (code and eye);
-- a treatment given elsewhere, or before this system, is typed in and belongs to no visit here.
-- drug NULL = nobody has said which. A drug or lot number can be filled in later, never changed: a wrong row is taken off with a reason and entered again.
CREATE TABLE treatments (
  treatment_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id      uuid NOT NULL,
  patient_id     uuid NOT NULL,
  encounter_id   uuid,
  code           text,                                    -- the signed procedure code
  name           text NOT NULL CHECK (name <> ''),
  eye            text NOT NULL CHECK (eye IN ('OD', 'OS', 'NA')),
  drug           text CHECK (drug <> ''),
  lot            text CHECK (lot <> ''),
  done_on        date NOT NULL,
  note           text,
  source         text NOT NULL,                           -- 'signed visit', or the role of who typed it in
  recorded_by    uuid NOT NULL REFERENCES users,
  recorded_at    timestamptz NOT NULL DEFAULT now(),
  filled_by      uuid REFERENCES users,                   -- who added the drug or lot number afterwards
  filled_at      timestamptz,
  removed_at     timestamptz,
  removed_by     uuid REFERENCES users,
  removed_reason text,
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  CONSTRAINT treatment_from_a_visit CHECK ((source = 'signed visit') = (encounter_id IS NOT NULL) AND (encounter_id IS NULL) = (code IS NULL)),
  CONSTRAINT treatment_filled_whole CHECK (num_nonnulls(filled_at, filled_by) IN (0, 2)),
  CONSTRAINT treatment_removed_whole CHECK (num_nonnulls(removed_at, removed_by, removed_reason) IN (0, 3))
);
CREATE INDEX treatments_patient ON treatments (patient_id, done_on DESC);
CREATE FUNCTION treatment_fill_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.removed_at IS NOT NULL OR (OLD.drug IS NOT NULL AND NEW.drug IS DISTINCT FROM OLD.drug) OR (OLD.lot IS NOT NULL AND NEW.lot IS DISTINCT FROM OLD.lot) THEN
    RAISE EXCEPTION 'this treatment is on record: take it off with a reason and enter it again' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER a_not_cancelled BEFORE INSERT ON treatments FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER encounter_locked BEFORE INSERT OR DELETE ON treatments FOR EACH ROW EXECUTE FUNCTION encounter_locked();   -- a signed visit gets no new ones
CREATE TRIGGER fill_only BEFORE UPDATE ON treatments FOR EACH ROW EXECUTE FUNCTION treatment_fill_only();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON treatments FOR EACH ROW EXECUTE FUNCTION audit_write('treatment_id');
ALTER TABLE treatments ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON treatments USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (drug, lot, filled_by, filled_at, removed_at, removed_by, removed_reason) ON treatments TO ehr_app;
