-- The medication list between visits: a stop says who, why and at which visit; a stopped line is history and never changes again.
-- New directions for a drug on the list are a new line: the old one is stopped and names the line that replaced it.
ALTER TABLE medications ADD COLUMN stopped_by uuid REFERENCES users, ADD COLUMN stopped_reason text,
  ADD COLUMN stopped_encounter uuid, ADD COLUMN replaced_by uuid REFERENCES medications,
  ADD CONSTRAINT medication_stopped_visit FOREIGN KEY (stopped_encounter, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  ADD CONSTRAINT medication_stopped_whole CHECK (status = 'stopped' OR num_nonnulls(stopped_at, stopped_by, stopped_reason, stopped_encounter, replaced_by) = 0);
CREATE FUNCTION medication_stopped_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status = 'stopped' THEN
    RAISE EXCEPTION 'this medication was stopped: add it again instead' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER a_stopped_final BEFORE UPDATE ON medications FOR EACH ROW EXECUTE FUNCTION medication_stopped_final();
