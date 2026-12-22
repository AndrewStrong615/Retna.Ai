-- Two ways a patient's account changes without an insurer: the clinic forgives part of what a patient owes (a write-off),
-- and a visit nobody insures is billed to the patient at the clinic's own fees. Both are a person's decision, never automatic.
-- The clinic's own rules, changed by its admin on the Balances page:
ALTER TABLE clinics
  ADD COLUMN writeoff_limit    numeric(8, 2) NOT NULL DEFAULT 50 CHECK (writeoff_limit >= 0),   -- per patient in 365 days; above it an admin decides
  ADD COLUMN self_pay_discount integer NOT NULL DEFAULT 0 CHECK (self_pay_discount BETWEEN 0 AND 90);   -- percent off the fees
GRANT UPDATE (writeoff_limit, self_pay_discount) ON clinics TO ehr_app;

-- A write-off is a row of the same append-only ledger. method = 'writeoff' marks it AND its void (which repeats the method),
-- so money and forgiveness are never added together: a refund cannot pay out what was only forgiven. It forgives one visit's
-- charge as it stands (for_claim). When a corrected claim replaces that charge it no longer counts: otherwise it would become a
-- credit nobody paid, and quietly swallow the next visit's share.
ALTER TABLE patient_payments
  ADD COLUMN for_claim uuid REFERENCES billing_claims,
  ADD CONSTRAINT writeoff_names_the_charge CHECK ((method = 'writeoff') = (for_claim IS NOT NULL)),
  DROP CONSTRAINT patient_payments_kind_check, DROP CONSTRAINT patient_payments_method_check,
  ADD CONSTRAINT patient_payments_kind_check CHECK (kind IN ('payment', 'refund', 'void', 'writeoff')),
  ADD CONSTRAINT patient_payments_method_check CHECK (method IN ('cash', 'card', 'check', 'other', 'writeoff')),
  ADD CONSTRAINT writeoff_is_no_money CHECK (kind = 'void' OR (kind = 'writeoff') = (method = 'writeoff')),
  ADD CONSTRAINT writeoff_lowers CHECK (kind <> 'writeoff' OR amount > 0);
CREATE INDEX writeoffs_by_claim ON patient_payments (for_claim) WHERE for_claim IS NOT NULL;

-- A visit billed to the patient: its claim is closed unsent, with what the patient owes for it.
ALTER TABLE billing_claims ADD COLUMN self_pay_amount numeric(10, 2) CHECK (self_pay_amount > 0),
  ADD CONSTRAINT self_pay_is_closed CHECK (self_pay_amount IS NULL OR closed_at IS NOT NULL);

CREATE FUNCTION self_pay_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.self_pay_amount IS DISTINCT FROM OLD.self_pay_amount AND OLD.closed_at IS NOT NULL THEN
    RAISE EXCEPTION 'this claim was closed; replace it with a corrected claim to bill it again' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER self_pay_fixed BEFORE UPDATE ON billing_claims FOR EACH ROW EXECUTE FUNCTION self_pay_fixed();

-- The patient owes that amount until a corrected claim replaces it (insurance turned up), or an insurer decides any claim of
-- the visit after all (a failed one that had arrived): from then on its answer counts, never the clinic's full fees.
CREATE FUNCTION self_pay_stands(c billing_claims) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT c.self_pay_amount IS NOT NULL AND c.superseded_at IS NULL AND NOT EXISTS (SELECT 1 FROM billing_claims d
    WHERE d.encounter_id = c.encounter_id AND (d.posted_at IS NOT NULL OR d.clearinghouse_status IN ('paid', 'denied')))
$$;

-- The insurer may answer the very claim that was billed to the patient: what was written off before that was a part of the full
-- fees, not of the share the insurer names. A void counts when the row it cancels does.
CREATE FUNCTION writeoff_counts(w patient_payments, c billing_claims) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT c.self_pay_amount IS NULL OR c.clearinghouse_status <> 'paid'
      OR coalesce((SELECT o.taken_at FROM patient_payments o WHERE o.payment_id = w.voids), w.taken_at) > c.posted_at
$$;

-- as in 027, plus visits billed to the patient
CREATE OR REPLACE VIEW visit_shares WITH (security_invoker = true) AS
  SELECT DISTINCT ON (e.patient_id, b.encounter_id) b.encounter_id, b.claim_id, e.patient_id, e.date_of_service,
         CASE WHEN b.clearinghouse_status = 'paid' THEN b.patient_responsibility ELSE b.self_pay_amount END AS share, coalesce(b.posted_at, b.closed_at) AS posted_at,
         b.clearinghouse_status <> 'paid' AS self_pay,
         (SELECT coalesce(sum(w.amount), 0) FROM patient_payments w WHERE w.for_claim = b.claim_id AND writeoff_counts(w, b)) AS written_off
  FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id)
  WHERE (b.self_pay_amount IS NOT NULL AND self_pay_stands(b))
     OR (b.clearinghouse_status = 'paid' AND b.patient_responsibility IS NOT NULL AND b.frequency_code <> '8'
    AND CASE WHEN EXISTS (SELECT 1 FROM billing_claims v WHERE v.encounter_id = b.encounter_id AND v.frequency_code = '8')
             THEN NOT claim_cancelled(b) ELSE true END)
  ORDER BY e.patient_id, b.encounter_id, b.created_at DESC;

-- as in 023; received is money only, and only a write-off of a charge that still stands counts
CREATE OR REPLACE VIEW patient_balances WITH (security_invoker = true) AS
  SELECT p.patient_id, s.owed - r.received - s.written_off AS balance, s.owed, r.received,
         (SELECT min(posted_at)::date FROM (SELECT posted_at, sum(share - written_off) OVER (ORDER BY posted_at, encounter_id) AS so_far
            FROM visit_shares v WHERE v.patient_id = p.patient_id) o WHERE so_far > r.received) AS owed_since,
         s.written_off
  FROM patients p,
       LATERAL (SELECT coalesce(sum(share), 0) AS owed, coalesce(sum(written_off), 0) AS written_off FROM visit_shares v WHERE v.patient_id = p.patient_id) s,
       LATERAL (SELECT coalesce(sum(amount), 0) AS received FROM patient_payments y WHERE y.patient_id = p.patient_id AND method <> 'writeoff') r;

CREATE OR REPLACE FUNCTION patient_payment_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  who   text;
  most  numeric;
  given numeric;
BEGIN
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION 'a recorded payment cannot be changed: void it' USING ERRCODE = 'check_violation';
  END IF;
  PERFORM 1 FROM patients WHERE patient_id = NEW.patient_id FOR UPDATE;   -- one at a time per patient: the sums below hold
  IF NEW.voids IS NOT NULL AND NOT EXISTS (SELECT 1 FROM patient_payments p WHERE p.payment_id = NEW.voids
      AND p.patient_id = NEW.patient_id AND p.amount = -NEW.amount AND p.method = NEW.method AND p.for_claim IS NOT DISTINCT FROM NEW.for_claim AND p.kind <> 'void') THEN
    RAISE EXCEPTION 'a void cancels exactly one payment or refund of the same patient' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.amount + (SELECT coalesce(sum(amount), 0) FROM patient_payments
                   WHERE patient_id = NEW.patient_id AND (method = 'writeoff') = (NEW.method = 'writeoff')) < 0 THEN
    RAISE EXCEPTION 'more would go back than the patient has paid' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.method = 'writeoff' THEN
    SELECT role INTO who FROM users WHERE user_id = NEW.taken_by;
    IF who IS NULL OR who NOT IN ('biller', 'admin') THEN
      RAISE EXCEPTION 'only a biller or an administrator can write off a balance or take that back' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  IF NEW.kind = 'writeoff' THEN
    IF NOT EXISTS (SELECT 1 FROM visit_shares v WHERE v.claim_id = NEW.for_claim AND v.patient_id = NEW.patient_id AND NEW.amount <= v.share - v.written_off) THEN
      RAISE EXCEPTION 'more than this visit still costs the patient cannot be written off; reload the page' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.amount > (SELECT balance FROM patient_balances WHERE patient_id = NEW.patient_id) THEN
      RAISE EXCEPTION 'more than the patient owes now cannot be written off' USING ERRCODE = 'check_violation';
    END IF;
    SELECT writeoff_limit INTO most FROM clinics WHERE clinic_id = NEW.clinic_id;
    SELECT coalesce(sum(amount), 0) INTO given FROM patient_payments p WHERE patient_id = NEW.patient_id AND kind = 'writeoff'
      AND EXISTS (SELECT 1 FROM visit_shares v JOIN billing_claims b USING (claim_id) WHERE v.patient_id = NEW.patient_id AND v.claim_id = p.for_claim AND writeoff_counts(p, b)) AND taken_at > now() - interval '365 days' AND NOT EXISTS (SELECT 1 FROM patient_payments v WHERE v.voids = p.payment_id);
    IF who <> 'admin' AND given + NEW.amount > most THEN
      RAISE EXCEPTION 'an administrator must write this off: a biller may write off $% per patient in a year, and $% is used', most, given
        USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$;

-- as in 020, plus rejected: "duplicate of a claim already received" means an earlier try did reach the insurer, and it may still answer
CREATE OR REPLACE FUNCTION claim_content_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.superseded_at IS NOT NULL AND NOT (OLD.clearinghouse_status IN ('submitted', 'accepted', 'error', 'rejected')
      AND NEW.clearinghouse_status IN ('paid', 'denied') AND (NEW.superseded_at, NEW.submitted_at, NEW.clearinghouse_ref)
      IS NOT DISTINCT FROM (OLD.superseded_at, OLD.submitted_at, OLD.clearinghouse_ref)) THEN
    RAISE EXCEPTION 'this claim was replaced by a corrected one and cannot change' USING ERRCODE = 'check_violation';
  END IF;
  -- a claim on its way to the clearinghouse, or still with the payer, cannot be replaced
  IF OLD.superseded_at IS NULL AND NEW.superseded_at IS NOT NULL AND OLD.clearinghouse_status NOT IN ('review', 'rejected', 'error', 'denied', 'paid')
     AND NOT claim_late(OLD) THEN
    RAISE EXCEPTION 'a % claim cannot be replaced yet', OLD.clearinghouse_status USING ERRCODE = 'check_violation';
  END IF;
  IF (NEW.cpt_codes, NEW.icd10_codes, NEW.modifiers, NEW.total_charges, NEW.encounter_id, NEW.clinic_id,
      NEW.environment, NEW.coding_version, NEW.review_reasons, NEW.replaces_claim_id, NEW.correction_reason,
      NEW.corrected_by, NEW.frequency_code, NEW.original_ref, NEW.prior_auth_number)
     IS DISTINCT FROM
     (OLD.cpt_codes, OLD.icd10_codes, OLD.modifiers, OLD.total_charges, OLD.encounter_id, OLD.clinic_id,
      OLD.environment, OLD.coding_version, OLD.review_reasons, OLD.replaces_claim_id, OLD.correction_reason,
      OLD.corrected_by, OLD.frequency_code, OLD.original_ref, OLD.prior_auth_number) THEN
    RAISE EXCEPTION 'claim codes and charges are fixed at signing; replace the claim with a corrected claim'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
