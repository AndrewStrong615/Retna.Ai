-- An image filed in error (wrong patient, wrong eye) and found only after the visit was signed. Until now it stayed on view in the wrong
-- person's chart for good, because nothing of a signed visit can be removed. It can now be WITHDRAWN: nobody can open it any more, who, when
-- and why stay on the record, and the file itself is kept, because the signed note may rest on it. The signed note does not change; a
-- provider task asks whether it needs an amendment. A read made on the image goes out of date, as before signing: the images left are read
-- again, or the study is closed without a read. The earlier read stays in the history. A withdrawal is final.
ALTER TABLE imaging_instances DROP CONSTRAINT imaging_instances_status_check;
ALTER TABLE imaging_instances ADD CONSTRAINT imaging_instances_status_check
  CHECK (status IN ('uploading', 'stored', 'failed', 'replaced', 'deleted', 'withdrawn'));
DO $$ DECLARE c text; BEGIN   -- 014 left this rule unnamed: removal fields are set exactly when the image is removed (now: or withdrawn)
  SELECT conname INTO STRICT c FROM pg_constraint WHERE conrelid = 'imaging_instances'::regclass AND contype = 'c'
    AND pg_get_constraintdef(oid) LIKE '%removed_at IS NOT NULL%';
  EXECUTE format('ALTER TABLE imaging_instances DROP CONSTRAINT %I', c);
END $$;
ALTER TABLE imaging_instances ADD CONSTRAINT imaging_instances_removed_check CHECK (
  (status IN ('deleted', 'withdrawn')) = (removed_at IS NOT NULL AND removed_by IS NOT NULL AND removed_reason IS NOT NULL));

-- From 014; new: stored or replaced -> withdrawn, only on a signed visit; replaced -> deleted before signing (a replaced picture can still be
-- opened, so another patient's must be removable too); who, when and why are final.
CREATE OR REPLACE FUNCTION imaging_instance_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE enc uuid; locked boolean := false;
BEGIN
  SELECT encounter_id INTO enc FROM imaging_studies WHERE study_id = NEW.study_id;
  IF enc IS NOT NULL THEN
    SELECT status IN ('signed', 'billed') INTO locked FROM encounters WHERE encounter_id = enc FOR SHARE;
  END IF;
  IF TG_OP = 'INSERT' THEN
    IF NEW.status <> 'uploading' THEN
      RAISE EXCEPTION 'an image starts as uploading' USING ERRCODE = 'check_violation';
    END IF;
    IF locked THEN
      RAISE EXCEPTION 'encounter is signed: images cannot be added to its studies (upload to the patient instead)'
        USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF (to_jsonb(NEW) - ARRAY['status', 'failure', 'removed_reason', 'removed_by', 'removed_at', 'updated_at',
                            'preview_note'])
     IS DISTINCT FROM
     (to_jsonb(OLD) - ARRAY['status', 'failure', 'removed_reason', 'removed_by', 'removed_at', 'updated_at',
                            'preview_note']) THEN
    RAISE EXCEPTION 'a stored image''s file, patient, study and metadata cannot be changed (upload a replacement)'
      USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
       (OLD.status = 'uploading' AND NEW.status = 'failed')
    OR (OLD.status = 'uploading' AND NEW.status = 'stored' AND NOT locked)
    OR (OLD.status = 'stored' AND NEW.status = 'replaced' AND NOT locked)
    OR (OLD.status IN ('stored', 'replaced') AND NEW.status = 'deleted' AND NOT locked)
    OR (OLD.status IN ('stored', 'replaced') AND NEW.status = 'withdrawn' AND locked)) THEN
    RAISE EXCEPTION 'image status cannot go from % to %', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.status IN ('deleted', 'withdrawn') AND (NEW.removed_reason, NEW.removed_by, NEW.removed_at)
     IS DISTINCT FROM (OLD.removed_reason, OLD.removed_by, OLD.removed_at) THEN
    RAISE EXCEPTION 'who removed an image, when and why cannot be changed' USING ERRCODE = 'check_violation';
  END IF;
  -- A replacement becomes the current image only in the same transaction that retires its original (stored ->
  -- replaced). If the original was removed or replaced by someone else meanwhile, this one cannot be stored.
  IF OLD.status = 'uploading' AND NEW.status = 'stored' AND NEW.replaces_instance_id IS NOT NULL
     AND NOT EXISTS (SELECT 1 FROM imaging_instances WHERE instance_id = NEW.replaces_instance_id
                     AND status = 'replaced') THEN
    RAISE EXCEPTION 'a replacement can only be stored once its original image has been replaced (it was removed or '
      'replaced by another upload)' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

-- One open task per visit that names every withdrawal, whether the image was read or not: only a person can tell if the note relied on it.
CREATE FUNCTION imaging_withdrawn_task() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE s record; what text;
BEGIN
  SELECT * INTO s FROM imaging_studies WHERE study_id = NEW.study_id;
  what := replace(s.kind, '_', ' ') || ' ' || s.eye || ' withdrawn: ' || NEW.removed_reason;
  UPDATE tasks SET detail = what || E'\n' || detail WHERE encounter_id = s.encounter_id AND status = 'open'
     AND title = 'Image withdrawn from a signed visit: check the note';
  IF NOT FOUND THEN
    INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role, detail)
    VALUES (s.clinic_id, s.patient_id, s.encounter_id, 'clinical', 'Image withdrawn from a signed visit: check the note', 'provider',
            what || E'\nIf the signed note or its billing relied on this, amend the note.');
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER imaging_withdrawn_task AFTER UPDATE OF status ON imaging_instances
  FOR EACH ROW WHEN (NEW.status = 'withdrawn' AND OLD.status <> 'withdrawn') EXECUTE FUNCTION imaging_withdrawn_task();

-- From 025; new: the image trigger may move the image revision and mark the read out of date (which only a withdrawal causes here), and an
-- out-of-date read may be followed by a new review (imaging_read_rules checks it, as before signing). The earlier read stays in imaging_reads.
CREATE OR REPLACE FUNCTION study_locked() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  review text[] := ARRAY['interpretation', 'no_images_reason', 'read_revision', 'reviewed_by', 'reviewed_at'];
  images text[] := ARRAY['image_revision', 'read_outdated_at', 'read_outdated_reason'];
  allowed boolean := false;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    allowed := -- the image set changed: a direct change of image_revision is refused by imaging_read_rules
               (NEW.image_revision = OLD.image_revision + 1 AND to_jsonb(NEW) - images = to_jsonb(OLD) - images)
               -- the first read of stored images, or a new review of an out-of-date one
            OR (to_jsonb(NEW) - review = to_jsonb(OLD) - review AND NEW.image_revision > 0
                AND NEW.read_revision IS DISTINCT FROM OLD.read_revision
                AND CASE WHEN OLD.read_revision IS NULL THEN OLD.interpretation IS NULL AND NEW.interpretation IS NOT NULL
                         ELSE OLD.read_outdated_at IS NOT NULL END);
  END IF;
  IF NOT allowed AND EXISTS (SELECT 1 FROM encounters e WHERE e.status IN ('signed', 'billed') AND e.encounter_id IN
             (CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.encounter_id END,
              CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE NEW.encounter_id END)) THEN
    RAISE EXCEPTION 'encounter is signed: % cannot be changed (add an amendment)', TG_TABLE_NAME
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
END $$;
