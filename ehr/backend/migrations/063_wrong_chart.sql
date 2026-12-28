-- Dictated into the wrong chart (app/wrong_chart.py): when the physician moves the words to the right visit, a note that was already made of them here must not be shown,
-- continued or signed here any more. Such a draft becomes kind 'moved': every reader of AI drafts passes it over by itself. Its text is not changed and nothing is deleted;
-- `moved_to` says where the words went, the audit log who did it and when.
ALTER TABLE notes ADD COLUMN moved_to uuid REFERENCES encounters;
ALTER TABLE notes DROP CONSTRAINT notes_kind_check;
ALTER TABLE notes ADD CONSTRAINT notes_kind_check CHECK (kind IN ('ai_draft', 'signed', 'amendment', 'moved'));
ALTER TABLE notes ADD CONSTRAINT notes_moved_to CHECK ((kind = 'moved') = (moved_to IS NOT NULL));

-- notes are append-only for ehr_app (no UPDATE grant). This narrow definer function is an exception like ambient_redact_draft (016): only AI drafts of an open visit, only
-- by that visit's own physician, only to another open visit of theirs in the same clinic, and never where a conversation was recorded (that has rules of its own).
CREATE FUNCTION draft_moved(p_from uuid, p_to uuid, p_versions integer[]) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE n integer;
BEGIN
  IF p_from = p_to OR (SELECT count(*) FROM encounters e WHERE e.encounter_id IN (p_from, p_to) AND e.clinic_id = current_clinic()
                         AND e.provider_id = current_app_user() AND e.status IN ('queued', 'in-progress')) <> 2
     OR EXISTS (SELECT 1 FROM ambient_sessions s WHERE s.encounter_id IN (p_from, p_to)) THEN
    RAISE EXCEPTION 'a draft moves only between two open visits of its own physician' USING ERRCODE = 'check_violation';
  END IF;
  UPDATE notes SET kind = 'moved', moved_to = p_to WHERE encounter_id = p_from AND version = ANY(p_versions) AND kind = 'ai_draft';
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;
REVOKE ALL ON FUNCTION draft_moved(uuid, uuid, integer[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION draft_moved(uuid, uuid, integer[]) TO ehr_app;

-- What was moved away from a visit is remembered with it (encrypted like the words themselves): another window that still shows those words, or a note that was being made of them,
-- must not bring them back in silence. It goes the same ways as the words: when the visit closes, and after a day.
ALTER TABLE spoken_words ADD COLUMN away bytea, ADD COLUMN away_at timestamptz;
CREATE OR REPLACE FUNCTION spoken_words_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.revision := 1;
  IF TG_OP = 'UPDATE' THEN
    IF NEW.encounter_id <> OLD.encounter_id THEN
      RAISE EXCEPTION 'spoken words belong to one visit' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.away IS DISTINCT FROM OLD.away AND NEW.words IS NOT DISTINCT FROM OLD.words THEN      -- the words themselves are the same as before
      NEW.revision := OLD.revision;
    ELSE
      NEW.revision := OLD.revision + 1;
    END IF;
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
CREATE OR REPLACE FUNCTION encounter_closed_erases_spoken_words() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE spoken_words SET words = NULL, away = NULL WHERE encounter_id = NEW.encounter_id AND (words IS NOT NULL OR away IS NOT NULL);
  RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION spoken_words_purge() RETURNS integer LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  WITH gone AS (UPDATE spoken_words SET words = CASE WHEN saved_at < clock_timestamp() - interval '24 hours' THEN NULL ELSE words END,
                                        away = CASE WHEN away_at < clock_timestamp() - interval '24 hours' THEN NULL ELSE away END
                WHERE (words IS NOT NULL AND saved_at < clock_timestamp() - interval '24 hours') OR (away IS NOT NULL AND away_at < clock_timestamp() - interval '24 hours') RETURNING 1)
  SELECT count(*)::int FROM gone
$$;
