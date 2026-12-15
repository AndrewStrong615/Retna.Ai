-- Physician working drafts: the physician's edits to an AI draft, saved on the server so a visit can be left and
-- resumed on any device. Append-only revision log (one row per save), never a note: it is not signed, creates no
-- claim, prescription, order or task, and the AI draft in `notes` is never touched. Signing stays the only way to
-- finalize (/sign records which revision it used).
--
-- Concurrency: every writer takes the encounter row first (API: SELECT ... FOR UPDATE; this trigger: FOR SHARE, which
-- conflicts with the UPDATE that signs), so a save and a signature, or two saves, can never interleave.
CREATE TABLE physician_drafts (
  draft_id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id            uuid NOT NULL,
  encounter_id         uuid NOT NULL,
  patient_id           uuid NOT NULL,                -- copied from the encounter by the trigger, never from a client
  provider_id          uuid NOT NULL REFERENCES users,
  revision             integer NOT NULL CHECK (revision >= 1),
  source_draft_version integer NOT NULL,             -- the AI draft (notes.version) these edits were made on
  content              jsonb NOT NULL,               -- editable note: findings, billing, orders, medications, ...
  review_decisions     jsonb NOT NULL DEFAULT '[]',  -- confirm / correct / remove per review item (validated on save)
  request_id           uuid NOT NULL,                -- client retry key: the same save is stored once
  created_by           uuid NOT NULL REFERENCES users,
  created_at           timestamptz NOT NULL DEFAULT now(),
  UNIQUE (encounter_id, revision),
  UNIQUE (encounter_id, request_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, source_draft_version) REFERENCES notes (encounter_id, version),
  CHECK (jsonb_typeof(content) = 'object' AND jsonb_typeof(review_decisions) = 'array')
);
CREATE INDEX physician_drafts_latest ON physician_drafts (encounter_id, revision DESC);

CREATE FUNCTION physician_draft_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE e record; latest integer; src integer; note_kind text;
BEGIN
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION 'physician draft revisions are permanent: save a new revision' USING ERRCODE = 'check_violation';
  END IF;
  SELECT status, patient_id, provider_id, clinic_id INTO e FROM encounters
    WHERE encounter_id = NEW.encounter_id FOR SHARE;
  IF e.status IN ('signed', 'billed') THEN
    RAISE EXCEPTION 'encounter is signed: its working draft cannot change (add an amendment)'
      USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.patient_id IS DISTINCT FROM e.patient_id OR NEW.provider_id IS DISTINCT FROM e.provider_id
     OR NEW.created_by IS DISTINCT FROM e.provider_id THEN
    RAISE EXCEPTION 'a working draft belongs to its encounter''s patient and provider' USING ERRCODE = 'check_violation';
  END IF;
  SELECT n.kind INTO note_kind FROM notes n WHERE n.encounter_id = NEW.encounter_id AND n.version = NEW.source_draft_version;
  IF note_kind IS DISTINCT FROM 'ai_draft' THEN
    RAISE EXCEPTION 'a working draft is made on an AI draft' USING ERRCODE = 'check_violation';
  END IF;
  SELECT max(version) INTO src FROM notes WHERE encounter_id = NEW.encounter_id AND kind = 'ai_draft';
  IF NEW.source_draft_version <> src THEN
    RAISE EXCEPTION 'the AI draft changed: save against the latest draft' USING ERRCODE = 'check_violation';
  END IF;
  SELECT coalesce(max(revision), 0) INTO latest FROM physician_drafts WHERE encounter_id = NEW.encounter_id;
  IF NEW.revision <> latest + 1 THEN
    RAISE EXCEPTION 'revisions are consecutive: expected %', latest + 1 USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER physician_draft_rules BEFORE INSERT OR UPDATE OR DELETE ON physician_drafts
  FOR EACH ROW EXECUTE FUNCTION physician_draft_rules();

CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON physician_drafts
  FOR EACH ROW EXECUTE FUNCTION audit_write('draft_id');
ALTER TABLE physician_drafts ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON physician_drafts USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON physician_drafts TO ehr_app;   -- no UPDATE/DELETE: revisions are history
