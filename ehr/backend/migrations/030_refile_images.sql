-- The same scan file, filed again where it belongs. A DICOM study, its series and its accession number may sit in one place per clinic (014),
-- and kept sitting there after the images were removed or withdrawn as another patient's, so the right patient's chart refused the file.
-- An identifier now holds its place only while its study still has an image (uploading, stored, or replaced and still viewable). When the
-- last one was removed or withdrawn the study is 'released': it keeps its identifiers as history, and the file can be filed elsewhere, checked against that
-- patient's name and birth date like any upload. A released study that gets an image again takes its place back, unless it is taken.
ALTER TABLE imaging_studies ADD COLUMN released boolean NOT NULL DEFAULT false;
ALTER TABLE imaging_series ADD COLUMN released boolean NOT NULL DEFAULT false;

ALTER TABLE imaging_studies DISABLE TRIGGER USER;   -- a schema change, not a change of anyone's record
ALTER TABLE imaging_series DISABLE TRIGGER USER;
UPDATE imaging_studies s SET released = true
 WHERE EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = s.study_id AND i.status IN ('deleted', 'withdrawn'))
   AND NOT EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = s.study_id AND i.status IN ('uploading', 'stored', 'replaced'));
UPDATE imaging_series se SET released = true FROM imaging_studies s WHERE s.study_id = se.study_id AND s.released;
ALTER TABLE imaging_studies ENABLE TRIGGER USER;
ALTER TABLE imaging_series ENABLE TRIGGER USER;

DROP INDEX imaging_studies_uid;
DROP INDEX imaging_studies_accession;
ALTER TABLE imaging_series DROP CONSTRAINT imaging_series_clinic_id_series_instance_uid_key;
CREATE UNIQUE INDEX imaging_studies_uid ON imaging_studies (clinic_id, study_instance_uid) WHERE study_instance_uid IS NOT NULL AND NOT released;
CREATE UNIQUE INDEX imaging_studies_accession ON imaging_studies (clinic_id, accession_number) WHERE accession_number IS NOT NULL AND NOT released;
CREATE UNIQUE INDEX imaging_series_uid ON imaging_series (clinic_id, series_instance_uid) WHERE NOT released;

-- Only the image trigger below releases or takes back.
CREATE FUNCTION imaging_released_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF pg_trigger_depth() < 2 THEN
    RAISE EXCEPTION 'whether a study still holds its identifiers is kept by the database' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER imaging_released_fixed BEFORE UPDATE ON imaging_studies
  FOR EACH ROW WHEN (OLD.released IS DISTINCT FROM NEW.released) EXECUTE FUNCTION imaging_released_fixed();
CREATE TRIGGER imaging_released_fixed BEFORE UPDATE ON imaging_series
  FOR EACH ROW WHEN (OLD.released IS DISTINCT FROM NEW.released) EXECUTE FUNCTION imaging_released_fixed();

CREATE FUNCTION imaging_release() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE gone boolean;
BEGIN
  PERFORM 1 FROM imaging_studies WHERE study_id = NEW.study_id FOR UPDATE;   -- two images leaving at once: the second sees the first gone
  -- failed uploads alone release nothing: the study is still waiting for its image
  SELECT count(*) FILTER (WHERE status IN ('deleted', 'withdrawn')) > 0 AND count(*) FILTER (WHERE status IN ('uploading', 'stored', 'replaced')) = 0
    INTO gone FROM imaging_instances WHERE study_id = NEW.study_id;
  UPDATE imaging_studies SET released = gone WHERE study_id = NEW.study_id AND released <> gone;
  UPDATE imaging_series SET released = gone WHERE study_id = NEW.study_id AND released <> gone;
  RETURN NULL;
END $$;
CREATE TRIGGER imaging_release AFTER INSERT OR UPDATE OF status ON imaging_instances
  FOR EACH ROW EXECUTE FUNCTION imaging_release();

-- From 029; new: a signed visit's study may be released.
CREATE OR REPLACE FUNCTION study_locked() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  review text[] := ARRAY['interpretation', 'no_images_reason', 'read_revision', 'reviewed_by', 'reviewed_at'];
  images text[] := ARRAY['image_revision', 'read_outdated_at', 'read_outdated_reason'];
  allowed boolean := false;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    allowed := -- the image set changed: a direct change of image_revision is refused by imaging_read_rules
               (NEW.image_revision = OLD.image_revision + 1 AND to_jsonb(NEW) - images = to_jsonb(OLD) - images)
               -- the study's last image was withdrawn (imaging_released_fixed: only the image trigger can do this)
            OR to_jsonb(NEW) - 'released' = to_jsonb(OLD) - 'released'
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
