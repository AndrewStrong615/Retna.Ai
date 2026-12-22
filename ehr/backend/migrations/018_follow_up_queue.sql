-- Follow-ups cannot be lost (2026-12-22). A recall is open until a signed visit completes it ('done') or a person
-- closes it with a reason ('closed'). 'due' = needs booking (the front desk's list), 'scheduled' = has a live appointment.
-- Before: a recall whose appointment was missed, cancelled or seen without completing it stayed 'scheduled' for good, on
-- nobody's list; and the "Book follow-up" task could be closed without booking, while the recall itself had no screen.
ALTER TABLE recalls DROP CONSTRAINT recalls_status_check;
ALTER TABLE recalls ADD CONSTRAINT recalls_status_check CHECK (status IN ('due', 'scheduled', 'done', 'closed')),
  ADD COLUMN encounter_id uuid,          -- the signed visit that asked for it (NULL: a missed appointment, or older rows)
  ADD COLUMN closed_reason text,
  ADD CONSTRAINT recalls_encounter FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  ADD CONSTRAINT recalls_closed_recorded CHECK (status <> 'closed' OR
    (length(btrim(closed_reason)) > 0 AND closed_reason IS NOT NULL AND done_at IS NOT NULL AND done_by IS NOT NULL));
CREATE INDEX appointments_recall_idx ON appointments (recall_id) WHERE recall_id IS NOT NULL;

-- A closed recall is history, like a completed one.
CREATE OR REPLACE FUNCTION recall_done_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status IN ('done', 'closed') THEN
    RAISE EXCEPTION 'recall is completed: it cannot be changed or removed' USING ERRCODE = 'check_violation';
  END IF;
  RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
END $$;

-- "Left without being seen": checked in, but the visit never happened (the note was never started).
ALTER TABLE appointments DROP CONSTRAINT appointments_status_check;
ALTER TABLE appointments ADD CONSTRAINT appointments_status_check
  CHECK (status IN ('scheduled', 'checked-in', 'no-show', 'cancelled', 'left'));

-- Which visit asked for an open follow-up: /sign wrote it and its task in one transaction, so both carry its now().
UPDATE recalls r SET encounter_id = t.encounter_id FROM tasks t WHERE r.status IN ('due', 'scheduled')
  AND t.kind = 'follow-up' AND t.patient_id = r.patient_id AND t.created_at = r.created_at AND t.encounter_id IS NOT NULL;

-- Follow-ups already lost this way come back to the list.
UPDATE recalls r SET status = 'due' WHERE status = 'scheduled' AND NOT EXISTS (
  SELECT 1 FROM appointments a LEFT JOIN encounters e USING (encounter_id, clinic_id) WHERE a.recall_id = r.recall_id
    AND (a.status = 'scheduled' OR (a.status = 'checked-in' AND e.status NOT IN ('signed', 'billed'))));
-- The recall is the work item now; the old task that pointed at it would list the same follow-up twice. A task whose
-- recall is no longer open (before 007 any signature closed them all) stays: it is the only trace of that follow-up.
UPDATE tasks t SET status = 'cancelled', resolution = 'replaced by the follow-up list' WHERE kind = 'follow-up'
  AND status = 'open' AND title LIKE 'Book follow-up by %' AND EXISTS (SELECT 1 FROM recalls r
  WHERE r.patient_id = t.patient_id AND r.due_on = t.due_on AND r.status IN ('due', 'scheduled'));
