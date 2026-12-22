-- A sent claim the payer never answers. Before: it stayed 'accepted' for good, nobody was told, and it could not be
-- replaced even when the payer said it had no such claim. Now it is overdue 30 days after it was sent, or on the day the
-- biller chose after asking the payer. An overdue claim is on the biller's list, and may be replaced like a failed one.
ALTER TABLE billing_claims ADD COLUMN check_on date;   -- the biller asked the payer: ask again on this day

CREATE FUNCTION claim_overdue(c billing_claims) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT c.superseded_at IS NULL AND c.clearinghouse_status IN ('submitted', 'accepted')
     AND current_date >= coalesce(c.check_on, coalesce(c.submitted_at, c.created_at)::date + 30)
$$;

-- as in 017, except that an overdue claim may be replaced, and that the payer's late answer to it is still recorded
CREATE OR REPLACE FUNCTION claim_content_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.superseded_at IS NOT NULL AND NOT (OLD.clearinghouse_status IN ('submitted', 'accepted')
      AND NEW.clearinghouse_status IN ('paid', 'denied') AND NEW.superseded_at = OLD.superseded_at) THEN
    RAISE EXCEPTION 'this claim was replaced by a corrected one and cannot change' USING ERRCODE = 'check_violation';
  END IF;
  -- a claim on its way to the clearinghouse, or still with the payer, cannot be replaced
  IF OLD.superseded_at IS NULL AND NEW.superseded_at IS NOT NULL AND OLD.clearinghouse_status NOT IN ('review', 'rejected', 'error', 'denied', 'paid')
     AND NOT claim_overdue(OLD) THEN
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
