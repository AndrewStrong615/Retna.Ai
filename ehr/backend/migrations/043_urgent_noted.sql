-- Urgent measurements (app/urgent.py): whether a visit is urgent is worked out from its measurements each time, never stored. What is
-- stored is what its physician has noted, which puts the patient back in the usual order; a worse value is urgent again.
ALTER TABLE encounters ADD COLUMN urgent_noted text[], ADD COLUMN urgent_noted_by uuid REFERENCES users, ADD COLUMN urgent_noted_at timestamptz,
  ADD CONSTRAINT urgent_noted_whole CHECK (num_nonnulls(urgent_noted, urgent_noted_by, urgent_noted_at) IN (0, 3));
-- 81 to 99 mmHg can be read off some devices: refusing exactly the highest pressures left them unmarked
ALTER TABLE clinical_findings DROP CONSTRAINT clinical_findings_iop_od_check, DROP CONSTRAINT clinical_findings_iop_os_check,
  ADD CONSTRAINT clinical_findings_iop_od_check CHECK (iop_od BETWEEN 0 AND 99), ADD CONSTRAINT clinical_findings_iop_os_check CHECK (iop_os BETWEEN 0 AND 99);
