"""PR 71 review round 2, issue 1: a role change takes effect at once (migration 012), against a real PostgreSQL.

Two independent guards: (1) a trigger ends every session of a user whose role (or clinic) changes, whoever changes it;
(2) every request's session check compares the role in the access token with the role in the database, so an old
token never carries privileges the database no longer grants, even if (1) were switched off. Role changes through the
API go only through an admin of the same clinic (auth_set_role), never one's own, and are audited.
"""
import psycopg
import pytest

from tests.test_sessions import (client, ended, ip, make_admin, make_user, owner, refresh, session, sid,  # noqa: F401
                                 sign_in)
from tests.test_phase1 import env, pytestmark  # noqa: F401


def uid(env, email):
    return str(owner(env, "SELECT user_id FROM users WHERE email = %s", email)[0][0])


def role_of(env, email):
    return owner(env, "SELECT role FROM users WHERE email = %s", email)[0][0]


def audit_page(c, heads):          # an admin-only action
    return c.get("/audit", headers=heads).status_code


def set_role(c, heads, user_id, role):
    return c.post(f"/users/{user_id}/role", headers=heads, json={"role": role})


def test_demoted_admin_loses_admin_rights_at_once_and_keeps_only_the_new_role(env):
    c = client(ip())
    victim, boss = make_admin(env), make_admin(env)
    vh, vtok, _ = sign_in(c, victim)
    bh, _, _ = sign_in(c, boss)
    assert audit_page(c, vh) == 200                                         # an admin, for now
    r = set_role(c, bh, uid(env, victim), "provider")
    assert r.status_code == 200 and r.json()["changed"] is True and role_of(env, victim) == "provider"
    # the old access token can no longer do anything, admin or not; its refresh token is refused too
    ended(c.get("/audit", headers=vh))
    ended(c.get("/encounters", headers=vh))
    ended(refresh(c, vtok))
    assert session(env, sid(vh))["reason"] == "role_changed"
    # after signing in again: exactly the provider's rights
    nh, _, _ = sign_in(c, victim)
    assert audit_page(c, nh) == 403
    assert c.get("/encounters", headers=nh).status_code == 200
    assert c.post(f"/users/{uid(env, boss)}/role", headers=nh, json={"role": "provider"}).status_code == 403
    assert audit_page(c, bh) == 200                                         # the other admin is untouched


def test_promotion_takes_effect_only_after_signing_in_again(env):
    c = client(ip())
    p, boss = make_user(env), make_admin(env)
    ph, ptok, _ = sign_in(c, p)
    bh, _, _ = sign_in(c, boss)
    assert audit_page(c, ph) == 403
    assert set_role(c, ph, uid(env, p), "admin").status_code == 403         # nobody promotes themselves
    assert role_of(env, p) == "provider"
    assert set_role(c, bh, uid(env, p), "admin").status_code == 200
    ended(c.get("/audit", headers=ph))                                      # the old provider token gains nothing
    ended(refresh(c, ptok))
    nh, _, _ = sign_in(c, p)
    assert audit_page(c, nh) == 200


def test_admins_change_roles_only_in_their_own_clinic_never_their_own_and_only_to_real_roles(env):
    c = client(ip())
    boss, outsider, other_admin = make_admin(env), make_user(env, clinic="other"), make_user(env, clinic="other")
    owner(env, "UPDATE users SET role = 'admin' WHERE email = %s", other_admin)
    bh, _, _ = sign_in(c, boss)
    oh, _, _ = sign_in(c, outsider)
    r = set_role(c, bh, uid(env, outsider), "admin")
    assert r.status_code == 404 and role_of(env, outsider) == "provider"   # another clinic's user looks unknown
    assert c.get("/encounters", headers=oh).status_code == 200              # and their session is untouched
    assert set_role(c, bh, uid(env, boss), "provider").status_code == 403 and role_of(env, boss) == "admin"
    target = make_user(env)
    assert set_role(c, bh, uid(env, target), "superuser").status_code == 422 and role_of(env, target) == "provider"
    r = set_role(c, bh, uid(env, target), "provider")
    assert r.status_code == 200 and r.json()["changed"] is False            # no-op: nothing ended, nothing audited
    # another clinic's admin cannot reach this clinic's users either
    ah, _, _ = sign_in(c, other_admin)
    assert set_role(c, ah, uid(env, target), "admin").status_code == 404 and role_of(env, target) == "provider"
    # the API role cannot change a role by itself, with or without the clinic set
    with psycopg.connect(env["owner"].replace("postgres:postgres", "ehr_app:ehr_app_dev")) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE users SET role = 'admin' WHERE user_id = %s", (uid(env, target),))


def test_role_changes_are_audited_through_the_api_and_from_psql(env):
    c = client(ip())
    boss, target = make_admin(env), make_user(env)
    bh, _, _ = sign_in(c, boss)
    th, _, _ = sign_in(c, target)
    assert set_role(c, bh, uid(env, target), "biller").status_code == 200
    rows = owner(env, "SELECT user_id::text, detail->>'from', detail->>'to' FROM audit_logs WHERE action = 'ADMIN' "
                      "AND record_id = %s AND detail->>'event' = 'role_change'", uid(env, target))
    assert rows == [(uid(env, boss), "provider", "biller")]
    assert owner(env, "SELECT count(*) FROM audit_logs WHERE action = 'AUTH' AND record_id = %s "
                      "AND detail->>'reason' = 'role_changed'", sid(th))[0][0] == 1
    # an owner changing a role in psql is recorded too (no app user: user_id NULL), and ends the session the same way
    th2, _, _ = sign_in(c, target)
    owner(env, "UPDATE users SET role = 'technician' WHERE email = %s", target)
    ended(c.get("/tasks", headers=th2))
    assert session(env, sid(th2))["reason"] == "role_changed"
    rows = owner(env, "SELECT user_id, detail->>'from', detail->>'to' FROM audit_logs WHERE record_id = %s "
                      "AND detail->>'event' = 'role_change' ORDER BY log_id", uid(env, target))
    assert rows[-1] == (None, "biller", "technician")


def test_the_request_role_is_checked_against_the_database_even_without_the_trigger(env):
    """The second guard alone: with the session-ending trigger switched off (as only a superuser/owner could), a
    demoted user's old token is still refused, because session_check compares the token's role with the database."""
    c = client(ip())
    victim = make_admin(env)
    vh, _, _ = sign_in(c, victim)
    owner(env, "ALTER TABLE users DISABLE TRIGGER end_sessions")
    try:
        owner(env, "UPDATE users SET role = 'provider' WHERE email = %s", victim)
        assert session(env, sid(vh))["revoked_at"] is None                 # the trigger really did not run
        ended(c.get("/audit", headers=vh))
        assert session(env, sid(vh))["reason"] == "role_changed"           # ended by the check itself
    finally:
        owner(env, "ALTER TABLE users ENABLE TRIGGER end_sessions")


def test_auth_me_answers_from_the_server(env):
    c = client(ip())
    email = make_user(env)
    h, _, _ = sign_in(c, email)
    r = c.get("/auth/me", headers=h)
    assert r.status_code == 200 and r.json()["role"] == "provider" and r.json()["session_id"] == sid(h)
    assert r.json()["full_name"]   # the sidebar shows the signed-in user's own name
    owner(env, "UPDATE users SET disabled_at = now() WHERE email = %s", email)
    ended(c.get("/auth/me", headers=h))
