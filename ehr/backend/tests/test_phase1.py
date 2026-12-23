"""Phase 1 checks against a real Postgres (RLS, triggers and grants can't be mocked).

EHR_TEST_ADMIN_URL=postgresql://postgres:postgres@localhost/postgres pytest -q
The fixture drops and recreates the database `ehr_test` on that server.
"""
import os
import re

import psycopg
import pyotp
import pytest
from fastapi.testclient import TestClient

from app import config, db, main, migrate, seed

ADMIN = os.environ.get("EHR_TEST_ADMIN_URL")
pytestmark = pytest.mark.skipif(not ADMIN, reason="set EHR_TEST_ADMIN_URL to a Postgres superuser URL")


@pytest.fixture(scope="module")
def env():
    db.close_all()   # pooled connections to the old test database would die with it
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute("DROP DATABASE IF EXISTS ehr_test WITH (FORCE)")
        c.execute("CREATE DATABASE ehr_test")
    owner = re.sub(r"/[^/]*$", "/ehr_test", ADMIN)
    migrate.migrate(owner)
    seed.seed(owner)
    host = re.search(r"@([^/]+)/", ADMIN).group(1)
    config.DATABASE_URL = f"postgresql://ehr_app:ehr_app_dev@{host}/ehr_test"
    config.WORKER_DATABASE_URL = f"postgresql://ehr_worker:ehr_worker_dev@{host}/ehr_test"
    config.JWT_SECRET = "test-secret-" + "x" * 32
    yield {"owner": owner, "client": TestClient(main.app)}
    db.close_all()


def login(client, email, secrets={}, fresh=False):
    """Password -> (enroll on first login) -> TOTP -> access headers.

    A TOTP code is accepted once (migration 010), so a second sign-in of the same account inside the same 30-second
    step would be refused, as it should. The helper therefore reuses this client's access token for an account while
    it is well inside its 15 minutes; fresh=True always signs in again (waiting for the next step if needed)."""
    import time
    cache = client.__dict__.setdefault("_ehr_tokens", {})
    if not fresh and email in cache and time.time() - cache[email][1] < 600:
        return cache[email][0]
    r = client.post("/auth/login", json={"email": email, "password": seed.DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    pending = {"Authorization": "Bearer " + r.json()["pending_token"]}
    if not r.json()["mfa_enrolled"]:
        secrets[email] = client.post("/auth/mfa/enroll", headers=pending).json()["secret"]
    totp = pyotp.TOTP(secrets[email])
    r = client.post("/auth/mfa/verify", headers=pending, json={"code": totp.now()})
    if r.status_code == 401 and fresh:   # this step's code was already used: the next step's code is accepted soon
        time.sleep(totp.interval - time.time() % totp.interval + 0.5)
        r = client.post("/auth/mfa/verify", headers=pending, json={"code": totp.now()})
    assert r.status_code == 200, r.text
    heads = {"Authorization": "Bearer " + r.json()["access_token"]}
    cache[email] = (heads, time.time())
    return heads


def test_login_needs_password_and_mfa(env):
    c = env["client"]
    assert c.post("/auth/login", json={"email": "provider@demo.example", "password": "nope"}).status_code == 401
    assert c.post("/auth/login", json={"email": "ghost@demo.example", "password": "x"}).status_code == 401
    r = c.post("/auth/login", json={"email": "provider@demo.example", "password": seed.DEMO_PASSWORD})
    pending = {"Authorization": "Bearer " + r.json()["pending_token"]}
    assert c.post("/patients/search", headers=pending, json={}).status_code == 401          # password alone: no data
    assert c.post("/patients/search", json={}).status_code == 401
    login(c, "provider@demo.example")
    # once enrolled, a password holder cannot re-enroll a new authenticator
    r = c.post("/auth/login", json={"email": "provider@demo.example", "password": seed.DEMO_PASSWORD})
    pending = {"Authorization": "Bearer " + r.json()["pending_token"]}
    assert c.post("/auth/mfa/enroll", headers=pending).status_code == 409
    assert c.post("/auth/mfa/verify", headers=pending, json={"code": "000000"}).status_code == 401


def test_clinics_are_isolated(env):
    c = env["client"]
    a, b = login(c, "provider@demo.example"), login(c, "provider@other.example")
    names_a = {p["last_name"] for p in c.post("/patients/search", headers=a, json={}).json()}
    names_b = {p["last_name"] for p in c.post("/patients/search", headers=b, json={}).json()}
    assert len(names_a) == 5 and len(names_b) == 2 and not names_a & names_b
    other_id = c.post("/patients/search", headers=b, json={}).json()[0]["patient_id"]
    assert c.get(f"/patients/{other_id}", headers=a).status_code == 404
    assert c.post("/encounters", headers=a, json={"patient_id": other_id}).status_code == 404
    # the app role sees nothing at all without a clinic set (clinics included, since 006) and cannot write
    with psycopg.connect(env["owner"]) as owner:
        clinic = owner.execute("SELECT clinic_id FROM clinics LIMIT 1").fetchone()[0]
    with psycopg.connect(config.DATABASE_URL) as conn:
        assert conn.execute("SELECT count(*) FROM patients").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM clinics").fetchone()[0] == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("INSERT INTO patients (clinic_id, first_name, last_name, dob) "
                         "VALUES (%s, 'X', 'Y', '2000-01-01')", (clinic,))


def test_tech_handoff_and_audit(env):
    c = env["client"]
    doc, tech, admin = (login(c, f"{r}@demo.example") for r in ("provider", "technician", "admin"))
    pid = c.post("/patients/search", headers=doc, json={"q": "Synth"}).json()[0]["patient_id"]
    enc = c.post("/encounters", headers=doc, json={"patient_id": pid, "chief_complaint": "blurry OS"})
    assert enc.status_code == 201, enc.text
    eid = enc.json()["encounter_id"]
    r = c.put(f"/encounters/{eid}/findings", headers=tech,
              json={"va_sc_od": "20/25", "va_sc_os": "20/60", "iop_od": 15, "iop_os": 17})
    assert r.status_code == 200, r.text
    assert c.put(f"/encounters/{eid}/findings", headers=tech, json={"plan_text": "x"}).status_code == 403
    assert c.put(f"/encounters/{eid}/findings", headers=tech, json={"iop_od": 100}).status_code == 422   # up to 99 since migration 043: some devices read that far
    assert c.put(f"/encounters/{eid}/findings", headers=doc,
                 json={"lens_os": "2+ NS"}).json()["iop_os"] == 17   # partial update keeps vitals
    got = c.get(f"/encounters/{eid}", headers=doc).json()
    assert got["status"] == "in-progress" and got["findings"]["va_sc_os"] == "20/60"

    log = c.get("/audit", headers=admin).json()
    mine = [(l["action"], l["table_name"]) for l in log if l["record_id"] in (eid, pid)]
    assert ("CREATE", "encounters") in mine and ("CREATE", "clinical_findings") in mine
    assert ("UPDATE", "clinical_findings") in mine and ("READ", "clinical_findings") in mine
    assert ("READ", "patients") in mine
    assert all(l["user_id"] for l in log if l["record_id"] == eid)   # who did it is recorded
    assert c.get("/audit", headers=doc).status_code == 403


def test_emptying_a_measurement_asks_like_replacing_it(env):
    """A box emptied on a page opened before a colleague's change would erase the value they never saw."""
    c = env["client"]
    doc, tech = login(c, "provider@demo.example"), login(c, "technician@demo.example")
    pid = c.post("/patients/search", headers=doc, json={"q": "Synth"}).json()[0]["patient_id"]
    url = f"/encounters/{c.post('/encounters', headers=doc, json={'patient_id': pid}).json()['encounter_id']}/findings"
    assert c.put(url, headers=tech, json={"iop_od": 24}).status_code == 200
    r = c.put(url, headers=tech, json={"iop_od": None})
    assert r.status_code == 409 and r.json()["detail"]["conflicts"] == {"iop_od": {"on_file": "24", "new": ""}}
    assert c.put(url, headers=tech, json={"iop_od": None, "iop_os": None}, params={"confirm": True}).json()["iop_od"] is None
    assert c.put(url, headers=tech, json={"iop_od": 24}).status_code == 200
    r = c.put(url, headers=tech, json={"iop_od": 30, "replaces": {"iop_od": "28"}})   # changed since the person was asked
    assert r.status_code == 409 and c.get(url[:-9], headers=tech).json()["findings"]["iop_od"] == 24
    assert c.put(url, headers=tech, json={"iop_od": None, "replaces": {"iop_od": "24"}}).json()["iop_od"] is None
    assert c.put(url, headers=tech, json={"iop_od": None}).status_code == 200   # already empty: nothing to ask


def test_vision_is_kept_as_measured(env):
    """Letters missed on the line and the distance of counting fingers are part of the measurement (were refused)."""
    va = lambda v: main.FindingsIn(va_cc_od=v).va_cc_od
    for typed, kept in {"20/25": "20/25", "20/25-2": "20/25 -2", " 20/40 + 1 ": "20/40 +1", "cf": "CF", "CF 3ft": "CF 3 FT",
                        "hm @ 2'": "HM 2 FT", "20/25\u22121": "20/25 -1", "CF at 3 feet": "CF 3 FT", "nlp": "NLP"}.items():
        assert va(typed) == kept and va(kept) == kept
    assert va(None) is None
    from app import scribe_review
    from app.ambient import reconcile
    said = "Vision with glasses 20/25 right eye."   # the same line as dictated is no contradiction, another line is
    assert not scribe_review.check_va(said, {"va_cc_od": "20/25 -2"}) and scribe_review.check_va(said, {"va_cc_od": "20/40 -2"})
    assert reconcile._same_measure("20/25 -2", "20/25") and reconcile._same_measure("CF 3 FT", "CF")
    assert not reconcile._same_measure("20/40 -2", "20/25") and not reconcile._same_measure("20/25", "20/25 -2")
    for bad in ("20/4", "20/00", "20/05", "20/25-22", "20/30 ph 20/20", "NLP 3", "CF -2", "", "good"):
        with pytest.raises(ValueError):
            va(bad)


def test_audit_log_is_append_only(env):
    with psycopg.connect(config.DATABASE_URL) as conn:        # app role: no grant
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM audit_logs")
    with psycopg.connect(env["owner"]) as conn:               # even the owner: trigger blocks it
        for stmt in ("UPDATE audit_logs SET action = 'READ'", "DELETE FROM audit_logs",
                     "TRUNCATE audit_logs"):
            with pytest.raises(psycopg.errors.RaiseException):
                conn.execute(stmt)
            conn.rollback()
