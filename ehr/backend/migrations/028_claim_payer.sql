-- Each claim remembers the insurer it was sent to. Before, the 837 always took the insurer from the patient's chart at the
-- moment of sending, so once a patient had changed plans, a corrected or taken-back claim for an older visit went to the
-- NEW insurer, carrying the OLD insurer's claim number.
-- NULL = never sent (it follows the chart), or sent before this migration (where to is not known).
ALTER TABLE billing_claims ADD COLUMN payer_id text, ADD COLUMN member_id text,
  ADD COLUMN chart_payer_id text;   -- a correction: the insurer on the chart when it was made, so what the biller knew when they chose
GRANT UPDATE (payer_id, member_id) ON billing_claims TO ehr_worker;

CREATE FUNCTION payer_key(p text) RETURNS text LANGUAGE sql IMMUTABLE AS $$ SELECT nullif(upper(btrim(p)), '') $$;

-- Written when a correction is created and at each sending (and taken back when that sending certainly failed), never otherwise; a claim that names an insurer's own number
-- (replacement, take-back) can never go to another insurer.
CREATE FUNCTION claim_payer_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT (OLD.clearinghouse_status = 'submitting' AND NEW.clearinghouse_status IN ('pending', 'error'))
     AND (NEW.clearinghouse_status <> 'submitting' OR (OLD.frequency_code <> '1' AND OLD.payer_id IS NOT NULL AND NEW.payer_id IS DISTINCT FROM OLD.payer_id)) THEN
    RAISE EXCEPTION 'the insurer of a claim is fixed; correct the claim to send it elsewhere' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER claim_payer_fixed BEFORE UPDATE ON billing_claims FOR EACH ROW
  WHEN ((NEW.payer_id, NEW.member_id) IS DISTINCT FROM (OLD.payer_id, OLD.member_id)) EXECUTE FUNCTION claim_payer_fixed();

-- as in 020, except that a DENIAL by another insurer does not stop a claim: that is why it was sent elsewhere. A payment does.
CREATE OR REPLACE FUNCTION claim_outdated(c billing_claims) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM billing_claims o WHERE o.encounter_id = c.encounter_id AND o.claim_id <> c.claim_id
                 AND NOT (o.clearinghouse_status = 'denied' AND coalesce(o.payer_id <> c.payer_id, false))
                 AND o.posted_at > c.created_at AND (o.payer_claim_number IS NULL OR o.payer_claim_number IS DISTINCT FROM c.original_ref))
$$;

-- as in 027, except that a payment without a number is only cancelled by a take-back sent to the insurer that paid it
CREATE OR REPLACE FUNCTION claim_cancelled(c billing_claims) RETURNS boolean LANGUAGE sql STABLE AS $$
  WITH RECURSIVE gone (num, asked, payer) AS (
    SELECT v.original_ref, v.created_at, v.payer_id FROM billing_claims v
      WHERE v.encounter_id = c.encounter_id AND v.frequency_code = '8' AND v.clearinghouse_status = 'paid'
    UNION SELECT v.original_ref, g.asked, g.payer FROM billing_claims v JOIN gone g ON v.payer_claim_number = g.num
        -- or its number was only typed in, when the claim that replaced it was made
        OR (v.payer_claim_number IS NULL AND EXISTS (SELECT 1 FROM billing_claims n WHERE n.replaces_claim_id = v.claim_id
            AND n.encounter_id = v.encounter_id AND n.original_ref = g.num))
      WHERE v.encounter_id = c.encounter_id AND v.original_ref IS NOT NULL)
  SELECT EXISTS (SELECT 1 FROM gone WHERE c.payer_claim_number = num OR (c.original_ref = num AND (c.clearinghouse_status <> 'paid' OR c.frequency_code = '8'))
                 -- paid, and its number was typed in for the take-back
                 OR (c.payer_claim_number IS NULL AND c.clearinghouse_status = 'paid' AND c.created_at < asked AND coalesce(c.payer_id = payer, true)
                     AND NOT EXISTS (SELECT 1 FROM billing_claims k WHERE k.encounter_id = c.encounter_id AND k.payer_claim_number = num)))
$$;
