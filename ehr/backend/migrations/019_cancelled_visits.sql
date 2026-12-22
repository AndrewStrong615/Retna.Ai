-- A visit opened by mistake can be cancelled, with a reason (2026-12-22). Before, an unsigned visit had no way out but a
-- signature, so a wrong or duplicate one stayed on the physician's unsigned list for good.
-- Nothing is erased: the row and whatever was entered stay in the chart, marked cancelled. It is final, like a signature.
ALTER TABLE encounters DROP CONSTRAINT encounters_status_check;
ALTER TABLE encounters ADD CONSTRAINT encounters_status_check
    CHECK (status IN ('queued', 'in-progress', 'signed', 'billed', 'cancelled')),
  ADD COLUMN cancelled_at timestamptz,
  ADD COLUMN cancelled_by uuid REFERENCES users,
  ADD COLUMN cancel_reason text,
  ADD CONSTRAINT encounters_cancel_recorded CHECK (CASE WHEN status = 'cancelled'
    THEN cancelled_at IS NOT NULL AND cancelled_by IS NOT NULL AND cancel_reason IS NOT NULL AND imaging_text_ok(cancel_reason, 3, 300)
    ELSE cancelled_at IS NULL AND cancelled_by IS NULL AND cancel_reason IS NULL END);

-- 1. The encounter row: only an open visit is cancelled (006 already refuses signed ones), and it stays as it is. Not while
--    it is being recorded.
CREATE FUNCTION encounter_cancel_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status = 'cancelled' THEN
    RAISE EXCEPTION 'this visit was cancelled: it cannot be reopened or changed' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = 'cancelled' THEN
    IF EXISTS (SELECT 1 FROM ambient_sessions WHERE encounter_id = NEW.encounter_id AND state IN ('recording', 'paused')) THEN
      RAISE EXCEPTION 'this visit is being recorded: stop the recording first' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER encounter_cancel_rules BEFORE UPDATE ON encounters FOR EACH ROW EXECUTE FUNCTION encounter_cancel_rules();

-- 2. Nothing is added to a cancelled visit. The encounter row is locked FOR SHARE, so a save racing the cancellation either
--    commits first (and the cancellation then sees it) or is refused.
CREATE FUNCTION encounter_not_cancelled() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE enc uuid; s text;
BEGIN
  IF TG_TABLE_NAME = 'imaging_instances' THEN
    SELECT encounter_id INTO enc FROM imaging_studies WHERE study_id = NEW.study_id;
  ELSE
    enc := NEW.encounter_id;
  END IF;
  IF enc IS NOT NULL THEN
    SELECT status INTO s FROM encounters WHERE encounter_id = enc FOR SHARE;
    IF s = 'cancelled' THEN
      RAISE EXCEPTION 'this visit was cancelled: nothing can be added to it' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$;
-- a_: before the tables' other BEFORE triggers (alphabetical), so the answer names the real reason
CREATE TRIGGER a_not_cancelled BEFORE INSERT OR UPDATE ON clinical_findings FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER a_not_cancelled BEFORE INSERT OR UPDATE ON prescriptions FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER a_not_cancelled BEFORE INSERT ON imaging_studies FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER a_not_cancelled BEFORE INSERT ON notes FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER a_not_cancelled BEFORE INSERT ON physician_drafts FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER a_not_cancelled BEFORE INSERT ON ambient_sessions FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER a_not_cancelled BEFORE INSERT ON imaging_instances FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();

-- 3. Images belong to the patient, not to the mistake: a study that ever had one is filed under the patient without a visit,
--    where it can still be read, added to or removed. Only a cancellation may take a study off its visit (rest as 014).
CREATE OR REPLACE FUNCTION imaging_study_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.patient_id, NEW.clinic_id, NEW.created_by, NEW.created_at, NEW.kind)
     IS DISTINCT FROM (OLD.patient_id, OLD.clinic_id, OLD.created_by, OLD.created_at, OLD.kind)
     OR (NEW.encounter_id IS DISTINCT FROM OLD.encounter_id AND NOT (NEW.encounter_id IS NULL
         AND EXISTS (SELECT 1 FROM encounters WHERE encounter_id = OLD.encounter_id AND status = 'cancelled')))
     OR (OLD.study_instance_uid IS NOT NULL AND NEW.study_instance_uid IS DISTINCT FROM OLD.study_instance_uid)
     OR (OLD.accession_number IS NOT NULL AND NEW.accession_number IS DISTINCT FROM OLD.accession_number)
     OR (OLD.eye <> 'unknown' AND NEW.eye IS DISTINCT FROM OLD.eye) THEN
    RAISE EXCEPTION 'an imaging study''s patient, visit, type, eye and identifiers cannot be changed'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION encounter_cancel_keeps_images() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE imaging_studies s SET encounter_id = NULL, provenance = provenance || jsonb_build_object('cancelled_visit', NEW.encounter_id)
   WHERE s.encounter_id = NEW.encounter_id AND EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = s.study_id);
  RETURN NULL;
END $$;
CREATE TRIGGER encounter_cancel_keeps_images AFTER UPDATE OF status ON encounters
  FOR EACH ROW WHEN (NEW.status = 'cancelled') EXECUTE FUNCTION encounter_cancel_keeps_images();

-- 4. A stopped recording's transcript is erased with the cancellation, as it is with a signature (016).
ALTER TABLE ambient_sessions DROP CONSTRAINT ambient_sessions_end_reason_check;
ALTER TABLE ambient_sessions ADD CONSTRAINT ambient_sessions_end_reason_check
  CHECK (end_reason IN ('discarded', 'withdrawn', 'signed', 'expired', 'cancelled'));
CREATE FUNCTION encounter_cancel_closes_ambient() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE ambient_sessions SET state = 'closed', snapshot = NULL, row_version = row_version + 1, ended_at = now(),
         end_reason = 'cancelled' WHERE encounter_id = NEW.encounter_id AND state = 'stopped';
  RETURN NULL;
END $$;
CREATE TRIGGER encounter_cancel_closes_ambient AFTER UPDATE OF status ON encounters
  FOR EACH ROW WHEN (NEW.status = 'cancelled') EXECUTE FUNCTION encounter_cancel_closes_ambient();

-- 5. Consent withdrawn after the recording was closed (visit cancelled, or its transcript expired) still erases the draft made
--    from it, as long as the visit was never signed. 016 kept it, though its exception is for signed notes only.
CREATE OR REPLACE FUNCTION ambient_redact_draft(p_encounter uuid, p_version integer, p_content jsonb) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF p_content->>'redacted' IS DISTINCT FROM 'true' THEN
    RAISE EXCEPTION 'redacted content must be marked redacted' USING ERRCODE = 'check_violation';
  END IF;
  IF NOT EXISTS (
      SELECT 1 FROM ambient_finalizations fz JOIN ambient_sessions s USING (session_id)
        JOIN encounters e ON e.encounter_id = fz.encounter_id
       WHERE fz.encounter_id = p_encounter AND fz.note_version = p_version
         AND fz.clinic_id = current_clinic() AND s.state IN ('discarded', 'withdrawn', 'closed')
         AND e.status IN ('queued', 'in-progress', 'cancelled')) THEN
    RETURN false;
  END IF;
  UPDATE notes SET transcript = '', content = p_content
   WHERE encounter_id = p_encounter AND version = p_version AND kind = 'ai_draft';
  RETURN true;
END $$;
