-- Phase 0.3 (MASTER_ROADMAP.md C-4): sign-in throttling, lockout and TOTP replay protection, all in PostgreSQL so every
-- API instance shares the same counters and nothing depends on Redis or process memory.
--
-- Policy (also in app/auth.py and ehr/README.md). A "failure" is a wrong password / code, a replayed code, or an
-- attempt still 'pending' (the server died or the database failed between reserving and finishing it: fail closed).
--   TOTP, per account (user):   5 failures in 5 min allowed; the 6th attempt is refused (even with a right code) and
--                               locks MFA for that account for 15 min. Only a password holder can reach this stage.
--   Password, per email:        10 failures in 15 min; the 11th attempt is refused and locks that email for 15 min.
--                               Unknown emails are counted exactly like real ones (no account enumeration).
--   IP:                         30 failures (both stages) in 15 min; the next attempt is refused and blocks the IP 15 min.
--   Reset:                      a successful attempt clears that account's counter for that stage (failures before it
--                               no longer count). It never clears an IP counter, and nothing can succeed while locked.
--   Expiry:                     every lock ends after 15 min (no permanent lockout); an admin can lift a user's locks
--                               early (auth_unlock). Failures before a lock never count again after it.
--
-- The API role (ehr_app) gets NO privileges on these tables: only the SECURITY DEFINER functions below, so it can
-- reserve and finish attempts but cannot read, edit or delete the counters. Nothing here stores a password, a TOTP
-- code or a secret: emails are stored as sha256 of the lower-cased address, TOTP as the accepted 30-second step number.
--
-- Rollback (if ever needed, as the owner): DROP FUNCTION auth_gate, auth_finish, auth_unlock, totp_claim;
-- DROP TABLE auth_attempts, auth_lockouts, totp_used; and restore audit_logs_action_check without 'AUTH' (only after
-- removing nothing: AUTH audit rows are append-only, so keep 'AUTH' in the check rather than delete them).
-- The previous code (no throttling) keeps working on this schema, so an app rollback needs no schema rollback.

CREATE TABLE auth_attempts (
  attempt_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),   -- unguessable: auth_finish needs it
  at          timestamptz NOT NULL DEFAULT clock_timestamp(),
  stage       text NOT NULL CHECK (stage IN ('password', 'totp')),
  account_key text NOT NULL,          -- 'email:<sha256>' (password stage) or 'user:<uuid>' (totp stage)
  user_id     uuid,                   -- the account, when it exists (never shown to the caller)
  clinic_id   uuid,
  ip          text NOT NULL,          -- client address as resolved by app/auth.client_ip (trusted proxies only)
  result      text NOT NULL CHECK (result IN ('pending', 'ok', 'fail', 'locked')),
  reason      text                    -- 'wrong_password', 'wrong_code', 'replay', 'account_locked', 'ip_locked', ...
);
CREATE INDEX auth_attempts_account ON auth_attempts (stage, account_key, at);
CREATE INDEX auth_attempts_ip ON auth_attempts (ip, at);

CREATE TABLE auth_lockouts (
  scope        text NOT NULL CHECK (scope IN ('password', 'totp', 'ip')),
  key          text NOT NULL,         -- account_key for password/totp, the IP for 'ip'
  locked_at    timestamptz NOT NULL,
  locked_until timestamptz NOT NULL,
  PRIMARY KEY (scope, key),
  CHECK (locked_until > locked_at)
);

-- Accepted TOTP time steps (RFC 6238 step = unix time / 30). The code itself is never stored. One row per accepted
-- step and user: the primary key makes a second acceptance of the same step impossible, whatever the application does.
CREATE TABLE totp_used (
  user_id     uuid NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
  time_step   bigint NOT NULL CHECK (time_step > 0),
  accepted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (user_id, time_step)
);

REVOKE ALL ON auth_attempts, auth_lockouts, totp_used FROM PUBLIC;   -- ehr_app / ehr_worker: no table access at all

ALTER TABLE audit_logs DROP CONSTRAINT audit_logs_action_check;
ALTER TABLE audit_logs ADD CONSTRAINT audit_logs_action_check CHECK (action IN
  ('CREATE', 'READ', 'UPDATE', 'DELETE', 'SIGN', 'AMEND', 'APPROVE', 'ADMIN', 'FAILED', 'CLAIM', 'AUTH'));

-- AUTH audit row for a known account (unknown emails are only in auth_attempts, as a hash). Owner rights: the
-- caller has no clinic set at sign-in, and the row is in the account's own clinic and name.
CREATE FUNCTION auth_audit(p_attempt uuid, p_user uuid, p_clinic uuid, p_stage text, p_result text, p_reason text,
                           p_ip text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail)
  SELECT p_clinic, p_user, 'AUTH', 'auth', p_attempt::text,
         jsonb_build_object('stage', p_stage, 'result', p_result, 'reason', p_reason, 'ip', p_ip)
  WHERE p_user IS NOT NULL
$$;
REVOKE ALL ON FUNCTION auth_audit(uuid, uuid, uuid, text, text, text, text) FROM PUBLIC;

-- Failures that still count for one counter: inside the window, after the last success (account counters only) and
-- after the last lock ended or began, so an expired lock gives a fresh budget instead of re-locking at once.
CREATE FUNCTION auth_failures(p_stage text, p_account text, p_ip text, p_window interval, p_since timestamptz)
RETURNS integer LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT count(*)::integer FROM auth_attempts
  WHERE at > greatest(clock_timestamp() - p_window, coalesce(p_since, '-infinity'))
    AND result IN ('pending', 'fail')
    AND (p_ip IS NULL OR ip = p_ip)
    AND (p_account IS NULL OR (stage = p_stage AND account_key = p_account))
$$;
REVOKE ALL ON FUNCTION auth_failures(text, text, text, interval, timestamptz) FROM PUBLIC;

-- Reserve one attempt BEFORE the password / code is checked. Call it in its own transaction and commit, so a
-- concurrent attempt sees this one as a failure until auth_finish says otherwise. Serialized per account and per IP
-- with transaction advisory locks (namespaces 1 = account, 2 = IP, always taken in that order: no deadlock).
-- Returns allowed = false (and writes a 'locked' attempt + lock) when a limit is reached; retry_after in seconds.
CREATE FUNCTION auth_gate(p_stage text, p_email text, p_user uuid, p_clinic uuid, p_ip text,
                          OUT attempt_id uuid, OUT allowed boolean, OUT retry_after integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
  acct text;
  max_fail integer;  win interval;
  lock_for constant interval := interval '15 minutes';
  ip_max constant integer := 30;  ip_win constant interval := interval '15 minutes';
  lk record;  since timestamptz;  why text;  lock_scope text;  locked_key text;  until timestamptz;
BEGIN
  IF p_stage = 'password' THEN
    IF p_email IS NULL THEN RAISE EXCEPTION 'auth_gate: password stage needs the email'; END IF;
    acct := 'email:' || encode(sha256(convert_to(lower(btrim(p_email)), 'UTF8')), 'hex');
    max_fail := 10;  win := interval '15 minutes';
  ELSIF p_stage = 'totp' THEN
    IF p_user IS NULL THEN RAISE EXCEPTION 'auth_gate: totp stage needs the user'; END IF;
    acct := 'user:' || p_user::text;
    max_fail := 5;  win := interval '5 minutes';
  ELSE
    RAISE EXCEPTION 'auth_gate: unknown stage %', p_stage;
  END IF;
  IF p_ip IS NULL OR p_ip = '' THEN RAISE EXCEPTION 'auth_gate: client address required'; END IF;

  PERFORM pg_advisory_xact_lock(1, hashtext(p_stage || '|' || acct));
  PERFORM pg_advisory_xact_lock(2, hashtext(p_ip));

  -- 1. an active lock (account first, then IP)
  SELECT * INTO lk FROM auth_lockouts l WHERE l.scope = p_stage AND l.key = acct AND l.locked_until > clock_timestamp();
  IF FOUND THEN why := 'account_locked'; until := lk.locked_until;
  ELSE
    SELECT * INTO lk FROM auth_lockouts l WHERE l.scope = 'ip' AND l.key = p_ip AND l.locked_until > clock_timestamp();
    IF FOUND THEN why := 'ip_locked'; until := lk.locked_until; END IF;
  END IF;

  -- 2. no lock yet: would this attempt exceed a limit? Then lock now and refuse it.
  IF why IS NULL THEN
    SELECT greatest(
             (SELECT max(a.at) FROM auth_attempts a WHERE a.stage = p_stage AND a.account_key = acct AND a.result = 'ok'),
             (SELECT l.locked_until FROM auth_lockouts l WHERE l.scope = p_stage AND l.key = acct))
      INTO since;
    IF auth_failures(p_stage, acct, NULL, win, since) >= max_fail THEN
      why := 'account_locked'; lock_scope := p_stage; locked_key := acct;
    ELSE
      SELECT l.locked_until INTO since FROM auth_lockouts l WHERE l.scope = 'ip' AND l.key = p_ip;
      IF auth_failures(NULL, NULL, p_ip, ip_win, since) >= ip_max THEN
        why := 'ip_locked'; lock_scope := 'ip'; locked_key := p_ip;
      END IF;
    END IF;
    IF lock_scope IS NOT NULL THEN
      until := clock_timestamp() + lock_for;
      INSERT INTO auth_lockouts AS l (scope, key, locked_at, locked_until) VALUES (lock_scope, locked_key, clock_timestamp(), until)
      ON CONFLICT ON CONSTRAINT auth_lockouts_pkey
        DO UPDATE SET locked_at = EXCLUDED.locked_at, locked_until = EXCLUDED.locked_until;
    END IF;
  END IF;

  IF why IS NOT NULL THEN
    INSERT INTO auth_attempts (stage, account_key, user_id, clinic_id, ip, result, reason)
    VALUES (p_stage, acct, p_user, p_clinic, p_ip, 'locked', why) RETURNING auth_attempts.attempt_id INTO attempt_id;
    PERFORM auth_audit(attempt_id, p_user, p_clinic, p_stage,
                       CASE WHEN lock_scope IS NOT NULL THEN 'lockout' ELSE 'locked' END, why, p_ip);
    allowed := false;
    retry_after := greatest(1, ceil(extract(epoch FROM until - clock_timestamp())))::integer;
    RETURN;
  END IF;

  INSERT INTO auth_attempts (stage, account_key, user_id, clinic_id, ip, result)
  VALUES (p_stage, acct, p_user, p_clinic, p_ip, 'pending') RETURNING auth_attempts.attempt_id INTO attempt_id;
  allowed := true;  retry_after := 0;
END $$;
REVOKE ALL ON FUNCTION auth_gate(text, text, uuid, uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_gate(text, text, uuid, uuid, text) TO ehr_app;

-- Finish a reserved attempt exactly once: pending -> ok | fail. Any other transition is refused, so a finished
-- attempt can never be turned into a success afterwards.
CREATE FUNCTION auth_finish(p_attempt uuid, p_ok boolean, p_reason text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE a auth_attempts;
BEGIN
  UPDATE auth_attempts SET result = CASE WHEN p_ok THEN 'ok' ELSE 'fail' END, reason = p_reason
  WHERE attempt_id = p_attempt AND result = 'pending' RETURNING * INTO a;
  IF NOT FOUND THEN RAISE EXCEPTION 'auth_finish: attempt % is not pending', p_attempt; END IF;
  PERFORM auth_audit(a.attempt_id, a.user_id, a.clinic_id, a.stage, a.result, a.reason, a.ip);
END $$;
REVOKE ALL ON FUNCTION auth_finish(uuid, boolean, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_finish(uuid, boolean, text) TO ehr_app;

-- Accept one TOTP step for the CURRENT user (app.user_id of this transaction, set by db.scoped from the pending token),
-- once. Refused if that step or any later one was already accepted (RFC 6238 section 5.2: one code, one use; an older
-- code still inside the +-1 step window is not accepted after a newer one). Serialized per user; the primary key is
-- the last line of defence. Keeps only the newest steps per user.
CREATE FUNCTION totp_claim(p_step bigint) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE u uuid := current_app_user();
BEGIN
  IF u IS NULL THEN RAISE EXCEPTION 'totp_claim: no user in this transaction'; END IF;
  PERFORM pg_advisory_xact_lock(3, hashtext(u::text));
  IF EXISTS (SELECT 1 FROM totp_used WHERE user_id = u AND time_step >= p_step) THEN
    RETURN false;
  END IF;
  INSERT INTO totp_used (user_id, time_step) VALUES (u, p_step);
  DELETE FROM totp_used WHERE user_id = u AND time_step < p_step - 10;
  RETURN true;
END $$;
REVOKE ALL ON FUNCTION totp_claim(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION totp_claim(bigint) TO ehr_app;

-- An admin lifts the locks of one user of THEIR clinic (both stages). Returns false if the user is not in the
-- caller's clinic. IP blocks are not lifted here (they are not one clinic's to lift); they expire after 15 minutes.
CREATE FUNCTION auth_unlock(p_user uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE u users;
BEGIN
  SELECT * INTO u FROM users WHERE user_id = p_user AND clinic_id = current_clinic();
  IF NOT FOUND OR current_clinic() IS NULL THEN RETURN false; END IF;
  UPDATE auth_lockouts SET locked_until = clock_timestamp(), locked_at = least(locked_at, clock_timestamp() - interval '1 microsecond')
  WHERE locked_until > clock_timestamp()
    AND ((scope = 'totp' AND key = 'user:' || u.user_id::text)
      OR (scope = 'password' AND key = 'email:' || encode(sha256(convert_to(lower(btrim(u.email)), 'UTF8')), 'hex')));
  INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail)
  VALUES (current_clinic(), current_app_user(), 'ADMIN', 'auth', p_user::text, jsonb_build_object('event', 'unlock'));
  RETURN true;
END $$;
REVOKE ALL ON FUNCTION auth_unlock(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_unlock(uuid) TO ehr_app;
