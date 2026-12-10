-- Phase 0.2 (MASTER_ROADMAP.md C-3): the claim row itself is the durable work item (a transactional outbox).
-- Before: signing committed the claim as 'pending' and only AFTER the commit pushed a job onto Redis. If Redis was
-- down at that moment, or the API stopped between the commit and the push, nothing ever pushed it again: the claim sat
-- in 'pending' forever with no task and no error. Now the worker finds its work in Postgres (Redis is only a wake-up
-- nudge), so a claim that is committed is a claim that will be worked on.
--
-- States the worker moves a claim through:
--   pending/queued --lease--> submitting --answer--> submitted | accepted | rejected      (normal)
--   submitting --"not sent" (safe to retry)--> pending, next_attempt_at later; after max attempts --> error
--   submitting --ambiguous failure (may have been received)--> error                       (a person decides)
--   submitting, lease expired (worker died mid-submission) --> error                        (a person decides)
-- 'error' always comes with a biller task; a person resubmits it (/claims/{id}/resubmit).

ALTER TABLE billing_claims DROP CONSTRAINT clearinghouse_status_ok;
ALTER TABLE billing_claims ADD CONSTRAINT clearinghouse_status_ok CHECK (clearinghouse_status IN
  ('review', 'pending', 'queued', 'submitting', 'submitted', 'accepted', 'rejected', 'error', 'paid', 'denied'));

ALTER TABLE billing_claims
  ADD COLUMN attempts        integer NOT NULL DEFAULT 0,       -- submissions tried since the last (re)submit
  ADD COLUMN next_attempt_at timestamptz NOT NULL DEFAULT now(),  -- not before this (back-off after a failure)
  ADD COLUMN last_attempt_at timestamptz,
  ADD COLUMN last_error      text,                             -- most recent failure, for the biller
  ADD COLUMN lease_until     timestamptz;                      -- while 'submitting': the worker's lease

-- A lease always has an end; only a claim being submitted has one.
ALTER TABLE billing_claims ADD CONSTRAINT submitting_has_lease
  CHECK ((clearinghouse_status = 'submitting') = (lease_until IS NOT NULL));

CREATE INDEX billing_claims_due ON billing_claims (next_attempt_at)
  WHERE clearinghouse_status IN ('pending', 'queued', 'submitting');

-- The worker serves every clinic, but RLS lets it see one clinic at a time. This function (owner rights) tells it
-- only WHICH claims need work and in which clinic; it then reads and changes each claim under that clinic's RLS.
-- No claim content, no PHI.
CREATE FUNCTION claim_jobs_due(max_rows integer) RETURNS TABLE (clinic_id uuid, claim_id uuid, stale boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT b.clinic_id, b.claim_id, b.clearinghouse_status = 'submitting'
  FROM billing_claims b
  WHERE (b.clearinghouse_status IN ('pending', 'queued') AND b.next_attempt_at <= now())
     OR (b.clearinghouse_status = 'submitting' AND b.lease_until < now())
  ORDER BY b.next_attempt_at
  LIMIT max_rows
$$;
REVOKE ALL ON FUNCTION claim_jobs_due(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION claim_jobs_due(integer) TO ehr_app;

-- Each worker step writes one CLAIM audit row with where the claim came from and went (ids, states, attempt; no PHI).
ALTER TABLE audit_logs DROP CONSTRAINT audit_logs_action_check;
ALTER TABLE audit_logs ADD CONSTRAINT audit_logs_action_check CHECK (action IN
  ('CREATE', 'READ', 'UPDATE', 'DELETE', 'SIGN', 'AMEND', 'APPROVE', 'ADMIN', 'FAILED', 'CLAIM'));
