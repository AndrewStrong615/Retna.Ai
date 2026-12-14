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

-- Late answers (PR 71 review): the answer of rotation S0 -> S1 can reach the browser AFTER another tab recovered S1 and
-- already rotated S1 -> S2. With one cookie name, its Set-Cookie would overwrite S2 with the used S1, and the next
-- refresh would be reuse. So each token gets its OWN cookie name (app/auth.refresh_cookie_name): a late answer adds a
-- second cookie instead of replacing the newer one, and the browser sends both. This function therefore takes every
-- presented token and uses ONE of them:
--   * the presented token that is still unused (the live one) if there is one. A used token of the SAME session next
--     to it is harmless: it is an older link of the chain the live token proves (one unused token per session, so the
--     live one is that session's newest), and whoever has the live token already has the session;
--   * otherwise the most recently issued presented token, judged exactly as before (recovery, or reuse = session ends).
-- A used token presented WITHOUT its own session's live token is therefore still reuse. A used token of ANOTHER
-- session is never made harmless by this session's live token (PR 71 review 4): that other session is judged on its
-- own and ended as 'refresh_reuse' (if still open), while the session of the chosen token is handled as usual, so an
-- unrelated live session is not ended by someone else's replayed cookie. p_new holds the successor proposed for each
-- presented token (derived from it and the op id, or random), in the same order; new_hash says which one was used.

DROP FUNCTION session_refresh(bytea, bytea);

-- status: 'ok' | 'invalid' (no presented token is known) | 'reuse' | 'revoked' | 'expired' | 'account_disabled'.
-- recovered: true when 'ok' re-delivered the existing successor instead of rotating. new_hash: the token now live.
CREATE FUNCTION session_refresh(p_old bytea[], p_new bytea[], p_recover interval,
                                OUT status text, OUT session_id uuid, OUT user_id uuid, OUT clinic_id uuid,
                                OUT role text, OUT absolute_expires_at timestamptz, OUT recovered boolean,
                                OUT new_hash bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE t refresh_tokens;  n refresh_tokens;  s auth_sessions;  o auth_sessions;  u users;  why text;  p_cand bytea;
BEGIN
  recovered := false;
  IF coalesce(array_length(p_old, 1), 0) = 0 OR array_length(p_old, 1) <> array_length(p_new, 1)
     OR array_length(p_old, 1) > 8 THEN
    status := 'invalid'; RETURN;
  END IF;
  -- locks in generation order (the chosen token, then its successor), then the session: the same order a normal
  -- rotation of the successor takes (its token, then the session), so the two can never deadlock
  SELECT * INTO t FROM refresh_tokens r WHERE r.token_hash = ANY (p_old)
  ORDER BY (r.used_at IS NULL) DESC, r.issued_at DESC LIMIT 1 FOR UPDATE;
  IF NOT FOUND THEN status := 'invalid'; RETURN; END IF;
  p_cand := p_new[array_position(p_old, t.token_hash)];
  IF t.used_at IS NOT NULL THEN
    SELECT * INTO n FROM refresh_tokens r
    WHERE r.session_id = t.session_id AND r.generation = t.generation + 1 FOR UPDATE;
    recovered := coalesce(p_recover > interval '0' AND n.token_hash = p_cand AND n.used_at IS NULL
                          AND clock_timestamp() < t.used_at + p_recover, false);
  END IF;
  -- every session a presented token belongs to, locked in session_id order (so two such requests cannot deadlock)
  PERFORM 1 FROM auth_sessions a
  WHERE a.session_id IN (SELECT r.session_id FROM refresh_tokens r WHERE r.token_hash = ANY (p_old))
  ORDER BY a.session_id FOR UPDATE;
  -- replay detection for OTHER sessions: their used tokens are not covered by this session's live token
  FOR o IN SELECT a.* FROM auth_sessions a
           WHERE a.session_id <> t.session_id AND a.session_id IN
                 (SELECT r.session_id FROM refresh_tokens r WHERE r.token_hash = ANY (p_old) AND r.used_at IS NOT NULL)
           ORDER BY a.session_id LOOP
    IF session_end(o.session_id, 'refresh_reuse') THEN
      PERFORM session_audit(o, 'refresh_reuse', jsonb_build_object('presented_with_session', t.session_id));
    END IF;
  END LOOP;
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
    UPDATE refresh_tokens SET used_at = clock_timestamp() WHERE token_hash = t.token_hash;
    INSERT INTO refresh_tokens (token_hash, session_id, generation, expires_at)
    VALUES (p_cand, s.session_id, t.generation + 1, s.absolute_expires_at);
    UPDATE auth_sessions a SET last_refresh_at = clock_timestamp() WHERE a.session_id = s.session_id;
  END IF;
  status := 'ok';  user_id := u.user_id;  clinic_id := u.clinic_id;  role := u.role;
  absolute_expires_at := s.absolute_expires_at;  new_hash := p_cand;
END $$;
REVOKE ALL ON FUNCTION session_refresh(bytea[], bytea[], interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION session_refresh(bytea[], bytea[], interval) TO ehr_app;
