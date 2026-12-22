"""Phase 0.4: server-side sessions, rotating single-use refresh tokens, logout, idle and absolute expiry, against a real
PostgreSQL (locking, uniqueness, triggers and grants live there; no mocks for any of them).

Model under test (migration 011): the TOTP step starts a session; the access token names it and every request checks
it; the refresh token (HttpOnly cookie, only its sha256 stored) is rotated on every refresh, and a rotated token
presented again revokes the session. Idle and absolute limits are enforced by the database on every check.
"""
import concurrent.futures as cf
import datetime as dt
import logging
import threading
import time

import jwt
import psycopg
import pyotp
import pytest
from fastapi import Response

from app import auth, config, db, main, seed
from tests.test_auth_throttle import SECRET, client, ip, make_user, owner, stalled
from tests.test_phase1 import env, pytestmark  # noqa: F401

CSRF = {"X-Requested-With": "aetheris"}
LAST_STEP: dict[str, int] = {}
TOKENS: list[str] = []          # every refresh token handed out, to prove none reached the database or a log


def sign_in(c, email):
    """Password + TOTP -> (access headers, refresh token, login response). A TOTP step is accepted once per user, so
    each call uses the next unused step (the window allows now-1 .. now+1) and waits for the clock when they run out.
    Never a step that runs out within 5 seconds: the server may check it just after the clock ticked over."""
    r = c.post("/auth/login", json={"email": email, "password": seed.DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    pending = {"Authorization": "Bearer " + r.json()["pending_token"]}
    while True:
        now = int(time.time() // 30)
        step = max(LAST_STEP.get(email, 0) + 1, int((time.time() + 5) // 30) - 1)
        if step <= now + 1:
            break
        time.sleep(30 - time.time() % 30 + 0.2)
    LAST_STEP[email] = step
    r = c.post("/auth/mfa/verify", headers=pending, json={"code": pyotp.TOTP(SECRET).at(step * 30)})
    assert r.status_code == 200, r.text
    tok = cookie(r)
    TOKENS.append(tok)
    return {"Authorization": "Bearer " + r.json()["access_token"]}, tok, r


def set_cookies(r):
    """The Set-Cookie headers for refresh cookies (bare name or the per-token names of migration 013)."""
    return [h for h in r.headers.get_list("set-cookie")
            if h.split("=", 1)[0] == config.REFRESH_COOKIE or h.startswith(config.REFRESH_COOKIE + "_")]


def cookie(r):
    """The refresh token a response set (None if it set none or cleared it)."""
    for h in set_cookies(r):
        value = h.split(";")[0].split("=", 1)[1]
        if value and value != '""' and "max-age=0" not in h.lower():
            return value
    return None


def attrs(header):
    return {p.strip().split("=")[0].lower(): (p.strip().split("=", 1) + [""])[1] for p in header.split(";")[1:]}


def refresh(c, tok, **kw):
    r = c.post("/auth/refresh", headers={**CSRF, "Cookie": f"{config.REFRESH_COOKIE}={tok}"}, **kw)
    if r.status_code == 200:
        TOKENS.append(cookie(r))
    return r


def access(r):
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def sid(heads):
    return auth.decode(heads["Authorization"].split()[1])["sid"]


def session(env, session_id):
    rows = owner(env, "SELECT revoked_at, revoke_reason, last_activity_at, absolute_expires_at, user_id, clinic_id "
                      "FROM auth_sessions WHERE session_id = %s", session_id)
    return dict(zip(("revoked_at", "reason", "last_activity_at", "absolute_expires_at", "user_id", "clinic_id"),
                    rows[0]))


def ok(c, heads, background=False):
    return c.get("/status", headers={**heads, **({"X-Aetheris-Background": "1"} if background else {})}).status_code


def ended(r):
    assert r.status_code == 401, (r.status_code, r.text)
    assert r.json() == {"detail": auth.SESSION_ENDED}


# ---------- normal behaviour ----------

def test_sign_in_creates_a_server_side_session_and_an_httponly_cookie(env):
    c, email = client(ip()), make_user(env)
    heads, tok, r = sign_in(c, email)
    s = session(env, sid(heads))
    uid = owner(env, "SELECT user_id, clinic_id FROM users WHERE email = %s", email)[0]
    assert (s["user_id"], s["clinic_id"]) == uid and s["revoked_at"] is None
    absolute = s["absolute_expires_at"]
    # (both columns come from clock_timestamp() in one INSERT, so they can differ by microseconds either way)
    assert dt.timedelta(hours=11, minutes=59) < absolute - s["last_activity_at"] <= dt.timedelta(hours=12, seconds=1)
    # the database holds only the token's sha256, one live generation
    rows = owner(env, "SELECT token_hash, generation, used_at FROM refresh_tokens WHERE session_id = %s", sid(heads))
    assert rows == [(auth.token_hash(tok), 1, None)] and len(tok) >= 43            # 256 bits, url-safe
    # cookie: HttpOnly, SameSite=Strict, only the auth routes, expires with the session; not Secure in test mode
    (h,) = set_cookies(r)
    a = attrs(h)
    assert "httponly" in a and a["samesite"].lower() == "strict" and a["path"] == "/api/auth" and "secure" not in a
    assert abs(int(a["max-age"]) - (absolute - dt.datetime.now(dt.timezone.utc)).total_seconds()) < 5
    # the access token names the session and never outlives it
    claims = auth.decode(heads["Authorization"].split()[1])
    assert claims["exp"] <= absolute.timestamp() and ok(c, heads) == 200
    assert owner(env, "SELECT count(*) FROM audit_logs WHERE action = 'AUTH' AND record_id = %s "
                      "AND detail->>'event' = 'session_start'", sid(heads))[0][0] == 1


def test_refresh_rotates_and_the_new_token_works(env):
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    r1 = refresh(c, tok)
    assert r1.status_code == 200, r1.text
    tok2 = cookie(r1)
    assert tok2 and tok2 != tok and ok(c, access(r1)) == 200 and sid(access(r1)) == sid(heads)
    r2 = refresh(c, tok2)                                           # the new one works, and rotates again
    assert r2.status_code == 200 and cookie(r2) not in (tok, tok2)
    rows = owner(env, "SELECT generation, used_at IS NOT NULL FROM refresh_tokens WHERE session_id = %s "
                      "ORDER BY generation", sid(heads))
    assert rows == [(1, True), (2, True), (3, False)]


def test_logout_revokes_the_session_clears_the_cookie_and_is_repeatable(env):
    c = client(ip())
    heads, tok, set_r = sign_in(c, make_user(env))
    r = c.post("/auth/logout", headers={**CSRF, **heads, "Cookie": f"{config.REFRESH_COOKIE}={tok}"})
    assert r.status_code == 200 and r.json() == {"signed_out": True}
    (cleared,) = set_cookies(r)
    a, b = attrs(cleared), attrs(set_cookies(set_r)[0])
    assert a["max-age"] == "0" and all(a.get(k) == b.get(k) for k in ("path", "samesite", "httponly", "secure"))
    assert session(env, sid(heads))["reason"] == "logout"
    assert ok(c, heads) == 401                                      # the 15-minute access token died with it
    ended(refresh(c, tok))                                          # and the refresh token
    again = c.post("/auth/logout", headers={**CSRF, **heads, "Cookie": f"{config.REFRESH_COOKIE}={tok}"})
    assert again.status_code == 200 and set_cookies(again)
    assert c.post("/auth/logout", headers=CSRF).status_code == 200  # nothing at all: still fine


def test_logout_with_only_the_access_token_or_only_the_cookie(env):
    c, email = client(ip()), make_user(env)
    h1, t1, _ = sign_in(c, email)
    h2, t2, _ = sign_in(c, email)
    expired = jwt.encode({**auth.decode(h1["Authorization"].split()[1]), "exp": int(time.time()) - 60},
                         config.JWT_SECRET, algorithm="HS256")      # past its 15 minutes, still names the session
    assert c.post("/auth/logout", headers={**CSRF, "Authorization": "Bearer " + expired}).status_code == 200
    ended(refresh(c, t1))
    assert c.post("/auth/logout", headers={**CSRF, "Cookie": f"{config.REFRESH_COOKIE}={t2}"}).status_code == 200
    assert ok(c, h2) == 401


def test_logout_all_ends_every_session_of_the_user_only(env):
    c, email, bystander = client(ip()), make_user(env), make_user(env)
    sessions = [sign_in(c, email) for _ in range(3)]
    other, other_tok, _ = sign_in(c, bystander)
    r = c.post("/auth/logout-all", headers=sessions[0][0])
    assert r.status_code == 200 and r.json() == {"revoked": 3} and set_cookies(r)
    for heads, tok, _ in sessions:
        assert ok(c, heads) == 401
        ended(refresh(c, tok))
        assert session(env, sid(heads))["reason"] == "logout_all"
    assert ok(c, other) == 200 and refresh(c, other_tok).status_code == 200   # another user is untouched


# ---------- expiry ----------

def test_idle_timeout_is_enforced_for_requests_and_refresh(env):
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    owner(env, "UPDATE auth_sessions SET last_activity_at = clock_timestamp() - interval '31 minutes' "
               "WHERE session_id = %s", sid(heads))
    assert ok(c, heads) == 401
    assert session(env, sid(heads))["reason"] == "idle_timeout"
    ended(refresh(c, tok))
    # the same with only the refresh token left (the browser kept the cookie, the tab was closed)
    heads, tok, _ = sign_in(c, make_user(env))
    owner(env, "UPDATE auth_sessions SET last_activity_at = clock_timestamp() - interval '31 minutes' "
               "WHERE session_id = %s", sid(heads))
    ended(refresh(c, tok))
    assert session(env, sid(heads))["reason"] == "idle_timeout"


def test_absolute_lifetime_is_enforced_and_refresh_never_extends_it(env):
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    # 2 minutes left: refreshing (even many times) neither moves the expiry nor issues anything that outlives it
    owner(env, "UPDATE auth_sessions SET absolute_expires_at = clock_timestamp() + interval '2 minutes' "
               "WHERE session_id = %s", sid(heads))
    limit = session(env, sid(heads))["absolute_expires_at"]
    for _ in range(5):
        r = refresh(c, tok)
        assert r.status_code == 200
        tok = cookie(r)
        assert auth.decode(r.json()["access_token"])["exp"] <= limit.timestamp()
        assert int(attrs(set_cookies(r)[0])["max-age"]) <= 121
    assert session(env, sid(heads))["absolute_expires_at"] == limit
    # past it: rejected everywhere, though the access token's own exp is still in the future
    owner(env, "UPDATE auth_sessions SET created_at = clock_timestamp() - interval '13 hours', "
               "absolute_expires_at = clock_timestamp() - interval '1 second' WHERE session_id = %s", sid(heads))
    assert ok(c, access(r)) == 401
    ended(refresh(c, tok))
    assert session(env, sid(heads))["reason"] == "absolute_timeout"


def test_activity_is_written_throttled_and_background_polls_do_not_count(env):
    c = client(ip())
    heads, _, _ = sign_in(c, make_user(env))
    old = "clock_timestamp() - interval '20 minutes'"
    owner(env, f"UPDATE auth_sessions SET last_activity_at = {old} WHERE session_id = %s", sid(heads))
    before = session(env, sid(heads))["last_activity_at"]
    assert ok(c, heads, background=True) == 200
    assert session(env, sid(heads))["last_activity_at"] == before                 # a poll: no activity
    assert ok(c, heads) == 200
    after = session(env, sid(heads))["last_activity_at"]
    assert after > before + dt.timedelta(minutes=19)                               # the person: activity
    assert ok(c, heads) == 200
    assert session(env, sid(heads))["last_activity_at"] == after                   # within a minute: no new write


# ---------- security behaviour ----------

def test_reused_refresh_token_revokes_the_session(env, caplog):
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    r = refresh(c, tok)
    new_tok, new_heads = cookie(r), access(r)
    with caplog.at_level(logging.WARNING, logger="aetheris.auth"):
        reuse = refresh(c, tok)                                     # the rotated one again: a stolen copy or replay
    ended(reuse)
    assert set_cookies(reuse) and cookie(reuse) is None             # told to drop the cookie
    assert session(env, sid(heads))["reason"] == "refresh_reuse"
    ended(refresh(c, new_tok))                                      # the legitimate holder is out too
    assert ok(c, new_heads) == 401 and ok(c, heads) == 401
    events = owner(env, "SELECT detail->>'event' FROM audit_logs WHERE action = 'AUTH' AND record_id = %s "
                        "ORDER BY 1", sid(heads))
    assert [e for (e,) in events] == ["refresh_reuse", "session_end", "session_start"]
    assert "reused refresh token" in caplog.text and tok not in caplog.text


def test_concurrent_refreshes_rotate_once_over_http(env):
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    gate = threading.Barrier(8)

    def one(_):
        gate.wait()
        return refresh(client(ip()), tok).status_code
    with cf.ThreadPoolExecutor(8) as pool:
        got = sorted(pool.map(one, range(8)))
    assert got.count(200) == 1 and got.count(401) == 7, got
    # whichever arrived second found the token used: the session is ended, nothing can refresh it any more
    assert session(env, sid(heads))["reason"] == "refresh_reuse"
    assert owner(env, "SELECT count(*) FROM refresh_tokens WHERE session_id = %s AND used_at IS NULL",
                 sid(heads))[0][0] <= 1


def test_concurrent_refreshes_in_the_database_are_serialized(env):
    """The race straight at PostgreSQL: 20 connections rotate the same token at the same instant."""
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))
    conns = [psycopg.connect(config.DATABASE_URL, autocommit=True) for _ in range(20)]
    gate = threading.Barrier(len(conns))

    def one(i_conn):
        i, conn = i_conn
        gate.wait()
        return conn.execute("SELECT status FROM session_refresh(ARRAY[%s], ARRAY[%s], interval '2 minutes')",
                            (auth.token_hash(tok), auth.token_hash(f"new-{i}-{time.time()}"))).fetchone()[0]
    try:
        with cf.ThreadPoolExecutor(len(conns)) as pool:
            got = list(pool.map(one, enumerate(conns)))
    finally:
        for cn in conns:
            cn.close()
    assert got.count("ok") == 1 and set(got) <= {"ok", "reuse", "revoked"}, got
    assert owner(env, "SELECT count(*) FROM refresh_tokens WHERE session_id = %s", sid(heads))[0][0] == 2


def test_database_allows_one_live_token_per_session(env):
    c = client(ip())
    heads, _, _ = sign_in(c, make_user(env))
    with pytest.raises(psycopg.errors.UniqueViolation):
        owner(env, "INSERT INTO refresh_tokens (token_hash, session_id, generation, expires_at) "
                   "VALUES (sha256('x'), %s, 2, clock_timestamp() + interval '1 hour')", sid(heads))


def test_password_change_and_new_mfa_secret_end_every_session(env):
    c, email = client(ip()), make_user(env)
    heads, tok, _ = sign_in(c, email)
    owner(env, "UPDATE users SET password_hash = %s WHERE email = %s", auth.hasher.hash("new-password-5678"), email)
    assert ok(c, heads) == 401
    ended(refresh(c, tok))
    assert session(env, sid(heads))["reason"] == "password_changed"
    owner(env, "UPDATE users SET password_hash = (SELECT password_hash FROM users WHERE email = "
               "'provider@demo.example') WHERE email = %s", email)
    heads, tok, _ = sign_in(c, email)
    owner(env, "UPDATE users SET mfa_secret = %s WHERE email = %s", pyotp.random_base32(), email)
    ended(refresh(c, tok))
    assert session(env, sid(heads))["reason"] == "mfa_changed"


def test_disabled_user_cannot_refresh_sign_in_or_use_a_session(env):
    c, email = client(ip()), make_user(env)
    admin, _, _ = sign_in(c, make_admin(env))
    heads, tok, _ = sign_in(c, email)
    uid = owner(env, "SELECT user_id FROM users WHERE email = %s", email)[0][0]
    pending = c.post("/auth/login", json={"email": email, "password": seed.DEMO_PASSWORD}).json()["pending_token"]
    assert c.post(f"/users/{uid}/disabled", headers=heads, json={"disabled": True}).status_code == 403   # not admin
    r = c.post(f"/users/{uid}/disabled", headers=admin, json={"disabled": True})
    assert r.status_code == 200
    assert ok(c, heads) == 401
    ended(refresh(c, tok))
    assert session(env, sid(heads))["reason"] == "account_disabled"
    # cannot sign in again (same words as a wrong password), and a pending token from before cannot finish
    r = c.post("/auth/login", json={"email": email, "password": seed.DEMO_PASSWORD})
    assert r.status_code == 401 and r.json() == {"detail": "wrong email or password"}
    step = int(time.time() // 30) + 1
    LAST_STEP[email] = step
    r = c.post("/auth/mfa/verify", headers={"Authorization": "Bearer " + pending},
               json={"code": pyotp.TOTP(SECRET).at(step * 30)})
    assert r.status_code == 401 and not set_cookies(r)
    assert owner(env, "SELECT count(*) FROM auth_sessions WHERE user_id = %s AND revoked_at IS NULL", uid)[0][0] == 0
    # re-enabled: signs in again; old sessions stay ended
    assert c.post(f"/users/{uid}/disabled", headers=admin, json={"disabled": False}).status_code == 200
    sign_in(c, email)
    ended(refresh(c, tok))


def test_admins_disable_only_their_own_clinic_and_never_themselves(env):
    c = client(ip())
    admin_email = make_admin(env)
    admin, _, _ = sign_in(c, admin_email)
    me = owner(env, "SELECT user_id FROM users WHERE email = %s", admin_email)[0][0]
    other = owner(env, "SELECT user_id FROM users WHERE email = 'provider@other.example'")[0][0]
    assert c.post(f"/users/{me}/disabled", headers=admin, json={"disabled": True}).status_code == 404
    assert c.post(f"/users/{other}/disabled", headers=admin, json={"disabled": True}).status_code == 404
    assert owner(env, "SELECT count(*) FROM users WHERE disabled_at IS NOT NULL AND user_id IN (%s, %s)",
                 me, other)[0][0] == 0


def test_users_see_and_revoke_only_their_own_sessions(env):
    c, alice, bob = client(ip()), make_user(env), make_user(env)
    a1, _, _ = sign_in(c, alice)
    a2, a2_tok, _ = sign_in(c, alice)
    b1, b1_tok, _ = sign_in(c, bob)
    other_heads, _, _ = sign_in(c, make_user(env, clinic="other"))
    listed = c.get("/auth/sessions", headers=a1).json()
    assert {s["session_id"] for s in listed} == {sid(a1), sid(a2)}
    assert [s["current"] for s in listed if s["session_id"] == sid(a1)] == [True]
    assert all(set(s) == {"session_id", "created_at", "last_activity_at", "absolute_expires_at", "user_agent", "ip",
                          "current"} for s in listed)
    # another user's session, or another clinic's, looks exactly like an unknown one, and stays open
    for victim in (b1, other_heads):
        r = c.post(f"/auth/sessions/{sid(victim)}/revoke", headers=a1)
        assert r.status_code == 404 and ok(c, victim) == 200
    assert refresh(c, b1_tok).status_code == 200
    # own other session: revoked; own current one keeps working until revoked itself
    assert c.post(f"/auth/sessions/{sid(a2)}/revoke", headers=a1).status_code == 200
    ended(refresh(c, a2_tok))
    assert ok(c, a1) == 200 and session(env, sid(a2))["reason"] == "revoked_by_user"
    r = c.post(f"/auth/sessions/{sid(a1)}/revoke", headers=a1)
    assert r.status_code == 200 and set_cookies(r) and ok(c, a1) == 401


def test_session_tables_are_hidden_from_the_api_role(env):
    c = client(ip())
    heads, _, _ = sign_in(c, make_user(env))
    clinic = owner(env, "SELECT clinic_id FROM auth_sessions WHERE session_id = %s", sid(heads))[0][0]
    for table in ("auth_sessions", "refresh_tokens"):
        with db.scoped(clinic, auth.decode(heads["Authorization"].split()[1])["sub"]) as conn, \
                pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(f"SELECT * FROM {table}")
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        # without a user in the transaction the definer functions do nothing for the caller
        assert conn.execute("SELECT count(*) FROM session_list()").fetchone()[0] == 0
        assert conn.execute("SELECT session_revoke(%s)", (sid(heads),)).fetchone()[0] is False
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("SELECT session_revoke_all()")
        # the session check needs the session's own user (from the signed token), not just its id
        claims = auth.decode(heads["Authorization"].split()[1])
        assert conn.execute("SELECT session_check(%s, gen_random_uuid(), %s, %s, true, '1 minute')",
                            (sid(heads), claims["clinic"], claims["role"])).fetchone()[0] == "invalid"
        assert conn.execute("SELECT session_check(%s, %s, gen_random_uuid(), %s, true, '1 minute')",
                            (sid(heads), claims["sub"], claims["role"])).fetchone()[0] == "invalid"
    assert ok(c, heads) == 200


def test_access_tokens_without_a_session_are_refused(env):
    c, email = client(ip()), make_user(env)
    u = owner(env, "SELECT user_id, clinic_id, role FROM users WHERE email = %s", email)[0]
    legacy = jwt.encode({"sub": str(u[0]), "clinic": str(u[1]), "role": u[2], "scope": "access",
                         "exp": int(time.time()) + 600}, config.JWT_SECRET, algorithm="HS256")
    assert ok(c, {"Authorization": "Bearer " + legacy}) == 401
    heads, _, _ = sign_in(c, email)
    forged = auth.decode(heads["Authorization"].split()[1])
    forged["sub"] = str(owner(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0][0])
    assert ok(c, {"Authorization": "Bearer " + jwt.encode(forged, config.JWT_SECRET, algorithm="HS256")}) == 401


def test_refresh_and_logout_need_the_csrf_header_and_a_cookie(env):
    c = client(ip())
    _, tok, _ = sign_in(c, make_user(env))
    r = c.post("/auth/refresh", headers={"Cookie": f"{config.REFRESH_COOKIE}={tok}"})
    assert r.status_code == 403
    assert c.post("/auth/logout", headers={"Cookie": f"{config.REFRESH_COOKIE}={tok}"}).status_code == 403
    assert refresh(c, tok).status_code == 200                       # untouched by the refused calls
    ended(c.post("/auth/refresh", headers=CSRF))                    # no cookie
    ended(refresh(c, "not-a-token"))


# ---------- failures ----------

def test_database_failure_never_issues_or_refreshes_a_session(env):
    c, email = client(ip()), make_user(env)
    heads, tok, _ = sign_in(c, email)
    # refresh cannot lock its token: 503, nothing issued, the cookie left alone, the token not consumed
    with stalled(env, "refresh_tokens"):
        r = refresh(c, tok)
    assert r.status_code == 503 and r.json() == {"detail": auth.UNAVAILABLE} and not set_cookies(r)
    assert "access_token" not in r.text
    # a request cannot check its session: 503, not served (no session check = no access)
    with stalled(env, "auth_sessions"):
        assert c.get("/status", headers=heads).status_code == 503
        assert c.post("/patients/search", headers=heads, json={}).status_code == 503
    # the TOTP step cannot create its session: no session, no cookie, the code not used up
    uid = owner(env, "SELECT user_id FROM users WHERE email = %s", email)[0][0]
    before = owner(env, "SELECT count(*) FROM auth_sessions WHERE user_id = %s", uid)[0][0]
    pending = c.post("/auth/login", json={"email": email, "password": seed.DEMO_PASSWORD}).json()["pending_token"]
    step = max(LAST_STEP[email] + 1, int((time.time() + 5) // 30) - 1)
    if step > int(time.time() // 30) + 1:
        time.sleep(30 - time.time() % 30 + 0.2)
        step = int(time.time() // 30)
    with stalled(env, "auth_sessions"):
        r = c.post("/auth/mfa/verify", headers={"Authorization": "Bearer " + pending},
                   json={"code": pyotp.TOTP(SECRET).at(step * 30)})
    assert r.status_code == 503 and "access_token" not in r.text and not set_cookies(r)
    assert owner(env, "SELECT count(*) FROM auth_sessions WHERE user_id = %s", uid)[0][0] == before
    assert owner(env, "SELECT count(*) FROM totp_used WHERE user_id = %s AND time_step = %s", uid, step)[0][0] == 0
    # logout that cannot reach the database: 503, but the cookie is still removed from the browser
    with stalled(env, "refresh_tokens"):
        r = c.post("/auth/logout", headers={**CSRF, "Cookie": f"{config.REFRESH_COOKIE}={tok}"})
    assert r.status_code == 503 and set_cookies(r) and cookie(r) is None
    # back to normal: the original token still rotates (nothing was consumed by the failures)
    assert refresh(c, tok).status_code == 200


def test_no_connection_at_all_refuses_requests(env, monkeypatch):
    import contextlib

    import psycopg_pool
    c = client(ip())
    heads, tok, _ = sign_in(c, make_user(env))

    @contextlib.contextmanager
    def down(url=None):
        raise psycopg_pool.PoolTimeout("couldn't get a connection after 30.00 sec")
        yield
    monkeypatch.setattr(db, "connect", down)
    assert c.get("/status", headers=heads).status_code == 503
    r = refresh(c, tok)
    assert r.status_code == 503 and "access_token" not in r.text


def test_cookies_are_secure_in_production(monkeypatch):
    monkeypatch.setenv("APP_MODE", "production")
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    out = Response()
    auth.set_refresh_cookie(out, "x", dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1))
    a = attrs(out.headers["set-cookie"])
    assert "secure" in a and "httponly" in a and a["samesite"].lower() == "strict"
    out = Response()
    auth.clear_refresh_cookie(out)
    a = attrs(out.headers["set-cookie"])
    assert "secure" in a and "httponly" in a and a["max-age"] == "0" and a["path"] == "/api/auth"
    monkeypatch.setenv("COOKIE_SECURE", "0")
    assert any("COOKIE_SECURE" in p for p in config.problems())


def test_no_refresh_token_in_the_database_or_the_audit_log(env):
    assert len(TOKENS) > 20
    with psycopg.connect(env["owner"]) as conn:
        text = " ".join(str(r) for t in ("audit_logs", "auth_sessions", "refresh_tokens", "auth_attempts")
                        for r in conn.execute(f"SELECT * FROM {t}").fetchall())
    leaked = [t for t in TOKENS if t and t in text]
    assert not leaked


# ---------- helpers that need the fixtures above ----------

def make_admin(env):
    email = make_user(env)
    owner(env, "UPDATE users SET role = 'admin' WHERE email = %s", email)
    return email


_make_user = make_user


def make_user(env, clinic="demo"):  # noqa: F811
    email = _make_user(env)
    if clinic == "other":
        owner(env, "UPDATE users SET clinic_id = (SELECT clinic_id FROM users WHERE email = 'provider@other.example') "
                   "WHERE email = %s", email)
    return email
