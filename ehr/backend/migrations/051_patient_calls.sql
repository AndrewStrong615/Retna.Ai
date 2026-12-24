-- A patient's phone call reaches the doctor (app/calls.py). "Right eye very painful since last night, had a shot 2 days ago" had no place in the app: the front
-- desk could only book. A call is one row and never changes. What was answered are rows of their own, the newest counts, so a doctor can answer again and
-- both stay on file. A worrying reason typed into a booking is a call too (appointment_id).
ALTER TABLE tasks DROP CONSTRAINT tasks_kind_check;
ALTER TABLE tasks ADD CONSTRAINT tasks_kind_check CHECK (kind IN
  ('order', 'referral', 'follow-up', 'rx', 'claim-review', 'claim-rejected', 'insurance', 'clinical', 'system', 'letter', 'call'));

CREATE TABLE patient_calls (
  call_id        uuid PRIMARY KEY,                               -- made by the page: a save that is sent twice is one call
  clinic_id      uuid NOT NULL DEFAULT current_clinic(),
  patient_id     uuid NOT NULL,
  said           text NOT NULL CHECK (imaging_text_ok(said, 3, 500)),
  phone          text,                                           -- only when it is another number than the one on the chart
  urgent         boolean NOT NULL,                               -- first on the doctors' lists
  words          text[] NOT NULL DEFAULT '{}',                   -- why, by the words (app/calls.py); empty and urgent = whoever took the call said so
  appointment_id uuid REFERENCES appointments,                   -- the words are the reason of this booking
  taken_by       uuid NOT NULL REFERENCES users,
  taken_at       timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (call_id, clinic_id),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX patient_calls_patient ON patient_calls (patient_id, taken_at DESC);
CREATE INDEX patient_calls_clinic ON patient_calls (clinic_id, taken_at DESC);

CREATE TABLE call_answers (
  answer_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL DEFAULT current_clinic(),
  call_id     uuid NOT NULL,
  -- callback: a doctor is going to call, the call stays open. spoke: they did, nothing for the staff. booked: the booking is right as it is. again: what the answer rested on is over (not reached, no-show ...), a doctor has to look again. mistake: not this patient's call
  answer      text NOT NULL CHECK (answer IN ('today', 'week', 'refill', 'line', 'callback', 'spoke', 'booked', 'mistake', 'again')),
  words       text CHECK (imaging_text_ok(words, 1, 500)),
  refills     jsonb NOT NULL DEFAULT '[]',                       -- [{med_id, line, despite}]: the lines as they stood on the medication list
  answered_by uuid NOT NULL REFERENCES users,
  answered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (call_id, clinic_id) REFERENCES patient_calls (call_id, clinic_id),
  CHECK (answer NOT IN ('line', 'mistake', 'again') OR words IS NOT NULL),
  CHECK (answer <> 'refill' OR refills <> '[]')
);
CREATE INDEX call_answers_call ON call_answers (call_id, answered_at DESC);

-- what the staff do about an answer: tell the patient (kind 'call'), send the refill (kind 'rx', refill_of = the line; med_list.stop takes it back with the line)
ALTER TABLE tasks ADD COLUMN call_id uuid REFERENCES patient_calls, ADD COLUMN refill_of uuid REFERENCES medications,
  ADD COLUMN refill_off text,      -- a refill that is not wanted any more (its status alone does not say it: it may have been called in): why, in words the front desk may read
  ADD COLUMN cancel_at_pharmacy boolean NOT NULL DEFAULT false,      -- a refill that is, or may be, at the pharmacy and is not wanted: until the technician has told the pharmacy
  ADD COLUMN news jsonb;           -- the front desk's task about refills: {task_id of the refill: true = it is ordered, else why it does not come}. Closed as done = the patient has heard it (med_list.refill_news)
CREATE INDEX tasks_call ON tasks (call_id) WHERE call_id IS NOT NULL;
CREATE INDEX tasks_news ON tasks USING gin (news) WHERE news IS NOT NULL;
CREATE INDEX tasks_refill ON tasks (refill_of) WHERE refill_of IS NOT NULL;

CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON patient_calls FOR EACH ROW EXECUTE FUNCTION chart_joined();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON patient_calls FOR EACH ROW EXECUTE FUNCTION audit_write('call_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON call_answers FOR EACH ROW EXECUTE FUNCTION audit_write('answer_id');
ALTER TABLE patient_calls ENABLE ROW LEVEL SECURITY;
ALTER TABLE call_answers ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON patient_calls USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
CREATE POLICY tenant ON call_answers USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON patient_calls, call_answers TO ehr_app;

-- Charts joined by mistake and separated again (048): what the staff were asked to do about a call goes back with the call, and a call that was the reason of a booking with that booking.
DO $do$
DECLARE def text := pg_get_functiondef('chart_separate(uuid, text)'::regprocedure); old text := 'ELSE CASE WHEN t.by_visit THEN';
BEGIN
  IF strpos(def, old) = 0 THEN RAISE EXCEPTION 'chart_separate has changed: look at migration 051 again'; END IF;
  EXECUTE replace(def, old, $new$WHEN 'tasks' THEN 'x.encounter_id = ANY($4) OR x.call_id::text IN (SELECT jsonb_array_elements_text($6 -> ''patient_calls''))'
                     WHEN 'patient_calls' THEN 'x.appointment_id IN (SELECT appointment_id FROM appointments WHERE patient_id = $1)'
                     $new$ || old);
END $do$;
