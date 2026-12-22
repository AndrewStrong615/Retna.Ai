-- Each claim remembers the insurer it was sent to. Before, the 837 always took the insurer from the patient's chart at the
-- moment of sending, so once a patient had changed plans, a corrected or taken-back claim for an older visit went to the
-- NEW insurer, carrying the OLD insurer's claim number.
-- NULL = never sent (it follows the chart), or sent before this migration (where to is not known).
ALTER TABLE billing_claims ADD COLUMN payer_id text, ADD COLUMN member_id text;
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
