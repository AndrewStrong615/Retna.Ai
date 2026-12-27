-- What the visit assistant keeps for the doctor while a visit is open (app/assistant_kept.py): the reminders they asked for, in their own words, and which of its lines
-- they have seen. Kept here, so that both are there again after leaving the visit and on another computer. One row per thing, so two windows never overwrite each other.
-- No patient number, the visit has one. `words` is encrypted with a key the database never holds and becomes NULL with "Done"; that row stays, so a save that arrives late
-- never brings the reminder back. All rows of a visit go when it is signed or cancelled, and each of them after a day.
CREATE TABLE assistant_kept (
  encounter_id  uuid NOT NULL,
  item          text NOT NULL CHECK (item ~ '^[0-9a-f-]{8,40}$'),            -- a reminder: a number made by the page; a line that was seen: the line's own id (listen.py)
  clinic_id     uuid NOT NULL DEFAULT current_clinic(),
  kind          text NOT NULL CHECK (kind IN ('reminder', 'seen')),
  words         bytea,
  done_at       timestamptz,
  saved_at      timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (encounter_id, item),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  CHECK (words IS NULL OR (kind = 'reminder' AND done_at IS NULL)),
  CHECK (kind = 'seen' OR words IS NOT NULL OR done_at IS NOT NULL)
);
CREATE INDEX assistant_kept_age ON assistant_kept (saved_at);

CREATE FUNCTION assistant_kept_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (SELECT status FROM encounters WHERE encounter_id = NEW.encounter_id FOR SHARE) NOT IN ('queued', 'in-progress') THEN
    RAISE EXCEPTION 'this visit is closed: nothing is kept for it' USING ERRCODE = 'check_violation';
  END IF;
  IF TG_OP = 'UPDATE' AND ((NEW.encounter_id, NEW.item, NEW.clinic_id, NEW.kind, NEW.saved_at) IS DISTINCT FROM (OLD.encounter_id, OLD.item, OLD.clinic_id, OLD.kind, OLD.saved_at)
                           OR OLD.done_at IS NOT NULL OR NEW.done_at IS NULL) THEN
    RAISE EXCEPTION 'a kept reminder can only be done, once' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER assistant_kept_rules BEFORE INSERT OR UPDATE ON assistant_kept FOR EACH ROW EXECUTE FUNCTION assistant_kept_rules();
CREATE TRIGGER audit AFTER INSERT OR UPDATE ON assistant_kept FOR EACH ROW EXECUTE FUNCTION audit_write('encounter_id');

CREATE FUNCTION encounter_closed_erases_assistant_kept() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  DELETE FROM assistant_kept WHERE encounter_id = NEW.encounter_id;
  RETURN NULL;
END $$;
CREATE TRIGGER encounter_closed_erases_assistant_kept AFTER UPDATE OF status ON encounters FOR EACH ROW
  WHEN (OLD.status IN ('queued', 'in-progress') AND NEW.status NOT IN ('queued', 'in-progress'))
  EXECUTE FUNCTION encounter_closed_erases_assistant_kept();

-- The worker erases what is older than a day (the API does not show it any more by then).
CREATE FUNCTION assistant_kept_purge() RETURNS integer LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  WITH gone AS (DELETE FROM assistant_kept WHERE saved_at < clock_timestamp() - interval '24 hours' RETURNING 1)
  SELECT count(*)::int FROM gone
$$;
REVOKE ALL ON FUNCTION assistant_kept_purge() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION assistant_kept_purge() TO ehr_worker;

ALTER TABLE assistant_kept ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON assistant_kept USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE ON assistant_kept TO ehr_app;
