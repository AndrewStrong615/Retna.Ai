-- An allergy entered by mistake (wrong patient, misheard) comes off the list with a reason. The row stays, so what was believed and who
-- took it off can always be read; every list and every prescription check reads only rows with removed_at IS NULL.
ALTER TABLE allergies ADD COLUMN removed_at timestamptz, ADD COLUMN removed_by uuid REFERENCES users, ADD COLUMN removed_reason text,
  ADD CONSTRAINT allergy_removed_whole CHECK (num_nonnulls(removed_at, removed_by, removed_reason) IN (0, 3));
CREATE FUNCTION allergy_removed_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.removed_at IS NOT NULL THEN
    RAISE EXCEPTION 'this allergy was taken off the list: record it again instead' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER a_removed_final BEFORE UPDATE ON allergies FOR EACH ROW EXECUTE FUNCTION allergy_removed_final();
