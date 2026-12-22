-- Taking back a claim the payer paid but that should never have been billed (wrong patient, visit entered twice). Before,
-- a paid claim could only be replaced by another bill, so the overpayment stayed. X12 CLM05-3 = 8 tells the payer to
-- cancel the claim named in REF*F8 and take its money back. Like a correction it is a new row that waits for approval.
ALTER TABLE billing_claims
  DROP CONSTRAINT billing_claims_frequency_code_check,
  ADD CONSTRAINT billing_claims_frequency_code_check CHECK (frequency_code IN ('1', '7', '8')),
  DROP CONSTRAINT replacement_names_original,
  ADD CONSTRAINT replacement_names_original CHECK ((frequency_code <> '1') = (original_ref IS NOT NULL));

-- Cancelled at the payer by a processed take-back: the claim it named, the ones that claim had replaced (by number), and
-- whatever else was only ever meant to replace them. Another payment of the same visit is not touched: it still stands.
CREATE FUNCTION claim_cancelled(c billing_claims) RETURNS boolean LANGUAGE sql STABLE AS $$
  WITH RECURSIVE gone (num, asked) AS (
    SELECT v.original_ref, v.created_at FROM billing_claims v
      WHERE v.encounter_id = c.encounter_id AND v.frequency_code = '8' AND v.clearinghouse_status = 'paid'
    UNION SELECT v.original_ref, g.asked FROM billing_claims v JOIN gone g ON v.payer_claim_number = g.num
        -- or its number was only typed in, when the claim that replaced it was made
        OR (v.payer_claim_number IS NULL AND EXISTS (SELECT 1 FROM billing_claims n WHERE n.replaces_claim_id = v.claim_id
            AND n.encounter_id = v.encounter_id AND n.original_ref = g.num))
      WHERE v.encounter_id = c.encounter_id AND v.original_ref IS NOT NULL)
  SELECT EXISTS (SELECT 1 FROM gone WHERE c.payer_claim_number = num OR (c.original_ref = num AND (c.clearinghouse_status <> 'paid' OR c.frequency_code = '8'))
                 -- paid, and its number was typed in for the take-back
                 OR (c.payer_claim_number IS NULL AND c.clearinghouse_status = 'paid' AND c.created_at < asked
                     AND NOT EXISTS (SELECT 1 FROM billing_claims k WHERE k.encounter_id = c.encounter_id AND k.payer_claim_number = num)))
$$;
CREATE INDEX voids_by_encounter ON billing_claims (encounter_id) WHERE frequency_code = '8';

-- as in 023, without what was taken back
CREATE OR REPLACE VIEW visit_shares WITH (security_invoker = true) AS
  SELECT DISTINCT ON (e.patient_id, b.encounter_id) b.encounter_id, b.claim_id, e.patient_id, e.date_of_service,
         b.patient_responsibility AS share, b.posted_at
  FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id)
  WHERE b.clearinghouse_status = 'paid' AND b.patient_responsibility IS NOT NULL AND b.frequency_code <> '8'
    AND CASE WHEN EXISTS (SELECT 1 FROM billing_claims v WHERE v.encounter_id = b.encounter_id AND v.frequency_code = '8')
             THEN NOT claim_cancelled(b) ELSE true END
  ORDER BY e.patient_id, b.encounter_id, b.created_at DESC;
