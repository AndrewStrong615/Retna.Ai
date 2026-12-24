-- When the clinic is open (app/hours.py). NULL = nobody has entered it: booking then assumes Monday to Friday, 9 to 5, 20 minutes a visit, as before.
-- {"days": [Sunday first: ["09:00", "17:00"] or null], "lunch": ["12:00", "13:00"] or null, "minutes": {"<provider's user_id>": 30}}
ALTER TABLE clinics ADD COLUMN hours jsonb CHECK (jsonb_typeof(hours) = 'object');
GRANT UPDATE (hours) ON clinics TO ehr_app;

-- Days on which the clinic is closed (provider_id NULL) or one doctor is away. One entered by mistake is removed, and stays on file.
CREATE TABLE closures (
  closure_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL DEFAULT current_clinic(),
  provider_id uuid REFERENCES users,
  from_day    date NOT NULL,
  to_day      date NOT NULL,
  label       text CHECK (length(label) BETWEEN 1 AND 60),     -- "Christmas Day"; never why a doctor is away
  created_by  uuid NOT NULL REFERENCES users,
  created_at  timestamptz NOT NULL DEFAULT now(),
  removed_by  uuid REFERENCES users,
  removed_at  timestamptz,
  CHECK (from_day <= to_day),
  CHECK (provider_id IS NULL OR label IS NULL),
  CHECK ((removed_at IS NULL) = (removed_by IS NULL))
);
CREATE UNIQUE INDEX closures_once ON closures (clinic_id, provider_id, from_day, to_day) NULLS NOT DISTINCT WHERE removed_at IS NULL;
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON closures FOR EACH ROW EXECUTE FUNCTION audit_write('closure_id');
ALTER TABLE closures ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON closures USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (removed_by, removed_at) ON closures TO ehr_app;

-- Every reason the person who booked (or kept) this time was told that nobody is there: the closures, 'weekday', or the opening hours as they were then.
-- A reason that is not among them, such as a day away entered later, puts the patient on the front desk's list of bookings to move.
ALTER TABLE appointments ADD COLUMN closed_ok text[] NOT NULL DEFAULT '{}';
