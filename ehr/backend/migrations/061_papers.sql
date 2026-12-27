-- Two papers that are no letters to doctors (app/papers.py): a note for work or school, and the sheet of facts for the insurer about one drug or treatment. Signing writes them when the
-- physician asked for them; the front desk prints them (one task, kind 'letter') and presses "Given". The app sends nothing.
-- work:    `days` NULL = nobody has said how long; 'visit only' = the page says only that the patient was here. `limits` = the physician's own words ("No lifting"), chosen by the server
--          from a closed list. No diagnosis, drug or finding has a column here for this kind.
-- insurer: `drug` as the physician named it, `eye` NULL = nobody has said which.
-- The page is worked out anew at every opening until it has gone; then `content` is what was printed.
CREATE TABLE papers (
  paper_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  encounter_id uuid NOT NULL,
  task_id      uuid NOT NULL REFERENCES tasks,
  kind         text NOT NULL CHECK (kind IN ('work', 'insurer')),
  whom         text CHECK (length(whom) <= 60),
  days         text CHECK (days IN ('dates', 'visit only')),
  starts       date,
  ends         date,
  limits       text[] NOT NULL DEFAULT '{}',
  drug         text CHECK (length(drug) BETWEEN 2 AND 80),
  eye          text CHECK (eye IN ('OD', 'OS', 'OU', 'NA')),
  said         text CHECK (length(said) <= 600),              -- the sentence that asked for it; NULL = only the dictation did
  corrects     uuid REFERENCES papers,                        -- something on that one was corrected after it had gone
  because      text CHECK (length(because) = 16),             -- a mark of what was not true any more on it: closed as not needed, the same thing makes no other one
  filled_by    uuid REFERENCES users,                         -- who wrote down the days or the eye that the physician told them after signing
  filled_at    timestamptz,
  how          text CHECK (how IN ('given to the patient', 'mailed', 'faxed', 'sent another way')),
  content      jsonb,
  given_at     timestamptz,
  given_by     uuid REFERENCES users,
  created_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  CHECK (CASE kind WHEN 'work' THEN whom IS NOT NULL AND drug IS NULL AND eye IS NULL ELSE whom IS NULL AND drug IS NOT NULL AND days IS NULL AND limits = '{}' END),
  CHECK ((days IS NOT DISTINCT FROM 'dates') = (starts IS NOT NULL) AND (starts IS NULL) = (ends IS NULL) AND (starts IS NULL OR ends >= starts AND ends <= starts + 366)),
  CHECK (num_nonnulls(given_at, given_by, how, content) IN (0, 4) AND (given_at IS NULL OR days IS NOT NULL OR eye IS NOT NULL)),
  CHECK ((filled_at IS NULL) = (filled_by IS NULL))
);
CREATE INDEX papers_patient ON papers (patient_id);
CREATE INDEX papers_encounter ON papers (encounter_id);
CREATE INDEX papers_task ON papers (task_id);

-- One that has gone stays as it went; who asked for what never changes.
CREATE FUNCTION paper_locked() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;   -- two charts of one person are joined (048)
  IF OLD.given_at IS NOT NULL THEN
    RAISE EXCEPTION 'this paper has already been recorded as given' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER locked BEFORE UPDATE ON papers FOR EACH ROW EXECUTE FUNCTION paper_locked();
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON papers FOR EACH ROW EXECUTE FUNCTION chart_joined();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON papers FOR EACH ROW EXECUTE FUNCTION audit_write('paper_id');
ALTER TABLE papers ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON papers USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (days, starts, ends, limits, eye, filled_by, filled_at, how, content, given_at, given_by) ON papers TO ehr_app;
