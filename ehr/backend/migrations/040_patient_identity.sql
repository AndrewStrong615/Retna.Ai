-- One chart per person (app/patients.py). The front desk could only search by the start of the last name, a second chart was questioned only if last name
-- and birthday were exactly the same, and a misspelled name or wrong birthday could never be corrected.

-- A name as it is compared: small letters, no accents, spaces, hyphens, apostrophes or dots ("O’Brien-Núñez" = "obriennunez"). Marks of other scripts stay.
CREATE FUNCTION plain_name(t text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT translate(replace(replace(replace(regexp_replace(lower(normalize(t, NFKD)), '[\u0300-\u036f]', '', 'g'), 'ß', 'ss'), 'æ', 'ae'), 'œ', 'oe'),
                   'øłđıς' || E' \t\'’‘`´ʻʼ.,-‐‑–', 'oldiσ') $$;
ALTER TABLE patients ADD COLUMN name_key text GENERATED ALWAYS AS (plain_name(first_name) || ' ' || plain_name(last_name)) STORED;
CREATE INDEX appointments_patient ON appointments (patient_id, starts_at DESC);

-- What a chart said before a name, birthday or sex was corrected. Written by the database itself, so no way of changing them can lose the old value.
CREATE TABLE patient_corrections (
  correction_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id     uuid NOT NULL,
  patient_id    uuid NOT NULL,
  first_name    text NOT NULL,          -- as they were until corrected_at
  last_name     text NOT NULL,
  dob           date NOT NULL,
  sex           text,
  reason        text NOT NULL,
  corrected_by  uuid REFERENCES users,  -- NULL: outside the application
  corrected_at  timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX patient_corrections_patient ON patient_corrections (patient_id, corrected_at DESC);
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON patient_corrections FOR EACH ROW EXECUTE FUNCTION audit_write('correction_id');
ALTER TABLE patient_corrections ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON patient_corrections USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT ON patient_corrections TO ehr_app;   -- nobody but the trigger writes here

CREATE FUNCTION keep_old_identity() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE why text := trim(coalesce(current_setting('app.correction_reason', true), ''));
BEGIN
  IF (OLD.first_name, OLD.last_name, OLD.dob, OLD.sex) IS NOT DISTINCT FROM (NEW.first_name, NEW.last_name, NEW.dob, NEW.sex) THEN RETURN NEW; END IF;
  IF why = '' THEN
    IF (OLD.first_name, OLD.last_name, OLD.dob) IS NOT DISTINCT FROM (NEW.first_name, NEW.last_name, NEW.dob) AND coalesce(OLD.sex, 'U') = 'U' THEN
      RETURN NEW;                       -- a sex nobody had asked for yet is filled in, not corrected
    END IF;
    RAISE EXCEPTION 'a name, birthday or sex on file is changed only with a reason' USING ERRCODE = 'check_violation';
  END IF;
  INSERT INTO patient_corrections (clinic_id, patient_id, first_name, last_name, dob, sex, reason, corrected_by)
  VALUES (OLD.clinic_id, OLD.patient_id, OLD.first_name, OLD.last_name, OLD.dob, OLD.sex, why, current_app_user());
  RETURN NEW;
END $$;
CREATE TRIGGER keep_old_identity BEFORE UPDATE ON patients FOR EACH ROW EXECUTE FUNCTION keep_old_identity();
