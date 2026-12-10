"""Phase 0.3 (MASTER_ROADMAP.md C-4): sign-in throttling, lockout and TOTP replay protection, against a real
PostgreSQL (the counters, locks and the used-step table live there; no mocks for concurrency or uniqueness).

Policy under test (migration 010): TOTP 5 failures / 5 min per account, the 6th attempt refused + 15-min lock;
password 10 failures / 15 min per email (unknown emails alike); IP 30 failures / 15 min; success clears that
account's counter for that stage, never the IP's; locks expire, an admin of the same clinic can lift them early.
"""
import concurrent.futures as cf
import json
import uuid

import psycopg
import pyotp
import pytest
from fastapi.testclient import TestClient

from app import auth, config, main, seed
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

SECRET = pyotp.random_base32()   # every test account's authenticator (set directly, so no code is spent enrolling)
USED_CODES: list[str] = []       # every code sent, to prove none of them reached a log


def owner(env, sql, *args):
    with psycopg.connect(env["owner"]) as conn:
        cur = conn.execute(sql, args)
        return cur.fetchall() if cur.description else None


def make_user(env, secret=SECRET):
    """A fresh provider in the demo clinic with MFA already on. Fresh account = fresh counters."""
    email = f"t{uuid.uuid4().hex[:10]}@demo.example"
    owner(env, "INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) "
               "SELECT clinic_id, %s, 'Test User', 'provider', password_hash, %s, true FROM users "
               "WHERE email = 'provider@demo.example'", email, secret)
    return email


def client(ip):
    """A client seen by the API as `ip`: it connects from loopback (a trusted proxy, like the Next.js server) and the
    proxy says X-Forwarded-For: ip. Exceptions become 500 responses, as in production."""
    return TestClient(main.app, client=("127.0.0.1", 50000), headers={"X-Forwarded-For": ip},
                      raise_server_exceptions=False)


def ip():
    """A fresh client address per test, so tests never share an IP counter."""
    b = uuid.uuid4().bytes
    return f"10.{b[0]}.{b[1]}.{b[2] % 250 + 1}"


def pending(c, email, password=seed.DEMO_PASSWORD):
    r = c.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["pending_token"]}


def code(offset=0, secret=SECRET):
    """The code of the current 30-second step (+ offset steps); accepted while inside the +-1 step window."""
    t = pyotp.TOTP(secret)
    c = t.at(t.timecode(__import__("datetime").datetime.now()) * t.interval + offset * t.interval)
    USED_CODES.append(c)
    return c


def wrong(secret=SECRET):
    """A 6-digit code that matches none of the 3 accepted steps."""
    good = {code(o, secret) for o in (-1, 0, 1)}
    for n in range(1000000):
        c = f"{(n * 7919) % 1000000:06d}"
        if c not in good:
            USED_CODES.append(c)
            return c


def verify(c, heads, the_code):
    return c.post("/auth/mfa/verify", headers=heads, json={"code": the_code})


def user_id(env, email):
    return str(owner(env, "SELECT user_id FROM users WHERE email = %s", email)[0][0])


def lockouts(env, scope, key):
    return owner(env, "SELECT locked_until > now() FROM auth_lockouts WHERE scope = %s AND key = %s", scope, key)


def expire_locks_and_attempts(env, minutes=16):
    """Move every lock and attempt into the past, as if `minutes` had passed (owner only; tests time travel)."""
    owner(env, "UPDATE auth_lockouts SET locked_at = locked_at - make_interval(mins => %s), "
               "locked_until = locked_until - make_interval(mins => %s)", minutes, minutes)
    owner(env, "UPDATE auth_attempts SET at = at - make_interval(mins => %s)", minutes)


# ---------- TOTP: 5 wrong codes, the 6th attempt locked ----------

def test_sixth_wrong_code_in_five_minutes_is_locked_out(env):
    email, c = make_user(env), client(ip())
    heads = pending(c, email)
    for i in range(5):
        r = verify(c, heads, wrong())
        assert r.status_code == 401 and r.json()["detail"] == "wrong code", (i, r.text)
    r = verify(c, heads, wrong())                               # 6th: refused without looking at the code
    assert r.status_code == 429 and r.json()["detail"] == main.LOCKED
    assert 890 <= int(r.headers["Retry-After"]) <= 900
    assert lockouts(env, "totp", "user:" + user_id(env, email)) == [(True,)]
    assert verify(c, heads, code()).status_code == 429           # even the right code, while locked
    # a new password login does not help: the lock is the account's, not the pending token's
    assert verify(c, pending(c, email), code()).status_code == 429
    # nor does another address (the IP counter is separate; the account is locked everywhere)
    c2 = client(ip())
    assert verify(c2, pending(c2, email), code()).status_code == 429
    # the password step still answers as for any account (no hint to someone without the password)
    assert c.post("/auth/login", json={"email": email, "password": "nope"}).status_code == 401
    audit = owner(env, "SELECT detail FROM audit_logs WHERE action = 'AUTH' AND user_id = %s ORDER BY log_id",
                  user_id(env, email))
    stages = [(d["stage"], d["result"], d["reason"]) for (d,) in audit]
    assert stages.count(("totp", "fail", "wrong_code")) == 5
    assert stages.count(("totp", "lockout", "account_locked")) == 1
    assert stages.count(("totp", "locked", "account_locked")) == 3


def test_lock_expires_and_the_account_recovers(env):
    email, c = make_user(env), client(ip())
    heads = pending(c, email)
    for _ in range(5):
        verify(c, heads, wrong())
    assert verify(c, heads, code()).status_code == 429
    expire_locks_and_attempts(env, minutes=14)                  # 14 of 15 minutes: still locked
    assert verify(c, heads, code()).status_code == 429
    expire_locks_and_attempts(env, minutes=2)                   # past the end of the lock
    r = verify(c, heads, code())
    assert r.status_code == 200, r.text
    # a fresh budget after the lock: 5 more failures allowed (failures from before the lock never count again)
    heads = pending(c, email)
    assert [verify(c, heads, wrong()).status_code for _ in range(6)] == [401] * 5 + [429]


def test_failures_older_than_five_minutes_do_not_count(env):
    email, c = make_user(env), client(ip())
    heads = pending(c, email)
    for _ in range(5):
        assert verify(c, heads, wrong()).status_code == 401
    owner(env, "UPDATE auth_attempts SET at = at - interval '5 minutes 1 second' WHERE account_key = %s",
          "user:" + user_id(env, email))
    # the window slides: the 5 old failures dropped out, so 5 new ones are allowed again
    heads = pending(c, email)
    assert [verify(c, heads, wrong()).status_code for _ in range(6)] == [401] * 5 + [429]


def test_success_clears_the_account_counter_but_not_the_ip_counter(env):
    email, the_ip = make_user(env), ip()
    c = client(the_ip)
    heads = pending(c, email)
    for _ in range(4):
        assert verify(c, heads, wrong()).status_code == 401
    assert verify(c, heads, code()).status_code == 200            # success: the 4 failures no longer count
    heads = pending(c, email)
    assert [verify(c, heads, wrong()).status_code for _ in range(6)] == [401] * 5 + [429]
    # the IP's count kept all 9 failures (a success never resets an IP)
    n = owner(env, "SELECT count(*) FROM auth_attempts WHERE ip = %s AND result = 'fail'", the_ip)[0][0]
    assert n == 9


def test_concurrent_wrong_codes_never_exceed_the_limit(env):
    email = make_user(env)
    the_ip = ip()
    heads = pending(client(the_ip), email)
    codes = [wrong() for _ in range(12)]

    def one(cd):
        return verify(client(the_ip), heads, cd).status_code
    with cf.ThreadPoolExecutor(12) as pool:
        got = sorted(pool.map(one, codes))
    assert got == [401] * 5 + [429] * 7, got
    rows = owner(env, "SELECT result, count(*) FROM auth_attempts WHERE account_key = %s GROUP BY 1",
                 "user:" + user_id(env, email))
    assert dict(rows) == {"fail": 5, "locked": 7}


def test_concurrent_reservations_in_the_database_are_serialized(env):
    """The same race straight at PostgreSQL: 40 connections reserve attempts for one account at the same instant
    (a barrier releases them together). Exactly 5 may proceed; the counters must not be read stale."""
    import threading
    uid = user_id(env, make_user(env))
    clinic = owner(env, "SELECT clinic_id FROM users WHERE user_id = %s", uid)[0][0]
    conns = [psycopg.connect(config.DATABASE_URL, autocommit=True) for _ in range(40)]
    gate = threading.Barrier(len(conns))

    def one(conn):
        gate.wait()
        return conn.execute("SELECT allowed FROM auth_gate('totp', NULL, %s, %s, %s)", (uid, clinic, ip())).fetchone()[0]
    try:
        with cf.ThreadPoolExecutor(len(conns)) as pool:
            got = list(pool.map(one, conns))
    finally:
        for c in conns:
            c.close()
    assert got.count(True) == 5 and got.count(False) == 35, got


# ---------- password: per account, per IP, no enumeration ----------

def test_password_limit_per_account_and_unknown_emails_behave_the_same(env):
    real, fake = make_user(env), f"nobody{uuid.uuid4().hex[:8]}@demo.example"
    seen = {}
    for email in (real, fake):
        c = client(ip())
        out = []
        for _ in range(10):
            r = c.post("/auth/login", json={"email": email, "password": "wrong-password"})
            out.append((r.status_code, r.json(), "retry-after" in r.headers))
        for password in ("wrong-password", seed.DEMO_PASSWORD):   # the 11th attempt, even with the right password
            r = c.post("/auth/login", json={"email": email, "password": password})
            out.append((r.status_code, r.json(), "retry-after" in r.headers))
        seen[email] = out
    assert seen[real] == seen[fake]                                # same codes, same words, same headers
    assert [s for s, *_ in seen[real]] == [401] * 10 + [429, 429]
    key = lambda e: "email:" + __import__("hashlib").sha256(e.lower().encode()).hexdigest()
    assert lockouts(env, "password", key(real)) == [(True,)] and lockouts(env, "password", key(fake)) == [(True,)]
    # the unknown email is stored only as a hash and gets no audit row (no clinic, no user)
    assert owner(env, "SELECT count(*) FROM auth_attempts WHERE account_key LIKE %s", "%" + fake + "%")[0][0] == 0
    assert owner(env, "SELECT count(*) FROM auth_attempts WHERE account_key = %s AND user_id IS NULL",
                 key(fake))[0][0] == 12
    # a password success clears the account's password counter
    other = make_user(env)
    c = client(ip())
    for _ in range(9):
        c.post("/auth/login", json={"email": other, "password": "x"})
    pending(c, other)
    assert [c.post("/auth/login", json={"email": other, "password": "x"}).status_code for _ in range(11)] == \
        [401] * 10 + [429]


def test_ip_limit_and_other_addresses_unaffected(env):
    the_ip, email = ip(), make_user(env)
    c = client(the_ip)
    for i in range(30):   # 30 different (unknown) emails: no account reaches its own limit
        r = c.post("/auth/login", json={"email": f"spray{i}-{uuid.uuid4().hex[:6]}@demo.example", "password": "x"})
        assert r.status_code == 401
    r = c.post("/auth/login", json={"email": email, "password": seed.DEMO_PASSWORD})
    assert r.status_code == 429 and r.json()["detail"] == main.LOCKED   # the IP is blocked, for every account
    assert lockouts(env, "ip", the_ip) == [(True,)]
    assert client(ip()).post("/auth/login", json={"email": email, "password": seed.DEMO_PASSWORD}).status_code == 200
    # the block also covers the code step from that address
    heads = pending(client(ip()), email)
    assert verify(c, heads, code()).status_code == 429


def test_client_address_comes_only_from_trusted_proxies(env, monkeypatch):
    class Req:
        def __init__(self, peer, xff=()):
            self.client = type("C", (), {"host": peer})()
            self.headers = type("H", (), {"getlist": lambda _s, k: list(xff)})()
    monkeypatch.setattr(config, "TRUSTED_PROXIES", "127.0.0.1/32,::1/128,10.9.0.0/16")
    assert auth.client_ip(Req("203.0.113.7", ["1.2.3.4"])) == "203.0.113.7"       # untrusted peer: header ignored
    assert auth.client_ip(Req("127.0.0.1", ["203.0.113.7"])) == "203.0.113.7"     # Next.js on loopback
    # a client-supplied entry left of what the proxies appended is never used
    assert auth.client_ip(Req("127.0.0.1", ["6.6.6.6, 203.0.113.7, 10.9.1.1"])) == "203.0.113.7"
    assert auth.client_ip(Req("127.0.0.1", ["6.6.6.6", "203.0.113.7"])) == "203.0.113.7"   # two header lines
    assert auth.client_ip(Req("127.0.0.1", [])) == "127.0.0.1"
    assert auth.client_ip(Req("127.0.0.1", ["not-an-ip"])) == "127.0.0.1"
    assert auth.client_ip(Req("testclient")) == "peer:testclient"
    monkeypatch.setattr(config, "TRUSTED_PROXIES", "none")
    assert auth.client_ip(Req("127.0.0.1", ["203.0.113.7"])) == "127.0.0.1"
    monkeypatch.setattr(config, "TRUSTED_PROXIES", "10.0.0.300")
    assert any("TRUSTED_PROXIES" in p for p in config.problems())
    # end to end: an untrusted peer cannot dodge the IP limit by inventing X-Forwarded-For values
    peer = f"203.0.113.{uuid.uuid4().int % 200 + 1}"
    monkeypatch.setattr(config, "TRUSTED_PROXIES", "127.0.0.1/32")
    for i in range(31):
        c = TestClient(main.app, client=(peer, 1), headers={"X-Forwarded-For": ip()})
        r = c.post("/auth/login", json={"email": f"x{i}{uuid.uuid4().hex[:5]}@demo.example", "password": "x"})
    assert r.status_code == 429
    assert owner(env, "SELECT count(DISTINCT ip) FROM auth_attempts WHERE ip = %s", peer)[0][0] == 1


# ---------- TOTP replay ----------

def test_accepted_code_is_refused_when_replayed(env):
    email, c = make_user(env), client(ip())
    now_code = code()
    assert verify(c, pending(c, email), now_code).status_code == 200
    r = verify(c, pending(c, email), now_code)                       # same code, new password login
    assert r.status_code == 401 and r.json()["detail"] == "wrong code"
    r = verify(c, pending(c, email), code(-1))                       # an OLDER code, still in the window
    assert r.status_code == 401
    assert verify(c, pending(c, email), code(+1)).status_code == 200  # the next step's code works
    assert verify(c, pending(c, email), code(+1)).status_code == 401  # ... once
    reasons = owner(env, "SELECT reason FROM auth_attempts WHERE account_key = %s AND stage = 'totp' ORDER BY at",
                    "user:" + user_id(env, email))
    assert [r for (r,) in reasons] == [None, "replay", "replay", None, "replay"]
    assert owner(env, "SELECT count(*) FROM audit_logs WHERE action = 'AUTH' AND user_id = %s "
                      "AND detail->>'reason' = 'replay'", user_id(env, email))[0][0] == 3
    # only step numbers are stored, never the code
    steps = owner(env, "SELECT time_step FROM totp_used WHERE user_id = %s ORDER BY 1", user_id(env, email))
    assert len(steps) == 2 and steps[1][0] == steps[0][0] + 1


def test_replay_records_are_per_user(env):
    shared = pyotp.random_base32()   # two accounts that happen to share a secret: one's use never blocks the other
    a, b = make_user(env, shared), make_user(env, shared)
    c = client(ip())
    cd = code(0, shared)
    assert verify(c, pending(c, a), cd).status_code == 200
    assert verify(c, pending(c, b), cd).status_code == 200
    assert verify(c, pending(c, a), cd).status_code == 401


def test_concurrent_requests_with_the_same_code_succeed_once(env):
    email, the_ip = make_user(env), ip()
    heads = [pending(client(the_ip), email) for _ in range(5)]   # five sessions racing with one code
    cd = code()

    def one(h):
        return verify(client(the_ip), h, cd).status_code
    with cf.ThreadPoolExecutor(5) as pool:
        got = sorted(pool.map(one, heads))
    assert got == [200] + [401] * 4, got
    assert owner(env, "SELECT count(*) FROM totp_used WHERE user_id = %s", user_id(env, email))[0][0] == 1


def test_database_enforces_one_use_per_step_and_hides_the_tables(env):
    uid = user_id(env, make_user(env))
    owner(env, "INSERT INTO totp_used (user_id, time_step) VALUES (%s, 1000)", uid)
    with pytest.raises(psycopg.errors.UniqueViolation):
        owner(env, "INSERT INTO totp_used (user_id, time_step) VALUES (%s, 1000)", uid)
    with psycopg.connect(config.DATABASE_URL) as conn:   # the API role: functions only, no table access
        for t in ("auth_attempts", "auth_lockouts", "totp_used"):
            for stmt in (f"SELECT * FROM {t}", f"DELETE FROM {t}"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    conn.execute(stmt)
                conn.rollback()
        # totp_claim acts only for the transaction's own user
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("SELECT totp_claim(5)")
        conn.rollback()
        # a finished attempt cannot be turned into a success
        g = conn.execute("SELECT attempt_id FROM auth_gate('password', 'z@demo.example', NULL, NULL, '192.0.2.1')").fetchone()
        conn.execute("SELECT auth_finish(%s, false, 'wrong_password')", (g[0],))
        conn.commit()
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("SELECT auth_finish(%s, true, NULL)", (g[0],))


# ---------- admin unlock ----------

def test_admin_unlocks_own_clinic_only(env):
    email, c = make_user(env), client(ip())
    heads = pending(c, email)
    for _ in range(6):
        verify(c, heads, wrong())
    uid = user_id(env, email)
    assert verify(c, heads, code()).status_code == 429
    other_admin = login(env["client"], "admin@other.example")
    assert env["client"].post(f"/users/{uid}/unlock", headers=other_admin).status_code == 404
    assert verify(c, heads, code()).status_code == 429
    assert env["client"].post(f"/users/{uid}/unlock", headers=login(env["client"], "provider@demo.example")).status_code == 403
    r = env["client"].post(f"/users/{uid}/unlock", headers=login(env["client"], "admin@demo.example"))
    assert r.status_code == 200, r.text
    assert verify(c, heads, code()).status_code == 200
    assert owner(env, "SELECT count(*) FROM audit_logs WHERE action = 'ADMIN' AND record_id = %s "
                      "AND detail->>'event' = 'unlock'", uid)[0][0] == 1


# ---------- the database failing never signs anyone in ----------

def test_database_failure_refuses_sign_in(env):
    email, c = make_user(env), client(ip())
    owner(env, "REVOKE EXECUTE ON FUNCTION auth_gate(text, text, uuid, uuid, text) FROM ehr_app")
    try:
        r = c.post("/auth/login", json={"email": email, "password": seed.DEMO_PASSWORD})
        assert r.status_code == 503 and "pending_token" not in r.text
    finally:
        owner(env, "GRANT EXECUTE ON FUNCTION auth_gate(text, text, uuid, uuid, text) TO ehr_app")
    heads = pending(c, email)
    owner(env, "REVOKE EXECUTE ON FUNCTION totp_claim(bigint) FROM ehr_app")
    try:
        r = verify(c, heads, code())
        assert r.status_code == 500 and "access_token" not in r.text
    finally:
        owner(env, "GRANT EXECUTE ON FUNCTION totp_claim(bigint) TO ehr_app")
    # recording a failure fails: the attempt stays 'pending', which still counts (fail closed)
    owner(env, "REVOKE EXECUTE ON FUNCTION auth_finish(uuid, boolean, text) FROM ehr_app")
    try:
        assert [verify(c, heads, wrong()).status_code for _ in range(5)] == [401] * 4 + [429]
    finally:
        owner(env, "GRANT EXECUTE ON FUNCTION auth_finish(uuid, boolean, text) TO ehr_app")
    assert owner(env, "SELECT count(*) FROM auth_attempts WHERE account_key = %s AND result = 'pending'",
                 "user:" + user_id(env, email))[0][0] == 5   # the failed claim + 4 unrecorded failures


# ---------- the existing flow ----------

def test_first_login_enrols_and_existing_flow_still_works(env):
    c = env["client"]
    heads = login(c, "technician@demo.example", fresh=True)   # enrol + verify through the throttled routes
    assert c.get("/status", headers=heads).status_code == 200
    assert owner(env, "SELECT mfa_enabled FROM users WHERE email = 'technician@demo.example'") == [(True,)]


def test_no_credentials_in_audit_or_attempts(env):
    """Run last in this module: every code sent above, the password and the secrets must appear nowhere."""
    secrets = [s for (s,) in owner(env, "SELECT mfa_secret FROM users WHERE mfa_secret IS NOT NULL")]
    forbidden = [seed.DEMO_PASSWORD, "wrong-password", *secrets]
    details = [json.dumps(d) for (d,) in owner(env, "SELECT detail FROM audit_logs WHERE action IN ('AUTH', 'ADMIN') "
                                                    "AND table_name = 'auth'")]
    assert details
    for d in details:
        assert set(json.loads(d)) <= {"stage", "result", "reason", "ip", "event"}
        assert not any(f in d for f in forbidden)
        assert not any(cd in d for cd in set(USED_CODES))
    for row in owner(env, "SELECT stage, account_key, ip, result, coalesce(reason, '') FROM auth_attempts"):
        text = "|".join(row)
        assert not any(f in text for f in forbidden), row
        assert row[1].startswith(("email:", "user:")) and "@" not in row[1]
    assert not any("@" in r for (r,) in owner(env, "SELECT coalesce(reason, '') FROM auth_attempts"))
