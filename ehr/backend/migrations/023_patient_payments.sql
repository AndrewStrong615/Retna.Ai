-- What the patient pays. The payer's 835 says what the patient owes (billing_claims.patient_responsibility), but nothing
-- recorded a copay or payment, so nobody could say who still owed what, or was asked twice. Recorded by hand: the EHR
-- processes no cards. Append-only: a mistake is voided by a second row, never edited.
CREATE TABLE patient_payments (
  payment_id uuid PRIMARY KEY,                       -- chosen by the screen: a retried or double-clicked save is one payment
  clinic_id  uuid NOT NULL DEFAULT current_clinic(),
  patient_id uuid NOT NULL,
  kind       text NOT NULL CHECK (kind IN ('payment', 'refund', 'void')),
  amount     numeric(10, 2) NOT NULL,                -- received from the patient; negative: given back or voided
  method     text NOT NULL CHECK (method IN ('cash', 'card', 'check', 'other')),
  note       text,
  voids      uuid UNIQUE,
  taken_by   uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  taken_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (payment_id, clinic_id),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (voids, clinic_id) REFERENCES patient_payments (payment_id, clinic_id),
  CHECK ((kind = 'void') = (voids IS NOT NULL)),
  CHECK (CASE kind WHEN 'payment' THEN amount > 0 WHEN 'refund' THEN amount < 0 ELSE amount <> 0 END),
  CHECK (kind = 'payment' OR length(btrim(coalesce(note, ''))) >= 3)     -- money going back always has a reason
);
CREATE INDEX patient_payments_patient ON patient_payments (patient_id);

CREATE FUNCTION patient_payment_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION 'a recorded payment cannot be changed: void it' USING ERRCODE = 'check_violation';
  END IF;
  PERFORM 1 FROM patients WHERE patient_id = NEW.patient_id FOR UPDATE;   -- one at a time per patient: the sum below holds
  IF NEW.voids IS NOT NULL AND NOT EXISTS (SELECT 1 FROM patient_payments p WHERE p.payment_id = NEW.voids
      AND p.patient_id = NEW.patient_id AND p.amount = -NEW.amount AND p.method = NEW.method AND p.kind <> 'void') THEN
    RAISE EXCEPTION 'a void cancels exactly one payment or refund of the same patient' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.amount + (SELECT coalesce(sum(amount), 0) FROM patient_payments WHERE patient_id = NEW.patient_id) < 0 THEN
    RAISE EXCEPTION 'more would go back than the patient has paid' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER patient_payment_rules BEFORE INSERT OR UPDATE OR DELETE ON patient_payments
  FOR EACH ROW EXECUTE FUNCTION patient_payment_rules();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON patient_payments
  FOR EACH ROW EXECUTE FUNCTION audit_write('payment_id');
ALTER TABLE patient_payments ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON patient_payments USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON patient_payments TO ehr_app;

-- The patient's share of each visit: the newest version of its claim that the payer paid. While a correction waits for its
-- answer, and also when that correction is denied, the first claim's share stands: the money that claim brought is on file.
-- A visit whose claims were only ever denied leaves nothing to the patient.
CREATE INDEX billing_claims_by_encounter ON billing_claims (encounter_id);
-- patient_id leads DISTINCT ON so that a patient's filter reaches the claims; without it every balance sorts all claims
CREATE VIEW visit_shares WITH (security_invoker = true) AS
  SELECT DISTINCT ON (e.patient_id, b.encounter_id) b.encounter_id, b.claim_id, e.patient_id, e.date_of_service,
         b.patient_responsibility AS share, b.posted_at
  FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id)
  WHERE b.clearinghouse_status = 'paid' AND b.patient_responsibility IS NOT NULL
  ORDER BY e.patient_id, b.encounter_id, b.created_at DESC;

-- balance > 0: the patient owes it. < 0: paid ahead (a copay before the payer answered) or due back.
CREATE VIEW patient_balances WITH (security_invoker = true) AS
  SELECT p.patient_id, s.owed - r.received AS balance, s.owed, r.received,
         (SELECT min(posted_at)::date FROM (SELECT posted_at, sum(share) OVER (ORDER BY posted_at, encounter_id) AS so_far
            FROM visit_shares v WHERE v.patient_id = p.patient_id) o WHERE so_far > r.received) AS owed_since   -- payments cover the oldest first
  FROM patients p,
       LATERAL (SELECT coalesce(sum(share), 0) AS owed FROM visit_shares v WHERE v.patient_id = p.patient_id) s,
       LATERAL (SELECT coalesce(sum(amount), 0) AS received FROM patient_payments y WHERE y.patient_id = p.patient_id) r;
GRANT SELECT ON visit_shares, patient_balances TO ehr_app;
