-- Images nobody read before the visit was signed. 006 froze a signed visit's studies completely, so a scan taken at the visit and never read
-- could not be read at all afterwards, and no list showed it. One thing may now be added after signing: the FIRST read of stored images.
-- It carries its own author and time (imaging_reads), changes nothing that was signed, and is itself final. Everything else stays frozen.
CREATE FUNCTION study_locked() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  review text[] := ARRAY['interpretation', 'read_revision', 'reviewed_by', 'reviewed_at'];
BEGIN
  IF EXISTS (SELECT 1 FROM encounters e WHERE e.status IN ('signed', 'billed') AND e.encounter_id IN
             (CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.encounter_id END,
              CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE NEW.encounter_id END))
     AND (TG_OP <> 'UPDATE' OR OLD.read_revision IS NOT NULL OR OLD.interpretation IS NOT NULL OR NEW.interpretation IS NULL
          OR NEW.image_revision = 0 OR to_jsonb(NEW) - review IS DISTINCT FROM to_jsonb(OLD) - review) THEN
    RAISE EXCEPTION 'encounter is signed: % cannot be changed (add an amendment)', TG_TABLE_NAME
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
END $$;
DROP TRIGGER encounter_locked ON imaging_studies;
CREATE TRIGGER encounter_locked BEFORE INSERT OR UPDATE OR DELETE ON imaging_studies
  FOR EACH ROW EXECUTE FUNCTION study_locked();
