-- Staff accounts (audit C10.3): an administrator adds people, changes roles, closes accounts and helps with a forgotten
-- password or a lost phone, without ever knowing anyone's password.
--
--   * Adding someone, or resetting their sign-in, gives a one-time code to hand over in person. Only its HMAC is stored, one per
--     person, valid 8 hours. With it the person chooses the password and sets up the authenticator; both are saved together, and
--     the code is gone in the same transaction (setup_finish).
--   * An account waiting for its code has NO password (NULL) and no second factor: nothing the person or a thief had before works.
--   * Every change is checked here too: the caller is an active admin of the same clinic, and never the account itself. Changes in
--     one clinic wait for each other (staff_admin), so two administrators cannot remove each other in the same instant: an
--     administrator is always left.
--   * What gives somebody access asks for the administrator's own 6-digit code again when their last one is over 15 minutes old
--     (auth_sessions.confirmed_at): an unattended screen is not enough to make an account.

ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL;
ALTER TABLE users ADD CONSTRAINT users_no_factor_without_password CHECK (password_hash IS NOT NULL OR NOT mfa_enabled);
-- the API could insert a user of its clinic with any role; now only staff_add can
REVOKE INSERT ON users FROM ehr_app;

CREATE TABLE signin_codes (
  user_id    uuid PRIMARY KEY,                               -- one per person: a new code replaces the old one
  clinic_id  uuid NOT NULL,
  code_id    uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(), -- what a half-finished set-up names, so an older one stops working
  code_hash  bytea NOT NULL CHECK (length(code_hash) = 32),
  issued_by  uuid NOT NULL REFERENCES users,
  issued_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
  expires_at timestamptz NOT NULL CHECK (expires_at > issued_at),
  FOREIGN KEY (user_id, clinic_id) REFERENCES users (user_id, clinic_id) ON DELETE CASCADE
);
REVOKE ALL ON signin_codes FROM PUBLIC;
ALTER TABLE signin_codes ENABLE ROW LEVEL SECURITY;   -- no policy: only the functions below

-- Is the caller an active admin of their clinic, right now? Holds the clinic's staff lock until the transaction ends. mfa_enabled:
-- somebody whose own sign-in was reset while this request waited for the lock is no administrator until they are back, or two of
-- them could reset each other in the same instant and nobody could sign in.
CREATE FUNCTION staff_admin() RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF current_app_user() IS NULL OR current_clinic() IS NULL THEN RETURN false; END IF;
  PERFORM pg_advisory_xact_lock(4, hashtext(current_clinic()::text));
  RETURN EXISTS (SELECT 1 FROM users WHERE user_id = current_app_user() AND clinic_id = current_clinic() AND role = 'admin'
                                       AND disabled_at IS NULL AND mfa_enabled);
END $$;
REVOKE ALL ON FUNCTION staff_admin() FROM PUBLIC;

CREATE FUNCTION staff_event(p_user uuid, p_detail jsonb) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail)
  VALUES (current_clinic(), current_app_user(), 'ADMIN', 'users', p_user::text, p_detail)
$$;
REVOKE ALL ON FUNCTION staff_event(uuid, jsonb) FROM PUBLIC;

-- The clinic's accounts (no rows for anyone but an admin). last_sign_in: the newest session, which session_purge keeps.
CREATE FUNCTION staff_list() RETURNS TABLE (user_id uuid, full_name text, email text, role text, npi text, disabled_at timestamptz,
  has_password boolean, code_expires_at timestamptz, last_sign_in timestamptz, locked_until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF NOT staff_admin() THEN RETURN; END IF;
  RETURN QUERY SELECT u.user_id, u.full_name, u.email, u.role, u.npi, u.disabled_at, u.password_hash IS NOT NULL, c.expires_at,
      (SELECT max(s.created_at) FROM auth_sessions s WHERE s.user_id = u.user_id),
      (SELECT max(l.locked_until) FROM auth_lockouts l WHERE l.locked_until > clock_timestamp()
         AND ((l.scope = 'totp' AND l.key = 'user:' || u.user_id::text)
           OR (l.scope = 'password' AND l.key = 'email:' || encode(sha256(convert_to(lower(btrim(u.email)), 'UTF8')), 'hex'))))
    FROM users u LEFT JOIN signin_codes c USING (user_id) WHERE u.clinic_id = current_clinic()
    ORDER BY u.disabled_at IS NOT NULL, u.full_name, u.email;
END $$;
REVOKE ALL ON FUNCTION staff_list() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION staff_list() TO ehr_app;

-- A new account, without a password: it opens only with the one-time code staff_reset gives next. status 'email_taken' says
-- nothing about whose it is (an address signs in to one clinic only, so it may be another clinic's).
CREATE FUNCTION staff_add(p_email text, p_name text, p_role text, p_npi text, OUT status text, OUT user_id uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
#variable_conflict use_column
BEGIN
  IF NOT staff_admin() THEN status := 'not_allowed'; RETURN; END IF;
  INSERT INTO users AS u (clinic_id, email, full_name, role, npi) VALUES (current_clinic(), lower(btrim(p_email)), p_name, p_role, p_npi)
    ON CONFLICT (email) DO NOTHING RETURNING u.user_id INTO staff_add.user_id;
  IF staff_add.user_id IS NULL THEN status := 'email_taken'; RETURN; END IF;
  PERFORM staff_event(staff_add.user_id, jsonb_build_object('event', 'account_created', 'role', p_role));
  status := 'ok';
END $$;
REVOKE ALL ON FUNCTION staff_add(text, text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION staff_add(text, text, text, text) TO ehr_app;

-- email (the sign-in name), full_name, npi: only the ones p_changes names, so an old page cannot put back what somebody else
-- changed meanwhile. What changed is in the audit log, old and new.
CREATE FUNCTION staff_edit(p_user uuid, p_changes jsonb) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE o users;  n users;  changed jsonb;
BEGIN
  IF NOT staff_admin() THEN RETURN 'not_allowed'; END IF;
  SELECT * INTO o FROM users WHERE user_id = p_user AND clinic_id = current_clinic() FOR NO KEY UPDATE;
  IF NOT FOUND THEN RETURN 'no_user'; END IF;
  -- one's own address: a typing mistake would lock the only administrator out for good, and wrong passwords are counted per address
  IF p_user = current_app_user() AND lower(btrim(p_changes->>'email')) <> o.email THEN RETURN 'not_allowed'; END IF;
  BEGIN
    UPDATE users SET email = lower(btrim(coalesce(p_changes->>'email', email))), full_name = coalesce(p_changes->>'full_name', full_name),
      npi = CASE WHEN p_changes ? 'npi' THEN p_changes->>'npi' ELSE npi END
    WHERE user_id = p_user RETURNING * INTO n;
  EXCEPTION WHEN unique_violation THEN RETURN 'email_taken'; END;
  SELECT jsonb_object_agg(a.key, jsonb_build_object('from', a.value, 'to', b.value)) INTO changed
    FROM jsonb_each(to_jsonb(o)) a JOIN jsonb_each(to_jsonb(n)) b USING (key)
    WHERE a.key IN ('email', 'full_name', 'npi') AND a.value IS DISTINCT FROM b.value;
  IF changed IS NULL THEN RETURN 'unchanged'; END IF;
  PERFORM staff_event(p_user, jsonb_build_object('event', 'account_edited', 'changed', changed));
  RETURN 'ok';
END $$;
REVOKE ALL ON FUNCTION staff_edit(uuid, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION staff_edit(uuid, jsonb) TO ehr_app;

-- A one-time code for someone else's account. The old password and phone stop working at once, every session ends (trigger),
-- and wrong passwords typed so far are forgiven (auth_unlock), or the right person could not use the code.
CREATE FUNCTION staff_reset(p_user uuid, p_code_hash bytea, OUT status text, OUT expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
#variable_conflict use_column
DECLARE u users;
BEGIN
  IF NOT staff_admin() OR p_user = current_app_user() THEN status := 'not_allowed'; RETURN; END IF;
  SELECT * INTO u FROM users WHERE users.user_id = p_user AND users.clinic_id = current_clinic() FOR NO KEY UPDATE;
  IF NOT FOUND THEN status := 'no_user'; RETURN; END IF;
  IF u.disabled_at IS NOT NULL THEN status := 'closed'; RETURN; END IF;
  UPDATE users SET password_hash = NULL, mfa_secret = NULL, mfa_enabled = false WHERE users.user_id = p_user;
  DELETE FROM signin_codes WHERE signin_codes.user_id = p_user;
  INSERT INTO signin_codes AS c (user_id, clinic_id, code_hash, issued_by, expires_at)
    VALUES (p_user, u.clinic_id, p_code_hash, current_app_user(), clock_timestamp() + interval '8 hours')
    RETURNING c.expires_at INTO staff_reset.expires_at;
  PERFORM auth_unlock(p_user);
  PERFORM staff_event(p_user, jsonb_build_object('event', 'signin_code_issued', 'first', u.password_hash IS NULL));
  status := 'ok';
END $$;
REVOKE ALL ON FUNCTION staff_reset(uuid, bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION staff_reset(uuid, bytea) TO ehr_app;

-- ---------- the person with the code ----------

-- Nobody is signed in yet (like auth_lookup): exactly one row for the right email AND code, else none.
CREATE FUNCTION setup_lookup(p_email text, p_code_hash bytea) RETURNS TABLE (code_id uuid, user_id uuid, clinic_id uuid, email text, full_name text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT c.code_id, u.user_id, u.clinic_id, u.email, u.full_name FROM signin_codes c JOIN users u USING (user_id)
  WHERE u.email = lower(btrim(p_email)) AND c.code_hash = p_code_hash AND c.expires_at > clock_timestamp() AND u.disabled_at IS NULL
$$;
REVOKE ALL ON FUNCTION setup_lookup(text, bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION setup_lookup(text, bytea) TO ehr_app;

-- Use the code up: password and authenticator together, or nothing. The account is the transaction's user (from the signed set-up token).
CREATE FUNCTION setup_finish(p_code uuid, p_password_hash text, p_mfa_secret text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE u users;
BEGIN
  SELECT * INTO u FROM users WHERE user_id = current_app_user() AND clinic_id = current_clinic() FOR NO KEY UPDATE;   -- a reset or closing waits, or is seen
  IF NOT FOUND OR u.disabled_at IS NOT NULL OR p_password_hash IS NULL OR p_mfa_secret IS NULL THEN RETURN false; END IF;
  DELETE FROM signin_codes WHERE user_id = u.user_id AND code_id = p_code AND expires_at > clock_timestamp();
  IF NOT FOUND THEN RETURN false; END IF;
  UPDATE users SET password_hash = p_password_hash, mfa_secret = p_mfa_secret, mfa_enabled = true WHERE user_id = u.user_id;
  DELETE FROM totp_used WHERE user_id = u.user_id;   -- those steps belonged to the old authenticator
  INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail)
  VALUES (u.clinic_id, u.user_id, 'AUTH', 'users', u.user_id::text, jsonb_build_object('event', 'signin_code_used'));
  RETURN true;
END $$;
REVOKE ALL ON FUNCTION setup_finish(uuid, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION setup_finish(uuid, text, text) TO ehr_app;

-- The signed-in user's own password. p_old_hash: the one the current password was checked against, so a reset in between wins.
CREATE FUNCTION auth_change_password(p_old_hash text, p_new_hash text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF p_new_hash IS NULL THEN RETURN false; END IF;
  UPDATE users SET password_hash = p_new_hash WHERE user_id = current_app_user() AND clinic_id = current_clinic()
    AND disabled_at IS NULL AND password_hash = p_old_hash;   -- trigger: ends every session
  IF NOT FOUND THEN RETURN false; END IF;
  INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail)
  VALUES (current_clinic(), current_app_user(), 'AUTH', 'users', current_app_user()::text, jsonb_build_object('event', 'password_changed'));
  RETURN true;
END $$;
REVOKE ALL ON FUNCTION auth_change_password(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_change_password(text, text) TO ehr_app;

-- ---------- "it is really you" ----------
ALTER TABLE auth_sessions ADD COLUMN confirmed_at timestamptz;   -- the last 6-digit code entered in this session after sign-in

CREATE FUNCTION session_confirm(p_session uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  UPDATE auth_sessions SET confirmed_at = clock_timestamp()
  WHERE session_id = p_session AND user_id = current_app_user() AND clinic_id = current_clinic() AND revoked_at IS NULL;
  RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION session_confirm(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_confirm(uuid) TO ehr_app;

CREATE FUNCTION session_confirmed(p_session uuid, p_within interval) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM auth_sessions WHERE session_id = p_session AND user_id = current_app_user() AND clinic_id = current_clinic()
                 AND revoked_at IS NULL AND coalesce(confirmed_at, created_at) > clock_timestamp() - p_within)
$$;
REVOKE ALL ON FUNCTION session_confirmed(uuid, interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_confirmed(uuid, interval) TO ehr_app;

-- ---------- existing functions, now under the clinic's staff lock ----------
CREATE OR REPLACE FUNCTION auth_set_disabled(p_user uuid, p_disabled boolean) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE u users;
BEGIN
  IF NOT staff_admin() OR p_user = current_app_user() THEN RETURN false; END IF;
  SELECT * INTO u FROM users WHERE user_id = p_user AND clinic_id = current_clinic() FOR NO KEY UPDATE;
  IF NOT FOUND THEN RETURN false; END IF;
  IF (u.disabled_at IS NOT NULL) = p_disabled THEN RETURN true; END IF;   -- so already (an old list): a code handed over stays valid
  UPDATE users SET disabled_at = CASE WHEN p_disabled THEN clock_timestamp() END WHERE user_id = p_user;
  DELETE FROM signin_codes WHERE user_id = p_user;   -- a code on a slip of paper must not come back to life with the account
  PERFORM staff_event(p_user, jsonb_build_object('event', CASE WHEN p_disabled THEN 'disable' ELSE 'enable' END));
  RETURN true;
END $$;

-- As in 010, with three changes. Only for an administrator (the database checks it too). Failures that have not led to a lock yet are forgiven too: after 10 wrong passwords the right
-- one-time code was refused. And never for oneself: whoever sits at an administrator's open screen could otherwise guess the
-- 6-digit code of auth.confirmed without end.
CREATE OR REPLACE FUNCTION auth_unlock(p_user uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE u users;
BEGIN
  SELECT * INTO u FROM users WHERE user_id = p_user AND clinic_id = current_clinic();
  IF NOT FOUND OR NOT staff_admin() OR p_user = current_app_user() THEN RETURN false; END IF;
  INSERT INTO auth_lockouts AS l (scope, key, locked_at, locked_until)
    SELECT k.scope, k.key, clock_timestamp() - interval '1 microsecond', clock_timestamp()
    FROM (VALUES ('password', 'email:' || encode(sha256(convert_to(lower(btrim(u.email)), 'UTF8')), 'hex')),
                 ('totp', 'user:' || u.user_id::text)) k (scope, key)
    ON CONFLICT ON CONSTRAINT auth_lockouts_pkey DO UPDATE SET locked_until = EXCLUDED.locked_until, locked_at = least(l.locked_at, EXCLUDED.locked_at);
  INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail)
  VALUES (current_clinic(), current_app_user(), 'ADMIN', 'auth', p_user::text, jsonb_build_object('event', 'unlock'));
  RETURN true;
END $$;

CREATE OR REPLACE FUNCTION auth_set_role(p_user uuid, p_role text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE old text;
BEGIN
  IF NOT staff_admin() OR p_user = current_app_user() THEN RETURN 'not_allowed'; END IF;
  SELECT role INTO old FROM users WHERE user_id = p_user AND clinic_id = current_clinic() FOR UPDATE;
  IF NOT FOUND THEN RETURN 'no_user'; END IF;
  IF p_role NOT IN ('provider', 'technician', 'frontdesk', 'biller', 'admin') THEN RETURN 'bad_role'; END IF;
  IF old = p_role THEN RETURN 'unchanged'; END IF;
  UPDATE users SET role = p_role WHERE user_id = p_user AND clinic_id = current_clinic();   -- trigger: audit + end sessions
  RETURN 'ok';
END $$;

-- As in 012, but each person's newest session row stays: it is their "last sign-in" on the Staff page.
CREATE OR REPLACE FUNCTION session_purge(p_keep interval DEFAULT interval '30 days') RETURNS integer
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  WITH gone AS (
    DELETE FROM auth_sessions s
    WHERE least(coalesce(revoked_at, 'infinity'), absolute_expires_at) < clock_timestamp() - greatest(p_keep, interval '1 day')
      AND EXISTS (SELECT 1 FROM auth_sessions n WHERE n.user_id = s.user_id AND n.created_at > s.created_at)
    RETURNING 1)
  SELECT count(*)::int FROM gone
$$;
