-- Ending a claim that will not be paid: a denial the clinic accepts, or a correction that is no longer needed because the
-- payer paid the earlier claim after all. Before, such a claim stayed on the biller's list for good, and real work
-- drowned among them. Closing keeps the claim, its status and its history, and says who ended it and why.
ALTER TABLE billing_claims
  ADD COLUMN closed_at     timestamptz,
  ADD COLUMN closed_by     uuid REFERENCES users,
  ADD COLUMN closed_reason text,
  ADD CONSTRAINT closed_with_reason CHECK (num_nulls(closed_at, closed_by, closed_reason) IN (0, 3)),
  ADD CONSTRAINT closed_is_not_sent CHECK (closed_at IS NULL OR clearinghouse_status NOT IN ('pending', 'queued', 'submitting'));

CREATE FUNCTION claim_closing() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.closed_at IS NULL THEN
    IF NEW.closed_at IS NOT NULL AND (OLD.superseded_at IS NOT NULL
        OR NOT (OLD.clearinghouse_status IN ('review', 'rejected', 'error', 'denied') OR claim_late(OLD))) THEN
      RAISE EXCEPTION 'a % claim cannot be closed', OLD.clearinghouse_status USING ERRCODE = 'check_violation';
    END IF;
  ELSIF (NEW.closed_at, NEW.closed_by, NEW.closed_reason) IS DISTINCT FROM (OLD.closed_at, OLD.closed_by, OLD.closed_reason) THEN
    RAISE EXCEPTION 'this claim was closed; replace it with a corrected claim to bill it again' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER claim_closing BEFORE UPDATE ON billing_claims FOR EACH ROW EXECUTE FUNCTION claim_closing();
