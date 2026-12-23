-- Letters to other doctors, written from the signed note (app/letters.py). "Letter to primary care" was dictated, signed, and nobody wrote one.
-- The app sends nothing: the front desk prints the letter and records how it went. A row is one letter to one doctor; until it is recorded as gone its
-- text is made from the signed note and its corrections each time it is opened, from then on `content` is what was printed.
ALTER TABLE patients
  ADD COLUMN primary_care_name text, ADD COLUMN primary_care_contact text,      -- contact: a mailing address or a fax number, as the front desk writes it
  ADD COLUMN referring_name text, ADD COLUMN referring_contact text;

ALTER TABLE tasks DROP CONSTRAINT tasks_kind_check;
ALTER TABLE tasks ADD CONSTRAINT tasks_kind_check CHECK (kind IN
  ('order', 'referral', 'follow-up', 'rx', 'claim-review', 'claim-rejected', 'insurance', 'clinical', 'system', 'letter'));

CREATE TABLE letters (
  letter_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL,
  patient_id   uuid NOT NULL,
  encounter_id uuid NOT NULL,
  task_id      uuid NOT NULL REFERENCES tasks,               -- the front desk's work item; closed as not done = this letter does not go
  recipient    text NOT NULL,                                -- 'primary care', 'referring', or the doctor as the plan names them
  label        text NOT NULL,                                -- the same for people: "primary care", "the referring doctor", "her endocrinologist"
  named        text,                                         -- the name the physician said, if any; without one the doctor on file gets it
  said         text,                                         -- the sentence that asked for it; NULL = written for a new referring doctor on file
  corrects     uuid REFERENCES letters,                      -- the note was amended after that one had gone
  to_name      text,
  to_contact   text,
  how          text CHECK (how IN ('mailed', 'faxed', 'given to the patient', 'sent another way')),
  content      jsonb,
  sent_at      timestamptz,
  sent_by      uuid REFERENCES users,
  created_at   timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  CONSTRAINT letter_gone_whole CHECK (num_nonnulls(sent_at, sent_by, how, content) IN (0, 4) AND (sent_at IS NULL OR to_name <> ''))
);
CREATE INDEX letters_encounter ON letters (encounter_id);
CREATE INDEX letters_task ON letters (task_id);
CREATE FUNCTION letter_gone_is_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.sent_at IS NOT NULL THEN
    RAISE EXCEPTION 'this letter has already been recorded as gone' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER gone_is_final BEFORE UPDATE ON letters FOR EACH ROW EXECUTE FUNCTION letter_gone_is_final();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON letters FOR EACH ROW EXECUTE FUNCTION audit_write('letter_id');
ALTER TABLE letters ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON letters USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (to_name, to_contact, how, content, sent_at, sent_by) ON letters TO ehr_app;
