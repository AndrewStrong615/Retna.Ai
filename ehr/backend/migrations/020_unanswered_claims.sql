-- A sent claim the payer never answers. Before: it stayed 'accepted' for good, nobody was told, and it could not be
-- replaced even when the payer said it had no such claim. Now it is overdue 30 days after it was sent, or on the day the
-- biller chose after asking the payer. An overdue claim is on the biller's list, and may be replaced like a failed one.
ALTER TABLE billing_claims ADD COLUMN check_on date;   -- the biller asked the payer: ask again on this day

CREATE FUNCTION claim_overdue(c billing_claims) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT c.superseded_at IS NULL AND c.clearinghouse_status IN ('submitted', 'accepted')
     AND current_date >= coalesce(c.check_on, coalesce(c.submitted_at, c.created_at)::date + 30)
$$;

-- overdue now, or the biller asked about it and the payer's answer may come any day: then it may be replaced, or put off again
CREATE FUNCTION claim_late(c billing_claims) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT claim_overdue(c) OR (c.superseded_at IS NULL AND c.clearinghouse_status IN ('submitted', 'accepted') AND c.check_on IS NOT NULL)
$$;

-- the payer decided an earlier version of this claim after this one was made, and this one does not name that decision by
-- its number: sent like this it would be a duplicate. Checked at approval and resend, and by the worker right before sending
CREATE FUNCTION claim_outdated(c billing_claims) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM billing_claims o WHERE o.encounter_id = c.encounter_id AND o.claim_id <> c.claim_id
                 AND o.posted_at > c.created_at AND (o.payer_claim_number IS NULL OR o.payer_claim_number IS DISTINCT FROM c.original_ref))
$$;

-- as in 017, except that a late claim may be replaced, and that the payer's answer to it (or to a failed one) is still recorded, once
CREATE OR REPLACE FUNCTION claim_content_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.superseded_at IS NOT NULL AND NOT (OLD.clearinghouse_status IN ('submitted', 'accepted', 'error')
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
