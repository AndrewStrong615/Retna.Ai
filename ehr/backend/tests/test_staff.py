"""Staff accounts (migration 042, app/staff.py) against a real PostgreSQL: the one-time code opens exactly one account, once, for a
short time; a reset leaves nothing of the old sign-in alive; nobody reaches another clinic; a clinic always keeps an administrator."""
import concurrent.futures as cf
import datetime as dt
import re
import time
import uuid

import jwt
import psycopg
import pyotp
import pytest

from app import auth, config, main, seed, staff
from tests.test_auth_throttle import SECRET, client, ip, owner
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_roles import role_of, uid
from tests.test_sessions import LAST_STEP, access, cookie, ended, make_admin, make_user, ok, refresh, session, sid, sign_in

NEW = "seven quiet herons at dusk"


def fresh_email():
    return f"new-{uuid.uuid4().hex[:10]}@demo.example"


def add(c, heads, email=None, role="technician", name="Nora Newhire", **kw):
    return c.post("/users", headers=heads, json={"full_name": name, "email": email or fresh_email(), "role": role, **kw})


def start(c, email, code):
    return c.post("/auth/setup", json={"email": email, "code": code})


def finish(c, s, password=NEW, code=None):
    return c.post("/auth/setup/finish", headers={"Authorization": "Bearer " + s["setup_token"]},
                  json={"password": password, "code": code or pyotp.TOTP(s["secret"]).now()})


def set_up(c, email, code, password=NEW):
    """One-time code -> signed in. (access headers, refresh token, authenticator key)."""
    s = start(c, email, code)
    assert s.status_code == 200, s.text
    r = finish(c, s.json(), password)
    assert r.status_code == 200, r.text
    return access(r), cookie(r), s.json()["secret"]


def login(c, email, password=seed.DEMO_PASSWORD):
    return c.post("/auth/login", json={"email": email, "password": password})


def later(secret):
    """A code of the next step (accepted a little early): the one of now was used by the sign-in."""
    return pyotp.TOTP(secret).at(int(time.time()) + 30)


@pytest.fixture()
def boss(env):
    c, email = client(ip()), make_admin(env)
    return c, sign_in(c, email)[0], email


# ---------- a new person ----------

def test_a_new_person_gets_a_code_and_sets_up_their_own_sign_in(env, boss):
    c, h, _ = boss
    email = fresh_email()
    r = add(c, h, "  " + email.upper(), role="provider", npi="1234567893")
    assert r.status_code == 201, r.text
    code = r.json()["code"]
    assert re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{4}(-[0-9A-HJKMNP-TV-Z]{4}){2}", code)
    left = dt.datetime.fromisoformat(r.json()["expires_at"]) - dt.datetime.now(dt.timezone.utc)
    assert dt.timedelta(hours=7, minutes=59) < left <= dt.timedelta(hours=8, seconds=2)
    row = next(u for u in c.get("/users", headers=h).json() if u["email"] == email)
    assert (row["role"], row["npi"], row["has_password"], row["last_sign_in"]) == ("provider", "1234567893", False, None)
    assert row["code_expires_at"]
    me = client(ip())
    assert login(me, email).status_code == 401 and login(me, email, "").status_code == 401 and login(me, email, code).status_code == 401
    mine, _, secret = set_up(me, email.upper(), code.lower().replace("-", " "))      # typed as people type
    assert me.get("/auth/me", headers=mine).json()["role"] == "provider"
    # from now on: the password they chose and their own phone
    p = login(me, email, NEW)
    assert p.json()["mfa_enrolled"] is True
    v = me.post("/auth/mfa/verify", headers={"Authorization": "Bearer " + p.json()["pending_token"]}, json={"code": later(secret)})
    assert v.status_code == 200, v.text
    row = next(u for u in c.get("/users", headers=h).json() if u["email"] == email)
    assert row["has_password"] and row["last_sign_in"] and row["code_expires_at"] is None


def test_the_code_works_once_and_a_half_finished_set_up_dies_with_it(env, boss):
    c, h, _ = boss
    email = fresh_email()
    code = add(c, h, email).json()["code"]
    one, two = start(c, email, code).json(), start(c, email, code).json()     # a closed tab costs nothing: it can be started again
    assert one["secret"] != two["secret"]
    # what is wrong with the password or the 6 digits is said, and the code still works afterwards
    assert finish(c, one, "short").json()["detail"]["code"] == "password"
    assert finish(c, one, code="000000" if pyotp.TOTP(one["secret"]).now() != "000000" else "111111").json()["detail"]["code"] == "wrong_code"
    assert finish(c, two, code=pyotp.TOTP(one["secret"]).now()).status_code == 422
    assert finish(c, two).status_code == 200
    assert finish(c, one).status_code == 409 and finish(c, two).status_code == 409
    assert start(c, email, code).status_code == 401
    assert login(c, email, NEW).status_code == 200


def test_two_people_with_the_same_code_at_the_same_moment_only_one_gets_in(env, boss):
    c, h, _ = boss
    for _ in range(3):
        email = fresh_email()
        code = add(c, h, email).json()["code"]
        a, b = start(c, email, code).json(), start(c, email, code).json()
        with cf.ThreadPoolExecutor(2) as pool:
            got = list(pool.map(lambda x: finish(client(ip()), *x).status_code, ((a, NEW), (b, "nine other loud geese"))))
        assert sorted(got) == [200, 409]
        won = NEW if got[0] == 200 else "nine other loud geese"
        assert [login(c, email, p).status_code == 200 for p in (NEW, "nine other loud geese")] == [won == NEW, won != NEW]


def test_a_code_that_ran_out_was_replaced_or_belongs_to_a_closed_account_opens_nothing(env, boss):
    c, h, _ = boss
    email = fresh_email()
    r = add(c, h, email).json()
    begun = start(c, email, r["code"]).json()
    owner(env, "UPDATE signin_codes SET issued_at = now() - interval '9 hours', expires_at = now() - interval '1 second' WHERE user_id = %s", r["user_id"])
    assert start(c, email, r["code"]).status_code == 401 and finish(c, begun).status_code == 409
    second = c.post(f"/users/{r['user_id']}/reset", headers=h).json()["code"]
    third = c.post(f"/users/{r['user_id']}/reset", headers=h).json()["code"]
    assert len({r["code"], second, third}) == 3 and start(c, email, second).status_code == 401
    begun = start(c, email, third).json()
    for closed in (True, False):                                # closed, and it stays dead when the account is opened again
        assert c.post(f"/users/{r['user_id']}/disabled", headers=h, json={"disabled": closed}).status_code == 200
        assert start(c, email, third).status_code == 401 and finish(c, begun).status_code == 409
    assert c.post(f"/users/{r['user_id']}/disabled", headers=h, json={"disabled": True}).status_code == 200
    assert c.post(f"/users/{r['user_id']}/reset", headers=h).status_code == 409     # closed: reopen first


def test_every_wrong_guess_gets_the_same_answer_and_ten_lock_the_address(env, boss):
    c, h, _ = boss
    a, b, closed = fresh_email(), fresh_email(), fresh_email()
    code_a, code_b = add(c, h, a).json()["code"], add(c, h, b).json()["code"]
    gone = add(c, h, closed).json()
    owner(env, "UPDATE users SET disabled_at = now() WHERE user_id = %s", gone["user_id"])
    answers = [start(client(ip()), *x) for x in ((a, code_b), (a, "K7QM-3XRD-9FTW"), ("nobody@demo.example", code_a),
                                                 (closed, gone["code"]), (make_user(env), code_a), (a, ""), (a, "é" * 12))]
    assert {(r.status_code, r.text) for r in answers} == {(401, '{"detail":"wrong email or code"}')}
    codes = [start(client(ip()), b, "K7QM-3XRD-9FTW").status_code for _ in range(11)]
    assert codes[0] == 401 and codes[-1] == 429
    assert start(client(ip()), b, code_b).status_code == 429               # even the right one, until the lock is over or lifted
    assert c.post(f"/users/{uid(env, b)}/unlock", headers=h).status_code == 200
    assert start(client(ip()), b, code_b).status_code == 200


# ---------- a reset ----------

def test_a_reset_leaves_nothing_of_the_old_sign_in_alive(env, boss):
    c, h, _ = boss
    email = make_user(env)
    v = client(ip())
    old, tok, _ = sign_in(v, email)
    pending = {"Authorization": "Bearer " + login(v, email).json()["pending_token"]}          # password typed, code not yet
    r = c.post(f"/users/{uid(env, email)}/reset", headers=h)
    assert r.status_code == 200, r.text
    ended(v.get("/auth/me", headers=old))
    ended(refresh(v, tok))
    assert session(env, sid(old))["reason"] == "password_changed"
    assert login(v, email).status_code == 401
    # the thief's half-finished sign-in: no authenticator of their own, no session, not now and not after the owner is back
    for _ in range(2):
        assert v.post("/auth/mfa/enroll", headers=pending).status_code == 401
        assert v.post("/auth/mfa/verify", headers=pending, json={"code": pyotp.TOTP(SECRET).at(time.time() + 30)}).status_code == 401
        if not owner(env, "SELECT password_hash FROM users WHERE email = %s", email)[0][0]:
            mine, _, secret = set_up(client(ip()), email, r.json()["code"])
    assert ok(c, mine) == 200 and owner(env, "SELECT mfa_secret FROM users WHERE email = %s", email)[0][0] == secret
    assert login(client(ip()), email).status_code == 401 and login(client(ip()), email, NEW).status_code == 200


def test_a_first_password_typed_before_the_reset_cannot_enrol_after_it(env, boss):
    """A seeded account that never enrolled: whoever knows its first password must not get in through the enrolment step."""
    c, h, _ = boss
    email = make_user(env)
    owner(env, "UPDATE users SET mfa_enabled = false, mfa_secret = NULL WHERE email = %s", email)
    pending = {"Authorization": "Bearer " + login(c, email).json()["pending_token"]}
    code = c.post(f"/users/{uid(env, email)}/reset", headers=h).json()["code"]
    assert c.post("/auth/mfa/enroll", headers=pending).status_code == 401
    set_up(client(ip()), email, code)
    assert c.post("/auth/mfa/enroll", headers=pending).status_code == 401


def test_a_sign_in_racing_a_reset_never_survives_it(env, boss):
    c, h, _ = boss
    for _ in range(4):
        email = make_user(env)
        v = client(ip())
        pending = {"Authorization": "Bearer " + login(v, email).json()["pending_token"]}
        with cf.ThreadPoolExecutor(2) as pool:
            s = pool.submit(v.post, "/auth/mfa/verify", headers=pending, json={"code": pyotp.TOTP(SECRET).now()})
            r = pool.submit(c.post, f"/users/{uid(env, email)}/reset", headers=h)
            s, r = s.result(), r.result()
        assert r.status_code == 200 and s.status_code in (200, 401)
        if s.status_code == 200:
            ended(v.get("/auth/me", headers=access(s)))


def test_tokens_of_other_steps_open_no_set_up_and_a_set_up_token_opens_nothing_else(env, boss):
    c, h, _ = boss
    email = fresh_email()
    s = start(c, email, add(c, h, email).json()["code"]).json()
    set_token = {"Authorization": "Bearer " + s["setup_token"]}
    for method, path in (("GET", "/auth/me"), ("GET", "/users"), ("POST", "/auth/mfa/enroll"), ("POST", "/auth/mfa/verify"), ("POST", "/auth/password")):
        assert c.request(method, path, headers=set_token, json={"code": "123456", "current": "x", "new": NEW}).status_code == 401, path
    pending = login(c, make_user(env)).json()["pending_token"]
    for token in (pending, h["Authorization"].split()[1], "x", s["setup_token"][:-3] + "abc"):
        assert finish(c, {"setup_token": token, "secret": s["secret"]}).status_code == 401
    # a token for one account does not finish another's, whatever is changed in it: it is signed
    claims = jwt.decode(s["setup_token"], options={"verify_signature": False})
    forged = jwt.encode({**claims, "sub": uid(env, make_user(env))}, "k" * 40, algorithm="HS256")
    assert finish(c, {"setup_token": forged, "secret": s["secret"]}).status_code == 401
    # and signed with the right key, but naming the code of somebody else
    other = jwt.encode({**claims, "sub": uid(env, make_user(env))}, config.JWT_SECRET, algorithm="HS256")
    assert finish(c, {"setup_token": other, "secret": s["secret"]}).status_code == 409


# ---------- who may do what ----------

def test_another_clinics_administrator_sees_and_changes_nothing(env, boss):
    c, h, email = boss
    other = make_user(env, clinic="other")
    owner(env, "UPDATE users SET role = 'admin' WHERE email = %s", other)
    oh, _, _ = sign_in(c, other)
    mine = {u["email"] for u in c.get("/users", headers=h).json()}
    theirs = {u["email"] for u in c.get("/users", headers=oh).json()}
    assert email in mine and other in theirs and not mine & theirs
    target = add(c, h).json()
    person = {"full_name": "Someone Else", "email": fresh_email()}
    before = owner(env, "SELECT to_jsonb(u)::text FROM users u WHERE user_id = %s", target["user_id"])
    code_before = owner(env, "SELECT code_id FROM signin_codes WHERE user_id = %s", target["user_id"])
    for who in (target["user_id"], str(uuid.uuid4())):
        got = [c.patch(f"/users/{who}", headers=oh, json=person), c.post(f"/users/{who}/reset", headers=oh),
               c.post(f"/users/{who}/disabled", headers=oh, json={"disabled": True}), c.post(f"/users/{who}/role", headers=oh, json={"role": "admin"}),
               c.post(f"/users/{who}/unlock", headers=oh)]
        assert [(r.status_code, r.text) for r in got] == [(404, '{"detail":"no such user"}')] * 5
    assert owner(env, "SELECT to_jsonb(u)::text FROM users u WHERE user_id = %s", target["user_id"]) == before
    assert owner(env, "SELECT code_id FROM signin_codes WHERE user_id = %s", target["user_id"]) == code_before
    # an address in use anywhere cannot be taken, and the answer names nobody and no clinic
    r = add(c, oh, email)
    assert r.status_code == 409 and r.json()["detail"] == staff.TAKEN
    own = add(c, oh, fresh_email()).json()["user_id"]
    assert c.patch(f"/users/{own}", headers=oh, json={"full_name": "Olive Other", "email": email}).status_code == 409


def test_an_administrator_changes_others_but_not_their_own_access(env, boss):
    c, h, email = boss
    me = uid(env, email)
    for path, body in (("reset", None), ("role", {"role": "biller"})):
        assert c.post(f"/users/{me}/{path}", headers=h, json=body).status_code == 403
    assert c.post(f"/users/{me}/disabled", headers=h, json={"disabled": True}).status_code == 404
    assert role_of(env, email) == "admin" and ok(c, h) == 200
    # their name they may correct
    assert c.patch(f"/users/{me}", headers=h, json={"full_name": "Ada Boss"}).json()["changed"] is True
    assert c.get("/auth/me", headers=h).status_code == 200


def test_two_administrators_cannot_remove_each_other(env):
    """In one clinic with exactly two of them, both pressing at the same moment: one wins, and one who can sign in is left."""
    everyone = owner(env, "SELECT user_id FROM users WHERE role = 'admin' AND disabled_at IS NULL AND clinic_id = "
                          "(SELECT clinic_id FROM users WHERE email = 'admin@demo.example')")
    for (u,) in everyone:
        owner(env, "UPDATE users SET disabled_at = now() WHERE user_id = %s", u)
    try:
        for path, body in (("disabled", {"disabled": True}), ("role", {"role": "biller"}), ("reset", None)) * 3:
            a, b = make_admin(env), make_admin(env)
            ca, cb = client(ip()), client(ip())
            ha, hb = sign_in(ca, a)[0], sign_in(cb, b)[0]
            to_b, to_a = f"/users/{uid(env, b)}/{path}", f"/users/{uid(env, a)}/{path}"      # looked up first, or that would space them out
            with cf.ThreadPoolExecutor(2) as pool:
                got = [f.result().status_code for f in (pool.submit(ca.post, to_b, headers=ha, json=body), pool.submit(cb.post, to_a, headers=hb, json=body))]
            left = owner(env, "SELECT count(*) FROM users WHERE role = 'admin' AND disabled_at IS NULL AND password_hash IS NOT NULL "
                              "AND email = ANY(%s)", [a, b])[0][0]
            assert left == 1, (path, got)
            for e in (a, b):
                owner(env, "UPDATE users SET disabled_at = coalesce(disabled_at, now()) WHERE email = %s", e)
    finally:
        for (u,) in everyone:
            owner(env, "UPDATE users SET disabled_at = NULL WHERE user_id = %s", u)


@pytest.mark.parametrize("path, body", [("reset", None), ("disabled", {"disabled": True}), ("role", {"role": "biller"}), ("add", None)])
def test_a_request_of_an_administrator_who_was_reset_while_it_waited_does_nothing(env, boss, path, body):
    """The reset is first in the clinic's queue, the request of the one being reset (perhaps a stolen session) right behind it."""
    c, h, me = boss
    other = make_admin(env)
    oc = client(ip())
    oh = sign_in(oc, other)[0]
    mine, theirs, email = uid(env, me), uid(env, other), fresh_email()
    clinic = str(owner(env, "SELECT clinic_id FROM users WHERE user_id = %s", mine)[0][0])
    with psycopg.connect(env["owner"]) as queue, cf.ThreadPoolExecutor(2) as pool:
        queue.execute("SELECT pg_advisory_xact_lock(4, hashtext(%s))", (clinic,))
        first = pool.submit(c.post, f"/users/{theirs}/reset", headers=h)
        time.sleep(0.6)
        second = pool.submit(add, oc, oh, email, "admin") if path == "add" else pool.submit(oc.post, f"/users/{mine}/{path}", headers=oh, json=body)
        time.sleep(0.6)
        queue.commit()
        assert first.result().status_code == 200 and second.result().status_code in (401, 403, 404)
    assert owner(env, "SELECT role, disabled_at, mfa_enabled FROM users WHERE user_id = %s", mine) == [("admin", None, True)]
    assert owner(env, "SELECT count(*) FROM users WHERE email = %s", email)[0][0] == 0


def test_an_administrator_cannot_lift_their_own_limit(env, boss):
    """Or whoever sits at an open screen could guess the 6-digit code of auth.confirmed for as long as the session lasts."""
    c, h, email = boss
    me, who = uid(env, email), uid(env, make_user(env))
    assert c.post(f"/users/{me}/unlock", headers=h).status_code == 403
    owner(env, "UPDATE auth_sessions SET created_at = created_at - interval '16 minutes' WHERE session_id = %s", sid(h))
    got = [client(ip()).post("/auth/confirm", headers=h, json={"code": f"{i:06d}"}).status_code for i in range(6)]
    assert got.count(422) == 5 and got[-1] == 429
    assert c.post(f"/users/{me}/unlock", headers=h).status_code == 428 and c.post(f"/users/{who}/unlock", headers=h).status_code == 428
    # a new address would start with no wrong passwords
    assert c.patch(f"/users/{me}", headers=h, json={"email": fresh_email()}).status_code == 428
    assert c.patch(f"/users/{me}", headers=h, json={"full_name": "Ada Boss"}).status_code == 200


def test_a_reset_or_unlock_helps_somebody_who_just_used_up_their_wrong_passwords(env, boss):
    c, h, _ = boss
    a, b = make_user(env), make_user(env)
    for e in (a, b):
        assert [login(client(ip()), e, "wrong").status_code for _ in range(10)] == [401] * 10
    set_up(client(ip()), a, c.post(f"/users/{uid(env, a)}/reset", headers=h).json()["code"])
    assert c.post(f"/users/{uid(env, b)}/unlock", headers=h).status_code == 200 and login(client(ip()), b).status_code == 200


def test_a_sign_in_begun_before_the_reset_cannot_lock_the_owner_out(env, boss):
    c, h, _ = boss
    email = make_user(env)
    thief, me = client(ip()), client(ip())
    old = {"Authorization": "Bearer " + login(thief, email).json()["pending_token"]}
    code = c.post(f"/users/{uid(env, email)}/reset", headers=h).json()["code"]
    assert {thief.post("/auth/mfa/verify", headers=old, json={"code": "000000"}).status_code for _ in range(8)} == {401}
    _, _, secret = set_up(me, email, code)
    p = {"Authorization": "Bearer " + login(me, email, NEW).json()["pending_token"]}
    assert me.post("/auth/mfa/verify", headers=p, json={"code": later(secret)}).status_code == 200


def test_an_old_page_does_not_put_back_what_somebody_else_changed(env, boss):
    c, h, _ = boss
    who = uid(env, make_user(env))
    assert c.patch(f"/users/{who}", headers=h, json={"npi": "1234567893"}).json()["changed"] is True
    assert c.patch(f"/users/{who}", headers=h, json={"full_name": "Dr. New Name"}).json()["changed"] is True
    assert owner(env, "SELECT full_name, npi FROM users WHERE user_id = %s", who) == [("Dr. New Name", "1234567893")]
    assert c.patch(f"/users/{who}", headers=h, json={"full_name": "Dr. New Name"}).json()["changed"] is False
    for bad in ({"full_name": None}, {"email": None}, {"role": None}, {"role": "owner"}, {"password_hash": "x"}):
        assert c.patch(f"/users/{who}", headers=h, json=bad).status_code == 422
    assert c.patch(f"/users/{who}", headers=h, json={"npi": None}).json()["changed"] is True


def test_name_address_and_role_are_saved_together_or_not_at_all(env, boss):
    c, h, _ = boss
    who, taken = add(c, h, fresh_email(), "technician").json()["user_id"], make_user(env)
    assert c.patch(f"/users/{who}", headers=h, json={"role": "admin", "email": taken}).status_code == 409
    assert owner(env, "SELECT role FROM users WHERE user_id = %s", who) == [("technician",)]
    assert c.patch(f"/users/{who}", headers=h, json={"role": "biller", "full_name": "Bo Bill"}).json()["changed"] is True
    assert owner(env, "SELECT role, full_name FROM users WHERE user_id = %s", who) == [("biller", "Bo Bill")]
    owner(env, "UPDATE auth_sessions SET created_at = created_at - interval '16 minutes' WHERE session_id = %s", sid(h))
    assert c.patch(f"/users/{who}", headers=h, json={"role": "admin"}).status_code == 428


def test_an_administrator_does_not_change_their_own_address(env, boss):
    """One typing mistake, and the only administrator of a clinic could never sign in again."""
    c, h, email = boss
    me = uid(env, email)
    assert c.patch(f"/users/{me}", headers=h, json={"email": fresh_email()}).status_code == 403
    assert c.patch(f"/users/{me}", headers=h, json={"role": "provider"}).status_code == 403
    assert c.patch(f"/users/{me}", headers=h, json={"email": email.upper(), "full_name": "Ada Two"}).status_code == 200
    assert owner(env, "SELECT email, full_name, role FROM users WHERE user_id = %s", me) == [(email, "Ada Two", "admin")]


def test_reopening_an_open_account_leaves_its_code_alone(env, boss):
    """Two administrators, one of them with an old list."""
    c, h, _ = boss
    email = fresh_email()
    r = add(c, h, email).json()
    assert c.post(f"/users/{r['user_id']}/disabled", headers=h, json={"disabled": False}).status_code == 200
    assert start(client(ip()), email, r["code"]).status_code == 200


def test_signing_out_ends_the_session_of_this_tab_too(env):
    """Two people in one browser: the refresh cookie is the second one's, the first one's tab still has its own access token."""
    c = client(ip())
    a, b = make_user(env), make_user(env)
    ha = sign_in(c, a)[0]
    sign_in(c, b)
    assert c.post("/auth/logout", headers={**ha, "X-Requested-With": "aetheris"}).status_code == 200
    assert owner(env, "SELECT revoke_reason FROM auth_sessions WHERE session_id = %s", sid(ha)) == [("logout",)]


def test_odd_input_is_refused_without_repeating_it(env, boss):
    c, h, _ = boss
    email = fresh_email()
    s = start(c, email, add(c, h, email).json()["code"]).json()
    for digits in ("१२३४५६", "１２３４５６"):
        assert finish(c, s, code=digits).status_code == 422
        assert c.post("/auth/confirm", headers=h, json={"code": digits}).status_code == 422
    raw = lambda body: c.post("/auth/setup", content=body, headers={"Content-Type": "application/json"})  # noqa: E731
    assert raw('{"email": "a@b.example", "code": "\\ud800"}').status_code == 422
    assert raw('{"email": "a\\ud800@b.example", "code": "x"}').status_code == 422
    who = uid(env, email)
    assert c.patch(f"/users/{who}", headers={**h, "Content-Type": "application/json"}, content='{"full_name": "ab\\ud800cd"}').status_code == 422
    assert c.patch(f"/users/{who}", headers=h, json={"full_name": "Zoë Núñez 陈"}).json()["changed"] is True
    assert owner(env, "SELECT full_name FROM users WHERE user_id = %s", who) == [("Zoë Núñez 陈",)]
    token = {"Authorization": "Bearer " + s["setup_token"]}
    for path, body in (("/auth/setup/finish", {"password": NEW}), ("/auth/setup/finish", {"password": NEW, "code": NEW}), ("/auth/setup", {"code": NEW}),
                       ("/auth/setup", {"email": "x", "code": NEW * 5}), ("/auth/login", {"password": NEW})):
        r = c.post(path, headers=token, json=body)
        assert r.status_code == 422 and NEW not in r.text and r.json()["detail"][0]["msg"], path


def test_giving_access_asks_for_the_administrators_own_code_again(env, boss):
    c, h, email = boss
    person = make_user(env)
    who = uid(env, person)
    asks = (lambda: add(c, h), lambda: c.post(f"/users/{who}/reset", headers=h), lambda: c.post(f"/users/{who}/role", headers=h, json={"role": "admin"}),
            lambda: c.post(f"/users/{who}/disabled", headers=h, json={"disabled": False}))
    owner(env, "UPDATE auth_sessions SET created_at = created_at - interval '16 minutes' WHERE session_id = %s", sid(h))
    before = owner(env, "SELECT to_jsonb(u)::text FROM users u WHERE user_id = %s", who)
    for ask in asks:
        r = ask()
        assert r.status_code == 428 and r.json()["detail"]["code"] == "confirm"
    assert owner(env, "SELECT to_jsonb(u)::text FROM users u WHERE user_id = %s", who) == before
    assert c.post(f"/users/{who}/disabled", headers=h, json={"disabled": True}).status_code == 200      # closing never waits
    wrong = c.post("/auth/confirm", headers=h, json={"code": "000000"})
    assert wrong.status_code == 422 and asks[0]().status_code == 428
    # somebody else's code is no proof either; the administrator's own is
    while LAST_STEP[email] + 1 > int(time.time() // 30) + 1:
        time.sleep(1)
    LAST_STEP[email] += 1
    code = pyotp.TOTP(SECRET).at(LAST_STEP[email] * 30)
    assert c.post("/auth/confirm", headers=h, json={"code": code}).json() == {"confirmed": True}
    assert add(c, h).status_code == 201
    owner(env, "UPDATE auth_sessions SET confirmed_at = now() - interval '16 minutes' WHERE session_id = %s", sid(h))
    assert add(c, h).status_code == 428
    assert c.post("/auth/confirm", headers=h, json={"code": code}).status_code == 422      # each code once


# ---------- what is on file ----------

@pytest.mark.parametrize("npi, stored", [("1234567893", "1234567893"), ("123-456 7893", "1234567893"), ("", None), (None, None),
                                         ("1234567890", False), ("123456789", False), ("12345678930", False), ("१२३४५६७८९३", False), ("abc", False)])
def test_an_npi_is_checked_before_it_is_kept(env, boss, npi, stored):
    c, h, _ = boss
    who = uid(env, make_user(env))
    r = c.patch(f"/users/{who}", headers=h, json={"full_name": "Dr. Test", "email": fresh_email(), "npi": npi})
    assert r.status_code == (422 if stored is False else 200), r.text
    if stored is not False:
        assert owner(env, "SELECT npi FROM users WHERE user_id = %s", who) == [(stored,)]


@pytest.mark.parametrize("email", ["", "x", "a@b", "a b@c.example", "a@c.example\nb", "a@@c.example", "ä@c.example", "<x>@c.example"])
def test_an_address_that_is_none_is_refused(env, boss, email):
    c, h, _ = boss
    assert add(c, h, email or " ").status_code == 422


def test_the_page_says_what_a_doctor_would_leave_behind(env, boss):
    c, h, _ = boss
    doc = make_user(env)
    dh, _, _ = sign_in(c, doc)
    pid = c.post("/patients/search", headers=dh, json={}).json()[0]["patient_id"]
    assert c.post("/encounters", headers=dh, json={"patient_id": pid}).status_code == 201
    when = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=3)).isoformat()
    assert c.post("/appointments", headers=dh, json={"patient_id": pid, "starts_at": when, "provider_id": uid(env, doc)}).status_code == 201
    row = next(u for u in c.get("/users", headers=h).json() if u["email"] == doc)
    assert (row["open_visits"], row["booked"]) == (1, 1)


def test_everything_is_in_the_audit_log_and_no_secret_is(env, boss, caplog):
    c, h, _ = boss
    email, moved = fresh_email(), fresh_email()
    r = add(c, h, email).json()
    person = client(ip())
    ph, _, secret = set_up(person, email, r["code"])
    assert c.patch(f"/users/{r['user_id']}", headers=h, json={"full_name": "Nora Newname", "email": moved, "npi": "1234567893"}).status_code == 200
    again = c.post(f"/users/{r['user_id']}/reset", headers=h).json()["code"]
    c.post(f"/users/{r['user_id']}/disabled", headers=h, json={"disabled": True})
    rows = owner(env, "SELECT coalesce(detail::text, '') FROM audit_logs WHERE table_name = 'users' AND record_id = %s", r["user_id"])
    events = " ".join(d for (d,) in rows)
    for event in ("account_created", "signin_code_issued", "signin_code_used", "account_edited", "disable"):
        assert f'"{event}"' in events, event
    assert email in events and moved in events                                     # an address that changed is traceable
    everything = " ".join(d for (d,) in owner(env, "SELECT to_jsonb(a)::text FROM audit_logs a")) + caplog.text
    everything += " ".join(d for (d,) in owner(env, "SELECT to_jsonb(s)::text FROM signin_codes s"))
    for hidden in (r["code"], again, r["code"].replace("-", ""), again.replace("-", ""), secret, NEW):
        assert hidden not in everything


def test_the_api_role_cannot_go_around_the_functions(env, boss):
    c, h, _ = boss
    r = add(c, h).json()
    clinic, tech = owner(env, "SELECT clinic_id FROM users WHERE user_id = %s", r["user_id"])[0][0], make_user(env)
    owner(env, "UPDATE users SET role = 'technician' WHERE email = %s", tech)
    with psycopg.connect(env["owner"].replace("postgres:postgres", "ehr_app:ehr_app_dev"), autocommit=True) as conn:
        for sql in ("SELECT * FROM signin_codes", "INSERT INTO users (clinic_id, email, full_name, role) VALUES (gen_random_uuid(), 'x@y.example', 'x', 'admin')",
                    "UPDATE users SET password_hash = 'x'", "SELECT staff_admin()", "SELECT staff_event(gen_random_uuid(), '{}')"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
        # as a technician of the clinic, and as nobody at all: nothing is listed and nothing is done
        for who in (uid(env, tech), ""):
            with conn.transaction():
                conn.execute("SELECT set_config('app.clinic_id', %s, true), set_config('app.user_id', %s, true)", (str(clinic), who))
                assert conn.execute("SELECT count(*) FROM staff_list()").fetchone()[0] == 0
                assert conn.execute("SELECT status FROM staff_add('z@y.example', 'zz', 'admin', NULL)").fetchone()[0] == "not_allowed"
                assert conn.execute("SELECT status FROM staff_reset(%s, %s)", (r["user_id"], b"x" * 32)).fetchone()[0] == "not_allowed"
                assert conn.execute("SELECT staff_edit(%s, '{\"full_name\": \"zz\"}')", (r["user_id"],)).fetchone()[0] == "not_allowed"
    with pytest.raises(psycopg.errors.CheckViolation):                             # no phone without a password, ever
        owner(env, "UPDATE users SET mfa_enabled = true WHERE user_id = %s", r["user_id"])


# ---------- one's own password ----------

def test_changing_ones_own_password_needs_the_current_one_and_ends_every_session(env):
    c, email = client(ip()), make_user(env)
    h, tok, _ = sign_in(c, email)
    change = lambda cur, new: c.post("/auth/password", headers=h, json={"current": cur, "new": new})  # noqa: E731
    assert change("wrong", NEW).json()["detail"]["code"] == "current" and ok(c, h) == 200
    for weak in ("short", "aaaaaaaaaaaaaaa", "password1234", "Aetheris1234", seed.DEMO_PASSWORD, "x" * 300):
        assert change(seed.DEMO_PASSWORD, weak).json()["detail"]["code"] == "password", weak
    assert change(seed.DEMO_PASSWORD, NEW).json() == {"changed": True}
    ended(c.get("/auth/me", headers=h))
    ended(refresh(c, tok))
    assert login(c, email).status_code == 401 and login(c, email, NEW).status_code == 200
    assert owner(env, "SELECT count(*) FROM audit_logs WHERE detail->>'event' = 'password_changed' AND record_id = %s", uid(env, email))[0][0] == 1


def test_guessing_the_current_password_from_an_open_screen_is_limited(env):
    c, email = client(ip()), make_user(env)
    h, _, _ = sign_in(c, email)
    got = [c.post("/auth/password", headers=h, json={"current": f"guess {i}", "new": NEW}).status_code for i in range(12)]
    assert got[0] == 422 and got[-1] == 429


def test_the_newest_session_stays_on_file_as_the_last_sign_in(env, boss):
    c, h, _ = boss
    email = make_user(env)
    first, second = sign_in(c, email)[0], sign_in(c, email)[0]
    owner(env, "UPDATE auth_sessions SET created_at = created_at - interval '60 days', revoked_at = now() - interval '50 days', revoke_reason = 'logout', "
               "last_activity_at = last_activity_at - interval '60 days', absolute_expires_at = absolute_expires_at - interval '60 days' WHERE session_id = ANY(%s::uuid[])", [sid(first), sid(second)])
    owner(env, "SELECT session_purge()")
    assert owner(env, "SELECT session_id::text FROM auth_sessions WHERE user_id = %s", uid(env, email)) == [(sid(second),)]
    row = next(u for u in c.get("/users", headers=h).json() if u["email"] == email)
    assert row["last_sign_in"]
