-- A save whose answer gets lost (app/saves.py). On weak wireless a save arrives and its answer does not; pressed again, an allergy, a medicine or a visit was
-- stored twice. Now the page gives every save a number of its own and sends the same number again when it heard nothing. The number is stored in the same
-- transaction as the save, so a second one with it does nothing and gets the first one's answer.
-- One row per save. `answer` repeats what the page was told (it may name a patient), so it is erased after 10 minutes (the page asks for it for about two); the number stays a week.
CREATE TABLE saves (
  user_id  uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  number   text NOT NULL CHECK (number ~ '^[0-9a-f]{32}$'),
  clinic_id uuid NOT NULL DEFAULT current_clinic() REFERENCES clinics,
  what     text NOT NULL,                                 -- a hash of the request; '' = the page gave this save up before it arrived: it is never carried out
  status   integer,                                       -- of the answer
  answer   text,
  saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (user_id, number)
);
CREATE INDEX saves_old ON saves (saved_at);

-- The worker erases the answers, and later the numbers.
CREATE FUNCTION saves_purge() RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE n integer;
BEGIN
  UPDATE saves SET answer = NULL WHERE answer IS NOT NULL AND saved_at < clock_timestamp() - interval '10 minutes';
  GET DIAGNOSTICS n = ROW_COUNT;
  DELETE FROM saves WHERE saved_at < clock_timestamp() - interval '7 days';
  RETURN n;
END $$;
REVOKE ALL ON FUNCTION saves_purge() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION saves_purge() TO ehr_worker;

ALTER TABLE saves ENABLE ROW LEVEL SECURITY;
CREATE POLICY own ON saves USING (clinic_id = current_clinic() AND user_id = current_app_user()) WITH CHECK (clinic_id = current_clinic() AND user_id = current_app_user());
GRANT SELECT, INSERT (number, what), UPDATE (status, answer) ON saves TO ehr_app;
