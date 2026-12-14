-- PR 71 final review: recovering a rotation whose answer never reached the browser, without weakening replay detection.
--
-- The race (reproduced in e2e/refresh_recovery_real.js before this migration): a tab sends its refresh, the server
-- rotates (old token used, successor stored), and the answer is lost, delayed, or its tab is suspended past its
-- cross-tab lease. The browser still holds the OLD cookie, so the next refresh (another tab, or a retry) presents a
-- used token and session_refresh ended the session as 'refresh_reuse', signing out a legitimate user.
--
-- The protocol (app/main.py refresh, app/auth.successor_token): the browser names each rotation operation with a
-- random id (header X-Aetheris-Refresh-Op, 128+ bits, kept by the web app until that operation got a definite answer).
-- The server no longer draws the successor at random when an id is given: it is HMAC(server key, old token, op id).
-- The database still stores only the successor's sha256. A RETRY of the same operation (same old cookie, same op id)
-- recomputes the same successor, so this function can recognise it and re-deliver that SAME token: nothing is rotated
-- again, no second live token exists, and the late original answer (if it ever arrives) sets the same cookie.
--
-- It is a recovery only if ALL hold (otherwise it is reuse, exactly as before, and the session ends):
--   * the presented token was used, and its successor (generation + 1) is the hash the server just recomputed:
--     proves the same old token AND the same op id (no one can compute it without the server key);
--   * that successor is still unused: the chain has not moved on (once the new token was used, any old one is reuse);
--   * it is asked within p_recover (app setting REFRESH_RECOVERY_SECONDS, default 120 s; 0 = off) of the rotation;
--   * the session is otherwise usable (not revoked, not idle/absolute expired, user not disabled).
-- Recovery changes nothing in the token chain; it is audited ('refresh_recovered'). An attacker who stole the old
-- cookie but not the op id gets reuse (session ended). One who had both within the window gets the SAME token the
-- user has; whichever of the two uses it second presents a used token, so the theft still ends the session.

DROP FUNCTION session_refresh(bytea, bytea);

-- status: 'ok' | 'invalid' (unknown token) | 'reuse' | 'revoked' | 'expired' | 'account_disabled'.
-- recovered: true when 'ok' re-delivered the existing successor (p_new) instead of rotating.
CREATE FUNCTION session_refresh(p_old bytea, p_new bytea, p_recover interval,
                                OUT status text, OUT session_id uuid, OUT user_id uuid, OUT clinic_id uuid,
                                OUT role text, OUT absolute_expires_at timestamptz, OUT recovered boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE t refresh_tokens;  n refresh_tokens;  s auth_sessions;  u users;  why text;
BEGIN
  recovered := false;
  -- locks in generation order (presented token, then its successor), then the session: the same order a normal
  -- rotation of the successor takes (its token, then the session), so the two can never deadlock
  SELECT * INTO t FROM refresh_tokens r WHERE r.token_hash = p_old FOR UPDATE;
  IF NOT FOUND THEN status := 'invalid'; RETURN; END IF;
  IF t.used_at IS NOT NULL THEN
    SELECT * INTO n FROM refresh_tokens r
    WHERE r.session_id = t.session_id AND r.generation = t.generation + 1 FOR UPDATE;
    recovered := coalesce(p_recover > interval '0' AND n.token_hash = p_new AND n.used_at IS NULL
                          AND clock_timestamp() < t.used_at + p_recover, false);
  END IF;
  SELECT * INTO s FROM auth_sessions a WHERE a.session_id = t.session_id FOR UPDATE;
  SELECT * INTO u FROM users x WHERE x.user_id = s.user_id;
  session_id := s.session_id;
  IF t.used_at IS NOT NULL AND NOT recovered THEN
    PERFORM session_end(s.session_id, 'refresh_reuse');
    PERFORM session_audit(s, 'refresh_reuse', jsonb_build_object('generation', t.generation));
    status := 'reuse'; RETURN;
  END IF;
  why := session_problem(s, u.disabled_at);
  IF why IS NULL AND clock_timestamp() >= (CASE WHEN recovered THEN n.expires_at ELSE t.expires_at END) THEN
    why := 'absolute_timeout';
  END IF;
  IF why IS NOT NULL THEN
    IF why <> 'revoked' THEN PERFORM session_end(s.session_id, why); END IF;
    status := CASE why WHEN 'revoked' THEN 'revoked' WHEN 'account_disabled' THEN 'account_disabled' ELSE 'expired' END;
    recovered := false;
    RETURN;
  END IF;
  IF recovered THEN
    PERFORM session_audit(s, 'refresh_recovered', jsonb_build_object('generation', n.generation));
  ELSE
    UPDATE refresh_tokens SET used_at = clock_timestamp() WHERE token_hash = p_old;
    INSERT INTO refresh_tokens (token_hash, session_id, generation, expires_at)
    VALUES (p_new, s.session_id, t.generation + 1, s.absolute_expires_at);
    UPDATE auth_sessions a SET last_refresh_at = clock_timestamp() WHERE a.session_id = s.session_id;
  END IF;
  status := 'ok';  user_id := u.user_id;  clinic_id := u.clinic_id;  role := u.role;
  absolute_expires_at := s.absolute_expires_at;
END $$;
REVOKE ALL ON FUNCTION session_refresh(bytea, bytea, interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_refresh(bytea, bytea, interval) TO ehr_app;
