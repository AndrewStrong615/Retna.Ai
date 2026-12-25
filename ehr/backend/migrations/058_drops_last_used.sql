-- When the patient last used the pressure drops, in their own words. The technician asks only when today's pressure is clearly up (app/pressure_change.py).
ALTER TABLE clinical_findings ADD COLUMN drops_last_used text
  CONSTRAINT drops_last_used_ok CHECK (drops_last_used = btrim(drops_last_used) AND length(drops_last_used) BETWEEN 1 AND 200);
