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
--    it holds images (they would be locked unread: remove them, or finish the visit) or while it is being recorded.
CREATE FUNCTION encounter_cancel_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status = 'cancelled' THEN
    RAISE EXCEPTION 'this visit was cancelled: it cannot be reopened or changed' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = 'cancelled' THEN
    IF EXISTS (SELECT 1 FROM imaging_instances i JOIN imaging_studies s USING (study_id)
               WHERE s.encounter_id = NEW.encounter_id AND i.status IN ('uploading', 'stored')) THEN
      RAISE EXCEPTION 'this visit has images: remove them first if they are not this patient''s, or finish and sign the visit'
        USING ERRCODE = 'check_violation';
    END IF;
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
CREATE TRIGGER a_not_cancelled BEFORE INSERT OR UPDATE ON imaging_studies FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER a_not_cancelled BEFORE INSERT ON notes FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER a_not_cancelled BEFORE INSERT ON physician_drafts FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER a_not_cancelled BEFORE INSERT ON ambient_sessions FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();
CREATE TRIGGER a_not_cancelled BEFORE INSERT ON imaging_instances FOR EACH ROW EXECUTE FUNCTION encounter_not_cancelled();

-- 3. A stopped recording's transcript is erased with the cancellation, as it is with a signature (016).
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
