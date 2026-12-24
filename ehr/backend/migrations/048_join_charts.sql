-- Two charts of one person become one (app/join_charts.py). The rows of the other chart move to the chart that is kept (patient_id), so every query, check and list
-- of the program sees one patient without knowing about joins. The other chart stays on file, empty and hidden, and leads to the kept one. chart_joins keeps who
-- joined what, when, why, what the other chart said about the person and which rows came from it: that is what taking the join back needs.
CREATE TABLE chart_joins (
  join_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL,
  kept        uuid NOT NULL,
  other       uuid NOT NULL CHECK (other <> kept),
  first_name  text NOT NULL, last_name text NOT NULL, dob date NOT NULL, sex text,   -- of the other chart
  details     jsonb NOT NULL,                      -- its phone, address, insurance ... as they stood
  filled      jsonb NOT NULL DEFAULT '{}',         -- what the kept chart took over from it: {column: [before, after]}
  moved       jsonb NOT NULL DEFAULT '{}',         -- {table: [ids]}
  had         jsonb NOT NULL DEFAULT '{}',         -- the same for what the kept chart had of its own; what is in neither was written while they were joined
  kept_details jsonb NOT NULL DEFAULT '{}',        -- what the kept chart said about the person, name and birthday included
  reason      text NOT NULL CHECK (length(btrim(reason)) >= 3),
  joined_by   uuid NOT NULL REFERENCES users,
  joined_at   timestamptz NOT NULL,
  undone_reason text CHECK (undone_reason IS NULL OR length(btrim(undone_reason)) >= 3),
  undone_by   uuid REFERENCES users,
  undone_at   timestamptz,
  moving      xid8,                                -- the transaction that is moving the rows
  FOREIGN KEY (kept, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (other, clinic_id) REFERENCES patients (patient_id, clinic_id),
  CHECK ((undone_at IS NULL) = (undone_by IS NULL) AND (undone_at IS NULL) = (undone_reason IS NULL))
);
CREATE UNIQUE INDEX chart_joins_other ON chart_joins (other) WHERE undone_at IS NULL;
CREATE INDEX chart_joins_kept ON chart_joins (kept);

-- "These are two people": father and son, twins. The line about another chart is not shown for them any more.
CREATE TABLE charts_apart (
  pair_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id  uuid NOT NULL DEFAULT current_clinic(),
  chart_a    uuid NOT NULL,
  chart_b    uuid NOT NULL CHECK (chart_a < chart_b),
  said_by    uuid NOT NULL REFERENCES users DEFAULT current_app_user(),
  said_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (chart_a, chart_b),
  FOREIGN KEY (chart_a, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (chart_b, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX charts_apart_b ON charts_apart (chart_b);

CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON chart_joins FOR EACH ROW EXECUTE FUNCTION audit_write('join_id');
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON charts_apart FOR EACH ROW EXECUTE FUNCTION audit_write('pair_id');
ALTER TABLE chart_joins ENABLE ROW LEVEL SECURITY;
ALTER TABLE charts_apart ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON chart_joins USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
CREATE POLICY tenant ON charts_apart USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT ON chart_joins TO ehr_app;                    -- written by chart_join() and chart_separate() only
GRANT SELECT, INSERT ON charts_apart TO ehr_app;

-- A joined chart is on no list and opens nowhere, for either role of the program; nor can they mark one as joined.
ALTER TABLE patients ADD COLUMN joined_into uuid, ADD FOREIGN KEY (joined_into, clinic_id) REFERENCES patients (patient_id, clinic_id);
DROP POLICY tenant ON patients;
CREATE POLICY tenant ON patients USING (clinic_id = current_clinic() AND joined_into IS NULL) WITH CHECK (clinic_id = current_clinic() AND joined_into IS NULL);

-- Every other name and birthday a chart had: before a correction, and those of a chart joined into it. For finding the patient and for masking a dictation.
CREATE VIEW former_identities WITH (security_invoker = true) AS
  SELECT clinic_id, patient_id, first_name, last_name, dob FROM patient_corrections
  UNION ALL SELECT clinic_id, kept, first_name, last_name, dob FROM chart_joins WHERE undone_at IS NULL
  UNION ALL SELECT j.clinic_id, j.kept, c.first_name, c.last_name, c.dob FROM chart_joins j JOIN patient_corrections c ON c.patient_id = j.other WHERE j.undone_at IS NULL;
GRANT SELECT ON former_identities TO ehr_app;

-- Every table whose rows belong to a patient, with its key. Read from the catalogue: a table added later moves too.
CREATE FUNCTION chart_tables() RETURNS TABLE (tab text, key text, by_visit boolean) LANGUAGE sql STABLE SET search_path = public AS $$
  SELECT c.relname::text, a.attname::text, EXISTS (SELECT 1 FROM pg_attribute e WHERE e.attrelid = c.oid AND e.attname = 'encounter_id' AND NOT e.attisdropped)
  FROM pg_constraint f JOIN pg_class c ON c.oid = f.conrelid JOIN pg_attribute n ON n.attrelid = c.oid AND n.attnum = f.conkey[1] AND n.attname = 'patient_id'
  JOIN pg_constraint k ON k.conrelid = c.oid AND k.contype = 'p' JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.conkey[1]
  WHERE f.contype = 'f' AND f.confrelid = 'patients'::regclass AND c.relname <> 'patient_corrections'   -- what a chart said about itself stays with it (former_identities)
  ORDER BY c.relname <> 'encounters', c.relname $$;

-- Is this update nothing but the move of a row between two charts, by the join (or its end) of this very transaction?
CREATE FUNCTION chart_moving(was jsonb, now jsonb) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
BEGIN
  RETURN was -> 'patient_id' IS DISTINCT FROM now -> 'patient_id' AND was - 'patient_id' = now - 'patient_id' AND EXISTS (SELECT 1 FROM chart_joins
    WHERE moving = pg_current_xact_id_if_assigned() AND (was ->> 'patient_id', now ->> 'patient_id') IN ((kept::text, other::text), (other::text, kept::text)));
END $$;

-- The locks on signed visits, given treatments, taken payments ... stand for everything else and let exactly this move pass.
DO $$
DECLARE f record; def text; fixed text;
BEGIN
  FOR f IN SELECT DISTINCT p.oid FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid JOIN pg_class c ON c.oid = t.tgrelid JOIN chart_tables() x ON x.tab = c.relname
           WHERE NOT t.tgisinternal AND t.tgtype & 2 = 2 AND t.tgtype & 16 = 16 LOOP          -- BEFORE ... UPDATE
    def := pg_get_functiondef(f.oid);
    fixed := regexp_replace(def, E'\nBEGIN\n', E'\nBEGIN\n  IF TG_OP = ''UPDATE'' AND chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;   -- two charts of one person are joined (048)\n');
    IF fixed = def THEN RAISE EXCEPTION 'no BEGIN line in %', f.oid::regprocedure; END IF;
    EXECUTE fixed;
  END LOOP;
END $$;

-- After a refund on a joined chart that was separated again, one chart can stand below zero: money that comes in is never refused for that.
DO $$
DECLARE def text := pg_get_functiondef('patient_payment_rules()'::regprocedure); fixed text;
BEGIN
  fixed := replace(def, 'IF NEW.amount + (SELECT coalesce(sum(amount), 0) FROM patient_payments', 'IF NEW.amount < 0 AND NEW.amount + (SELECT coalesce(sum(amount), 0) FROM patient_payments');
  IF fixed = def THEN RAISE EXCEPTION 'patient_payment_rules() has changed'; END IF;
  EXECUTE fixed;
END $$;

-- A study and its visit change charts one after the other.
ALTER TABLE imaging_studies ALTER CONSTRAINT imaging_studies_encounter_id_patient_id_clinic_id_fkey DEFERRABLE INITIALLY IMMEDIATE;

-- What still arrives for a chart that was joined meanwhile (a request under way, the billing worker) goes to the kept one: it is the same person.
-- What stayed behind (exact doubles) does not change any more.
CREATE FUNCTION chart_joined() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE goes_to uuid;
BEGIN
  IF NEW.patient_id IS NULL THEN RETURN NEW; END IF;
  IF TG_OP = 'INSERT' THEN
    IF TG_TABLE_NAME = 'patient_payments' THEN      -- their own rule takes the chart for itself: with the weaker lock below first, two payments at once would wait for each other
      PERFORM 1 FROM patients WHERE patient_id = NEW.patient_id AND clinic_id = NEW.clinic_id FOR UPDATE;
    END IF;
    SELECT joined_into INTO goes_to FROM patients WHERE patient_id = NEW.patient_id AND clinic_id = NEW.clinic_id FOR KEY SHARE;   -- waits for a join that is under way
    NEW.patient_id := coalesce(goes_to, NEW.patient_id);
  ELSIF EXISTS (SELECT 1 FROM patients WHERE patient_id = NEW.patient_id AND joined_into IS NOT NULL) THEN
    RAISE EXCEPTION 'this chart was joined with another one of the same person: use that one' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
DO $$
DECLARE t record;
BEGIN
  FOR t IN SELECT * FROM chart_tables() LOOP
    EXECUTE format('CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION chart_joined()', t.tab);
  END LOOP;
END $$;

-- What both functions refuse, whoever asks. The caller has locked both charts' visits, then the charts (join_charts.locked).
CREATE FUNCTION chart_join_allowed(a uuid, b uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF (SELECT count(*) FROM patients WHERE patient_id IN (a, b) AND clinic_id = current_clinic()) <> 2
     OR NOT EXISTS (SELECT 1 FROM users WHERE user_id = current_app_user() AND clinic_id = current_clinic() AND role IN ('frontdesk', 'admin') AND disabled_at IS NULL) THEN
    RAISE EXCEPTION 'two charts of this clinic, and somebody of the front desk or an administrator, are needed' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM ambient_sessions WHERE patient_id IN (a, b) AND state IN ('recording', 'paused', 'stopped')) THEN
    RAISE EXCEPTION 'a conversation is being recorded for one of these charts: wait until that visit''s note is made' USING ERRCODE = 'check_violation';
  END IF;
END $$;

CREATE FUNCTION chart_fill(p_patient uuid, p_values jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE c record;
BEGIN
  FOR c IN SELECT * FROM jsonb_each(p_values) LOOP      -- {column: [before, after]}
    IF c.key NOT IN ('sex', 'phone', 'email', 'address_line', 'city', 'state', 'zip', 'emergency_contact', 'insurance_payer_id', 'insurance_member_id', 'language', 'needs_interpreter',
                     'primary_care_name', 'primary_care_contact', 'referring_name', 'referring_contact') THEN
      RAISE EXCEPTION 'column % is not taken over', c.key;
    END IF;
    EXECUTE format('UPDATE patients SET %1$I = (jsonb_populate_record(NULL::patients, jsonb_build_object(%1$L, $1 -> 1))).%1$I WHERE patient_id = $2', c.key)
      USING c.value, p_patient;
  END LOOP;
END $$;

CREATE FUNCTION chart_join(p_kept uuid, p_other uuid, p_reason text, p_filled jsonb) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE o patients; j uuid; t record; ids jsonb; besides text; all_moved jsonb := '{}'; all_had jsonb := '{}';
BEGIN
  PERFORM chart_join_allowed(p_kept, p_other);
  SELECT * INTO o FROM patients WHERE patient_id = p_other;
  IF o.joined_into IS NOT NULL OR EXISTS (SELECT 1 FROM patients WHERE patient_id = p_kept AND joined_into IS NOT NULL) THEN
    RAISE EXCEPTION 'one of these charts has already been joined' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM chart_joins WHERE kept = p_other AND undone_at IS NULL) THEN
    RAISE EXCEPTION '%', CASE WHEN EXISTS (SELECT 1 FROM chart_joins WHERE kept = p_kept AND undone_at IS NULL) THEN 'both charts have taken in another one: separate one of those first'
                         ELSE 'the other chart has itself taken in a chart: keep that one, and join this one into it' END USING ERRCODE = 'check_violation';
  END IF;
  INSERT INTO chart_joins (clinic_id, kept, other, first_name, last_name, dob, sex, details, kept_details, filled, reason, joined_by, joined_at, moving)
  VALUES (o.clinic_id, p_kept, p_other, o.first_name, o.last_name, o.dob, o.sex,
          to_jsonb(o) - ARRAY['patient_id', 'clinic_id', 'first_name', 'last_name', 'dob', 'sex', 'name_key', 'joined_into', 'created_at'], (SELECT to_jsonb(k) - ARRAY['patient_id', 'clinic_id', 'name_key', 'joined_into', 'created_at'] FROM patients k WHERE patient_id = p_kept), p_filled, p_reason, current_app_user(), clock_timestamp(), pg_current_xact_id())
  RETURNING join_id INTO j;
  SET CONSTRAINTS imaging_studies_encounter_id_patient_id_clinic_id_fkey DEFERRED;
  FOR t IN SELECT * FROM chart_tables() LOOP
    EXECUTE format('SELECT coalesce(jsonb_agg(%I), ''[]'') FROM %I WHERE patient_id = $1', t.key, t.tab) INTO ids USING p_kept;
    all_had := all_had || jsonb_build_object(t.tab, ids);
    -- An entry of the lists stays behind only if the kept chart has exactly the same one, word for word, and no older entry of its own chart was replaced by it.
    besides := CASE t.tab
      WHEN 'allergies' THEN 'AND NOT (x.removed_at IS NULL AND EXISTS (SELECT 1 FROM allergies k WHERE k.patient_id = $1 AND k.removed_at IS NULL AND (lower(btrim(k.substance)), lower(btrim(coalesce(k.reaction, ''''))), coalesce(k.severity, ''''))
                                                                       = (lower(btrim(x.substance)), lower(btrim(coalesce(x.reaction, ''''))), coalesce(x.severity, ''''))))'
      WHEN 'medications' THEN 'AND NOT (x.status = ''active'' AND NOT EXISTS (SELECT 1 FROM medications r WHERE r.replaced_by = x.med_id) AND EXISTS (SELECT 1 FROM medications k WHERE k.patient_id = $1 AND k.status = ''active'' AND (lower(btrim(k.name)), k.eye, lower(btrim(coalesce(k.sig, ''''))))
                                                                       = (lower(btrim(x.name)), x.eye, lower(btrim(coalesce(x.sig, ''''))))))'
      WHEN 'problems' THEN 'AND NOT (x.status = ''active'' AND NOT EXISTS (SELECT 1 FROM problems r WHERE r.replaced_by = x.problem_id) AND EXISTS (SELECT 1 FROM problems k WHERE k.patient_id = $1 AND k.status = ''active'' AND (coalesce(k.code, ''''), lower(btrim(k.description)), k.eye)
                                                                       = (coalesce(x.code, ''''), lower(btrim(x.description)), x.eye)))'
      ELSE '' END;
    EXECUTE format('WITH m AS (UPDATE %I x SET patient_id = $1 WHERE x.patient_id = $2 %s RETURNING x.%I AS id) SELECT jsonb_agg(id) FROM m', t.tab, besides, t.key) INTO ids USING p_kept, p_other;
    IF ids IS NOT NULL THEN all_moved := all_moved || jsonb_build_object(t.tab, ids); END IF;
  END LOOP;
  SET CONSTRAINTS imaging_studies_encounter_id_patient_id_clinic_id_fkey IMMEDIATE;
  PERFORM chart_fill(p_kept, p_filled);
  UPDATE patients SET joined_into = p_kept WHERE patient_id = p_other;
  UPDATE chart_joins SET moved = all_moved, had = all_had, moving = NULL WHERE join_id = j;
  RETURN j;
END $$;

-- It was the wrong person: what came from the other chart goes back, with everything written since on its visits. What the kept chart had of its own stays there, whatever visit it was used at.
-- What else was written since stays on the kept chart; separate_charts.py names it to the people who must sort it out.
CREATE FUNCTION chart_separate(p_join uuid, p_reason text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE j chart_joins; t record; visits uuid[]; more uuid[];
BEGIN
  SELECT * INTO j FROM chart_joins WHERE join_id = p_join AND clinic_id = current_clinic() FOR UPDATE;
  IF j.join_id IS NULL OR j.undone_at IS NOT NULL THEN
    RAISE EXCEPTION 'these charts are not joined any more' USING ERRCODE = 'check_violation';
  END IF;
  PERFORM chart_join_allowed(j.kept, j.other);
  IF EXISTS (SELECT 1 FROM chart_joins WHERE kept = j.kept AND undone_at IS NULL AND joined_at > j.joined_at) THEN
    RAISE EXCEPTION 'another chart was joined after this one: separate that one first' USING ERRCODE = 'check_violation';
  END IF;
  visits := ARRAY(SELECT jsonb_array_elements_text(j.moved -> 'encounters')::uuid);
  -- ... and the visits since that came from its own bookings: one it had already, or one made for its follow-ups (which such a visit can have made, or a booking that was missed).
  -- Who really came is another question: separate_charts.py asks about every visit that was opened while the charts were joined.
  LOOP
    more := ARRAY(SELECT DISTINCT e.encounter_id FROM encounters e JOIN appointments a ON a.encounter_id = e.encounter_id LEFT JOIN recalls r ON r.recall_id = a.recall_id
                  WHERE e.patient_id = j.kept AND e.encounter_id <> ALL (visits) AND NOT coalesce(j.had -> 'encounters', '[]') ? e.encounter_id::text AND NOT coalesce(j.had -> 'appointments', '[]') ? a.appointment_id::text
                    AND (coalesce(j.moved -> 'appointments', '[]') ? a.appointment_id::text OR coalesce(j.moved -> 'recalls', '[]') ? a.recall_id::text OR r.encounter_id = ANY (visits)
                         OR a.recall_id IN (SELECT o.recall_id FROM appointments o WHERE o.patient_id = j.kept AND coalesce(j.moved -> 'appointments', '[]') ? o.appointment_id::text)));
    EXIT WHEN more = '{}';
    visits := visits || more;
  END LOOP;
  UPDATE patients SET joined_into = NULL WHERE patient_id = j.other;
  UPDATE chart_joins SET moving = pg_current_xact_id() WHERE join_id = p_join;
  SET CONSTRAINTS imaging_studies_encounter_id_patient_id_clinic_id_fkey DEFERRED;
  FOR t IN SELECT * FROM chart_tables() LOOP
    EXECUTE format('UPDATE %I x SET patient_id = $1 WHERE x.patient_id = $2 AND (x.%2$I::text IN (SELECT jsonb_array_elements_text($3)) OR x.%2$I::text NOT IN (SELECT jsonb_array_elements_text($5)) AND (%3$s))', t.tab, t.key,
                   CASE t.tab
                     WHEN 'encounters' THEN 'x.encounter_id = ANY($4)'
                     WHEN 'patient_payments' THEN 'x.voids::text IN (SELECT jsonb_array_elements_text($3)) OR x.for_claim IN (SELECT claim_id FROM billing_claims WHERE encounter_id = ANY($4))'
                     -- a new booking: where the visit it became is, else where the follow-up is that it was made for
                     WHEN 'appointments' THEN 'x.encounter_id = ANY($4) OR x.encounter_id IS NULL AND x.recall_id IN (SELECT recall_id FROM recalls WHERE encounter_id = ANY($4) OR recall_id::text IN (SELECT jsonb_array_elements_text($6 -> ''recalls'')))'
                     -- a follow-up made because one of its bookings was missed or cancelled (appointments come first in this loop)
                     WHEN 'recalls' THEN 'x.encounter_id = ANY($4) OR x.encounter_id IS NULL AND x.recall_id IN (SELECT recall_id FROM appointments WHERE patient_id = $1)'
                     -- the report that answers one of its referrals
                     WHEN 'imaging_studies' THEN 'x.encounter_id = ANY($4) OR x.encounter_id IS NULL AND x.study_id IN (SELECT report_study_id FROM tasks WHERE encounter_id = ANY($4) OR task_id::text IN (SELECT jsonb_array_elements_text($6 -> ''tasks'')))'
                     ELSE CASE WHEN t.by_visit THEN 'x.encounter_id = ANY($4)' ELSE 'false' END END)
      USING j.other, j.kept, coalesce(j.moved -> t.tab, '[]'), visits, coalesce(j.had -> t.tab, '[]'), j.moved;
  END LOOP;
  SET CONSTRAINTS imaging_studies_encounter_id_patient_id_clinic_id_fkey IMMEDIATE;
  -- Where a row of one chart now points at a visit or a booking of the other one:
  -- a booking that was checked in to the other person's visit is only booked again (a day that is over is asked about on the schedule);
  UPDATE appointments a SET recall_id = NULL FROM recalls r WHERE a.patient_id IN (j.kept, j.other) AND r.recall_id = a.recall_id AND r.patient_id <> a.patient_id;
  WITH again AS (UPDATE appointments a SET status = CASE a.status WHEN 'checked-in' THEN 'scheduled' ELSE a.status END, encounter_id = NULL FROM encounters e
                 WHERE a.patient_id IN (j.kept, j.other) AND e.encounter_id = a.encounter_id AND e.patient_id <> a.patient_id RETURNING a.recall_id, a.status)
    UPDATE recalls r SET status = 'scheduled' FROM again WHERE r.recall_id = again.recall_id AND again.status = 'scheduled' AND r.status = 'due';
  -- a follow-up that the other person's visit completed is still to come; one without a booking of its own is to be booked;
  INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason) SELECT r.clinic_id, r.patient_id, (SELECT o.encounter_id FROM encounters o WHERE o.encounter_id = r.encounter_id AND o.patient_id = r.patient_id), r.due_on, r.reason
    FROM recalls r JOIN encounters e ON e.encounter_id = r.fulfilled_by_encounter WHERE r.patient_id IN (j.kept, j.other) AND e.patient_id IN (j.kept, j.other) AND e.patient_id <> r.patient_id AND r.done_at > j.joined_at;
  UPDATE recalls r SET status = 'due' WHERE r.patient_id IN (j.kept, j.other) AND r.status = 'scheduled'
    AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.recall_id = r.recall_id AND a.status IN ('scheduled', 'checked-in'));
  -- a diagnosis of one chart that was signed at the other person's visit is no longer that visit's (separate_charts.py writes it on the other chart too).
  UPDATE problems p SET encounter_id = NULL FROM encounters e WHERE p.patient_id IN (j.kept, j.other) AND e.encounter_id = p.encounter_id AND e.patient_id <> p.patient_id AND p.status = 'active';
  PERFORM set_config('app.correction_reason', 'charts separated: ' || p_reason, true);                                 -- a sex that was taken over
  PERFORM chart_fill(j.kept, (SELECT coalesce(jsonb_object_agg(key, jsonb_build_array(value -> 1, value -> 0)), '{}') FROM jsonb_each(j.filled)));
  UPDATE chart_joins SET moving = NULL, undone_at = now(), undone_by = current_app_user(), undone_reason = p_reason WHERE join_id = p_join;
  INSERT INTO charts_apart (clinic_id, chart_a, chart_b) VALUES (j.clinic_id, least(j.kept, j.other), greatest(j.kept, j.other)) ON CONFLICT DO NOTHING;
END $$;
REVOKE ALL ON FUNCTION chart_join_allowed(uuid, uuid), chart_fill(uuid, jsonb), chart_join(uuid, uuid, text, jsonb), chart_separate(uuid, text), chart_tables() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION chart_join(uuid, uuid, text, jsonb), chart_separate(uuid, text) TO ehr_app;
