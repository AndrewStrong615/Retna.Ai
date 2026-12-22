-- The clinic's own day. Every "today" in the API (current_date, starts_at::date) was the server's UTC day, so from 6 pm in Chicago
-- (4 pm in Los Angeles) a walk-in was filed under tomorrow: a wrong date of service on the note and on the claim, and today's visits
-- vanished from the worklist. The API and the worker now set each transaction's TimeZone from this column (db.scoped).
-- Clinics that exist already keep UTC (what they had) until their zone is set; a new clinic must name its own.
-- The CHECK wants an Area/City name (or UTC) that Postgres knows: 'CST' or 'UTC-5' would pass AT TIME ZONE alone, then break every request
-- of the clinic or mean another zone to Python.
ALTER TABLE clinics ADD COLUMN time_zone text NOT NULL DEFAULT 'UTC'
  CHECK (time_zone ~ '^(UTC|[A-Z][A-Za-z]+(/[A-Z][A-Za-z_+-]+[0-9]*)+)$' AND timestamptz '2026-01-01 00:00+00' AT TIME ZONE time_zone IS NOT NULL);
ALTER TABLE clinics ALTER COLUMN time_zone DROP DEFAULT;
