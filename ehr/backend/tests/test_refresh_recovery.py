"""PR 71 final review: a rotation whose answer never reached the browser is recoverable (migration 013), and every
other use of an old refresh token is still replay. Real PostgreSQL, real HTTP routes; no mocks.

Before migration 013 the retry in test_retry_of_an_interrupted_rotation_gets_the_same_token ended the session as
'refresh_reuse' (the race: rotated on the server, answer lost or its tab suspended, old cookie sent again).
"""
import concurrent.futures as cf
import logging
import secrets
import threading

import psycopg
import pytest

from app import auth, config
from tests.test_auth_throttle import client, ip, make_user, owner
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_sessions import CSRF, TOKENS, access, cookie, ended, ok, session, sid, sign_in


def new_op():
    return secrets.token_urlsafe(16)


def refresh(c, tok, op=None):
    heads = {**CSRF, "Cookie": f"{config.REFRESH_COOKIE}={tok}", **({"X-Aetheris-Refresh-Op": op} if op else {})}
    r = c.post("/auth/refresh", headers=heads)
    if r.status_code == 200:
        TOKENS.append(cookie(r))
    return r


def chain(env, session_id):
    """[(generation, used)] of a session's refresh tokens."""
    return owner(env, "SELECT generation, used_at IS NOT NULL FROM refresh_tokens WHERE session_id = %s "
                      "ORDER BY generation", session_id)


def events(env, session_id, event):
    return owner(env, "SELECT count(*) FROM audit_logs WHERE record_id = %s AND detail->>'event' = %s",
                 session_id, event)[0][0]


def test_retry_of_an_interrupted_rotation_gets_the_same_token(env, caplog):
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    s, op = sid(heads), new_op()
    first = refresh(c, tok, op)                     # the server rotates; this answer is "lost"
    assert first.status_code == 200
    with caplog.at_level(logging.INFO, logger="aetheris.auth"):
        again = refresh(c, tok, op)                 # the browser still has the old cookie: retry, same operation
    assert again.status_code == 200
    assert cookie(again) == cookie(first) == auth.successor_token(tok, op)   # the SAME new token, re-delivered
    assert chain(env, s) == [(1, True), (2, False)]                         # nothing rotated twice
    assert session(env, s)["reason"] is None and ok(c, access(again)) == 200
    assert events(env, s, "refresh_recovered") == 1 and events(env, s, "refresh_reuse") == 0
    assert "re-delivered" in caplog.text and tok not in caplog.text and op not in caplog.text
    assert cookie(first) not in caplog.text
    # the recovered token is an ordinary live token: it rotates normally
    nxt = refresh(c, cookie(again), new_op())
    assert nxt.status_code == 200 and chain(env, s) == [(1, True), (2, True), (3, False)]
    # and now that it was used, the first token with its own op id is plain reuse: the session ends
    ended(refresh(c, tok, op))
    assert session(env, s)["reason"] == "refresh_reuse"
    ended(refresh(c, cookie(nxt)))


def test_retry_when_the_server_never_got_the_request_is_an_ordinary_rotation(env):
    """Network failure BEFORE the server processed it: nothing was rotated; the retry (same op) simply rotates."""
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    op = new_op()
    r = refresh(c, tok, op)
    assert r.status_code == 200 and cookie(r) == auth.successor_token(tok, op)
    assert chain(env, sid(heads)) == [(1, True), (2, False)] and events(env, sid(heads), "refresh_recovered") == 0


@pytest.mark.parametrize("how", ["no op id", "another op id"])
def test_old_token_outside_the_protocol_is_still_reuse(env, how):
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    first = refresh(c, tok, new_op())
    assert first.status_code == 200
    ended(refresh(c, tok, None if how == "no op id" else new_op()))         # stolen copy / stale tab
    assert session(env, sid(heads))["reason"] == "refresh_reuse"
    assert events(env, sid(heads), "refresh_recovered") == 0
    ended(refresh(c, cookie(first)))                                       # the legitimate holder is out too


def test_old_token_two_rotations_back_is_reuse(env):
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    op = new_op()
    one = refresh(c, tok, op)
    two = refresh(c, cookie(one), new_op())
    assert two.status_code == 200
    ended(refresh(c, tok, op))
    assert session(env, sid(heads))["reason"] == "refresh_reuse"


def test_recovery_window_expires(env):
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    op = new_op()
    assert refresh(c, tok, op).status_code == 200
    owner(env, "UPDATE refresh_tokens SET used_at = used_at - make_interval(secs => %s + 1) "
               "WHERE session_id = %s AND generation = 1", config.REFRESH_RECOVERY_SECONDS, sid(heads))
    ended(refresh(c, tok, op))
    assert session(env, sid(heads))["reason"] == "refresh_reuse"


def test_recovery_can_be_turned_off(env, monkeypatch):
    monkeypatch.setattr(config, "REFRESH_RECOVERY_SECONDS", 0)
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    op = new_op()
    assert refresh(c, tok, op).status_code == 200
    ended(refresh(c, tok, op))
    assert session(env, sid(heads))["reason"] == "refresh_reuse"


@pytest.mark.parametrize("spoil", ["disabled", "revoked", "idle"])
def test_no_recovery_for_a_session_that_is_no_longer_usable(env, spoil):
    c = client(ip())
    email = make_user(env)
    heads, tok, _ = sign_in(c, email)
    s, op = sid(heads), new_op()
    assert refresh(c, tok, op).status_code == 200
    if spoil == "disabled":
        owner(env, "UPDATE users SET disabled_at = now() WHERE email = %s", email)
    elif spoil == "revoked":
        owner(env, "UPDATE auth_sessions SET revoked_at = now(), revoke_reason = 'revoked_by_user' "
                   "WHERE session_id = %s", s)
    else:
        owner(env, "UPDATE auth_sessions SET last_activity_at = now() - interval '2 days', "
                   "created_at = now() - interval '2 days', absolute_expires_at = now() + interval '1 hour' "
                   "WHERE session_id = %s", s)
    ended(refresh(c, tok, op))
    want = {"disabled": "account_disabled", "revoked": "revoked_by_user", "idle": "idle_timeout"}[spoil]
    assert session(env, s)["reason"] == want and events(env, s, "refresh_recovered") == 0


def test_concurrent_retries_of_one_operation_rotate_once(env):
    """Several tabs/retries of the SAME interrupted operation at the same instant: one rotation, all get its token."""
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    op = new_op()
    gate = threading.Barrier(8)

    def one(_):
        gate.wait()
        r = refresh(client(ip()), tok, op)
        return r.status_code, cookie(r)
    with cf.ThreadPoolExecutor(8) as pool:
        got = list(pool.map(one, range(8)))
    assert {g for g in got} == {(200, auth.successor_token(tok, op))}, got
    assert chain(env, sid(heads)) == [(1, True), (2, False)] and session(env, sid(heads))["reason"] is None
    assert events(env, sid(heads), "refresh_recovered") == 7


def test_concurrent_different_operations_still_rotate_once_and_end_the_session(env):
    """Two different operations on one token (what tab coordination prevents): replay protection as before."""
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    gate = threading.Barrier(6)

    def one(_):
        gate.wait()
        return refresh(client(ip()), tok, new_op()).status_code
    with cf.ThreadPoolExecutor(6) as pool:
        got = sorted(pool.map(one, range(6)))
    assert got.count(200) == 1 and got.count(401) == 5, got
    assert session(env, sid(heads))["reason"] == "refresh_reuse"


def test_bad_operation_id_is_refused_before_the_database(env):
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    for bad in ("short", "x" * 87, "has space in it plenty long", "a+b/c=" * 5):
        assert refresh(c, tok, bad).status_code == 400
    assert chain(env, sid(heads)) == [(1, False)]
    assert refresh(c, tok, new_op()).status_code == 200


def test_successor_needs_the_server_key(monkeypatch):
    tok, op = secrets.token_urlsafe(32), new_op()
    a = auth.successor_token(tok, op)
    assert len(a) == 43 and a == auth.successor_token(tok, op)
    assert a != auth.successor_token(tok, new_op()) and a != auth.successor_token(secrets.token_urlsafe(32), op)
    monkeypatch.setattr(config, "JWT_SECRET", "another-key-" + "z" * 40)
    assert auth.successor_token(tok, op) != a


def test_recovery_in_the_database_needs_the_matching_successor_hash(env):
    """Straight at PostgreSQL as the API role: a used token with any other 'new' hash is reuse, never recovery."""
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    op = new_op()
    assert refresh(c, tok, op).status_code == 200
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        st = conn.execute("SELECT status, recovered FROM session_refresh(ARRAY[%s], ARRAY[%s], interval '2 minutes')",
                          (auth.token_hash(tok), auth.token_hash(auth.successor_token(tok, op)))).fetchone()
        assert st == ("ok", True)
        st = conn.execute("SELECT status, recovered FROM session_refresh(ARRAY[%s], ARRAY[%s], interval '2 minutes')",
                          (auth.token_hash(tok), auth.token_hash("guess"))).fetchone()
        assert st == ("reuse", False)
    assert session(env, sid(heads))["reason"] == "refresh_reuse"


# ---------- late answers: one cookie name per token (migration 013) ----------

def refresh_jar(c, toks, op=None):
    """A refresh carrying several refresh cookies, each under its own name, as the browser keeps them."""
    jar = "; ".join(f"{auth.refresh_cookie_name(t)}={t}" for t in toks)
    heads = {**CSRF, "Cookie": jar, **({"X-Aetheris-Refresh-Op": op} if op else {})}
    r = c.post("/auth/refresh", headers=heads)
    if r.status_code == 200:
        TOKENS.append(cookie(r))
    return r


def deleted(r):
    """Names of the refresh cookies this answer deletes."""
    return {h.split("=", 1)[0] for h in r.headers.get_list("set-cookie")
            if h.startswith(config.REFRESH_COOKIE) and "max-age=0" in h.lower()}


def test_each_token_gets_its_own_cookie_name_and_older_ones_are_deleted(env):
    c = client(ip())
    heads, s0, login = sign_in(c, make_user(env))
    assert [h.split("=", 1)[0] for h in login.headers.get_list("set-cookie")] == [auth.refresh_cookie_name(s0)]
    r = refresh_jar(c, [s0], new_op())
    s1 = cookie(r)
    names = [h.split("=", 1)[0] for h in r.headers.get_list("set-cookie") if "max-age=0" not in h.lower()]
    assert names == [auth.refresh_cookie_name(s1)] != [auth.refresh_cookie_name(s0)]
    assert deleted(r) == {auth.refresh_cookie_name(s0)}


def test_a_late_answer_cannot_end_the_session(env):
    """Andrew's sequence: A's rotation S0 -> S1 is answered late; B recovers S1, then rotates S1 -> S2; then A's answer
    lands (its cookie S1 now sits NEXT TO S2, under its own name). The next refresh carries both: S2 is used, S1 is
    ignored, the session stays open."""
    c = client(ip())
    heads, s0, _ = sign_in(c, make_user(env))
    s, op = sid(heads), new_op()
    late = refresh_jar(c, [s0], op)                  # A: rotated on the server, answer held on the network
    s1 = cookie(late)
    rec = refresh_jar(c, [s0], op)                   # B: same operation, recovers S1
    assert rec.status_code == 200 and cookie(rec) == s1
    s2 = cookie(refresh_jar(c, [s1], new_op()))      # B: S1 -> S2
    nxt = refresh_jar(c, [s1, s2], new_op())         # A's late Set-Cookie for S1 landed: the jar holds S1 and S2
    assert nxt.status_code == 200 and session(env, s)["reason"] is None
    assert deleted(nxt) == {auth.refresh_cookie_name(s1), auth.refresh_cookie_name(s2)}   # both old names cleared
    assert chain(env, s) == [(1, True), (2, True), (3, True), (4, False)]
    assert events(env, s, "refresh_reuse") == 0
    # order in the Cookie header does not matter
    s4 = cookie(refresh_jar(c, [cookie(nxt), s2, s1], new_op()))
    assert s4 and session(env, s)["reason"] is None


@pytest.mark.parametrize("which", ["one used token", "two used tokens"])
def test_used_tokens_without_the_live_one_are_still_reuse(env, which):
    c = client(ip())
    heads, s0, _ = sign_in(c, make_user(env))
    s1 = cookie(refresh_jar(c, [s0]))
    s2 = cookie(refresh_jar(c, [s1]))
    assert s2
    ended(refresh_jar(c, [s1] if which == "one used token" else [s0, s1]))
    assert session(env, sid(heads))["reason"] == "refresh_reuse"


def test_same_sessions_old_token_next_to_its_live_one_is_harmless(env):
    """A late cookie of the SAME session (an older link of the chain) next to that session's live token."""
    c = client(ip())
    heads, s0, _ = sign_in(c, make_user(env))
    s1 = cookie(refresh_jar(c, [s0]))
    r = refresh_jar(c, [s0, s1])                     # s0 used, s1 live, same session
    assert r.status_code == 200 and session(env, sid(heads))["reason"] is None
    assert chain(env, sid(heads)) == [(1, True), (2, True), (3, False)]


def test_ended_sessions_old_token_next_to_a_live_one_is_ignored(env):
    """A leftover cookie of a session that really ended (logged out) does not block or end the live one."""
    c = client(ip())
    email = make_user(env)
    h1, a0, _ = sign_in(c, email)
    a1 = cookie(refresh_jar(c, [a0]))
    r = c.post("/auth/logout", headers={**CSRF, "Cookie": f"{auth.refresh_cookie_name(a1)}={a1}"})
    assert r.status_code == 200 and session(env, sid(h1))["reason"] == "logout"
    h2, b0, _ = sign_in(c, email)
    r = refresh_jar(c, [a0, b0])                     # a0 used (ended session 1), b0 live (session 2)
    assert r.status_code == 200 and session(env, sid(h2))["reason"] is None
    assert session(env, sid(h1))["reason"] == "logout"   # not rewritten as reuse
    assert chain(env, sid(h2)) == [(1, True), (2, False)]


def test_another_active_sessions_used_token_is_reuse_for_that_session_only(env):
    """A used token of another STILL ACTIVE session is not hidden by this session's live token: that other session
    ends as reuse, and the unrelated live session carries on."""
    c = client(ip())
    email = make_user(env)
    h1, a0, _ = sign_in(c, email)
    a1 = cookie(refresh_jar(c, [a0]))                # session 1 still active, a1 live
    h2, b0, _ = sign_in(c, email)
    r = refresh_jar(c, [a0, b0])                     # replayed a0 (session 1) next to live b0 (session 2)
    assert r.status_code == 200 and session(env, sid(h2))["reason"] is None
    assert session(env, sid(h1))["reason"] == "refresh_reuse"
    assert chain(env, sid(h2)) == [(1, True), (2, False)]
    ended(refresh_jar(c, [a1]))                      # session 1's live token no longer works
    assert events(env, sid(h1), "refresh_reuse") == 1 and events(env, sid(h2), "refresh_reuse") == 0


def test_too_many_cookies_are_not_all_read(env):
    c = client(ip())
    heads, s0, _ = sign_in(c, make_user(env))
    junk = [secrets.token_urlsafe(32) for _ in range(auth.MAX_REFRESH_COOKIES)]
    ended(refresh_jar(c, junk + [s0]))               # the live token is the 9th: not read; nothing known -> 401
    assert session(env, sid(heads))["reason"] is None   # unknown tokens end nothing
    assert refresh_jar(c, [s0]).status_code == 200


def test_logout_with_several_cookies_ends_the_session_and_deletes_them_all(env):
    c = client(ip())
    heads, s0, _ = sign_in(c, make_user(env))
    s1 = cookie(refresh_jar(c, [s0]))
    jar = "; ".join(f"{auth.refresh_cookie_name(t)}={t}" for t in (s0, s1))
    r = c.post("/auth/logout", headers={**CSRF, "Cookie": jar})
    assert r.status_code == 200 and session(env, sid(heads))["reason"] == "logout"
    assert deleted(r) == {auth.refresh_cookie_name(s0), auth.refresh_cookie_name(s1), config.REFRESH_COOKIE}
