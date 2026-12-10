-- Phase 0.1 (2026-12-10): a signed visit closes only the recalls it explicitly fulfils.
-- Before: /sign ran UPDATE recalls SET status = 'done' WHERE patient_id = ... AND status = 'due', so ANY visit closed
-- EVERY due recall of the patient (a cataract visit silently closed a glaucoma follow-up), and left no record of which
-- visit closed it. Now the physician names the recall(s) at signing; each closed recall records the visit, who and when.

-- 1. Which visit fulfilled a recall, who signed it, when. Composite FK: never another clinic's encounter.
ALTER TABLE recalls ADD CONSTRAINT recalls_id_clinic UNIQUE (recall_id, clinic_id);
ALTER TABLE recalls ADD COLUMN fulfilled_by_encounter uuid, ADD COLUMN done_at timestamptz,
                    ADD COLUMN done_by uuid REFERENCES users,
  ADD CONSTRAINT recalls_fulfilled_encounter FOREIGN KEY (fulfilled_by_encounter, clinic_id)
                 REFERENCES encounters (encounter_id, clinic_id);
-- A recall closed from now on must say by which visit, who and when. NOT VALID: rows closed by the old code have no
-- such record and are left as they are (no invented history); every new or changed row is checked.
ALTER TABLE recalls ADD CONSTRAINT recalls_done_recorded CHECK (status <> 'done' OR
  (fulfilled_by_encounter IS NOT NULL AND done_at IS NOT NULL AND done_by IS NOT NULL)) NOT VALID;

-- 2. A closed recall is history: it cannot be reopened, re-pointed at another visit, or deleted (the API role had no
--    DELETE grant already; this also stops the owner).
CREATE FUNCTION recall_done_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status = 'done' THEN
    RAISE EXCEPTION 'recall is completed: it cannot be changed or removed' USING ERRCODE = 'check_violation';
  END IF;
  RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER recall_done_final BEFORE UPDATE OR DELETE ON recalls FOR EACH ROW EXECUTE FUNCTION recall_done_final();

-- 3. An appointment booked from a recall remembers it, so the visit screen can suggest that recall (the physician
--    still confirms it at signing; nothing is closed automatically).
ALTER TABLE appointments ADD COLUMN recall_id uuid,
  ADD CONSTRAINT appointments_recall FOREIGN KEY (recall_id, clinic_id) REFERENCES recalls (recall_id, clinic_id);
