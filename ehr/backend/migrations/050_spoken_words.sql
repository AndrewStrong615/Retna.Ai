-- Dictated words that are in no note yet (app/spoken_words.py): kept on the server while they are spoken, so a page that reloads or a tablet that dies
-- loses none of them. One row per visit; no patient number, the visit has one. `words` is encrypted with a key the database never holds, and becomes NULL
-- as soon as a note holds them, the physician clears them, the visit is signed or cancelled, or a day has passed. The row stays: its revision never goes back.
-- Never the words of a recorded conversation (migration 016): those have rules of their own (consent, erasing).
CREATE TABLE spoken_words (
  encounter_id  uuid PRIMARY KEY,
  clinic_id     uuid NOT NULL DEFAULT current_clinic(),
  words         bytea,
  draft_version integer NOT NULL DEFAULT 0 CHECK (draft_version >= 0),   -- the AI draft that was on the screen while they were said; 0 = none yet
  revision      integer NOT NULL DEFAULT 1,
  saved_at      timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);
CREATE INDEX spoken_words_left ON spoken_words (saved_at) WHERE words IS NOT NULL;

CREATE FUNCTION spoken_words_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.revision := 1;
  IF TG_OP = 'UPDATE' THEN
    IF NEW.encounter_id <> OLD.encounter_id THEN
      RAISE EXCEPTION 'spoken words belong to one visit' USING ERRCODE = 'check_violation';
    END IF;
    NEW.revision := OLD.revision + 1;
  END IF;
  IF NEW.words IS NOT NULL THEN
    IF (SELECT status FROM encounters WHERE encounter_id = NEW.encounter_id FOR SHARE) NOT IN ('queued', 'in-progress') THEN
      RAISE EXCEPTION 'this visit is closed: no spoken words are kept for it' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM ambient_sessions WHERE encounter_id = NEW.encounter_id) THEN
      RAISE EXCEPTION 'this visit has a recorded conversation: its words are never kept here' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER spoken_words_rules BEFORE INSERT OR UPDATE ON spoken_words FOR EACH ROW EXECUTE FUNCTION spoken_words_rules();

-- Audited when words begin to be kept and when they are gone, not every few seconds in between.
CREATE TRIGGER audit AFTER INSERT ON spoken_words FOR EACH ROW EXECUTE FUNCTION audit_write('encounter_id');
CREATE TRIGGER audit_change AFTER UPDATE ON spoken_words FOR EACH ROW
  WHEN ((OLD.words IS NULL) <> (NEW.words IS NULL)) EXECUTE FUNCTION audit_write('encounter_id');

CREATE FUNCTION encounter_closed_erases_spoken_words() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE spoken_words SET words = NULL WHERE encounter_id = NEW.encounter_id AND words IS NOT NULL;
  RETURN NULL;
END $$;
CREATE TRIGGER encounter_closed_erases_spoken_words AFTER UPDATE OF status ON encounters FOR EACH ROW
  WHEN (OLD.status IN ('queued', 'in-progress') AND NEW.status NOT IN ('queued', 'in-progress'))
  EXECUTE FUNCTION encounter_closed_erases_spoken_words();

-- The worker erases what is older than a day (the API does not show it any more by then).
CREATE FUNCTION spoken_words_purge() RETURNS integer LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  WITH gone AS (UPDATE spoken_words SET words = NULL WHERE words IS NOT NULL AND saved_at < clock_timestamp() - interval '24 hours' RETURNING 1)
  SELECT count(*)::int FROM gone
$$;
REVOKE ALL ON FUNCTION spoken_words_purge() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION spoken_words_purge() TO ehr_worker;

ALTER TABLE spoken_words ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON spoken_words USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE ON spoken_words TO ehr_app;
