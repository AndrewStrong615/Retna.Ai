-- Phase 2A: Imaging Center foundation. Studies belong to a PATIENT (and, optionally, to one of that patient's visits),
-- carry the metadata a study really has (nothing is guessed: unknown stays NULL / 'unknown'), and hold image instances
-- whose bytes live in object storage (app/storage.py). The database enforces the safety rules itself, so no API bug can
-- move an image to another patient, another clinic or another eye.
--
-- 1. imaging_studies (from 003): patient_id added (backfilled from the visit), encounter_id now optional. A visit given
--    must be THIS patient's (composite FK on encounters (encounter_id, patient_id, clinic_id)). Patient, clinic and visit
--    never change after creation. New: modality, study date/time, DICOM Study Instance UID, accession number, body part,
--    ordering provider, performing organization, source device, description, provenance, who created / changed it.
--    eye: OD, OS, OU, or explicitly 'unknown' / 'NA' (not applicable).
-- 2. imaging_series: DICOM series (Series Instance UID, modality, laterality) inside one study.
-- 3. imaging_instances: one stored file each (original bytes + an optional derived PNG preview), its own laterality and
--    where that laterality came from (the file, or the uploader), checksum, size, status, failure reason, whitelisted
--    metadata (never patient names, IDs or birth dates), removal / replacement history. Fixed columns never change;
--    status moves only uploading -> stored | failed, stored -> replaced | deleted. No DELETE grant: rows are history.
-- 4. The signed-visit lock (006) covers images too: no image is added to, removed from or replaced in a signed visit's
--    study (an upload that started before signing may still finish or fail).
-- 5. Identifiers are unique per clinic: a Study / Series / SOP Instance UID can never land on two patients.

-- 0. Required clinical text (a read, a no-image resolution reason, a removal reason) must say something: no blank
--    text and no surrounding whitespace stored. Same rule and same character list as the API (app/textcheck.py EDGE):
--    every Unicode whitespace character (Python's str.isspace) plus zero-width space, word joiner and byte-order mark,
--    trimmed at both ends only. The API trims before storing; here, text that is blank or still has those characters at
--    either end is refused. Applies to NEW writes only: reads recorded before 014 are kept exactly as written.
CREATE FUNCTION imaging_text_ok(t text, lo integer, hi integer) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT t IS NULL OR (t = btrim(t, U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000\200B\2060\FEFF') AND char_length(t) BETWEEN lo AND hi)
$$;

-- 1. studies -------------------------------------------------------------------------------------------------------
ALTER TABLE encounters ADD CONSTRAINT encounters_patient_key UNIQUE (encounter_id, patient_id, clinic_id);

ALTER TABLE imaging_studies
  ADD COLUMN patient_id uuid,
  ADD COLUMN modality text CHECK (modality IN ('OP', 'OPT', 'OPV', 'OPM', 'XC', 'OT', 'SC')),
  ADD COLUMN study_at timestamptz,                -- when the study was performed, time zone known; NULL = not known
  -- As written in a DICOM file (StudyDate/StudyTime): the device's local clock, NO time zone in the file. Kept as
  -- written instead of guessing a zone; shown as "device time".
  ADD COLUMN study_local timestamp,
  ADD COLUMN study_instance_uid text CHECK (study_instance_uid ~ '^[0-9]+(\.[0-9]+)*$' AND length(study_instance_uid) <= 64),
  ADD COLUMN accession_number text CHECK (length(accession_number) BETWEEN 1 AND 64),
  ADD COLUMN body_part text CHECK (length(body_part) <= 64),
  ADD COLUMN ordering_provider_id uuid REFERENCES users,
  ADD COLUMN performing_organization text CHECK (length(performing_organization) <= 200),
  ADD COLUMN source_device text CHECK (length(source_device) <= 200),
  ADD COLUMN description text CHECK (length(description) <= 500),
  ADD COLUMN provenance jsonb NOT NULL DEFAULT '{}'::jsonb,
  ADD COLUMN created_by uuid REFERENCES users,
  ADD COLUMN updated_at timestamptz,
  ADD COLUMN updated_by uuid REFERENCES users;

-- Backfill without firing the signed-visit lock or writing audit rows for a schema change.
ALTER TABLE imaging_studies DISABLE TRIGGER encounter_locked;
ALTER TABLE imaging_studies DISABLE TRIGGER audit;
UPDATE imaging_studies i SET patient_id = e.patient_id,
       provenance = jsonb_build_object('created_via', 'order', 'backfilled_by', '014_imaging_center.sql')
  FROM encounters e WHERE e.encounter_id = i.encounter_id;
ALTER TABLE imaging_studies ENABLE TRIGGER encounter_locked;
ALTER TABLE imaging_studies ENABLE TRIGGER audit;

ALTER TABLE imaging_studies
  ALTER COLUMN patient_id SET NOT NULL,
  ALTER COLUMN encounter_id DROP NOT NULL,
  DROP CONSTRAINT imaging_studies_encounter_id_clinic_id_fkey,
  ADD FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  ADD FOREIGN KEY (encounter_id, patient_id, clinic_id) REFERENCES encounters (encounter_id, patient_id, clinic_id),
  DROP CONSTRAINT imaging_studies_eye_check,
  ADD CONSTRAINT imaging_studies_eye_check CHECK (eye IN ('OD', 'OS', 'OU', 'unknown', 'NA')),
  ADD UNIQUE (study_id, clinic_id);
CREATE UNIQUE INDEX imaging_studies_uid ON imaging_studies (clinic_id, study_instance_uid)
  WHERE study_instance_uid IS NOT NULL;
CREATE UNIQUE INDEX imaging_studies_accession ON imaging_studies (clinic_id, accession_number)
  WHERE accession_number IS NOT NULL;
CREATE INDEX imaging_studies_patient ON imaging_studies (clinic_id, patient_id);
CREATE INDEX imaging_studies_encounter ON imaging_studies (encounter_id) WHERE encounter_id IS NOT NULL;

-- A study never moves to another patient, clinic or visit, and who created it never changes. Blanks may be filled
-- (e.g. the Study Instance UID from the first DICOM file), but a known identifier is never replaced.
CREATE FUNCTION imaging_study_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.patient_id, NEW.clinic_id, NEW.encounter_id, NEW.created_by, NEW.created_at, NEW.kind)
     IS DISTINCT FROM (OLD.patient_id, OLD.clinic_id, OLD.encounter_id, OLD.created_by, OLD.created_at, OLD.kind)
     OR (OLD.study_instance_uid IS NOT NULL AND NEW.study_instance_uid IS DISTINCT FROM OLD.study_instance_uid)
     OR (OLD.accession_number IS NOT NULL AND NEW.accession_number IS DISTINCT FROM OLD.accession_number)
     OR (OLD.eye <> 'unknown' AND NEW.eye IS DISTINCT FROM OLD.eye) THEN
    RAISE EXCEPTION 'an imaging study''s patient, visit, type, eye and identifiers cannot be changed'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER imaging_study_fixed BEFORE UPDATE ON imaging_studies
  FOR EACH ROW EXECUTE FUNCTION imaging_study_fixed();

-- 2. series ---------------------------------------------------------------------------------------------------------
CREATE TABLE imaging_series (
  series_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id          uuid NOT NULL,
  study_id           uuid NOT NULL,
  series_instance_uid text NOT NULL CHECK (series_instance_uid ~ '^[0-9]+(\.[0-9]+)*$' AND length(series_instance_uid) <= 64),
  modality           text NOT NULL,
  laterality         text NOT NULL CHECK (laterality IN ('OD', 'OS', 'OU', 'unknown', 'NA')),
  series_number      integer,
  description        text CHECK (length(description) <= 200),
  created_at         timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (study_id, clinic_id) REFERENCES imaging_studies (study_id, clinic_id),
  UNIQUE (series_id, study_id, clinic_id),
  UNIQUE (clinic_id, series_instance_uid)
);

-- 3. instances ------------------------------------------------------------------------------------------------------
CREATE TABLE imaging_instances (
  instance_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id            uuid NOT NULL,
  study_id             uuid NOT NULL,
  series_id            uuid,
  sop_instance_uid     text CHECK (sop_instance_uid ~ '^[0-9]+(\.[0-9]+)*$' AND length(sop_instance_uid) <= 64),
  sop_class_uid        text CHECK (length(sop_class_uid) <= 64),
  format               text NOT NULL CHECK (format IN ('dicom', 'jpeg', 'png')),
  content_type         text NOT NULL CHECK (content_type IN ('application/dicom', 'image/jpeg', 'image/png')),
  size_bytes           bigint NOT NULL CHECK (size_bytes > 0),
  sha256               text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  laterality           text NOT NULL CHECK (laterality IN ('OD', 'OS', 'OU', 'unknown', 'NA')),
  laterality_source    text NOT NULL CHECK (laterality_source IN ('file', 'uploader', 'none')),
  acquired_local       timestamp,                           -- from the file, device clock, no zone; NULL = not in the file
  identity_check       text NOT NULL CHECK (identity_check IN ('match', 'incomplete', 'mismatch_confirmed', 'not_in_file',
                                                             'not_applicable')),
  identity_detail      jsonb,                               -- field NAMES agreeing / conflicting / missing, never values
  metadata             jsonb NOT NULL DEFAULT '{}'::jsonb,  -- whitelisted, non-identifying (app/dicom.py)
  object_key           text NOT NULL UNIQUE,
  preview_key          text UNIQUE,
  preview_note         text,                                -- why there is no preview, if there is none
  status               text NOT NULL DEFAULT 'uploading'
                       CHECK (status IN ('uploading', 'stored', 'failed', 'replaced', 'deleted')),
  failure              text,
  replaces_instance_id uuid REFERENCES imaging_instances,
  removed_reason       text CHECK (imaging_text_ok(removed_reason, 3, 500)),
  removed_by           uuid REFERENCES users,
  removed_at           timestamptz,
  created_by           uuid NOT NULL REFERENCES users,
  created_at           timestamptz NOT NULL DEFAULT now(),
  updated_at           timestamptz,
  FOREIGN KEY (study_id, clinic_id) REFERENCES imaging_studies (study_id, clinic_id),
  FOREIGN KEY (series_id, study_id, clinic_id) REFERENCES imaging_series (series_id, study_id, clinic_id),
  CHECK ((status = 'deleted') = (removed_at IS NOT NULL AND removed_by IS NOT NULL AND removed_reason IS NOT NULL)),
  CHECK (format = 'dicom' OR (sop_instance_uid IS NULL AND series_id IS NULL))
);
-- Active copies only: a removed or failed file may be uploaded again.
CREATE UNIQUE INDEX imaging_instances_sop ON imaging_instances (clinic_id, sop_instance_uid)
  WHERE sop_instance_uid IS NOT NULL AND status IN ('uploading', 'stored');
CREATE UNIQUE INDEX imaging_instances_same_file ON imaging_instances (study_id, sha256)
  WHERE status IN ('uploading', 'stored');
-- One successor per image: two uploads can never both replace the same original (the second is refused when it is
-- recorded, or waits for the first and is refused if the first commits). A failed attempt does not count.
CREATE UNIQUE INDEX imaging_instances_one_successor ON imaging_instances (replaces_instance_id)
  WHERE replaces_instance_id IS NOT NULL AND status <> 'failed';
CREATE INDEX imaging_instances_study ON imaging_instances (study_id, created_at);
CREATE INDEX imaging_instances_stale ON imaging_instances (clinic_id, created_at) WHERE status = 'uploading';

-- What a file IS never changes; only its status (in the allowed directions) and the removal / preview fields.
--
-- Signing vs images (deterministic policy): an encounter is signed with exactly the images that are stored when the
-- signature commits. While any image of the visit is still 'uploading' (or being replaced), signing is refused
-- (encounter_sign_waits_for_images below) and the user is told to wait; once signed, nothing can be added, finish
-- uploading, replace or remove an image of that visit. Both sides lock the encounter row (this trigger takes it FOR
-- SHARE, signing UPDATEs it), so the two can never interleave: whichever commits first decides, the other sees it.
CREATE FUNCTION imaging_instance_rules() RETURNS trigger LANGUAGE plpgsql AS $$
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
    OR (OLD.status = 'stored' AND NEW.status IN ('replaced', 'deleted') AND NOT locked)) THEN
    RAISE EXCEPTION 'image status cannot go from % to %', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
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
CREATE TRIGGER imaging_instance_rules BEFORE INSERT OR UPDATE ON imaging_instances
  FOR EACH ROW EXECUTE FUNCTION imaging_instance_rules();

CREATE FUNCTION encounter_sign_waits_for_images() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM imaging_instances i JOIN imaging_studies s USING (study_id)
             WHERE s.encounter_id = NEW.encounter_id AND i.status = 'uploading') THEN
    RAISE EXCEPTION 'an image is still uploading to this visit: wait until it is stored (or has failed), then sign'
      USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM imaging_studies WHERE encounter_id = NEW.encounter_id AND read_outdated_at IS NOT NULL) THEN
    RAISE EXCEPTION 'an imaging read of this visit is out of date (its images changed after it was read): the '
      'provider must re-review and read it again before signing' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER encounter_sign_waits_for_images BEFORE UPDATE OF status ON encounters
  FOR EACH ROW WHEN (NEW.status IN ('signed', 'billed') AND OLD.status NOT IN ('signed', 'billed'))
  EXECUTE FUNCTION encounter_sign_waits_for_images();

-- 3b. deleting files from object storage: a durable outbox -------------------------------------------------------
-- When an image is removed (or its upload failed), its row stays as clinical history and one cleanup job per stored
-- object (original, preview) is written IN THE SAME TRANSACTION, so a crash cannot lose it. The API tries the jobs
-- at once after committing; whatever fails is retried by the worker (app.worker -> imaging_cleanup.run_due) with
-- back-off until the store confirms the delete. Deleting is idempotent (a missing object counts as deleted), so a job
-- tried twice is harmless. 'done' is set only after the store said yes. Jobs are never deleted (history).
CREATE TABLE imaging_object_cleanup (
  cleanup_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id       uuid NOT NULL,
  instance_id     uuid NOT NULL REFERENCES imaging_instances,
  part            text NOT NULL CHECK (part IN ('original', 'preview')),
  object_key      text NOT NULL UNIQUE,
  reason          text NOT NULL CHECK (reason IN ('removed', 'upload_failed')),
  status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done')),
  attempts        integer NOT NULL DEFAULT 0,
  next_attempt_at timestamptz NOT NULL DEFAULT now(),
  last_attempt_at timestamptz,
  last_error      text CHECK (length(last_error) <= 200),   -- the kind of failure only (no keys, no patient data)
  alerted         boolean NOT NULL DEFAULT false,            -- an admin task was opened for it
  created_at      timestamptz NOT NULL DEFAULT now(),
  done_at         timestamptz,
  CHECK ((status = 'done') = (done_at IS NOT NULL))
);
CREATE INDEX imaging_object_cleanup_due ON imaging_object_cleanup (next_attempt_at) WHERE status = 'pending';
CREATE INDEX imaging_object_cleanup_instance ON imaging_object_cleanup (instance_id);

CREATE FUNCTION imaging_queue_cleanup() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public AS $$
BEGIN
  INSERT INTO imaging_object_cleanup (clinic_id, instance_id, part, object_key, reason)
  SELECT NEW.clinic_id, NEW.instance_id, k.part, k.key,
         CASE NEW.status WHEN 'deleted' THEN 'removed' ELSE 'upload_failed' END
  FROM (VALUES ('original', NEW.object_key), ('preview', NEW.preview_key)) AS k(part, key)
  WHERE k.key IS NOT NULL
  ON CONFLICT (object_key) DO NOTHING;
  RETURN NULL;
END $$;
CREATE TRIGGER imaging_queue_cleanup AFTER UPDATE OF status ON imaging_instances
  FOR EACH ROW WHEN (NEW.status IN ('deleted', 'failed') AND OLD.status IS DISTINCT FROM NEW.status)
  EXECUTE FUNCTION imaging_queue_cleanup();

-- A job's identity never changes, and a confirmed delete is never undone.
CREATE FUNCTION imaging_cleanup_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.cleanup_id, NEW.clinic_id, NEW.instance_id, NEW.part, NEW.object_key, NEW.reason, NEW.created_at)
     IS DISTINCT FROM (OLD.cleanup_id, OLD.clinic_id, OLD.instance_id, OLD.part, OLD.object_key, OLD.reason,
                       OLD.created_at)
     OR (OLD.status = 'done' AND (NEW.status, NEW.done_at) IS DISTINCT FROM (OLD.status, OLD.done_at)) THEN
    RAISE EXCEPTION 'a storage cleanup job cannot be changed, and a confirmed delete cannot be undone'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER imaging_cleanup_rules BEFORE UPDATE ON imaging_object_cleanup
  FOR EACH ROW EXECUTE FUNCTION imaging_cleanup_rules();

-- The worker lists due jobs of every clinic (ids only, owner rights) and then works each under that clinic's RLS.
CREATE FUNCTION imaging_cleanup_due(max_rows integer) RETURNS TABLE (clinic_id uuid, cleanup_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT c.clinic_id, c.cleanup_id FROM imaging_object_cleanup c
  WHERE c.status = 'pending' AND c.next_attempt_at <= now() ORDER BY c.next_attempt_at LIMIT max_rows
$$;
REVOKE ALL ON FUNCTION imaging_cleanup_due(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION imaging_cleanup_due(integer) TO ehr_worker;

-- 3c. reads stay true to the images they covered ------------------------------------------------------------------
-- image_revision counts every change to a study's set of stored images (an image stored, replaced or removed); each
-- change is listed in imaging_revisions. A review event (imaging_reads, append-only) is recorded against ONE revision:
-- either a read (the physician's interpretation) or, when no image is left, an explicit "no images" resolution with a
-- reason (no interpretation is made up). The API saves a review only if the revision the viewer showed is still the
-- current one (checked under the study row lock; an image change takes the same lock), so a read can never be recorded
-- against images the physician did not see. One review per revision: a second one for the same revision is refused;
-- after a change, the same conclusion may be recorded again as a NEW review event. If the images change after a
-- review, the database marks it out of date (read_outdated_at / read_outdated_reason), opens a provider task, and the
-- visit cannot be signed until the provider reviews again. A signed visit's images cannot change (above), so its
-- reviews stay current; the signed-visit lock (006) also freezes the study row.
ALTER TABLE imaging_studies
  ADD COLUMN image_revision integer NOT NULL DEFAULT 0,
  ADD COLUMN read_revision integer,                     -- the revision the current review event covered
  ADD COLUMN no_images_reason text CHECK (imaging_text_ok(no_images_reason, 5, 500)),
  ADD COLUMN read_outdated_at timestamptz,
  ADD COLUMN read_outdated_reason text CHECK (length(read_outdated_reason) <= 200),
  ADD CHECK (read_outdated_at IS NULL OR read_revision IS NOT NULL),
  ADD CHECK ((read_outdated_at IS NULL) = (read_outdated_reason IS NULL)),
  ADD CHECK (interpretation IS NULL OR no_images_reason IS NULL),
  ADD CHECK (read_revision IS NULL OR interpretation IS NOT NULL OR no_images_reason IS NOT NULL);

CREATE TABLE imaging_revisions (
  clinic_id   uuid NOT NULL,
  study_id    uuid NOT NULL,
  revision    integer NOT NULL,
  instance_id uuid NOT NULL REFERENCES imaging_instances,
  change      text NOT NULL CHECK (change IN ('added', 'removed', 'replaced', 'added as a replacement')),
  changed_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (study_id, revision),
  FOREIGN KEY (study_id, clinic_id) REFERENCES imaging_studies (study_id, clinic_id)
);

CREATE TABLE imaging_reads (
  read_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id      uuid NOT NULL,
  study_id       uuid NOT NULL,
  kind           text NOT NULL DEFAULT 'read' CHECK (kind IN ('read', 'no_images')),
  interpretation text,
  reason         text CHECK (imaging_text_ok(reason, 5, 500)),
  image_revision integer NOT NULL,   -- the image set reviewed
  reviewed_by    uuid REFERENCES users,
  reviewed_at    timestamptz,
  instance_ids   uuid[],             -- the images stored at that revision; NULL = read recorded before 014
  recorded_at    timestamptz NOT NULL DEFAULT now(),
  CHECK ((kind = 'read') = (interpretation IS NOT NULL AND reason IS NULL)),
  CHECK ((kind = 'no_images') = (interpretation IS NULL AND reason IS NOT NULL)),
  UNIQUE (study_id, image_revision),  -- one review per image set
  FOREIGN KEY (study_id, clinic_id) REFERENCES imaging_studies (study_id, clinic_id)
);
CREATE INDEX imaging_reads_study ON imaging_reads (study_id, recorded_at);

-- Existing reads (before 014) cover revision 0 (the images then are not known). No trigger or audit for a backfill.
ALTER TABLE imaging_studies DISABLE TRIGGER encounter_locked;
ALTER TABLE imaging_studies DISABLE TRIGGER audit;
UPDATE imaging_studies SET read_revision = 0 WHERE interpretation IS NOT NULL;
ALTER TABLE imaging_studies ENABLE TRIGGER encounter_locked;
ALTER TABLE imaging_studies ENABLE TRIGGER audit;
INSERT INTO imaging_reads (clinic_id, study_id, interpretation, image_revision, reviewed_by, reviewed_at, recorded_at)
  SELECT clinic_id, study_id, interpretation, 0, reviewed_by, reviewed_at, coalesce(reviewed_at, now())
  FROM imaging_studies WHERE interpretation IS NOT NULL;

-- Owner rights: the history rows are written only here (the API role may read them, never write them).
CREATE FUNCTION imaging_read_rules() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.interpretation IS NOT NULL OR NEW.read_revision IS NOT NULL OR NEW.no_images_reason IS NOT NULL
       OR NEW.read_outdated_at IS NOT NULL OR NEW.image_revision <> 0 THEN
      RAISE EXCEPTION 'a study is reviewed after its images are stored, not when it is created'
        USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  -- the image revision moves only by one, only from the image trigger below
  IF NEW.image_revision IS DISTINCT FROM OLD.image_revision
     AND (NEW.image_revision <> OLD.image_revision + 1 OR pg_trigger_depth() < 2) THEN
    RAISE EXCEPTION 'a study''s image revision is kept by the database' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.read_revision IS NOT DISTINCT FROM OLD.read_revision THEN   -- not a new review event
    IF (NEW.interpretation, NEW.no_images_reason, NEW.reviewed_by, NEW.reviewed_at)
       IS DISTINCT FROM (OLD.interpretation, OLD.no_images_reason, OLD.reviewed_by, OLD.reviewed_at)
       OR (OLD.read_outdated_at IS NOT NULL AND NEW.read_outdated_at IS DISTINCT FROM OLD.read_outdated_at) THEN
      RAISE EXCEPTION 'this study''s review is current for its images: it cannot be changed (add an amendment to the '
        'note)' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  -- a new review event
  IF OLD.read_revision IS NOT NULL AND OLD.read_outdated_at IS NULL THEN
    RAISE EXCEPTION 'this study was already reviewed for its current images' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.read_revision IS DISTINCT FROM NEW.image_revision OR NEW.reviewed_by IS NULL OR NEW.reviewed_at IS NULL THEN
    RAISE EXCEPTION 'a review covers the study''s current images, with who and when' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.interpretation IS NULL THEN
    IF NEW.no_images_reason IS NULL OR EXISTS (SELECT 1 FROM imaging_instances WHERE study_id = NEW.study_id
                                                AND status IN ('stored', 'uploading')) THEN
      RAISE EXCEPTION 'a study may be closed without a read only when no image is left, with a reason'
        USING ERRCODE = 'check_violation';
    END IF;
  ELSIF NEW.no_images_reason IS NOT NULL
        OR (NEW.image_revision > 0       -- revision 0 = nothing was ever uploaded: read at the device, as before
            AND NOT EXISTS (SELECT 1 FROM imaging_instances WHERE study_id = NEW.study_id AND status = 'stored')) THEN
    RAISE EXCEPTION 'a read needs stored images once images were uploaded' USING ERRCODE = 'check_violation';
  END IF;
  IF NOT imaging_text_ok(NEW.interpretation, 1, 2000) THEN   -- a new read is never blank (older reads stay as written)
    RAISE EXCEPTION 'a read must contain text, without surrounding whitespace' USING ERRCODE = 'check_violation';
  END IF;
  NEW.read_outdated_at := NULL;
  NEW.read_outdated_reason := NULL;
  INSERT INTO imaging_reads (clinic_id, study_id, kind, interpretation, reason, image_revision, reviewed_by,
                             reviewed_at, instance_ids)
  VALUES (NEW.clinic_id, NEW.study_id, CASE WHEN NEW.interpretation IS NULL THEN 'no_images' ELSE 'read' END,
          NEW.interpretation, NEW.no_images_reason, NEW.read_revision, NEW.reviewed_by, NEW.reviewed_at,
          ARRAY(SELECT instance_id FROM imaging_instances WHERE study_id = NEW.study_id AND status = 'stored'
                ORDER BY created_at, instance_id));
  UPDATE tasks SET status = 'done', done_at = now()
   WHERE status = 'open' AND kind = 'clinical' AND title = 'Imaging changed after it was read: re-review'
     AND detail LIKE 'study ' || NEW.study_id || ':%';
  RETURN NEW;
END $$;
CREATE TRIGGER imaging_read_rules BEFORE INSERT OR UPDATE ON imaging_studies
  FOR EACH ROW EXECUTE FUNCTION imaging_read_rules();

-- Every change to the stored image set: next revision, what changed, and an out-of-date mark on the review.
CREATE FUNCTION imaging_set_changed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE s record; what text; why text; fresh boolean;
BEGIN
  SELECT read_revision IS NOT NULL AND read_outdated_at IS NULL INTO fresh
    FROM imaging_studies WHERE study_id = NEW.study_id FOR UPDATE;
  what := CASE WHEN OLD.status = 'stored' AND NEW.status = 'replaced' THEN 'replaced'
               WHEN OLD.status = 'stored' THEN 'removed'
               WHEN NEW.replaces_instance_id IS NOT NULL THEN 'added as a replacement'
               ELSE 'added' END;
  why := CASE what WHEN 'removed' THEN 'an image was removed after the read'
                   WHEN 'added' THEN 'an image was added after the read'
                   ELSE 'an image was replaced after the read' END;
  UPDATE imaging_studies SET image_revision = image_revision + 1,
         read_outdated_at = CASE WHEN fresh THEN now() ELSE read_outdated_at END,
         read_outdated_reason = CASE WHEN fresh THEN why ELSE read_outdated_reason END
   WHERE study_id = NEW.study_id
   RETURNING clinic_id, patient_id, encounter_id, image_revision INTO s;
  INSERT INTO imaging_revisions (clinic_id, study_id, revision, instance_id, change)
  VALUES (s.clinic_id, NEW.study_id, s.image_revision, NEW.instance_id, what);
  IF fresh THEN
    INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role, detail)
    VALUES (s.clinic_id, s.patient_id, s.encounter_id, 'clinical', 'Imaging changed after it was read: re-review',
            'provider', 'study ' || NEW.study_id || ': ' || why || '; review it again (the earlier review is kept)');
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER imaging_set_changed AFTER UPDATE OF status ON imaging_instances
  FOR EACH ROW WHEN ((OLD.status = 'stored') IS DISTINCT FROM (NEW.status = 'stored'))
  EXECUTE FUNCTION imaging_set_changed();

-- 4./5. audit, tenancy, grants --------------------------------------------------------------------------------------
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON imaging_series
  FOR EACH ROW EXECUTE FUNCTION audit_write('series_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON imaging_instances
  FOR EACH ROW EXECUTE FUNCTION audit_write('instance_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON imaging_object_cleanup
  FOR EACH ROW EXECUTE FUNCTION audit_write('cleanup_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON imaging_reads
  FOR EACH ROW EXECUTE FUNCTION audit_write('read_id');
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['imaging_series', 'imaging_instances', 'imaging_object_cleanup', 'imaging_reads',
                         'imaging_revisions'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (clinic_id = current_clinic()) '
                   'WITH CHECK (clinic_id = current_clinic())', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE ON imaging_series, imaging_instances TO ehr_app;
GRANT SELECT ON imaging_reads, imaging_revisions TO ehr_app;   -- history, written only by the triggers
-- cleanup jobs: written only by the trigger; the API and the worker may record attempts, nothing else (no DELETE)
GRANT SELECT, UPDATE (status, attempts, next_attempt_at, last_attempt_at, last_error, alerted, done_at)
  ON imaging_object_cleanup TO ehr_app, ehr_worker;
