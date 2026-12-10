-- Phase 4: the rest of a patient's trip through an eye clinic.
-- schedule -> check-in (insurance eligibility, 270/271) -> visit -> glasses/contacts Rx, imaging review
-- -> prior authorization for drugs/procedures -> claim -> payment or denial (835) -> recall for the next visit.
-- Same rules as phase 1: clinic_id on every row, RLS, composite FKs, writes audited by triggers.

CREATE TABLE appointments (
  appointment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id      uuid NOT NULL,
  patient_id     uuid NOT NULL,
  provider_id    uuid NOT NULL REFERENCES users,
  starts_at      timestamptz NOT NULL,
  reason         text,
  status         text NOT NULL DEFAULT 'scheduled'
                 CHECK (status IN ('scheduled', 'checked-in', 'no-show', 'cancelled')),
  encounter_id   uuid,                           -- set at check-in
  created_at     timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);

-- One row per 270/271 eligibility check (stubbed until a clearinghouse contract exists).
CREATE TABLE eligibility_checks (
  check_id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id            uuid NOT NULL,
  patient_id           uuid NOT NULL,
  payer_id             text,
  member_id            text,
  active               boolean NOT NULL,
  plan_name            text,
  copay                numeric(10, 2),
  deductible_remaining numeric(10, 2),
  detail               text,
  checked_at           timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);

-- Payers want approval before costly eye drugs/procedures (e.g. anti-VEGF injections, 67028).
CREATE TABLE prior_auths (
  auth_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL,
  patient_id  uuid NOT NULL,
  cpt_code    text NOT NULL,
  drug        text,
  eye         text CHECK (eye IN ('OD', 'OS', 'OU')),
  status      text NOT NULL DEFAULT 'requested' CHECK (status IN ('requested', 'approved', 'denied')),
  auth_number text,
  valid_until date,
  created_at  timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);

-- Glasses / contact lens prescriptions. od/os = {"sph": -2.25, "cyl": -0.5, "axis": 90, "add": 2.0}
-- (contacts also "bc" base curve, "dia" diameter, "brand").
CREATE TABLE prescriptions (
  rx_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL,
  encounter_id uuid NOT NULL,
  kind         text NOT NULL CHECK (kind IN ('glasses', 'contacts')),
  od           jsonb NOT NULL,
  os           jsonb NOT NULL,
  pd_mm        numeric(4, 1),
  notes        text,
  expires_on   date NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);

-- OCT / fundus photo / visual field: ordered (often by the technician), then read by the provider.
-- The image files themselves belong in S3 with KMS (image_key); not wired in this scaffold.
CREATE TABLE imaging_studies (
  study_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id      uuid NOT NULL,
  encounter_id   uuid NOT NULL,
  kind           text NOT NULL CHECK (kind IN ('oct_macula', 'oct_nerve', 'fundus_photo', 'visual_field')),
  eye            text NOT NULL CHECK (eye IN ('OD', 'OS', 'OU')),
  image_key      text,
  interpretation text,
  reviewed_by    uuid REFERENCES users,
  reviewed_at    timestamptz,
  created_at     timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);

-- When the patient should come back (from the signed plan: "return 4 weeks").
CREATE TABLE recalls (
  recall_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id  uuid NOT NULL,
  patient_id uuid NOT NULL,
  due_on     date NOT NULL,
  reason     text,
  status     text NOT NULL DEFAULT 'due' CHECK (status IN ('due', 'scheduled', 'done')),
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);

-- Payment posting from the payer's 835 remittance: paid, or denied with a reason code (CARC).
ALTER TABLE billing_claims ADD COLUMN paid_amount numeric(10, 2), ADD COLUMN patient_responsibility numeric(10, 2),
  ADD COLUMN adjustment numeric(10, 2), ADD COLUMN denial_code text, ADD COLUMN posted_at timestamptz;
ALTER TABLE billing_claims DROP CONSTRAINT clearinghouse_status_ok;
ALTER TABLE billing_claims ADD CONSTRAINT clearinghouse_status_ok CHECK (clearinghouse_status IN
  ('pending', 'queued', 'submitted', 'accepted', 'rejected', 'error', 'paid', 'denied'));

CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON appointments
  FOR EACH ROW EXECUTE FUNCTION audit_write('appointment_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON eligibility_checks
  FOR EACH ROW EXECUTE FUNCTION audit_write('check_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON prior_auths
  FOR EACH ROW EXECUTE FUNCTION audit_write('auth_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON prescriptions
  FOR EACH ROW EXECUTE FUNCTION audit_write('rx_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON imaging_studies
  FOR EACH ROW EXECUTE FUNCTION audit_write('study_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON recalls
  FOR EACH ROW EXECUTE FUNCTION audit_write('recall_id');

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['appointments', 'eligibility_checks', 'prior_auths', 'prescriptions',
                           'imaging_studies', 'recalls'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (clinic_id = current_clinic()) '
                   'WITH CHECK (clinic_id = current_clinic())', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE ON appointments, eligibility_checks, prior_auths, prescriptions,
  imaging_studies, recalls TO ehr_app;
