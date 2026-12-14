-- Phase 0.4: server-side sessions, rotating single-use refresh tokens, logout, idle and absolute expiry.
--
-- Model (also in app/auth.py and ehr/README.md):
--   * A session starts when the TOTP step succeeds (session_create, in the same transaction that claims the code).
--   * The browser holds a refresh token (256 random bits) in an HttpOnly cookie. Only its sha256 is stored here.
--     Each successful refresh marks the presented token used and issues the next one (generation + 1); at most one
--     unused token per session exists (partial unique index), so two refreshes can never both succeed.
--   * A used token presented again = reuse (stolen copy or replay): the whole session is revoked and audited.
--   * Every authenticated API request checks its session here (session_check): revoked, idle, past its absolute
--     lifetime, or the user disabled -> refused. Revocation therefore takes effect at once, not when the 15-minute
--     access token runs out. Refreshing never moves the absolute expiry and never counts as activity.
--   * A changed password hash or MFA secret, or a disabled account, revokes every session of that user (trigger).
--
-- The API role (ehr_app) gets NO privileges on these tables (and RLS is on with no policy, as a second wall): only the
-- SECURITY DEFINER functions below, which take the user and clinic from the transaction (db.scoped) or from a token
-- hash, never from a client-supplied id. Nothing here stores a raw token.
--
-- Existing data: no session existed before, so nothing is migrated; access tokens issued before this migration carry
-- no session id and are refused (users sign in again). users.disabled_at is NULL for every existing user.

ALTER TABLE users ADD COLUMN disabled_at timestamptz;
-- lets sessions reference (user, clinic) together, so a session's clinic is always its user's clinic
ALTER TABLE users ADD CONSTRAINT users_user_clinic UNIQUE (user_id, clinic_id);

CREATE TABLE auth_sessions (
  session_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id             uuid NOT NULL,
  clinic_id           uuid NOT NULL,
  created_at          timestamptz NOT NULL DEFAULT clock_timestamp(),
  last_activity_at    timestamptz NOT NULL DEFAULT clock_timestamp(),   -- written at most once per minute (app setting)
  last_refresh_at     timestamptz,
  idle_timeout        interval NOT NULL CHECK (idle_timeout >= interval '1 minute' AND idle_timeout <= interval '24 hours'),
  absolute_expires_at timestamptz NOT NULL,
  revoked_at          timestamptz,
  revoke_reason       text CHECK (revoke_reason IN ('logout', 'logout_all', 'revoked_by_user', 'refresh_reuse',
                                                    'idle_timeout', 'absolute_timeout', 'password_changed',
                                                    'mfa_changed', 'account_disabled')),
  user_agent          text CHECK (length(user_agent) <= 120),   -- shortened browser string, to recognise "this laptop"
  ip                  text CHECK (length(ip) <= 64),           -- client address at sign-in (app/auth.client_ip)
  FOREIGN KEY (user_id, clinic_id) REFERENCES users (user_id, clinic_id) ON DELETE CASCADE,
  CHECK (absolute_expires_at > created_at AND absolute_expires_at <= created_at + interval '7 days'),
  CHECK ((revoked_at IS NULL) = (revoke_reason IS NULL))
);
CREATE INDEX auth_sessions_user_live ON auth_sessions (user_id) WHERE revoked_at IS NULL;

CREATE TABLE refresh_tokens (
  token_hash  bytea PRIMARY KEY CHECK (length(token_hash) = 32),   -- sha256 of the token; the token itself never
  session_id  uuid NOT NULL REFERENCES auth_sessions ON DELETE CASCADE,
  generation  integer NOT NULL CHECK (generation >= 1),
  issued_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  expires_at  timestamptz NOT NULL,
  used_at     timestamptz,                                        -- set when rotated; never cleared
  UNIQUE (session_id, generation),
  CHECK (expires_at > issued_at)
);
-- One live (unused) token per session: a second concurrent rotation cannot insert its successor.
CREATE UNIQUE INDEX refresh_tokens_one_live ON refresh_tokens (session_id) WHERE used_at IS NULL;

REVOKE ALL ON auth_sessions, refresh_tokens FROM PUBLIC;
ALTER TABLE auth_sessions ENABLE ROW LEVEL SECURITY;     -- no policy: any non-owner role sees no row even if granted
ALTER TABLE refresh_tokens ENABLE ROW LEVEL SECURITY;

-- AUTH audit row for a session event, in the session user's clinic. record_id = session id; detail never holds a token.
CREATE FUNCTION session_audit(s auth_sessions, p_event text, p_detail jsonb DEFAULT '{}') RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail)
  VALUES (s.clinic_id, coalesce(current_app_user(), s.user_id), 'AUTH', 'auth_sessions', s.session_id::text,
          jsonb_build_object('event', p_event) || p_detail)
$$;
REVOKE ALL ON FUNCTION session_audit(auth_sessions, text, jsonb) FROM PUBLIC;

-- End one session (if still open) and audit it. Returns true if this call ended it.
CREATE FUNCTION session_end(p_session uuid, p_reason text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE s auth_sessions;
BEGIN
  UPDATE auth_sessions SET revoked_at = clock_timestamp(), revoke_reason = p_reason
  WHERE session_id = p_session AND revoked_at IS NULL RETURNING * INTO s;
  IF NOT FOUND THEN RETURN false; END IF;
  PERFORM session_audit(s, 'session_end', jsonb_build_object('reason', p_reason));
  RETURN true;
END $$;
REVOKE ALL ON FUNCTION session_end(uuid, text) FROM PUBLIC;

-- Why a session can no longer be used, or NULL if it can (the caller has the row; users row joined for the flag).
CREATE FUNCTION session_problem(s auth_sessions, p_disabled timestamptz) RETURNS text
LANGUAGE sql STABLE SET search_path = public AS $$
  SELECT CASE
    WHEN s.revoked_at IS NOT NULL THEN 'revoked'
    WHEN p_disabled IS NOT NULL THEN 'account_disabled'
    WHEN clock_timestamp() >= s.absolute_expires_at THEN 'absolute_timeout'
    WHEN clock_timestamp() >= s.last_activity_at + s.idle_timeout THEN 'idle_timeout'
  END
$$;
REVOKE ALL ON FUNCTION session_problem(auth_sessions, timestamptz) FROM PUBLIC;

-- Start a session for the CURRENT user of this transaction (app.user_id / app.clinic_id, set by db.scoped from the
-- signed pending token after the TOTP step was claimed). Refused (NULL) for a disabled user or one without MFA on.
CREATE FUNCTION session_create(p_token_hash bytea, p_idle interval, p_absolute interval, p_user_agent text, p_ip text,
                               OUT session_id uuid, OUT absolute_expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE u users;  s auth_sessions;
BEGIN
  SELECT * INTO u FROM users WHERE users.user_id = current_app_user() AND users.clinic_id = current_clinic();
  IF NOT FOUND OR u.disabled_at IS NOT NULL OR NOT u.mfa_enabled THEN RETURN; END IF;
  INSERT INTO auth_sessions (user_id, clinic_id, idle_timeout, absolute_expires_at, user_agent, ip)
  VALUES (u.user_id, u.clinic_id, p_idle, clock_timestamp() + p_absolute, left(p_user_agent, 120), left(p_ip, 64))
  RETURNING * INTO s;
  INSERT INTO refresh_tokens (token_hash, session_id, generation, expires_at)
  VALUES (p_token_hash, s.session_id, 1, s.absolute_expires_at);
  PERFORM session_audit(s, 'session_start', jsonb_build_object('ip', s.ip));
  -- housekeeping: token rows of this user's sessions that ended over a day ago (the session rows stay, for audit)
  DELETE FROM refresh_tokens t USING auth_sessions o
  WHERE t.session_id = o.session_id AND o.user_id = u.user_id
    AND least(coalesce(o.revoked_at, 'infinity'), o.absolute_expires_at) < clock_timestamp() - interval '1 day';
  session_id := s.session_id;  absolute_expires_at := s.absolute_expires_at;
END $$;
REVOKE ALL ON FUNCTION session_create(bytea, interval, interval, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_create(bytea, interval, interval, text, text) TO ehr_app;

-- Rotate a refresh token. The token row and then its session are locked, so concurrent refreshes of one token are
-- serialized: the first rotates it, any later one finds it used = reuse, which revokes the session.
-- status: 'ok' | 'invalid' (unknown token) | 'reuse' | 'revoked' | 'expired' | 'account_disabled'.
CREATE FUNCTION session_refresh(p_old bytea, p_new bytea,
                                OUT status text, OUT session_id uuid, OUT user_id uuid, OUT clinic_id uuid,
                                OUT role text, OUT absolute_expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE t refresh_tokens;  s auth_sessions;  u users;  why text;
BEGIN
  SELECT * INTO t FROM refresh_tokens r WHERE r.token_hash = p_old FOR UPDATE;
  IF NOT FOUND THEN status := 'invalid'; RETURN; END IF;
  SELECT * INTO s FROM auth_sessions a WHERE a.session_id = t.session_id FOR UPDATE;
  SELECT * INTO u FROM users x WHERE x.user_id = s.user_id;
  session_id := s.session_id;
  IF t.used_at IS NOT NULL THEN
    PERFORM session_end(s.session_id, 'refresh_reuse');
    PERFORM session_audit(s, 'refresh_reuse', jsonb_build_object('generation', t.generation));
    status := 'reuse'; RETURN;
  END IF;
  why := session_problem(s, u.disabled_at);
  IF why IS NULL AND clock_timestamp() >= t.expires_at THEN why := 'absolute_timeout'; END IF;
  IF why IS NOT NULL THEN
    IF why <> 'revoked' THEN PERFORM session_end(s.session_id, why); END IF;
    status := CASE why WHEN 'revoked' THEN 'revoked' WHEN 'account_disabled' THEN 'account_disabled' ELSE 'expired' END;
    RETURN;
  END IF;
  UPDATE refresh_tokens SET used_at = clock_timestamp() WHERE token_hash = p_old;
  INSERT INTO refresh_tokens (token_hash, session_id, generation, expires_at)
  VALUES (p_new, s.session_id, t.generation + 1, s.absolute_expires_at);
  UPDATE auth_sessions a SET last_refresh_at = clock_timestamp() WHERE a.session_id = s.session_id;
  status := 'ok';  user_id := u.user_id;  clinic_id := u.clinic_id;  role := u.role;
  absolute_expires_at := s.absolute_expires_at;
END $$;
REVOKE ALL ON FUNCTION session_refresh(bytea, bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_refresh(bytea, bytea) TO ehr_app;

-- Checked on every authenticated request. p_user and p_clinic come from the signed access token and must be the
-- session's own (the token's clinic is the one every query of the request is scoped to).
-- p_activity: the request is the person working (not a background poll); last_activity_at is then written if it is
-- older than p_write_after (a throttled write: idle is measured to within that much). Returns NULL if the session is
-- usable, else the reason; an expired or disabled session is ended here.
CREATE FUNCTION session_check(p_session uuid, p_user uuid, p_clinic uuid, p_activity boolean, p_write_after interval)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE s auth_sessions;  d timestamptz;  why text;
BEGIN
  SELECT * INTO s FROM auth_sessions a WHERE a.session_id = p_session AND a.user_id = p_user AND a.clinic_id = p_clinic;
  IF NOT FOUND THEN RETURN 'invalid'; END IF;
  SELECT disabled_at INTO d FROM users WHERE user_id = p_user;
  why := session_problem(s, d);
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
REVOKE ALL ON FUNCTION session_check(uuid, uuid, uuid, boolean, interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_check(uuid, uuid, uuid, boolean, interval) TO ehr_app;

-- Logout. By refresh token (any generation of the session: whoever holds one may end it), or by the session id and
-- user of a signed access token. Safe to call again: returns false when there was nothing open to end.
CREATE FUNCTION session_logout(p_token_hash bytea, p_session uuid, p_user uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE sid uuid;
BEGIN
  IF p_token_hash IS NOT NULL THEN
    SELECT session_id INTO sid FROM refresh_tokens WHERE token_hash = p_token_hash;
  END IF;
  IF sid IS NULL AND p_session IS NOT NULL THEN
    SELECT session_id INTO sid FROM auth_sessions WHERE session_id = p_session AND user_id = p_user;
  END IF;
  IF sid IS NULL THEN RETURN false; END IF;
  RETURN session_end(sid, 'logout');
END $$;
REVOKE ALL ON FUNCTION session_logout(bytea, uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_logout(bytea, uuid, uuid) TO ehr_app;

-- The current user's own sessions that can still be used (never another user's, never another clinic's).
CREATE FUNCTION session_list() RETURNS TABLE (session_id uuid, created_at timestamptz, last_activity_at timestamptz,
                                               absolute_expires_at timestamptz, user_agent text, ip text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT s.session_id, s.created_at, s.last_activity_at, s.absolute_expires_at, s.user_agent, s.ip
  FROM auth_sessions s JOIN users u USING (user_id)
  WHERE s.user_id = current_app_user() AND s.clinic_id = current_clinic() AND u.disabled_at IS NULL
    AND session_problem(s, u.disabled_at) IS NULL
  ORDER BY s.last_activity_at DESC
$$;
REVOKE ALL ON FUNCTION session_list() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_list() TO ehr_app;

-- Revoke one of the current user's own sessions (false if it is not theirs or already ended).
CREATE FUNCTION session_revoke(p_session uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF current_app_user() IS NULL THEN RETURN false; END IF;
  PERFORM 1 FROM auth_sessions WHERE session_id = p_session AND user_id = current_app_user()
                                 AND clinic_id = current_clinic();
  IF NOT FOUND THEN RETURN false; END IF;
  RETURN session_end(p_session, 'revoked_by_user');
END $$;
REVOKE ALL ON FUNCTION session_revoke(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_revoke(uuid) TO ehr_app;

-- Revoke every open session of the current user ('logout_all'). Returns how many were ended.
CREATE FUNCTION session_revoke_all() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE n integer := 0;  sid uuid;
BEGIN
  IF current_app_user() IS NULL THEN RAISE EXCEPTION 'session_revoke_all: no user in this transaction'; END IF;
  FOR sid IN SELECT session_id FROM auth_sessions WHERE user_id = current_app_user() AND revoked_at IS NULL LOOP
    IF session_end(sid, 'logout_all') THEN n := n + 1; END IF;
  END LOOP;
  RETURN n;
END $$;
REVOKE ALL ON FUNCTION session_revoke_all() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_revoke_all() TO ehr_app;

-- Account-security events end every session of the user, whoever made the change (API, admin SQL, a future
-- password-change route): a new password hash, a replaced MFA secret, or the account being disabled.
CREATE FUNCTION users_end_sessions() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE why text;  sid uuid;
BEGIN
  IF NEW.disabled_at IS NOT NULL AND OLD.disabled_at IS NULL THEN why := 'account_disabled';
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
REVOKE ALL ON FUNCTION users_end_sessions() FROM PUBLIC;
CREATE TRIGGER end_sessions AFTER UPDATE OF password_hash, mfa_secret, disabled_at ON users
  FOR EACH ROW EXECUTE FUNCTION users_end_sessions();

-- An admin disables or re-enables a user of THEIR clinic (not themselves). Checked here too, not only by the API.
CREATE FUNCTION auth_set_disabled(p_user uuid, p_disabled boolean) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF current_app_user() IS NULL OR p_user = current_app_user() THEN RETURN false; END IF;
  PERFORM 1 FROM users WHERE user_id = current_app_user() AND clinic_id = current_clinic() AND role = 'admin'
                         AND disabled_at IS NULL;
  IF NOT FOUND THEN RETURN false; END IF;
  UPDATE users SET disabled_at = CASE WHEN p_disabled THEN coalesce(disabled_at, clock_timestamp()) END
  WHERE user_id = p_user AND clinic_id = current_clinic();
  IF NOT FOUND THEN RETURN false; END IF;
  INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail)
  VALUES (current_clinic(), current_app_user(), 'ADMIN', 'users', p_user::text,
          jsonb_build_object('event', CASE WHEN p_disabled THEN 'disable' ELSE 'enable' END));
  RETURN true;
END $$;
REVOKE ALL ON FUNCTION auth_set_disabled(uuid, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_set_disabled(uuid, boolean) TO ehr_app;

-- Sign-in also needs to know a user is disabled (refused at the password step, like a wrong password).
DROP FUNCTION auth_lookup(text);
CREATE FUNCTION auth_lookup(p_email text)
RETURNS TABLE (user_id uuid, clinic_id uuid, role text, password_hash text,
               mfa_secret text, mfa_enabled boolean, disabled boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS
  $$ SELECT user_id, clinic_id, role, password_hash, mfa_secret, mfa_enabled, disabled_at IS NOT NULL
     FROM users WHERE email = lower(p_email) $$;
REVOKE ALL ON FUNCTION auth_lookup(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_lookup(text) TO ehr_app;
