"""Migration 012 applied to a database that already ran 001-011 (and has live sessions) ends in the same schema as a
fresh database migrated in one go, keeps the existing rows, and enforces the new rules on them. Real PostgreSQL."""
import pathlib
import re
import shutil
import subprocess
import uuid

import psycopg
import pytest

from app import migrate, seed
from tests.test_phase1 import ADMIN, env, pytestmark  # noqa: F401


def fresh_db(name):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {name}")
    return re.sub(r"/[^/]*$", "/" + name, ADMIN)


def schema(url):
    out = subprocess.run(["pg_dump", "--schema-only", "--no-owner", "--no-privileges", url],
                         capture_output=True, text=True, check=True).stdout
    return "\n".join(l for l in out.splitlines() if not l.startswith(("--", "\\restrict", "\\unrestrict")))


def privileges(url):
    with psycopg.connect(url) as c:
        return sorted(c.execute(
            "SELECT p.proname, pg_get_function_identity_arguments(p.oid), coalesce(p.proacl::text, '') "
            "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public'").fetchall())


@pytest.fixture
def upgraded(tmp_path, monkeypatch):
    """A database migrated to 011, seeded, with one open session, then migrated again to the latest."""
    url = fresh_db("ehr_upgrade_test")
    old = tmp_path / "migrations"
    old.mkdir()
    for f in sorted(migrate.DIR.glob("*.sql")):
        if f.name <= "011_sessions.sql":
            shutil.copy(f, old / f.name)
    monkeypatch.setattr(migrate, "DIR", old)
    migrate.migrate(url)
    seed.seed(url)
    with psycopg.connect(url) as c:
        user, clinic = c.execute("SELECT user_id, clinic_id FROM users WHERE email = 'admin@demo.example'").fetchone()
        sid = c.execute("INSERT INTO auth_sessions (user_id, clinic_id, idle_timeout, absolute_expires_at) "
                        "VALUES (%s, %s, interval '30 minutes', now() + interval '12 hours') RETURNING session_id",
                        (user, clinic)).fetchone()[0]
        c.execute("INSERT INTO refresh_tokens (token_hash, session_id, generation, expires_at) "
                  "VALUES (%s, %s, 1, now() + interval '12 hours')", (uuid.uuid4().bytes * 2, sid))
    monkeypatch.setattr(migrate, "DIR", pathlib.Path(migrate.__file__).resolve().parent.parent / "migrations")
    migrate.migrate(url)
    yield url, sid, user, clinic


def test_upgrade_from_011_equals_a_fresh_database_and_keeps_sessions(upgraded):
    url, sid, user, clinic = upgraded
    fresh = fresh_db("ehr_fresh_test")
    migrate.migrate(fresh)
    assert schema(url) == schema(fresh)
    assert privileges(url) == privileges(fresh)
    with psycopg.connect(url) as c:
        assert c.execute("SELECT revoked_at FROM auth_sessions WHERE session_id = %s", (sid,)).fetchone() == (None,)
        assert c.execute("SELECT count(*) FROM pg_proc WHERE proname = 'session_check'").fetchone() == (1,)
        # the pre-existing session obeys the new rules: a token naming the old role is refused...
        why = c.execute("SELECT session_check(%s, %s, %s, 'provider', true, interval '1 minute')",
                        (sid, user, clinic)).fetchone()[0]
        assert why == "role_changed"
    with psycopg.connect(url) as c:
        sid2 = c.execute("INSERT INTO auth_sessions (user_id, clinic_id, idle_timeout, absolute_expires_at) "
                         "VALUES (%s, %s, interval '30 minutes', now() + interval '12 hours') RETURNING session_id",
                         (user, clinic)).fetchone()[0]
        c.execute("UPDATE users SET role = 'biller' WHERE user_id = %s", (user,))   # ...and a role change ends it
        assert c.execute("SELECT revoke_reason FROM auth_sessions WHERE session_id = %s", (sid2,)).fetchone() == (
            "role_changed",)
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute("DROP DATABASE ehr_fresh_test WITH (FORCE)")
        c.execute("DROP DATABASE ehr_upgrade_test WITH (FORCE)")


def test_session_purge_keeps_live_and_recent_sessions(env):
    from tests.test_sessions import owner
    user, clinic = owner(env, "SELECT user_id, clinic_id FROM users WHERE email = 'biller@demo.example'")[0]
    ids = {}
    for name, created, revoked in [("live", "now()", None), ("ended_recently", "now() - interval '2 days'", "now() - interval '1 day'"),
                                   ("ended_long_ago", "now() - interval '40 days'", "now() - interval '39 days'"),
                                   ("expired_long_ago", "now() - interval '40 days'", None)]:
        ids[name] = owner(env, f"INSERT INTO auth_sessions (user_id, clinic_id, created_at, last_activity_at, idle_timeout, "
                               f"absolute_expires_at, revoked_at, revoke_reason) VALUES (%s, %s, {created}, {created}, "
                               f"interval '30 minutes', {created} + interval '12 hours', {revoked or 'NULL'}, "
                               f"{'%s' if revoked else 'NULL'}) RETURNING session_id",
                          *((user, clinic, "logout") if revoked else (user, clinic)))[0][0]
        owner(env, "INSERT INTO refresh_tokens (token_hash, session_id, generation, expires_at) "
                   "VALUES (%s, %s, 1, now() + interval '1 hour')", uuid.uuid4().bytes * 2, ids[name])
    worker = env["owner"].replace("postgres:postgres", "ehr_worker:ehr_worker_dev")
    with psycopg.connect(worker) as c:
        assert c.execute("SELECT session_purge()").fetchone()[0] >= 2
    left = {r[0] for r in owner(env, "SELECT session_id FROM auth_sessions")}
    assert ids["live"] in left and ids["ended_recently"] in left
    assert ids["ended_long_ago"] not in left and ids["expired_long_ago"] not in left
    assert owner(env, "SELECT count(*) FROM refresh_tokens WHERE session_id = ANY(%s)",
                 [ids["ended_long_ago"], ids["expired_long_ago"]])[0][0] == 0          # hashes go with them
    app_role = env["owner"].replace("postgres:postgres", "ehr_app:ehr_app_dev")
    with psycopg.connect(app_role) as c, pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("SELECT session_purge()")                                            # only the worker may purge
