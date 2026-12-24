-- Copies of the whole record for a patient (app/record_copy.py). A patient has a right to one (45 CFR 164.524), and nobody could make it.
-- One row per copy: who asked for it, what it held (counts only) and to whom it was given. The copy itself is not kept: it is made anew each time.
CREATE TABLE record_copies (
  copy_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id  uuid NOT NULL DEFAULT current_clinic(),
  patient_id uuid NOT NULL,
  form       text NOT NULL CHECK (form IN ('file', 'paper')),
  since      date,                                               -- visits from this day on; NULL = everything
  asked_by   text NOT NULL CHECK (asked_by IN ('patient', 'representative', 'doctor', 'other')),
  asked_name text CHECK (imaging_text_ok(asked_name, 2, 200)),
  contents   jsonb NOT NULL,                                     -- how many visits, pictures, letters; how many pictures could not be read
  sha256     text NOT NULL,                                      -- of what was handed out: the page, or in a file the pictures and the page (all in front of the file's own list of them)
  made_by    uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  made_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
  given_to   text CHECK (imaging_text_ok(given_to, 2, 200)),
  given_how  text CHECK (given_how IN ('in person', 'mailed', 'faxed', 'sent another way')),
  given_by   uuid REFERENCES users,
  given_at   timestamptz,
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  CHECK (asked_by = 'patient' OR asked_name IS NOT NULL),
  CHECK (num_nonnulls(given_to, given_how, given_by, given_at) IN (0, 4))
);
CREATE INDEX record_copies_patient ON record_copies (patient_id, made_at DESC);

-- What was recorded stays: only the hand-over is added, once.
CREATE FUNCTION record_copy_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;
  IF OLD.given_at IS NOT NULL THEN
    RAISE EXCEPTION 'this copy has already been recorded as given' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.given_at IS NOT NULL THEN      -- whoever writes it down, now: nobody else's name and no other day (and nobody at all without a user: the check above)
    NEW.given_by := current_app_user(); NEW.given_at := clock_timestamp();
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON record_copies FOR EACH ROW EXECUTE FUNCTION chart_joined();
CREATE TRIGGER given_is_final BEFORE UPDATE ON record_copies FOR EACH ROW EXECUTE FUNCTION record_copy_final();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON record_copies FOR EACH ROW EXECUTE FUNCTION audit_write('copy_id');
-- A medicine that was never this patient's (typed into the wrong chart) is left out of a copy. Only a person can say so: the reason is free text, and every list of words read it wrongly.
ALTER TABLE medications ADD COLUMN mistake boolean NOT NULL DEFAULT false, ADD CONSTRAINT medication_mistake_is_off CHECK (status = 'stopped' OR NOT mistake);
ALTER TABLE record_copies ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON record_copies USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
-- made_by and made_at cannot be written: they are the caller and the moment
GRANT SELECT, INSERT (patient_id, form, since, asked_by, asked_name, contents, sha256), UPDATE (given_to, given_how, given_by, given_at) ON record_copies TO ehr_app;
