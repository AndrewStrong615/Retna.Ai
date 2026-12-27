-- A doctor's own plans (app/own_plans.py): "my dry eye plan" = the rows of a note they finished once, under a name they gave it. Prescriptions, orders, the return visit and
-- sentences of the plan; never an eye, a treatment or a code. No patient and no visit stands in it, on purpose: it is a pattern, not a part of anybody's record.
-- A plan is never changed, only renamed. Saved again it is a new row and the old one is gone (`gone_at`), so what a note was filed from can always be looked up. Every row
-- belongs to one doctor and nobody else of the clinic can read it.
CREATE TABLE own_plans (
  plan_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL DEFAULT current_clinic() REFERENCES clinics (clinic_id),
  provider_id uuid NOT NULL DEFAULT current_app_user() REFERENCES users (user_id),
  name        text NOT NULL CHECK (length(name) >= 2) CHECK (length(name) <= 60) CHECK (name = btrim(name)),
  rows        jsonb NOT NULL CHECK (jsonb_typeof(rows) = 'array') CHECK (jsonb_array_length(rows) >= 1) CHECK (jsonb_array_length(rows) <= 12),
  created_at  timestamptz NOT NULL DEFAULT now(),
  gone_at     timestamptz
);
CREATE UNIQUE INDEX own_plans_name ON own_plans (provider_id, lower(name)) WHERE gone_at IS NULL;

CREATE FUNCTION own_plans_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.plan_id, NEW.clinic_id, NEW.provider_id, NEW.rows, NEW.created_at) IS DISTINCT FROM (OLD.plan_id, OLD.clinic_id, OLD.provider_id, OLD.rows, OLD.created_at) OR OLD.gone_at IS NOT NULL THEN
    RAISE EXCEPTION 'a saved plan can only be renamed or taken away' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER own_plans_rules BEFORE UPDATE ON own_plans FOR EACH ROW EXECUTE FUNCTION own_plans_rules();
CREATE TRIGGER audit AFTER INSERT OR UPDATE ON own_plans FOR EACH ROW EXECUTE FUNCTION audit_write('plan_id');

ALTER TABLE own_plans ENABLE ROW LEVEL SECURITY;
CREATE POLICY own ON own_plans USING (clinic_id = current_clinic() AND provider_id = current_app_user()) WITH CHECK (clinic_id = current_clinic() AND provider_id = current_app_user());
GRANT SELECT, INSERT, UPDATE (name, gone_at) ON own_plans TO ehr_app;
