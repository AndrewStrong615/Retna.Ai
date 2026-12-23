-- Clean claims (app/charges.py): the clinic's own prices, the injected drug as a claim line, and no line that goes out at $0 because nobody had a price.
-- A price is never changed: a new row replaces it from its day on. The newest row for a code on or before the visit's day counts; 0 is a price ("no charge").
CREATE TABLE clinic_prices (
  price_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  clinic_id      uuid NOT NULL REFERENCES clinics,
  code           text NOT NULL CHECK (code ~ '^([0-9]{4}[0-9A-Z]|[A-Z][0-9]{4})$'),
  words          text NOT NULL CHECK (words <> ''),
  price          numeric(8, 2) NOT NULL CHECK (price >= 0),          -- per unit: one service, or one billing unit of a drug
  effective_from date NOT NULL,
  created_by     uuid NOT NULL REFERENCES users,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX clinic_prices_code ON clinic_prices (clinic_id, code, effective_from DESC, price_id DESC);
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON clinic_prices FOR EACH ROW EXECUTE FUNCTION audit_write('price_id');
ALTER TABLE clinic_prices ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON clinic_prices USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON clinic_prices TO ehr_app;

-- Each claim line now holds its own charge (NULL = no price yet) and, for a drug, its units and the treatments it was given in ("drug": [treatment_id]).
-- Lines from before this migration have neither key: they keep the fee they were sent with (charges.line_charge).
-- drugs_unbilled: [{"drug": [treatment_id], "reason", "by"}], a drug the clinic does not bill for (a sample, sent by a pharmacy).
-- to_do: what must be answered before the claim can go: [{"kind": "price", "code", ...} or {"kind": "drug", "drug": [treatment_id], "why", ...}].
ALTER TABLE billing_claims
  ADD COLUMN drugs_unbilled jsonb NOT NULL DEFAULT '[]',
  ADD COLUMN to_do jsonb NOT NULL DEFAULT '[]',
  ADD CONSTRAINT claim_sent_with_prices CHECK (clearinghouse_status NOT IN ('pending', 'queued', 'submitting') OR (to_do = '[]' AND NOT cpt_codes @> '[{"charge": null}]'));

-- What the physician signed, or the biller corrected: every line that is no drug, without its charge. Modifier 25 ("the exam was separate") may still be set by the biller.
CREATE FUNCTION claim_service_lines(lines jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce(jsonb_agg(l - 'charge' || jsonb_build_object('modifiers', coalesce(l->'modifiers', '[]') - '25' - '57') ORDER BY n), '[]') FROM jsonb_array_elements(lines) WITH ORDINALITY AS x(l, n) WHERE NOT l ? 'drug' $$;

-- as in 037, except: while a claim still waits for the biller and was never sent, its charges may follow the price list and its drug lines may be decided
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
  IF (NEW.icd10_codes, NEW.encounter_id, NEW.clinic_id,
      NEW.environment, NEW.coding_version, NEW.review_reasons, NEW.replaces_claim_id, NEW.correction_reason,
      NEW.corrected_by, NEW.frequency_code, NEW.original_ref, NEW.prior_auth_number)
     IS DISTINCT FROM
     (OLD.icd10_codes, OLD.encounter_id, OLD.clinic_id,
      OLD.environment, OLD.coding_version, OLD.review_reasons, OLD.replaces_claim_id, OLD.correction_reason,
      OLD.corrected_by, OLD.frequency_code, OLD.original_ref, OLD.prior_auth_number)
     OR ((NEW.cpt_codes, NEW.modifiers, NEW.total_charges, NEW.drugs_unbilled, NEW.to_do) IS DISTINCT FROM (OLD.cpt_codes, OLD.modifiers, OLD.total_charges, OLD.drugs_unbilled, OLD.to_do)
         AND (OLD.clearinghouse_status = 'review' AND NEW.clearinghouse_status = 'review' AND OLD.frequency_code <> '8'
                  AND OLD.superseded_at IS NULL AND NEW.superseded_at IS NULL AND OLD.closed_at IS NULL AND NEW.closed_at IS NULL
                  AND OLD.last_attempt_at IS NULL AND OLD.submitted_at IS NULL AND OLD.paid_amount IS NULL
                  AND claim_service_lines(NEW.cpt_codes) = claim_service_lines(OLD.cpt_codes)
                  AND NEW.total_charges = (SELECT coalesce(sum((l->>'charge')::numeric), 0) FROM jsonb_array_elements(NEW.cpt_codes) l)) IS NOT TRUE) THEN
    RAISE EXCEPTION 'claim codes and charges are fixed at signing; replace the claim with a corrected claim'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
