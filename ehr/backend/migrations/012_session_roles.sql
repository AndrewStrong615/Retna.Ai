-- Phase 0.4, PR 71 review round 2: a role change takes effect at once, and old session rows are purged.
-- Forward-only on top of 011 (databases that already ran 011 get exactly the same result as fresh ones).
--
-- 1. Role (and clinic) changes end the user's sessions: the trigger from 011 now also fires on `role` and `clinic_id`,
--    with the new reason 'role_changed'. A demoted admin's access token stops working on its next request and the
--    refresh token is refused; the user signs in again and gets a token with the role the database holds.
-- 2. Belt and braces: session_check now also receives the role named in the access token and refuses the request
--    if the database holds a different one (so even a role change that somehow left a session open, e.g. a trigger
--    disabled by a superuser, cannot keep the old privileges). The old 5-argument session_check is dropped, so no code
--    path can skip the role comparison.
-- 3. Role changes are audited (who, from, to), whoever makes them (the API's admin route or an owner in psql).
-- 4. auth_set_role: an admin changes the role of a user of THEIR clinic, never their own; the only way the API can
--    change a role (ehr_app has no UPDATE on users.role, migration 006).
-- 5. session_purge: deletes sessions (and their refresh-token hashes) that ended more than N days ago, for the
--    billing worker to run hourly. Audit rows about those sessions stay (audit_logs is append-only).

ALTER TABLE auth_sessions DROP CONSTRAINT auth_sessions_revoke_reason_check;
ALTER TABLE auth_sessions ADD CONSTRAINT auth_sessions_revoke_reason_check CHECK (revoke_reason IN (
  'logout', 'logout_all', 'revoked_by_user', 'refresh_reuse', 'idle_timeout', 'absolute_timeout',
  'password_changed', 'mfa_changed', 'account_disabled', 'role_changed'));

-- ---------- 1 + 3. ending sessions and auditing on a role change ----------
CREATE OR REPLACE FUNCTION users_end_sessions() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE why text;  sid uuid;
BEGIN
  IF NEW.role IS DISTINCT FROM OLD.role OR NEW.clinic_id IS DISTINCT FROM OLD.clinic_id THEN
    -- audited here, so a change made outside the API (psql as owner) is recorded too
    INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail)
    VALUES (NEW.clinic_id, current_app_user(), 'ADMIN', 'users', NEW.user_id::text,
            jsonb_build_object('event', 'role_change', 'from', OLD.role, 'to', NEW.role)
            || CASE WHEN NEW.clinic_id IS DISTINCT FROM OLD.clinic_id
                    THEN jsonb_build_object('from_clinic', OLD.clinic_id, 'to_clinic', NEW.clinic_id) ELSE '{}' END);
  END IF;
  IF NEW.disabled_at IS NOT NULL AND OLD.disabled_at IS NULL THEN why := 'account_disabled';
  ELSIF NEW.role IS DISTINCT FROM OLD.role OR NEW.clinic_id IS DISTINCT FROM OLD.clinic_id THEN why := 'role_changed';
  ELSIF NEW.password_hash IS DISTINCT FROM OLD.password_hash THEN why := 'password_changed';
  ELSIF OLD.mfa_secret IS NOT NULL AND NEW.mfa_secret IS DISTINCT FROM OLD.mfa_secret THEN why := 'mfa_changed';
  END IF;
  IF why IS NOT NULL THEN
    FOR sid IN SELECT session_id FROM auth_sessions WHERE user_id = NEW.user_id AND revoked_at IS NULL LOOP
      PERFORM session_end(sid, why);
    END LOOP;
  END IF;
  RETURN NULL;
END $$;
DROP TRIGGER end_sessions ON users;
CREATE TRIGGER end_sessions AFTER UPDATE OF password_hash, mfa_secret, disabled_at, role, clinic_id ON users
  FOR EACH ROW EXECUTE FUNCTION users_end_sessions();

-- ---------- 2. the request's role must be the database's ----------
DROP FUNCTION session_check(uuid, uuid, uuid, boolean, interval);
CREATE FUNCTION session_check(p_session uuid, p_user uuid, p_clinic uuid, p_role text, p_activity boolean,
                              p_write_after interval)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE s auth_sessions;  u users;  why text;
BEGIN
  SELECT * INTO s FROM auth_sessions a WHERE a.session_id = p_session AND a.user_id = p_user AND a.clinic_id = p_clinic;
  IF NOT FOUND THEN RETURN 'invalid'; END IF;
  SELECT * INTO u FROM users x WHERE x.user_id = p_user;
  why := session_problem(s, u.disabled_at);
  IF why IS NULL AND (u.role IS DISTINCT FROM p_role OR u.clinic_id IS DISTINCT FROM p_clinic) THEN
    why := 'role_changed';
  END IF;
  IF why IS NOT NULL THEN
    IF why <> 'revoked' THEN PERFORM session_end(s.session_id, why); END IF;
    RETURN why;
  END IF;
  IF p_activity AND s.last_activity_at < clock_timestamp() - p_write_after THEN
    UPDATE auth_sessions a SET last_activity_at = clock_timestamp()
    WHERE a.session_id = p_session AND a.revoked_at IS NULL;
  END IF;
  RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION session_check(uuid, uuid, uuid, text, boolean, interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_check(uuid, uuid, uuid, text, boolean, interval) TO ehr_app;

-- ---------- 4. the admin route ----------
-- Returns 'ok', or why not: 'not_allowed' (caller is not an active admin, or names themselves), 'no_user' (no such
-- user in the caller's clinic: another clinic's user looks the same as an unknown one), 'bad_role', 'unchanged'.
CREATE FUNCTION auth_set_role(p_user uuid, p_role text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE old text;
BEGIN
  IF current_app_user() IS NULL OR p_user = current_app_user() THEN RETURN 'not_allowed'; END IF;
  PERFORM 1 FROM users WHERE user_id = current_app_user() AND clinic_id = current_clinic() AND role = 'admin'
                         AND disabled_at IS NULL;
  IF NOT FOUND THEN RETURN 'not_allowed'; END IF;
  SELECT role INTO old FROM users WHERE user_id = p_user AND clinic_id = current_clinic() FOR UPDATE;
  IF NOT FOUND THEN RETURN 'no_user'; END IF;
  IF p_role NOT IN ('provider', 'technician', 'frontdesk', 'biller', 'admin') THEN RETURN 'bad_role'; END IF;
  IF old = p_role THEN RETURN 'unchanged'; END IF;
  UPDATE users SET role = p_role WHERE user_id = p_user AND clinic_id = current_clinic();   -- trigger: audit + end sessions
  RETURN 'ok';
END $$;
REVOKE ALL ON FUNCTION auth_set_role(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_set_role(uuid, text) TO ehr_app;

-- ---------- 5. retention ----------
-- A session row is only needed while it can be used, and briefly after (the Sessions page, incident review: the audit
-- log keeps the history). Every session ends at most 7 days after it starts (absolute lifetime, migration 011), so
-- "ended or past its absolute expiry more than p_keep ago" eventually covers every row.
CREATE FUNCTION session_purge(p_keep interval DEFAULT interval '30 days') RETURNS integer
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  WITH gone AS (
    DELETE FROM auth_sessions
    WHERE least(coalesce(revoked_at, 'infinity'), absolute_expires_at) < clock_timestamp() - greatest(p_keep, interval '1 day')
    RETURNING 1)
  SELECT count(*)::int FROM gone
$$;
REVOKE ALL ON FUNCTION session_purge(interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_purge(interval) TO ehr_worker;
