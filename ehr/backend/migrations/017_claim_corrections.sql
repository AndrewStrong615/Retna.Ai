-- Claim corrections (audit defect C-2). Before: codes fixed at signing + one claim per encounter, so a rejected, denied
-- or wrong claim could only be sent again unchanged, and resending a denied one erased the denial.
-- Now a correction is a NEW claim row that names the one it replaces; the old row keeps its codes, status, denial and
-- payment and never changes again. The signed note is untouched (006). Still one LIVE claim per encounter.

ALTER TABLE billing_claims
  ADD COLUMN superseded_at       timestamptz,        -- set once, when a corrected claim replaces this one
  ADD COLUMN replaces_claim_id   uuid,
  ADD COLUMN correction_reason   text,
  ADD COLUMN corrected_by        uuid REFERENCES users,
  -- X12 CLM05-3: 1 = original (the payer never took the earlier one), 7 = replaces a claim the payer has on file,
  -- which must then be named by the payer's own number (REF*F8)
  ADD COLUMN frequency_code      text NOT NULL DEFAULT '1' CHECK (frequency_code IN ('1', '7')),
  ADD COLUMN original_ref        text,
  ADD COLUMN prior_auth_number   text,               -- REF*G1
  ADD COLUMN payer_claim_number  text,               -- the payer's number for THIS claim, from its 835
  ADD CONSTRAINT replacement_names_original CHECK ((frequency_code = '7') = (original_ref IS NOT NULL)),
  ADD CONSTRAINT correction_complete CHECK ((replaces_claim_id IS NULL) = (correction_reason IS NULL)
                                        AND (replaces_claim_id IS NULL) = (corrected_by IS NULL)),
  ADD CONSTRAINT claim_visit UNIQUE (claim_id, encounter_id, clinic_id),
  ADD CONSTRAINT replaces_same_visit FOREIGN KEY (replaces_claim_id, encounter_id, clinic_id)
    REFERENCES billing_claims (claim_id, encounter_id, clinic_id),
  ADD CONSTRAINT replaced_once UNIQUE (replaces_claim_id),
  DROP CONSTRAINT one_claim_per_encounter;
CREATE UNIQUE INDEX one_live_claim_per_encounter ON billing_claims (encounter_id) WHERE superseded_at IS NULL;

CREATE OR REPLACE FUNCTION claim_content_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.superseded_at IS NOT NULL THEN
    RAISE EXCEPTION 'this claim was replaced by a corrected one and cannot change' USING ERRCODE = 'check_violation';
  END IF;
  -- a claim on its way to the clearinghouse, or still with the payer, cannot be replaced
  IF NEW.superseded_at IS NOT NULL AND OLD.clearinghouse_status NOT IN ('review', 'rejected', 'error', 'denied', 'paid') THEN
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
