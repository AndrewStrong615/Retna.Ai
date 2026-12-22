-- The problem list between visits: a problem is resolved, was entered by mistake, or was replaced by a later stage or eye of the same diagnosis.
-- The row stays, with who, when and why; an ended problem is history and never changes again, except that
-- a stage comes back when the one that replaced it was itself entered by mistake. Lists and prescription checks read 'active' only.
ALTER TABLE problems ADD COLUMN ended_at timestamptz, ADD COLUMN ended_by uuid REFERENCES users, ADD COLUMN ended_reason text, ADD COLUMN replaced_by uuid REFERENCES problems,
  DROP CONSTRAINT problems_status_check, ADD CONSTRAINT problems_status_check CHECK (status IN ('active', 'resolved', 'mistake', 'replaced')),
  ADD CONSTRAINT problem_ended_whole CHECK (CASE WHEN status = 'active' THEN num_nonnulls(ended_at, ended_by, ended_reason, replaced_by) = 0
                                                 ELSE num_nonnulls(ended_at, ended_by, ended_reason) = 3 AND (status = 'replaced') = (replaced_by IS NOT NULL) END) NOT VALID;
CREATE FUNCTION problem_ended_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status <> 'active' AND NOT (OLD.status = 'replaced' AND NEW.status = 'active'
                                     AND EXISTS (SELECT 1 FROM problems r WHERE r.problem_id = OLD.replaced_by AND r.status = 'mistake')) THEN
    RAISE EXCEPTION 'this problem was ended: record it again instead' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER a_ended_final BEFORE UPDATE ON problems FOR EACH ROW EXECUTE FUNCTION problem_ended_final();
