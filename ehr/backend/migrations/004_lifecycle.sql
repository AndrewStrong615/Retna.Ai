-- Phase 5: the prepared encounter and the full visit lifecycle.
-- Longitudinal chart (allergies, medications, problems), front-desk role, fuller exam, versioned notes,
-- follow-up tasks, claim review policy + acknowledgements, physician-time telemetry.
-- Same rules: clinic_id on every row, RLS, composite FKs, writes audited by triggers.

ALTER TABLE users DROP CONSTRAINT users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check
  CHECK (role IN ('provider', 'technician', 'frontdesk', 'biller', 'admin'));

ALTER TABLE patients ADD COLUMN phone text, ADD COLUMN email text, ADD COLUMN address_line text,
  ADD COLUMN city text, ADD COLUMN state text, ADD COLUMN zip text, ADD COLUMN emergency_contact text;

-- Chart lists. source says where a row came from (intake form, the physician at a visit, an import);
-- recorded_at is when. Nothing here is written by the AI on its own: rows come from people or from a signed note.
CREATE TABLE allergies (
  allergy_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL,
  patient_id  uuid NOT NULL,
  substance   text NOT NULL,
  reaction    text,
  severity    text CHECK (severity IN ('mild', 'moderate', 'severe')),
  source      text NOT NULL DEFAULT 'staff',
  recorded_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);

CREATE TABLE medications (
  med_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL,
  patient_id   uuid NOT NULL,
  encounter_id uuid,                                   -- the visit that prescribed it, if any
  name         text NOT NULL,
  eye          text CHECK (eye IN ('OD', 'OS', 'OU', 'NA')) DEFAULT 'NA',
  sig          text,                                   -- e.g. "1 drop qHS"
  status       text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'stopped')),
  erx_status   text NOT NULL DEFAULT 'not-sent'        -- not-sent: eRx adapter not configured; never faked
               CHECK (erx_status IN ('not-sent', 'sent', 'failed', 'n/a')),
  source       text NOT NULL DEFAULT 'staff',
  recorded_at  timestamptz NOT NULL DEFAULT now(),
  stopped_at   timestamptz,
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);

CREATE TABLE problems (
  problem_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL,
  patient_id   uuid NOT NULL,
  encounter_id uuid,
  code         text,                                   -- ICD-10-CM
  description  text NOT NULL,
  eye          text CHECK (eye IN ('OD', 'OS', 'OU', 'NA')) DEFAULT 'NA',
  status       text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'resolved')),
  source       text NOT NULL DEFAULT 'staff',
  recorded_at  timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);

-- Fuller exam (brief section 4C) and technician extras.
ALTER TABLE clinical_findings ADD COLUMN va_cc_od text, ADD COLUMN va_cc_os text,
  ADD COLUMN pupils_od text, ADD COLUMN pupils_os text, ADD COLUMN eom text,
  ADD COLUMN visual_fields_od text, ADD COLUMN visual_fields_os text,
  ADD COLUMN iris_od text, ADD COLUMN iris_os text, ADD COLUMN vitreous_od text, ADD COLUMN vitreous_os text,
  ADD COLUMN vessels_od text, ADD COLUMN vessels_os text;

-- Encounter timeline + telemetry (no PHI: durations and counts only).
ALTER TABLE encounters ADD COLUMN intake_done_at timestamptz, ADD COLUMN signed_at timestamptz,
  ADD COLUMN signed_by uuid REFERENCES users, ADD COLUMN physician_seconds integer,
  ADD COLUMN edits integer, ADD COLUMN uncertain_count integer;

-- Every version of the note: the AI draft (with its transcript and model), the signed note, amendments.
-- Append-only for the API role: a signed version is never changed, a correction is a new 'amendment' row.
CREATE TABLE notes (
  note_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL,
  encounter_id uuid NOT NULL,
  version      integer NOT NULL,
  kind         text NOT NULL CHECK (kind IN ('ai_draft', 'signed', 'amendment')),
  transcript   text,                                   -- original dictation (not de-identified), kept with the note
  content      jsonb NOT NULL,                         -- findings, review items, orders, codes
  model        text,                                   -- which scribe produced the draft
  created_by   uuid REFERENCES users,
  created_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (encounter_id, version),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);

-- Outstanding work that must not get lost: orders, referrals, follow-up requests, claim reviews.
CREATE TABLE tasks (
  task_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL,
  patient_id   uuid NOT NULL,
  encounter_id uuid,
  kind         text NOT NULL CHECK (kind IN ('order', 'referral', 'follow-up', 'rx', 'claim-review')),
  title        text NOT NULL,
  eye          text CHECK (eye IN ('OD', 'OS', 'OU', 'NA')),
  role         text NOT NULL,                          -- whose queue: technician, frontdesk, biller, provider
  due_on       date,
  status       text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'cancelled')),
  created_at   timestamptz NOT NULL DEFAULT now(),
  done_at      timestamptz,
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);

-- Claims: one per encounter (a double-click or retry can never bill twice), review queue, acknowledgements.
ALTER TABLE billing_claims ADD CONSTRAINT one_claim_per_encounter UNIQUE (encounter_id);
ALTER TABLE billing_claims DROP CONSTRAINT clearinghouse_status_ok;
ALTER TABLE billing_claims ADD CONSTRAINT clearinghouse_status_ok CHECK (clearinghouse_status IN
  ('review', 'pending', 'queued', 'submitted', 'accepted', 'rejected', 'error', 'paid', 'denied'));
ALTER TABLE billing_claims ADD COLUMN review_reasons jsonb NOT NULL DEFAULT '[]',
  ADD COLUMN ack_999 text, ADD COLUMN ack_277ca text, ADD COLUMN approved_by uuid REFERENCES users;
-- Clinic policy: submit clean claims without a person (true) or send every claim to the biller (false).
ALTER TABLE clinics ADD COLUMN auto_submit_clean_claims boolean NOT NULL DEFAULT true;

CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON allergies
  FOR EACH ROW EXECUTE FUNCTION audit_write('allergy_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON medications
  FOR EACH ROW EXECUTE FUNCTION audit_write('med_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON problems
  FOR EACH ROW EXECUTE FUNCTION audit_write('problem_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON notes
  FOR EACH ROW EXECUTE FUNCTION audit_write('note_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON tasks
  FOR EACH ROW EXECUTE FUNCTION audit_write('task_id');

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['allergies', 'medications', 'problems', 'notes', 'tasks'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (clinic_id = current_clinic()) '
                   'WITH CHECK (clinic_id = current_clinic())', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE ON allergies, medications, problems, tasks TO ehr_app;
GRANT SELECT, INSERT ON notes TO ehr_app;            -- no UPDATE/DELETE: versions are permanent
