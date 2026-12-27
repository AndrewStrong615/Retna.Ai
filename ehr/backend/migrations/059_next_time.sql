-- "Remind me next visit to do gonioscopy" (app/next_time.py): what a physician wants to be told at this patient's next visit, word for word. It stands on the chart until a
-- physician or a technician presses Done: signing, a cancelled visit or a missed appointment do not end it. Nothing interprets it, and it is no task: no due date, nobody's queue.
-- encounter_id: the visit at which it was said. The same words said again at a later visit are a row of their own and end the old one ('said again').
-- With "Again next time" at a later visit, `again_encounter` is that visit: it stands on the first one that is neither.
CREATE TABLE next_time_notes (
  next_id          uuid PRIMARY KEY,                       -- made by the page, so a save that arrives twice is one row
  clinic_id        uuid NOT NULL DEFAULT current_clinic(),
  patient_id       uuid NOT NULL,
  encounter_id     uuid NOT NULL,
  words            text NOT NULL CHECK (imaging_text_ok(words, 2, 500)),
  written_by       uuid NOT NULL REFERENCES users,
  written_at       timestamptz NOT NULL DEFAULT clock_timestamp(),
  again_encounter  uuid,
  again_by         uuid REFERENCES users,
  again_at         timestamptz,
  ended_encounter  uuid,                                   -- the visit at which Done was pressed; NULL: on the chart, without a visit
  ended_by         uuid REFERENCES users,
  ended_at         timestamptz,
  end_kind         text CHECK (end_kind IN ('done', 'taken back', 'said again')),       -- taken back: it was never meant, or not for this patient
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  FOREIGN KEY (again_encounter, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  FOREIGN KEY (ended_encounter, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  CHECK ((again_at IS NULL) = (again_by IS NULL) AND (again_at IS NULL) = (again_encounter IS NULL)),
  CHECK ((ended_at IS NULL) = (ended_by IS NULL) AND (ended_at IS NULL) = (end_kind IS NULL) AND (ended_at IS NOT NULL OR ended_encounter IS NULL))
);
CREATE INDEX next_time_patient ON next_time_notes (patient_id);
CREATE INDEX next_time_visit ON next_time_notes (encounter_id);
CREATE INDEX next_time_ended ON next_time_notes (ended_encounter);
CREATE INDEX next_time_again ON next_time_notes (again_encounter);

-- What was said, by whom and when never changes; Done can be taken back.
CREATE FUNCTION next_time_locked() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;   -- two charts of one person are joined (048)
  IF (NEW.next_id, NEW.clinic_id, NEW.patient_id, NEW.encounter_id, NEW.words, NEW.written_by, NEW.written_at)
     IS DISTINCT FROM (OLD.next_id, OLD.clinic_id, OLD.patient_id, OLD.encounter_id, OLD.words, OLD.written_by, OLD.written_at) THEN
    RAISE EXCEPTION 'a note for the next visit keeps its words' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER locked BEFORE UPDATE ON next_time_notes FOR EACH ROW EXECUTE FUNCTION next_time_locked();
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON next_time_notes FOR EACH ROW EXECUTE FUNCTION chart_joined();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON next_time_notes FOR EACH ROW EXECUTE FUNCTION audit_write('next_id');
ALTER TABLE next_time_notes ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON next_time_notes USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE ON next_time_notes TO ehr_app;
