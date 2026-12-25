-- A clinic brings its patients along from its old system (app/bring_over.py): persons, bookings to come, allergies, medicines and problems out of CSV files.
-- One row per press of "Bring in", and one row for everything it made. Those rows are why the same file loaded twice changes nothing, why a later file finds
-- the patients by the old system's number, and why a whole import can be taken back.
CREATE TABLE bring_overs (
  bring_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL DEFAULT current_clinic() REFERENCES clinics,
  files       jsonb NOT NULL,                      -- [{name, kind, rows, new, sha256}]: which files, nothing of what stood in them
  made        jsonb NOT NULL,                      -- how many: {patients, appointments, allergies, medications, problems}
  brought_by  uuid NOT NULL REFERENCES users DEFAULT current_app_user(),
  brought_at  timestamptz NOT NULL DEFAULT now(),
  undone_at   timestamptz,
  undone_by   uuid REFERENCES users,
  undone_reason text CHECK (undone_reason IS NULL OR length(btrim(undone_reason)) >= 3),
  kept        integer,                             -- charts that stayed when it was taken back, because somebody had worked on them
  UNIQUE (bring_id, clinic_id),
  CHECK ((undone_at IS NULL) = (undone_by IS NULL) AND (undone_at IS NULL) = (undone_reason IS NULL) AND (undone_at IS NULL) = (kept IS NULL))
);
CREATE INDEX bring_overs_clinic ON bring_overs (clinic_id, brought_at DESC);

CREATE TABLE brought_rows (
  clinic_id  uuid NOT NULL DEFAULT current_clinic(),
  bring_id   uuid NOT NULL,
  tab        text NOT NULL CHECK (tab IN ('patients', 'appointments', 'allergies', 'medications', 'problems', 'patient_calls')),
  key        text NOT NULL,                        -- what the row is in the old system: a patient's number there ('n:4711'), or a hash of the content
  row_id     uuid NOT NULL,                        -- the row here
  chart      uuid NOT NULL,                        -- the chart it went to (it may have been joined with another one since)
  made       boolean NOT NULL,                     -- false: the patient had a chart here already, only the number was noted
  PRIMARY KEY (clinic_id, tab, key),
  FOREIGN KEY (bring_id, clinic_id) REFERENCES bring_overs (bring_id, clinic_id)
);
CREATE INDEX brought_rows_bring ON brought_rows (bring_id, tab, row_id);
CREATE INDEX brought_rows_chart ON brought_rows (chart);

CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON bring_overs FOR EACH ROW EXECUTE FUNCTION audit_write('bring_id');
ALTER TABLE bring_overs ENABLE ROW LEVEL SECURITY;
ALTER TABLE brought_rows ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON bring_overs USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
CREATE POLICY tenant ON brought_rows USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON bring_overs, brought_rows TO ehr_app;      -- ended by bring_undo() only

-- Taking an import back deletes its rows, and each deleted row is looked for in every column that may point at it: 10,000 times through the whole table without these.
CREATE INDEX medications_replaced_by ON medications (replaced_by) WHERE replaced_by IS NOT NULL;
CREATE INDEX problems_replaced_by ON problems (replaced_by) WHERE replaced_by IS NOT NULL;
CREATE INDEX patients_joined_into ON patients (joined_into) WHERE joined_into IS NOT NULL;
CREATE INDEX patient_calls_appointment ON patient_calls (appointment_id) WHERE appointment_id IS NOT NULL;

-- The charts of an import that somebody has worked on since. For a chart it made: anything there that did not come with it, or that was changed. For a chart that
-- was here before: anything written on it since. A chart that was only looked at is not on this list.
CREATE FUNCTION bring_worked_on(p_bring uuid) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
DECLARE b bring_overs; t record; found uuid[] := '{}'; more uuid[]; mine uuid[]; theirs uuid[]; v_log bigint;
BEGIN
  SELECT * INTO b FROM bring_overs WHERE bring_id = p_bring AND clinic_id = current_clinic() AND undone_at IS NULL;
  IF b.bring_id IS NULL THEN RETURN; END IF;
  -- the import's own last line in the access log: what stands before it, the import did itself (it closes the reminder to record an allergy, for one)
  SELECT coalesce(max(log_id), 0) INTO v_log FROM audit_logs WHERE clinic_id = b.clinic_id AND table_name = 'bring_overs' AND record_id = p_bring::text AND action = 'ADMIN';
  SELECT coalesce(array_agg(c), '{}') INTO mine FROM (SELECT DISTINCT chart AS c FROM brought_rows WHERE bring_id = p_bring AND tab = 'patients' AND made) x;
  SELECT coalesce(array_agg(c), '{}') INTO theirs FROM (SELECT chart AS c FROM brought_rows WHERE bring_id = p_bring EXCEPT SELECT chart FROM brought_rows WHERE bring_id = p_bring AND tab = 'patients' AND made) x;
  -- a row that came with it was changed since: a corrected name, a stopped medicine, a moved booking
  SELECT array_agg(DISTINCT r.chart) INTO more FROM brought_rows r JOIN audit_logs a ON a.clinic_id = r.clinic_id AND a.table_name = r.tab AND a.record_id = r.row_id::text AND a.action = 'UPDATE'
    WHERE r.bring_id = p_bring AND r.made;
  found := found || coalesce(more, '{}');
  SELECT array_agg(DISTINCT r.chart) INTO more FROM brought_rows r WHERE r.bring_id = p_bring AND (
    EXISTS (SELECT 1 FROM chart_joins j WHERE r.chart IN (j.kept, j.other) AND greatest(j.joined_at, j.undone_at) >= b.brought_at)
    OR EXISTS (SELECT 1 FROM charts_apart x WHERE r.chart IN (x.chart_a, x.chart_b) AND x.said_at >= b.brought_at));
  found := found || coalesce(more, '{}');
  FOR t IN SELECT * FROM chart_tables() LOOP
    EXECUTE format('SELECT array_agg(DISTINCT x.patient_id) FROM %1$I x WHERE x.patient_id = ANY ($2) AND NOT EXISTS (SELECT 1 FROM brought_rows r WHERE r.bring_id = $1 AND r.tab = %1$L AND r.row_id = x.%2$I)', t.tab, t.key)
      INTO more USING p_bring, mine;
    found := found || coalesce(more, '{}');
    EXECUTE format('SELECT array_agg(DISTINCT x.patient_id) FROM %1$I x JOIN audit_logs a ON a.clinic_id = x.clinic_id AND a.table_name = %1$L AND a.record_id = x.%2$I::text AND a."timestamp" >= $3 AND a.log_id > $4 AND a.action <> ''READ''
                    WHERE x.patient_id = ANY ($2) AND NOT EXISTS (SELECT 1 FROM brought_rows r WHERE r.bring_id = $1 AND r.tab = %1$L AND r.row_id = x.%2$I)', t.tab, t.key)
      INTO more USING p_bring, theirs, b.brought_at, v_log;
    found := found || coalesce(more, '{}');
  END LOOP;
  -- what hangs on those rows without a patient of its own: a doctor's answer to a call, a claim, an image. Every such table that writes down when a row was made, also one added later.
  FOR t IN
    SELECT c.conrelid::regclass::text AS child, ca.attname AS fk, ct.tab, ct.key, string_agg(DISTINCT format('x.%I', a.attname), ', ') AS times
    FROM chart_tables() ct JOIN pg_constraint c ON c.contype = 'f' AND c.confrelid = ct.tab::regclass
    JOIN pg_attribute pa ON pa.attrelid = c.confrelid AND pa.attname = ct.key
    JOIN pg_attribute ca ON ca.attrelid = c.conrelid AND ca.attnum = c.conkey[array_position(c.confkey, pa.attnum)]
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.atttypid = 'timestamptz'::regtype AND NOT a.attisdropped
    JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum AND pg_get_expr(d.adbin, d.adrelid) ~ '(now|clock_timestamp)\(\)$'
    WHERE NOT EXISTS (SELECT 1 FROM chart_tables() o WHERE o.tab::regclass = c.conrelid) GROUP BY 1, 2, 3, 4
  LOOP
    EXECUTE format('SELECT array_agg(DISTINCT p.patient_id) FROM %s x JOIN %I p ON p.%I = x.%I WHERE p.patient_id = ANY ($1) AND greatest(%s) >= $2', t.child, t.tab, t.key, t.fk, t.times)
      INTO more USING mine || theirs, b.brought_at;
    found := found || coalesce(more, '{}');
  END LOOP;
  RETURN QUERY SELECT DISTINCT x FROM unnest(found) x;
END $$;

-- Takes an import back: everything it made is gone, except on the charts named in p_keep (the ones somebody has worked on, as the administrator was shown them).
-- Rows are deleted, not hidden: 10,000 charts of a wrong file must not stay in every search. Nobody has worked on them, each deletion stands in the audit log, and
-- should anything at all still point at one of them, the database refuses and nothing is taken back.
CREATE FUNCTION bring_undo(p_bring uuid, p_reason text, p_keep uuid[]) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE b bring_overs; t text; k text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM users WHERE user_id = current_app_user() AND clinic_id = current_clinic() AND role = 'admin' AND disabled_at IS NULL) THEN
    RAISE EXCEPTION 'only an administrator can take an import back' USING ERRCODE = 'check_violation';
  END IF;
  SELECT * INTO b FROM bring_overs WHERE bring_id = p_bring AND clinic_id = current_clinic() FOR UPDATE;
  IF b.bring_id IS NULL OR b.undone_at IS NOT NULL THEN
    RAISE EXCEPTION 'this import is not there any more' USING ERRCODE = 'check_violation';
  END IF;
  PERFORM 1 FROM patients WHERE patient_id IN (SELECT chart FROM brought_rows WHERE bring_id = p_bring) ORDER BY patient_id FOR UPDATE;   -- nobody can begin to work on them from here on
  FOR t, k IN VALUES ('appointments', 'appointment_id'), ('patient_calls', 'call_id'), ('allergies', 'allergy_id'), ('medications', 'med_id'), ('problems', 'problem_id') LOOP      -- and whoever is changing a row this moment comes first
    EXECUTE format('SELECT 1 FROM %I x WHERE x.%I IN (SELECT row_id FROM brought_rows WHERE bring_id = $1 AND tab = %L) ORDER BY x.%I FOR UPDATE', t, k, t, k) USING p_bring;
  END LOOP;
  IF EXISTS (SELECT 1 FROM bring_worked_on(p_bring) w WHERE w <> ALL (p_keep)) THEN
    RAISE EXCEPTION 'somebody has worked on one of these charts meanwhile' USING ERRCODE = 'check_violation';
  END IF;
  FOR t, k IN VALUES ('patient_calls', 'call_id'), ('appointments', 'appointment_id'), ('allergies', 'allergy_id'), ('medications', 'med_id'), ('problems', 'problem_id'), ('patients', 'patient_id') LOOP
    EXECUTE format('DELETE FROM %I x USING brought_rows r WHERE r.bring_id = $1 AND r.tab = %L AND r.made AND r.chart <> ALL ($2) AND x.%I = r.row_id', t, t, k) USING p_bring, p_keep;
  END LOOP;
  -- the reminders it had closed ("record the allergy said at the visit") are open again: that allergy is off the chart
  UPDATE tasks SET status = 'open', done_at = NULL, done_by = NULL, resolution = NULL WHERE clinic_id = b.clinic_id AND status = 'done' AND done_at = b.brought_at AND resolution = 'recorded on the chart'
    AND patient_id IN (SELECT chart FROM brought_rows WHERE bring_id = p_bring AND chart <> ALL (p_keep));
  UPDATE bring_overs SET undone_at = now(), undone_by = current_app_user(), undone_reason = p_reason,
    kept = (SELECT count(DISTINCT chart) FROM brought_rows WHERE bring_id = p_bring AND chart = ANY (p_keep)) WHERE bring_id = p_bring;
  DELETE FROM brought_rows WHERE bring_id = p_bring AND chart <> ALL (p_keep);     -- what stayed is still known: the same file does not bring it a second time
  RETURN (SELECT count(*) FROM brought_rows WHERE bring_id = p_bring);
END $$;
-- Two charts that were joined are two people after all. What a file brought in between went to the chart they shared, and nobody knows whose it was: its keys are given up, so that
-- the same file asks again instead of saying "here already". The rows stay known to their import, which can still be taken back.
CREATE FUNCTION bring_separated() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  UPDATE brought_rows r SET key = 'separated:' || r.tab || ':' || r.row_id || ':' || md5(r.key) FROM bring_overs b
    WHERE r.chart = NEW.kept AND b.bring_id = r.bring_id AND b.brought_at BETWEEN NEW.joined_at AND NEW.undone_at;
  RETURN NULL;
END $$;
CREATE TRIGGER brought_separated AFTER UPDATE ON chart_joins FOR EACH ROW WHEN (OLD.undone_at IS NULL AND NEW.undone_at IS NOT NULL) EXECUTE FUNCTION bring_separated();

REVOKE ALL ON FUNCTION bring_worked_on(uuid), bring_undo(uuid, text, uuid[]), bring_separated() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION bring_worked_on(uuid), bring_undo(uuid, text, uuid[]) TO ehr_app;
