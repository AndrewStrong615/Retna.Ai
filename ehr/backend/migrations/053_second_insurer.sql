-- A second insurer, and plans held by somebody else (a parent, a spouse). Before, the patient was asked for a share that another plan would have paid.
-- *_holder: {relation, first_name, last_name, dob}; relation = what the patient is to the holder. NULL: the plan is the patient's own. Which insurer comes first is what the clinic entered.
ALTER TABLE patients
  ADD COLUMN insurance_holder jsonb, ADD COLUMN second_payer_id text, ADD COLUMN second_member_id text, ADD COLUMN second_holder jsonb,
  ADD CONSTRAINT holders_complete CHECK (coalesce(insurance_holder ?& '{relation,first_name,last_name,dob}', true) AND coalesce(second_holder ?& '{relation,first_name,last_name,dob}', true));
GRANT SELECT (insurance_holder, second_payer_id, second_member_id, second_holder) ON patients TO ehr_worker;

-- whose plan the claim named when it was sent, next to payer_id and member_id (028)
ALTER TABLE billing_claims ADD COLUMN plan_holder jsonb;
GRANT UPDATE (plan_holder) ON billing_claims TO ehr_worker;
CREATE TRIGGER claim_plan_holder_fixed BEFORE UPDATE ON billing_claims FOR EACH ROW WHEN (NEW.plan_holder IS DISTINCT FROM OLD.plan_holder) EXECUTE FUNCTION claim_payer_fixed();

-- The second insurer's part of a visit, hanging on the claim the first one paid. A table of its own: every row of billing_claims of a visit is a version of ONE claim.
-- One row = one claim that one insurer gets: after it was sent, another try is a row of its own, and the old one stays as it was (superseded_at).
CREATE TABLE second_claims (
  second_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  encounter_id uuid NOT NULL,
  claim_id     uuid NOT NULL REFERENCES billing_claims,
  payer_id     text NOT NULL,
  member_id    text,
  plan_holder  jsonb,
  -- forwarded: the first insurer passed it on itself, so nothing is sent; closed: the patient owes what the first insurer left
  status       text NOT NULL CHECK (status IN ('review', 'pending', 'submitting', 'submitted', 'accepted', 'forwarded', 'rejected', 'error', 'paid', 'denied', 'closed')),
  status_detail text,
  original_ref text,                                 -- this insurer's number of the claim that this one replaces
  approved_at  timestamptz NOT NULL DEFAULT clock_timestamp(),      -- what the insurer gets or answers for this visit after this is not known to whoever let it go
  sent_at      timestamptz,                          -- the insurer has it, or may have it; undecided while posted_at is NULL
  superseded_at timestamptz,
  paid_amount numeric(10, 2), patient_responsibility numeric(10, 2), adjustment numeric(10, 2), denial_code text, payer_claim_number text,
  posted_at    timestamptz,
  closed_at    timestamptz,
  attempts integer NOT NULL DEFAULT 0, next_attempt_at timestamptz NOT NULL DEFAULT now(), lease_until timestamptz,
  created_at   timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  CHECK ((status = 'submitting') = (lease_until IS NOT NULL)),
  CHECK (status <> 'paid' OR posted_at IS NOT NULL), CHECK (status NOT IN ('paid', 'closed') OR patient_responsibility IS NOT NULL),
  CHECK (status NOT IN ('submitted', 'accepted', 'forwarded') OR sent_at IS NOT NULL)
);
CREATE UNIQUE INDEX second_claims_one ON second_claims (claim_id) WHERE superseded_at IS NULL;
CREATE INDEX second_claims_visit ON second_claims (encounter_id);
CREATE INDEX second_claims_open ON second_claims (next_attempt_at) WHERE status IN ('pending', 'submitting');

CREATE FUNCTION second_claim_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.superseded_at IS NOT NULL AND NEW.superseded_at IS DISTINCT FROM OLD.superseded_at OR OLD.status = 'paid' AND to_jsonb(NEW) - 'superseded_at' <> to_jsonb(OLD) - 'superseded_at' OR (NEW.claim_id, NEW.encounter_id, NEW.clinic_id) IS DISTINCT FROM (OLD.claim_id, OLD.encounter_id, OLD.clinic_id) THEN
    RAISE EXCEPTION 'what the second insurer paid is final' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER second_claim_fixed BEFORE UPDATE ON second_claims FOR EACH ROW EXECUTE FUNCTION second_claim_fixed();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON second_claims FOR EACH ROW EXECUTE FUNCTION audit_write('second_id');
ALTER TABLE second_claims ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON second_claims USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE ON second_claims TO ehr_app;
GRANT SELECT, UPDATE (status, status_detail, sent_at, attempts, next_attempt_at, lease_until) ON second_claims TO ehr_worker;

-- as claim_jobs_due (008, 009): ids only, for the worker alone
CREATE FUNCTION second_jobs_due(max_rows integer) RETURNS TABLE (clinic_id uuid, second_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT s.clinic_id, s.second_id FROM second_claims s
  WHERE (s.status = 'pending' AND s.next_attempt_at <= now()) OR (s.status = 'submitting' AND s.lease_until < now())
  ORDER BY s.next_attempt_at LIMIT max_rows
$$;
REVOKE ALL ON FUNCTION second_jobs_due(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION second_jobs_due(integer) TO ehr_worker;

-- as in 037, plus the second insurer: until it has answered the patient owes nothing for the visit (waiting = what the first insurer left), then what IT leaves; a write-off is
-- never more than what is owed, or the second insurer's payment would turn it into a credit nobody paid.
CREATE OR REPLACE VIEW visit_shares WITH (security_invoker = true) AS
  SELECT v.encounter_id, v.claim_id, v.patient_id, v.date_of_service, v.share, v.posted_at, v.self_pay, least(v.written_off, v.share) AS written_off, v.waiting, v.second_payer, v.second_status, v.second_paid
  FROM (
  SELECT DISTINCT ON (e.patient_id, b.encounter_id) b.encounter_id, b.claim_id, e.patient_id, e.date_of_service,
         CASE WHEN b.clearinghouse_status <> 'paid' THEN b.self_pay_amount WHEN s.status IN ('paid', 'closed') THEN s.patient_responsibility
              WHEN s.status IS NULL THEN b.patient_responsibility ELSE 0 END::numeric(10, 2) AS share,
         coalesce(CASE s.status WHEN 'paid' THEN s.posted_at WHEN 'closed' THEN s.closed_at END, b.posted_at, b.closed_at) AS posted_at,
         b.clearinghouse_status <> 'paid' AS self_pay,
         (SELECT coalesce(sum(w.amount), 0) FROM patient_payments w WHERE w.for_claim = b.claim_id AND writeoff_counts(w, b)) AS written_off,
         CASE WHEN s.status NOT IN ('paid', 'closed') THEN b.patient_responsibility ELSE 0 END::numeric(10, 2) AS waiting, s.payer_id AS second_payer, s.status AS second_status, s.paid_amount AS second_paid
  FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) LEFT JOIN second_claims s ON s.claim_id = b.claim_id AND s.superseded_at IS NULL
  WHERE (b.self_pay_amount IS NOT NULL AND self_pay_stands(b))
     OR (b.clearinghouse_status = 'paid' AND b.patient_responsibility IS NOT NULL AND b.frequency_code <> '8'
    AND CASE WHEN EXISTS (SELECT 1 FROM billing_claims v WHERE v.encounter_id = b.encounter_id AND v.frequency_code = '8')
             THEN NOT claim_cancelled(b) ELSE true END)
  ORDER BY e.patient_id, b.encounter_id, b.created_at DESC) v;

CREATE OR REPLACE VIEW patient_balances WITH (security_invoker = true) AS
  SELECT p.patient_id, s.owed - r.received - s.written_off AS balance, s.owed, r.received,
         (SELECT min(posted_at)::date FROM (SELECT posted_at, sum(share - written_off) OVER (ORDER BY posted_at, encounter_id) AS so_far
            FROM visit_shares v WHERE v.patient_id = p.patient_id) o WHERE so_far > r.received) AS owed_since,
         s.written_off, s.waiting
  FROM patients p,
       LATERAL (SELECT coalesce(sum(share), 0) AS owed, coalesce(sum(written_off), 0) AS written_off, coalesce(sum(waiting), 0) AS waiting FROM visit_shares v WHERE v.patient_id = p.patient_id) s,
       LATERAL (SELECT coalesce(sum(amount), 0) AS received FROM patient_payments y WHERE y.patient_id = p.patient_id AND method <> 'writeoff') r;

-- for the worker, which may not read payments: is this the claim that the patient's account counts now?
CREATE FUNCTION claim_stands(p_encounter uuid, p_claim uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM visit_shares WHERE encounter_id = p_encounter AND claim_id = p_claim AND NOT self_pay)
$$;
REVOKE ALL ON FUNCTION claim_stands(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION claim_stands(uuid, uuid) TO ehr_worker;

-- as in 028, and what the insurer answered as the SECOND one since this claim was made (the clinic has changed the order)
CREATE OR REPLACE FUNCTION claim_outdated(c billing_claims) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM billing_claims o WHERE o.encounter_id = c.encounter_id AND o.claim_id <> c.claim_id
                 AND NOT (o.clearinghouse_status = 'denied' AND coalesce(o.payer_id <> c.payer_id, false))
                 AND o.posted_at > c.created_at AND (o.payer_claim_number IS NULL OR o.payer_claim_number IS DISTINCT FROM c.original_ref))
      OR EXISTS (SELECT 1 FROM second_claims s WHERE s.encounter_id = c.encounter_id AND s.payer_id = c.payer_id AND c.frequency_code = '1' AND s.posted_at > c.created_at)
$$;

-- as in 048, with the new columns
CREATE OR REPLACE FUNCTION chart_fill(p_patient uuid, p_values jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE c record;
BEGIN
  FOR c IN SELECT * FROM jsonb_each(p_values) LOOP      -- {column: [before, after]}
    IF c.key NOT IN ('sex', 'phone', 'email', 'address_line', 'city', 'state', 'zip', 'emergency_contact', 'insurance_payer_id', 'insurance_member_id', 'language', 'needs_interpreter',
                     'primary_care_name', 'primary_care_contact', 'referring_name', 'referring_contact', 'insurance_holder', 'second_payer_id', 'second_member_id', 'second_holder') THEN
      RAISE EXCEPTION 'column % is not taken over', c.key;
    END IF;
    EXECUTE format('UPDATE patients SET %1$I = (jsonb_populate_record(NULL::patients, jsonb_build_object(%1$L, $1 -> 1))).%1$I WHERE patient_id = $2', c.key)
      USING c.value, p_patient;
  END LOOP;
END $$;
