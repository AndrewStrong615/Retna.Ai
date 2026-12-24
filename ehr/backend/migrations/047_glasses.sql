-- The glasses prescription is written when the physician signs their own refraction (app/glasses.py) and prints with the take-home page.
-- Rows are never changed: a correction after signing is a new row with a reason, the newest one counts, `withdrawn` = there is none any more.
-- note_version NULL: written on a visit that was not signed, as before this migration. Nobody signed it, so it is shown but not printed until the physician says that it is right.
ALTER TABLE prescriptions ADD COLUMN written_by uuid REFERENCES users, ADD COLUMN reason text, ADD COLUMN withdrawn boolean NOT NULL DEFAULT false, ADD COLUMN note_version integer;
ALTER TABLE prescriptions ALTER COLUMN created_at SET DEFAULT clock_timestamp();
CREATE INDEX prescriptions_visit ON prescriptions (encounter_id, kind, created_at DESC);

-- A power for this eye, and an axis with every cylinder.
CREATE FUNCTION glasses_eye_ok(e jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce(e = '{"balance": true}' OR jsonb_typeof(e -> 'sph') = 'number' AND (NOT e ? 'add' OR jsonb_typeof(e -> 'add') = 'number') AND (NOT e ? 'prism' OR jsonb_typeof(e -> 'prism') = 'array') AND (NOT e ? 'cyl' OR jsonb_typeof(e -> 'cyl') = 'number' AND jsonb_typeof(e -> 'axis') = 'number'), false) $$;

CREATE FUNCTION prescription_locked() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND 'glasses' IN (OLD.kind, NEW.kind) THEN
    RAISE EXCEPTION 'a glasses prescription is never changed: a corrected one is a new row' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM encounters e WHERE e.status IN ('signed', 'billed') AND e.encounter_id IN
             (CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.encounter_id END, CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE NEW.encounter_id END))
     AND NOT (TG_OP = 'INSERT' AND NEW.kind = 'glasses' AND length(btrim(coalesce(NEW.reason, ''))) >= 3) THEN
    RAISE EXCEPTION 'encounter is signed: % cannot be changed (the signing physician adds a corrected prescription with a reason)', TG_TABLE_NAME USING ERRCODE = 'check_violation';
  END IF;
  IF TG_OP = 'INSERT' AND NEW.kind = 'glasses' THEN      -- nobody but the database says when it was written and after which version of the note: a later correction of the note holds it back
    NEW.created_at := clock_timestamp();
    SELECT max(version) INTO NEW.note_version FROM notes WHERE encounter_id = NEW.encounter_id AND EXISTS (SELECT 1 FROM notes s WHERE s.encounter_id = NEW.encounter_id AND s.kind = 'signed');      -- no signed note yet: nobody signed this
    IF NOT EXISTS (SELECT 1 FROM encounters e WHERE e.encounter_id = NEW.encounter_id AND e.provider_id = current_app_user() AND e.provider_id = NEW.written_by AND NEW.expires_on <= e.date_of_service + 366)
       OR NOT glasses_eye_ok(NEW.od) OR NOT glasses_eye_ok(NEW.os) THEN
      RAISE EXCEPTION 'a glasses prescription needs the physician of the visit, a power for each eye and at most a year' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
END $$;
DROP TRIGGER encounter_locked ON prescriptions;
CREATE TRIGGER encounter_locked BEFORE INSERT OR UPDATE OR DELETE ON prescriptions FOR EACH ROW EXECUTE FUNCTION prescription_locked();
