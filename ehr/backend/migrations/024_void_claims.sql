-- Taking back a claim the payer paid but that should never have been billed (wrong patient, visit entered twice). Before,
-- a paid claim could only be replaced by another bill, so the overpayment stayed. X12 CLM05-3 = 8 tells the payer to
-- cancel the claim named in REF*F8 and take its money back. Like a correction it is a new row that waits for approval.
ALTER TABLE billing_claims
  DROP CONSTRAINT billing_claims_frequency_code_check,
  ADD CONSTRAINT billing_claims_frequency_code_check CHECK (frequency_code IN ('1', '7', '8')),
  DROP CONSTRAINT replacement_names_original,
  ADD CONSTRAINT replacement_names_original CHECK ((frequency_code <> '1') = (original_ref IS NOT NULL));
