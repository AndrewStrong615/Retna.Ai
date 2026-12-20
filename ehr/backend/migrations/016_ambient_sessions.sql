-- Ambient encounter sessions (app/ambient_ehr.py, docs/AMBIENT_EHR_API.md). Used only when AMBIENT_ENABLED=1; with the flag
-- off these tables stay empty and every rule below is inert (the sign trigger finds nothing).
--
-- 1. ambient_sessions: one row per recording session of an encounter. The engine's whole session state (transcript store,
--    consent log, identity holds and resolutions) is kept ENCRYPTED in `snapshot` (pgp_sym_encrypt, key held by the API,
--    never in the database) and set to NULL on discard, consent withdrawal, signing and expiry. No audio is ever stored.
-- 2. ambient_identity_holds: every wrong-patient hold the engine registered, with its status, kept APART from the snapshot
--    so a hold outlives restarts, reconnects, transcript revisions, discards and the snapshot itself. Status only moves
--    forward (open -> resolved | wrong_patient_confirmed, resolved -> wrong_patient_confirmed); only the encounter's provider
--    resolves. No hold words here (they are transcript content: only in the encrypted snapshot).
-- 3. ambient_finalizations: which AI draft (notes.version) was made from which session state. Append-only.
-- 4. Signing guard (trigger on encounters, race-free: signing UPDATEs the encounter row, every ambient writer holds it
--    FOR UPDATE / FOR SHARE first): no signature while a session records, while a hold is open / confirmed wrong, from a
--    discarded / withdrawn session's draft, or from a draft its session has moved past. Signing closes the sessions.
-- 5. ambient_redact_draft: erase an unsigned AI draft made from a discarded / withdrawn session (notes are otherwise
--    append-only for the API role). 6. ambient_purge: the worker erases expired snapshots.

-- named audit events for the session lifecycle (consent given, paused, ..., identity resolved, finalized): ids only
ALTER TABLE audit_logs DROP CONSTRAINT audit_logs_action_check;
ALTER TABLE audit_logs ADD CONSTRAINT audit_logs_action_check CHECK (action IN
  ('CREATE', 'READ', 'UPDATE', 'DELETE', 'SIGN', 'AMEND', 'APPROVE', 'ADMIN', 'FAILED', 'CLAIM', 'AUTH', 'AMBIENT'));

CREATE TABLE ambient_sessions (
  session_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id           uuid NOT NULL,
  encounter_id        uuid NOT NULL,
  patient_id          uuid NOT NULL,                  -- copied from the encounter, checked by the trigger
  provider_id         uuid NOT NULL REFERENCES users, -- the encounter's provider
  state               text NOT NULL CHECK (state IN ('recording', 'paused', 'stopped', 'discarded', 'withdrawn', 'closed')),
  consent_given_by    text NOT NULL CHECK (consent_given_by IN ('patient', 'guardian', 'representative')),
  consent_method      text NOT NULL CHECK (consent_method IN ('verbal', 'written', 'electronic')),
  consent_recorded_by uuid NOT NULL REFERENCES users,
  request_id          uuid NOT NULL,                  -- idempotency key of the start request
  snapshot            bytea,                          -- encrypted engine state; NULL once erased
  transcript_revision integer NOT NULL DEFAULT 0 CHECK (transcript_revision >= 0),
  identity_version    integer NOT NULL DEFAULT 0 CHECK (identity_version >= 0),
  segments            integer NOT NULL DEFAULT 0 CHECK (segments >= 0),
  row_version         integer NOT NULL DEFAULT 1,
  provider_kind       text NOT NULL,                  -- 'simulated' | 'anthropic': which extractor this session uses
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  expires_at          timestamptz NOT NULL,
  ended_at            timestamptz,
  end_reason          text CHECK (end_reason IN ('discarded', 'withdrawn', 'signed', 'expired')),
  UNIQUE (encounter_id, request_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  CHECK (state IN ('recording', 'paused', 'stopped') OR snapshot IS NULL),   -- a closed session holds no transcript
  CHECK (expires_at > created_at)
);
-- one session can record at a time per visit (stopped ones may stay, e.g. one finalized earlier)
CREATE UNIQUE INDEX ambient_sessions_one_live ON ambient_sessions (encounter_id) WHERE state IN ('recording', 'paused');
CREATE INDEX ambient_sessions_encounter ON ambient_sessions (encounter_id, created_at DESC);
CREATE INDEX ambient_sessions_expiry ON ambient_sessions (expires_at) WHERE snapshot IS NOT NULL;

CREATE FUNCTION ambient_session_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE e record;
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'ambient sessions are kept as a record (their transcript is erased instead)' USING ERRCODE = 'check_violation';
  END IF;
  SELECT status, patient_id, provider_id, clinic_id INTO e FROM encounters WHERE encounter_id = NEW.encounter_id FOR SHARE;
  IF TG_OP = 'INSERT' THEN
    IF e.status NOT IN ('queued', 'in-progress') THEN
      RAISE EXCEPTION 'encounter is signed: no ambient session can start' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.patient_id IS DISTINCT FROM e.patient_id OR NEW.provider_id IS DISTINCT FROM e.provider_id
       OR NEW.consent_recorded_by IS DISTINCT FROM e.provider_id THEN
      RAISE EXCEPTION 'an ambient session belongs to its encounter''s patient and provider' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.state <> 'recording' OR NEW.row_version <> 1 THEN
      RAISE EXCEPTION 'an ambient session starts recording, after consent' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  -- UPDATE
  IF (to_jsonb(NEW) - ARRAY['state', 'snapshot', 'transcript_revision', 'identity_version', 'segments', 'row_version',
                            'updated_at', 'ended_at', 'end_reason'])
     IS DISTINCT FROM
     (to_jsonb(OLD) - ARRAY['state', 'snapshot', 'transcript_revision', 'identity_version', 'segments', 'row_version',
                            'updated_at', 'ended_at', 'end_reason']) THEN
    RAISE EXCEPTION 'an ambient session''s encounter, patient, provider and consent cannot change' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.row_version <> OLD.row_version + 1 THEN
    RAISE EXCEPTION 'ambient session changed concurrently (row version)' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.state IN ('discarded', 'withdrawn', 'closed') THEN
    -- final: only a later withdrawal of a discarded session is recorded; nothing comes back
    IF NOT (OLD.state = 'discarded' AND NEW.state = 'withdrawn') OR NEW.snapshot IS NOT NULL THEN
      RAISE EXCEPTION 'this ambient session has ended' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  IF e.status NOT IN ('queued', 'in-progress') AND NOT (NEW.state IN ('closed', 'withdrawn') AND NEW.snapshot IS NULL) THEN
    RAISE EXCEPTION 'encounter is signed: its ambient session can only be closed' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.transcript_revision < OLD.transcript_revision OR NEW.identity_version < OLD.identity_version THEN
    RAISE EXCEPTION 'ambient session state cannot go back to an older version' USING ERRCODE = 'check_violation';
  END IF;
  NEW.updated_at := now();
  RETURN NEW;
END $$;
CREATE TRIGGER ambient_session_rules BEFORE INSERT OR UPDATE OR DELETE ON ambient_sessions
  FOR EACH ROW EXECUTE FUNCTION ambient_session_rules();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON ambient_sessions
  FOR EACH ROW EXECUTE FUNCTION audit_write('session_id');

CREATE TABLE ambient_identity_holds (
  clinic_id       uuid NOT NULL,
  session_id      uuid NOT NULL REFERENCES ambient_sessions,
  encounter_id    uuid NOT NULL,
  hold_id         text NOT NULL CHECK (hold_id ~ '^idh_[a-z0-9_]{1,60}$'),
  status          text NOT NULL CHECK (status IN ('open', 'resolved', 'wrong_patient_confirmed')),
  resolved_by     uuid REFERENCES users,
  resolved_at     timestamptz,
  auth_session_id uuid,                     -- the signed-in session the resolution came from
  request_id      text,                     -- idempotency key of the resolution
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (session_id, hold_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  CHECK ((status = 'open') = (resolved_by IS NULL) AND (status = 'open') = (resolved_at IS NULL))
);
CREATE INDEX ambient_identity_holds_encounter ON ambient_identity_holds (encounter_id) WHERE status <> 'resolved';

CREATE FUNCTION ambient_hold_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s record;
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'identity holds are permanent' USING ERRCODE = 'check_violation';
  END IF;
  SELECT a.encounter_id, a.provider_id, a.clinic_id INTO s FROM ambient_sessions a WHERE a.session_id = NEW.session_id;
  IF NEW.encounter_id IS DISTINCT FROM s.encounter_id OR NEW.clinic_id IS DISTINCT FROM s.clinic_id THEN
    RAISE EXCEPTION 'an identity hold belongs to its session''s encounter' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status <> 'open' AND NEW.resolved_by IS DISTINCT FROM s.provider_id THEN
    RAISE EXCEPTION 'only the encounter''s provider can resolve an identity hold' USING ERRCODE = 'check_violation';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF NEW.hold_id <> OLD.hold_id OR NEW.session_id <> OLD.session_id OR NEW.created_at <> OLD.created_at THEN
      RAISE EXCEPTION 'an identity hold cannot move' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status = OLD.status THEN
      IF (to_jsonb(NEW) - 'updated_at') IS DISTINCT FROM (to_jsonb(OLD) - 'updated_at') THEN
        RAISE EXCEPTION 'a resolved identity hold cannot be changed' USING ERRCODE = 'check_violation';
      END IF;
    ELSIF NOT ((OLD.status = 'open' AND NEW.status IN ('resolved', 'wrong_patient_confirmed'))
               OR (OLD.status = 'resolved' AND NEW.status = 'wrong_patient_confirmed')) THEN
      RAISE EXCEPTION 'identity hold status % cannot become %', OLD.status, NEW.status USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  NEW.updated_at := now();
  RETURN NEW;
END $$;
CREATE TRIGGER ambient_hold_rules BEFORE INSERT OR UPDATE OR DELETE ON ambient_identity_holds
  FOR EACH ROW EXECUTE FUNCTION ambient_hold_rules();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON ambient_identity_holds
  FOR EACH ROW EXECUTE FUNCTION audit_write('session_id');

CREATE TABLE ambient_finalizations (
  clinic_id           uuid NOT NULL,
  encounter_id        uuid NOT NULL,
  note_version        integer NOT NULL,
  session_id          uuid NOT NULL REFERENCES ambient_sessions,
  request_id          uuid NOT NULL,
  transcript_revision integer NOT NULL,
  identity_version    integer NOT NULL,
  transcript_digest   text NOT NULL,
  created_by          uuid NOT NULL REFERENCES users,
  created_at          timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (encounter_id, note_version),
  UNIQUE (session_id, request_id),
  FOREIGN KEY (encounter_id, note_version) REFERENCES notes (encounter_id, version),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);
CREATE INDEX ambient_finalizations_session ON ambient_finalizations (session_id, transcript_revision, identity_version);

CREATE FUNCTION ambient_finalization_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s record; kind text; latest integer;
BEGIN
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION 'ambient finalizations are permanent' USING ERRCODE = 'check_violation';
  END IF;
  SELECT a.encounter_id, a.state, a.provider_id, a.transcript_revision, a.identity_version INTO s
    FROM ambient_sessions a WHERE a.session_id = NEW.session_id;
  IF s.encounter_id IS DISTINCT FROM NEW.encounter_id OR NEW.created_by IS DISTINCT FROM s.provider_id THEN
    RAISE EXCEPTION 'a finalization belongs to its session''s encounter and provider' USING ERRCODE = 'check_violation';
  END IF;
  IF s.state NOT IN ('recording', 'paused', 'stopped') THEN
    RAISE EXCEPTION 'this ambient session has ended: it cannot produce a draft' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.transcript_revision <> s.transcript_revision OR NEW.identity_version <> s.identity_version THEN
    RAISE EXCEPTION 'the ambient session changed: finalize again' USING ERRCODE = 'check_violation';
  END IF;
  SELECT n.kind INTO kind FROM notes n WHERE n.encounter_id = NEW.encounter_id AND n.version = NEW.note_version;
  SELECT max(version) INTO latest FROM notes WHERE encounter_id = NEW.encounter_id AND notes.kind = 'ai_draft';
  IF kind IS DISTINCT FROM 'ai_draft' OR NEW.note_version <> latest THEN
    RAISE EXCEPTION 'a finalization records the latest AI draft' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ambient_finalization_rules BEFORE INSERT OR UPDATE OR DELETE ON ambient_finalizations
  FOR EACH ROW EXECUTE FUNCTION ambient_finalization_rules();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON ambient_finalizations
  FOR EACH ROW EXECUTE FUNCTION audit_write('session_id');

-- 4. signing guard ------------------------------------------------------------------------------------------------
CREATE FUNCTION encounter_sign_ambient_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE latest integer; f record;
BEGIN
  IF EXISTS (SELECT 1 FROM ambient_sessions WHERE encounter_id = NEW.encounter_id AND state IN ('recording', 'paused')) THEN
    RAISE EXCEPTION 'an ambient recording of this visit is still running: stop it, then sign' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM ambient_identity_holds h JOIN ambient_sessions s USING (session_id)
             WHERE h.encounter_id = NEW.encounter_id AND h.status <> 'resolved' AND s.state = 'stopped') THEN
    RAISE EXCEPTION 'a patient-identity hold of this visit''s ambient session is not resolved: resolve it, then sign'
      USING ERRCODE = 'check_violation';
  END IF;
  SELECT max(version) INTO latest FROM notes WHERE encounter_id = NEW.encounter_id AND kind = 'ai_draft';
  SELECT fz.transcript_revision AS frev, fz.identity_version AS fid, s.state, s.transcript_revision AS srev,
         s.identity_version AS sid, s.session_id INTO f
    FROM ambient_finalizations fz JOIN ambient_sessions s USING (session_id)
    WHERE fz.encounter_id = NEW.encounter_id AND fz.note_version = latest;
  IF FOUND THEN
    IF f.state IN ('discarded', 'withdrawn') THEN
      RAISE EXCEPTION 'the latest draft came from an ambient session that was discarded or whose consent was withdrawn: '
        'make a new draft' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM ambient_identity_holds WHERE session_id = f.session_id AND status <> 'resolved') THEN
      RAISE EXCEPTION 'a patient-identity hold of the ambient session behind the latest draft is not resolved'
        USING ERRCODE = 'check_violation';
    END IF;
    IF f.state <> 'closed' AND (f.srev <> f.frev OR f.sid <> f.fid) THEN
      RAISE EXCEPTION 'the ambient session changed after the latest draft was made (more speech, a revision or an identity '
        'decision): finalize it again, then sign' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER encounter_sign_ambient_guard BEFORE UPDATE OF status ON encounters
  FOR EACH ROW WHEN (NEW.status IN ('signed', 'billed') AND OLD.status NOT IN ('signed', 'billed'))
  EXECUTE FUNCTION encounter_sign_ambient_guard();

CREATE FUNCTION encounter_sign_closes_ambient() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE ambient_sessions SET state = 'closed', snapshot = NULL, row_version = row_version + 1, ended_at = now(),
         end_reason = 'signed'
   WHERE encounter_id = NEW.encounter_id AND state IN ('recording', 'paused', 'stopped');
  RETURN NULL;
END $$;
CREATE TRIGGER encounter_sign_closes_ambient AFTER UPDATE OF status ON encounters
  FOR EACH ROW WHEN (NEW.status IN ('signed', 'billed') AND OLD.status NOT IN ('signed', 'billed'))
  EXECUTE FUNCTION encounter_sign_closes_ambient();

-- 5. erasing an unsigned AI draft of a discarded / withdrawn session ------------------------------------------------
-- notes are append-only for ehr_app (no UPDATE grant); this narrow definer function is the one exception. It refuses
-- unless the draft was made by an ambient session of the caller's clinic that has ended by discard / withdrawal, and the
-- visit is not signed. `p_content` replaces the content (the API passes an empty draft marked redacted).
CREATE FUNCTION ambient_redact_draft(p_encounter uuid, p_version integer, p_content jsonb) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF p_content->>'redacted' IS DISTINCT FROM 'true' THEN
    RAISE EXCEPTION 'redacted content must be marked redacted' USING ERRCODE = 'check_violation';
  END IF;
  IF NOT EXISTS (
      SELECT 1 FROM ambient_finalizations fz JOIN ambient_sessions s USING (session_id)
        JOIN encounters e ON e.encounter_id = fz.encounter_id
       WHERE fz.encounter_id = p_encounter AND fz.note_version = p_version
         AND fz.clinic_id = current_clinic() AND s.state IN ('discarded', 'withdrawn')
         AND e.status IN ('queued', 'in-progress')) THEN
    RETURN false;
  END IF;
  UPDATE notes SET transcript = '', content = p_content
   WHERE encounter_id = p_encounter AND version = p_version AND kind = 'ai_draft';
  RETURN true;
END $$;
REVOKE ALL ON FUNCTION ambient_redact_draft(uuid, integer, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ambient_redact_draft(uuid, integer, jsonb) TO ehr_app;

-- 6. retention ------------------------------------------------------------------------------------------------------
CREATE FUNCTION ambient_purge() RETURNS integer
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  WITH gone AS (
    UPDATE ambient_sessions SET snapshot = NULL, row_version = row_version + 1,
           state = CASE WHEN state IN ('recording', 'paused', 'stopped') THEN 'closed' ELSE state END,
           ended_at = coalesce(ended_at, now()), end_reason = coalesce(end_reason, 'expired')
     WHERE snapshot IS NOT NULL AND expires_at < clock_timestamp()
    RETURNING 1)
  SELECT count(*)::int FROM gone
$$;
REVOKE ALL ON FUNCTION ambient_purge() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ambient_purge() TO ehr_worker;

ALTER TABLE ambient_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE ambient_identity_holds ENABLE ROW LEVEL SECURITY;
ALTER TABLE ambient_finalizations ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON ambient_sessions USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
CREATE POLICY tenant ON ambient_identity_holds USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
CREATE POLICY tenant ON ambient_finalizations USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE ON ambient_sessions TO ehr_app;            -- no DELETE: kept as a record
GRANT SELECT, INSERT, UPDATE ON ambient_identity_holds TO ehr_app;      -- no DELETE; status moves forward only
GRANT SELECT, INSERT ON ambient_finalizations TO ehr_app;               -- append-only
